"""
Pruebas de db.py: sincronización de wallets, filtro de polling por estilo de
trading, y la migración de `trading_style`/`month_turnover` sobre un esquema
"legacy" real (sin esas columnas) — mismo patrón ya usado en el radar-rhc
cancelado para no romper datos ya desplegados.
    python3 test_db.py
"""

import sqlite3
import sys
import tempfile
from pathlib import Path

from app.db import Database

fails = []


def check(name, cond, detail=""):
    print(("  ok    " if cond else "  FALLA ") + name + ("" if cond else "  " + detail))
    if not cond:
        fails.append(name)


def new_db() -> Database:
    return Database(Path(tempfile.mkdtemp()) / "hlwt.db")


def wallet(address, rank, trading_style="normal", month_turnover=1.0):
    return {
        "address": address, "rank": rank, "pnl_alltime": 1000.0,
        "account_value": 1_000_000.0, "month_turnover": month_turnover,
        "trading_style": trading_style,
    }


# ── sync_tracked_wallets + active_wallets_for_polling ────────────────────────
print("sync_tracked_wallets / active_wallets_for_polling")

db = new_db()
db.sync_tracked_wallets(
    [wallet("0xaaa", 1, "normal"), wallet("0xbbb", 2, "high_frequency", 168.0)],
    "2026-09-09 00:00:00",
)
check("active_wallets trae TODAS (transparencia, no oculta las HFT)", len(db.active_wallets()) == 2)
polling = db.active_wallets_for_polling()
check("active_wallets_for_polling excluye las high_frequency", [w["address"] for w in polling] == ["0xaaa"])

counts = db.counts()
check("counts refleja cuántas quedaron excluidas por alta frecuencia", counts["high_frequency_excluded"] == 1)
check("counts sigue contando el total activo sin filtrar", counts["active"] == 2)

# Una wallet sin clasificación todavía (trading_style=None) NO debe excluirse
# — nunca excluir por un dato ausente.
db2 = new_db()
db2.sync_tracked_wallets([{
    "address": "0xccc", "rank": 1, "pnl_alltime": 1.0, "account_value": 1.0,
    "month_turnover": None, "trading_style": None,
}], "2026-09-09 00:00:00")
check(
    "trading_style=None no excluye del polling (dato ausente no es lo mismo que 'es HFT')",
    len(db2.active_wallets_for_polling()) == 1,
)

# ── Desactivación al salir del top ────────────────────────────────────────────
print("\ndesactivación al salir del top")

db3 = new_db()
db3.sync_tracked_wallets([wallet("0xaaa", 1), wallet("0xbbb", 2)], "2026-09-09 00:00:00")
db3.sync_tracked_wallets([wallet("0xaaa", 1)], "2026-09-09 01:00:00")  # 0xbbb salió del top
check("la que salió del top queda desactivada, no borrada", db3.counts() == {"total": 2, "active": 1, "high_frequency_excluded": 0})

# ── Migración sobre esquema legacy real ──────────────────────────────────────
print("\nmigración de trading_style/month_turnover (esquema legacy real)")

legacy_path = Path(tempfile.mkdtemp()) / "legacy.db"
_conn = sqlite3.connect(legacy_path)
_conn.execute("""
    CREATE TABLE rhwt_tracked_wallets (
        address TEXT PRIMARY KEY, rank INTEGER, pnl_alltime REAL, account_value REAL,
        tracking_active INTEGER NOT NULL DEFAULT 1, last_fill_time INTEGER,
        added_at TEXT NOT NULL, deactivated_at TEXT
    )
""")
_conn.execute(
    "INSERT INTO rhwt_tracked_wallets (address, rank, pnl_alltime, account_value, added_at) VALUES (?,?,?,?,?)",
    ("0xdddd", 1, 1.0, 1.0, "2026-09-09 00:00:00"),
)
_conn.commit()
_conn.close()

