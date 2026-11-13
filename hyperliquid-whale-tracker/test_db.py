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

print()
if fails:
    print("%d PRUEBA(S) FALLARON: %s" % (len(fails), fails))
    sys.exit(1)
print("todas las pruebas pasaron")
