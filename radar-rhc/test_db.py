"""
Pruebas de persistencia: cursores, upsert idempotente y retiro de tokens.
    python3 test_db.py

El caso que más importa acá es la idempotencia de `upsert_token`: el
criterio de aceptación del spec es que un reinicio no duplique tokens. Con
`INSERT OR IGNORE` sobre una PRIMARY KEY, reprocesar el mismo log dos veces
(por ejemplo porque el cursor no se guardó antes de un crash) tiene que ser
un no-op la segunda vez, no una fila duplicada ni un error.
"""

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
    return Database(Path(tempfile.mkdtemp()) / "rhc.db")


def token_row(**overrides):
    row = dict(
        token_address="0xaaaa000000000000000000000000000000000a",
        symbol="TEST", name="Test Token", quote_token=None, quote_symbol=None,
        launchpad="pons", pair_address="0xcurve", deployer="0xdeployer",
        created_block=100, created_at="2026-09-08 12:00:00",
        is_verified_launch=1, tracking_active=1,
    )
    row.update(overrides)
    return row


# ── Cursores ─────────────────────────────────────────────────────────────────
print("cursores por launchpad")

db = new_db()
check("sin cursor todavía -> None", db.get_cursor("pons") is None)
db.set_cursor("pons", 12345, "2026-09-08 12:00:00")
check("cursor guardado se lee de vuelta", db.get_cursor("pons") == 12345)
db.set_cursor("pons", 12999, "2026-09-08 12:05:00")
check("cursor se actualiza (no se duplica la fila)", db.get_cursor("pons") == 12999)
check("otro launchpad no comparte cursor", db.get_cursor("flap") is None)

# ── upsert idempotente ────────────────────────────────────────────────────────
print("\nupsert_token: idempotencia (el criterio de aceptación del spec)")

db2 = new_db()
first = db2.upsert_token(**token_row())
check("primera vez inserta (True)", first is True)

second = db2.upsert_token(**token_row(symbol="OTRO_SYMBOL_SI_ESTO_APARECE_HAY_BUG"))
check("reprocesar el MISMO token_address no inserta de nuevo (False)", second is False)

rows = db2.recent_tokens(10)
check("sigue habiendo una sola fila, no dos", len(rows) == 1, "(%d filas)" % len(rows))
check("los datos son los de la PRIMERA inserción, no se pisan con la segunda",
      rows[0]["symbol"] == "TEST", "(%s)" % rows[0]["symbol"])

# ── retiro ────────────────────────────────────────────────────────────────────
print("\nretiro de tokens")

db3 = new_db()
db3.upsert_token(**token_row(token_address="0xbbbb000000000000000000000000000000000b"))
check("counts: 1 total, 1 activo", db3.counts() == {"total": 1, "active": 1})

db3.retire_token("0xbbbb000000000000000000000000000000000b", "2026-09-15 00:00:00", "edad > 7 días")
check("counts: 1 total, 0 activos tras retirar", db3.counts() == {"total": 1, "active": 0})
check("active_tokens() ya no lo trae", db3.active_tokens() == [])

retired = db3.recent_tokens(1)[0]
check("tracking_active queda en 0", retired["tracking_active"] == 0)
check("guarda el motivo del retiro", retired["retired_reason"] == "edad > 7 días")

# ── quote_token se puede completar después ───────────────────────────────────
print("\nupdate_token_quote")

db4 = new_db()
db4.upsert_token(**token_row(token_address="0xcccc000000000000000000000000000000000c", quote_token=None, quote_symbol=None))
db4.update_token_quote("0xcccc000000000000000000000000000000000c", "0xNVDA", "NVDA")
row = db4.recent_tokens(1)[0]
check("quote_token se completa sin tocar el resto de la fila", row["quote_token"] == "0xNVDA" and row["quote_symbol"] == "NVDA")

# ── runs ──────────────────────────────────────────────────────────────────────
print("\nrhc_runs")

db5 = new_db()
db5.record_run("2026-09-08 12:00:00", "discovery", ok=True, detail="3 nuevos", error=None)
db5.record_run("2026-09-08 12:05:00", "snapshot", ok=False, detail=None, error="rpc timeout")
runs = db5.recent_runs(10)
check("guarda las dos corridas", len(runs) == 2)
check("la más reciente primero", runs[0]["job"] == "snapshot")
check("guarda el error cuando ok=False", runs[0]["error"] == "rpc timeout")

print()
if fails:
    print("%d PRUEBA(S) FALLARON: %s" % (len(fails), fails))
    sys.exit(1)
print("todas las pruebas pasaron")