db4 = Database(legacy_path)  # el constructor corre _init() -> la migración real
row = db4.active_wallets()[0]
check("la fila legacy sigue ahí después de migrar", row["address"] == "0xdddd")
check("trading_style queda NULL para filas legacy (no se inventa un valor)", row["trading_style"] is None)
check("una wallet legacy (sin clasificar) sigue pollenándose", len(db4.active_wallets_for_polling()) == 1)

print("whale_positions")
db5 = new_db()
db5.sync_tracked_wallets([wallet("0xreal", 1), wallet("0xmm", 2, trading_style="high_frequency", month_turnover=168.0),
                          wallet("0xplana", 3)], "2026-11-13 00:00:00")
resumen = lambda l, s_, n: {"long_usd": l, "short_usd": s_, "n_positions": n, "unrealized_pnl": 5.0, "funding_collected": 0.0}
pos = lambda coin, szi, v: {"coin": coin, "szi": szi, "position_value_usd": v, "entry_px": 1.0, "unrealized_pnl": 1.0,
                            "leverage": 3.0, "liquidation_px": 0.5, "cum_funding": 0.0}
db5.save_wallet_positions("2026-11-13 00:15:00", "0xreal", 1e6, "directional", resumen(2e6, 1e6, 2),
                          [pos("BTC", 1.0, 2e6), pos("ETH", -10.0, 1e6)])
db5.save_wallet_positions("2026-11-13 00:15:00", "0xmm", 1e6, "directional", resumen(9e6, 9e6, 1), [pos("BTC", 1.0, 9e6)])
db5.save_wallet_positions("2026-11-13 00:15:00", "0xplana", 1e6, "directional", resumen(0, 0, 0), [])
wp = db5.whale_positions()
check("el market maker no aparece, aunque tenga la mayor exposición", [w["wallet"] for w in wp["wallets"]] == ["0xreal"])
check("la wallet sin posiciones abiertas no se lista", all(w["wallet"] != "0xplana" for w in wp["wallets"]))
check("trae sus posiciones, la más grande primero", [p["coin"] for p in wp["wallets"][0]["positions"]] == ["BTC", "ETH"])
check("sin snapshots devuelve vacío", new_db().whale_positions() == {"snapshot_at": None, "wallets": []})

print("prune_old_positions con archivo")
import gzip, json
from datetime import datetime, timedelta


def _dia(dias_atras, hora="10:15:00"):
    return (datetime.utcnow() - timedelta(days=dias_atras)).strftime("%Y-%m-%d ") + hora


def _poblar(d):
    for atras in (10, 8, 7, 0):
        for hora in ("00:15:00", "23:45:00"):
            d.save_wallet_positions(_dia(atras, hora), "0xreal", 1e6, "directional", resumen(2e6, 1e6, 2),
                                    [pos("BTC", 1.0, 2e6), pos("ETH", -10.0, 1e6)])


def _filas(d):
    with d.connect() as c:
        return c.execute("SELECT COUNT(*) FROM rhwt_positions").fetchone()[0]


d6 = new_db()
_poblar(d6)
arch = Path(tempfile.mkdtemp()) / "archivo"
check("antes: 8 snapshots x 2 posiciones", _filas(d6) == 16)
borradas = d6.prune_old_positions(7, str(arch))
check("borra sólo los días completos más viejos que la retención (10 y 8 días atrás)", borradas == 8 and _filas(d6) == 8)
check("el día del borde (hace 7 días) y hoy se conservan",
      _filas(d6) == 8 and not (arch / "positions" / f"{_dia(7)[:10]}.jsonl.gz").exists())
f10 = arch / "positions" / f"{_dia(10)[:10]}.jsonl.gz"
check("el día borrado quedó en un .jsonl.gz", f10.exists() and not list((arch / "positions").glob("*.tmp")))
with gzip.open(f10, "rt", encoding="utf-8") as fh:
    arch_filas = [json.loads(l) for l in fh]
check("el archivo tiene TODAS las filas del día, con todas las columnas",
      len(arch_filas) == 4 and set(arch_filas[0]) == {"snapshot_at", "wallet", "coin", "szi", "position_value_usd",
                                                      "entry_px", "unrealized_pnl", "leverage", "liquidation_px", "cum_funding"})
check("los valores se conservan (BTC largo 1.0, ETH corto -10.0)",
      {(r["coin"], r["szi"]) for r in arch_filas} == {("BTC", 1.0), ("ETH", -10.0)})
check("una segunda corrida no hace nada (idempotente)", d6.prune_old_positions(7, str(arch)) == 0 and _filas(d6) == 8)

d7 = new_db()
_poblar(d7)
bloqueado = Path(tempfile.mkdtemp()) / "no_es_carpeta"
bloqueado.write_text("soy un archivo, no se puede crear carpeta adentro")
check("si el archivo no se puede escribir, NO se borra nada (aunque venza)",
      d7.prune_old_positions(7, str(bloqueado)) == 0 and _filas(d7) == 16)

d8 = new_db()
_poblar(d8)
check("sin archive_dir se comporta como antes (purga por timestamp)", d8.prune_old_positions(7) >= 8 and _filas(d8) <= 8)

print("rhwt_runs: dos corridas en el mismo segundo")
db9 = new_db()
db9.record_run("2026-11-21 15:00:00", "fills_poll", True, "93 fills", None)
db9.record_run("2026-11-21 15:00:00", "positions_poll", True, "31 de 50", None)
db9.record_run("2026-11-21 15:00:00", "leaderboard_refresh", False, None, "boom")
runs = db9.recent_runs(10)
check("las tres corridas del mismo segundo quedan (antes se pisaban)", sorted(r["job"] for r in runs) ==
      ["fills_poll", "leaderboard_refresh", "positions_poll"])
check("recent_runs no expone el id interno", set(runs[0]) == {"ts", "job", "ok", "detail", "error"})
db9.record_run("2026-11-21 15:02:00", "fills_poll", True, "x", None)
check("sigue ordenado de más nuevo a más viejo", db9.recent_runs(1)[0]["ts"] == "2026-11-21 15:02:00")

print("rhwt_runs: migración desde el esquema viejo (ts como clave)")
viejo_path = Path(tempfile.mkdtemp()) / "viejo.db"
_c = sqlite3.connect(viejo_path)
_c.execute("CREATE TABLE rhwt_runs (ts TEXT PRIMARY KEY, job TEXT NOT NULL, ok INTEGER NOT NULL, detail TEXT, error TEXT)")
_c.executemany("INSERT INTO rhwt_runs VALUES (?,?,?,?,?)",
               [("2026-11-20 10:00:00", "fills_poll", 1, "a", None), ("2026-11-20 10:02:00", "fills_poll", 0, None, "err"),
                ("2026-11-20 10:15:00", "positions_poll", 1, "b", None)])
_c.commit()
_c.close()
db10 = Database(viejo_path)
runs = db10.recent_runs(10)
check("la migración conserva todas las filas", len(runs) == 3)
check("conserva el contenido (incluido el error)", any(r["error"] == "err" and r["ok"] == 0 for r in runs))
db10.record_run("2026-11-20 10:15:00", "fills_poll", True, "mismo segundo", None)
check("después de migrar, el mismo segundo ya no se pisa", len(db10.recent_runs(10)) == 4)
Database(viejo_path)  # reabrir no vuelve a migrar ni falla
check("reabrir una base ya migrada no pierde nada", len(Database(viejo_path).recent_runs(10)) == 4)
with Database(viejo_path).connect() as _cx:
    check("no queda la tabla temporal de la migración", not _cx.execute(
        "SELECT 1 FROM sqlite_master WHERE name='rhwt_runs_viejo'").fetchone())

print("wallets fijas (no rotan)")
A1, A2, A3 = "0x" + "a" * 40, "0x" + "b" * 40, "0x" + "c" * 40


def _fila(d, addr):
    with d.connect() as c:
        r = c.execute("SELECT * FROM rhwt_tracked_wallets WHERE address=?", (addr,)).fetchone()
    return dict(r) if r else None


d11 = new_db()
d11.sync_tracked_wallets([wallet(A1, 1), wallet(A2, 2), wallet(A3, 3)], "2026-11-01 00:00:00")
d11.set_last_fill_time(A1, 1_700_000_000_000)
check("sin fijar nada, todas arrancan como no fijas", all(_fila(d11, a)["pinned"] == 0 for a in (A1, A2, A3)))
fijadas = d11.pin_all_active()
check("pin_all_active fija las tres y devuelve sus direcciones", sorted(fijadas) == sorted([A1, A2, A3]) and
      all(_fila(d11, a)["pinned"] == 1 for a in (A1, A2, A3)))

# Un refresh posterior ya NO trae a A1 ni A3: el leaderboard rotó.
r = d11.sync_tracked_wallets([wallet(A2, 1), wallet("0x" + "d" * 40, 2)], "2026-11-10 00:00:00")
check("las fijas NO se desactivan al salir del top", _fila(d11, A1)["tracking_active"] == 1 and
      _fila(d11, A3)["tracking_active"] == 1 and _fila(d11, A1)["deactivated_at"] is None)
check("no cuenta como desactivada ninguna fija", r["deactivated"] == 0)
d11.sync_tracked_wallets([wallet("0x" + "d" * 40, 1)], "2026-11-11 00:00:00")
check("una fija ausente del refresh sigue activa, y la nueva ('d') queda activa",
      _fila(d11, A2)["tracking_active"] == 1 and _fila(d11, "0x" + "d" * 40)["tracking_active"] == 1)
d11.sync_tracked_wallets([wallet(A1, 5)], "2026-11-12 00:00:00")
check("una no fija ('d') que sale del top se desactiva",
      _fila(d11, "0x" + "d" * 40)["tracking_active"] == 0 and _fila(d11, "0x" + "d" * 40)["deactivated_at"] == "2026-11-12 00:00:00")
check("actualizar los datos del leaderboard no desfija", _fila(d11, A1)["pinned"] == 1 and _fila(d11, A1)["rank"] == 5)
check("las fijas conservan su cursor de fills", _fila(d11, A1)["last_fill_time"] == 1_700_000_000_000)

# Reactivar una desactivada (el caso de 0x5b5d): se conserva added_at y el cursor.
d12 = new_db()
d12.sync_tracked_wallets([wallet(A1, 1)], "2026-09-09 02:00:00")
d12.set_last_fill_time(A1, 1_790_000_000_000)
d12.sync_tracked_wallets([wallet(A2, 1)], "2026-11-16 18:00:00")
check("antes de fijarla, A1 quedó desactivada por la rotación", _fila(d12, A1)["tracking_active"] == 0)
res = d12.set_pinned([A1], "2026-11-21 20:00:00")
f = _fila(d12, A1)
check("set_pinned la reactiva y la cuenta como reactivada", f["tracking_active"] == 1 and f["pinned"] == 1 and
      f["deactivated_at"] is None and res == {"nuevas": 0, "reactivadas": 1})
check("conserva added_at (la ventana fuera de muestra no se mueve)", f["added_at"] == "2026-09-09 02:00:00")
check("conserva el cursor: el próximo sondeo recupera el hueco", f["last_fill_time"] == 1_790_000_000_000)
check("vuelve a pollearse", A1 in [w["address"] for w in d12.active_wallets_for_polling()])

# Una dirección que no estaba en la base.
res = d12.set_pinned([A3], "2026-11-21 20:00:00")
f = _fila(d12, A3)
check("una dirección nueva se agrega activa y fija, sin inventar datos del leaderboard",
      res == {"nuevas": 1, "reactivadas": 0} and f["pinned"] == 1 and f["tracking_active"] == 1 and
      f["rank"] is None and f["added_at"] == "2026-11-21 20:00:00" and f["last_fill_time"] is None)
check("fijar dos veces no duplica ni rompe", d12.set_pinned([A3], "2026-11-22 00:00:00") == {"nuevas": 0, "reactivadas": 0} and
      _fila(d12, A3)["added_at"] == "2026-11-21 20:00:00")

# Una fija de alta frecuencia sigue sin pollearse (fijar no pisa esa regla).
d13 = new_db()
d13.sync_tracked_wallets([wallet(A1, 1, trading_style="high_frequency", month_turnover=168.0)], "2026-11-01 00:00:00")
d13.set_pinned([A1], "2026-11-02 00:00:00")
check("una fija 'high_frequency' sigue excluida del polling", d13.active_wallets_for_polling() == [])

# Migración: una base de antes de `pinned`.
legacy2 = Path(tempfile.mkdtemp()) / "sin_pinned.db"
_c2 = sqlite3.connect(legacy2)
_c2.execute("""
    CREATE TABLE rhwt_tracked_wallets (
        address TEXT PRIMARY KEY, rank INTEGER, pnl_alltime REAL, account_value REAL, month_turnover REAL,
        trading_style TEXT, tracking_active INTEGER NOT NULL DEFAULT 1, last_fill_time INTEGER,
        added_at TEXT NOT NULL, deactivated_at TEXT
    )
""")
_c2.execute("INSERT INTO rhwt_tracked_wallets (address, rank, tracking_active, added_at) VALUES (?,?,?,?)",
            (A1, 1, 1, "2026-09-09 00:00:00"))
_c2.commit()
_c2.close()
d14 = Database(legacy2)
check("la migración agrega `pinned` en 0 y no pierde la fila", _fila(d14, A1)["pinned"] == 0 and _fila(d14, A1)["rank"] == 1)
check("reabrir una base ya migrada no falla", Database(legacy2).active_wallets()[0]["address"] == A1)

# parse_fijas
from app.leaderboard import parse_fijas  # noqa: E402
check("parse_fijas: minúsculas, sin repetidas, ignora vacías",
      parse_fijas(" 0x" + "A" * 40 + " , ," + A2 + "," + A2 + ",") == [A1, A2])
check("parse_fijas: lo que no es una dirección se ignora (no tumba el refresh)",
      parse_fijas("hola,0x123," + A1) == [A1])
check("parse_fijas: vacío", parse_fijas("") == [] and parse_fijas(None) == [])

# app/fijar.py (el comando)
import os as _os  # noqa: E402
_os.environ["HLWT_DB_PATH"] = str(Path(tempfile.mkdtemp()) / "fijar.db")
import importlib  # noqa: E402
import app.config as _cfg  # noqa: E402
importlib.reload(_cfg)
import app.db as _dbm, app.fijar as _fijar  # noqa: E402,E401
importlib.reload(_fijar)
_fijar.settings = _cfg.settings
_d = Database(_cfg.settings.db_path)
_d.sync_tracked_wallets([wallet(A1, 1), wallet(A2, 2)], "2026-11-01 00:00:00")
_d.sync_tracked_wallets([wallet(A1, 1)], "2026-11-05 00:00:00")        # A2 se desactiva
check("(antes) A2 está desactivada", _fila(_d, A2)["tracking_active"] == 0)
check("el comando devuelve 0", _fijar.main(["--activas", A2]) == 0)
check("--activas fijó A1 y la dirección dada reactivó A2",
      _fila(_d, A1)["pinned"] == 1 and _fila(_d, A2)["pinned"] == 1 and _fila(_d, A2)["tracking_active"] == 1)

print()
if fails:
    print("%d PRUEBA(S) FALLARON: %s" % (len(fails), fails))
    sys.exit(1)
print("todas las pruebas pasaron")
