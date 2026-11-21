"""
Pruebas de persistencia: abrir/cerrar posiciones y los agregados de summary().
    python3 test_db.py

El foco está en summary(): que 'expired_missing_price' NUNCA entre en el PnL
promedio (no es un resultado real de la estrategia, es un hueco del
colector), y que una posición 'open' tampoco cuente hasta cerrarse.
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
    return Database(Path(tempfile.mkdtemp()) / "pt.db")


# ── abrir y leer ──────────────────────────────────────────────────────────────
print("open_position / open_positions")

db = new_db()
db.open_position(coin="BTC", direction="short", entry_ts="2026-09-01 12:00:00", entry_price=100.0,
                  entry_score=0.8, entry_n_samples=30, entry_confidence="provisional", notional_usd=100.0)
open_ = db.open_positions()
check("aparece como abierta", len(open_) == 1)
check("guarda la dirección", open_[0]["direction"] == "short")
check("status arranca en open", open_[0]["status"] == "open")

# UNIQUE(coin, entry_ts): abrir dos veces la MISMA vela para el mismo activo
# no debe duplicar la fila (protege contra un scheduler que corre dos veces
# por un reintento).
try:
    db.open_position(coin="BTC", direction="short", entry_ts="2026-09-01 12:00:00", entry_price=101.0,
                      entry_score=0.8, entry_n_samples=30, entry_confidence="provisional", notional_usd=100.0)
    check("UNIQUE(coin, entry_ts) rechaza el duplicado", False, "no lanzó excepción")
except Exception:
    check("UNIQUE(coin, entry_ts) rechaza el duplicado", True)

# ── cerrar con ganancia y con pérdida ────────────────────────────────────────
print("\ncerrar posiciones")

db2 = new_db()
db2.open_position(coin="BTC", direction="long", entry_ts="2026-09-01 12:00:00", entry_price=100.0,
                   entry_score=-0.7, entry_n_samples=150, entry_confidence="ok", notional_usd=100.0)
db2.open_position(coin="ETH", direction="short", entry_ts="2026-09-01 12:00:00", entry_price=50.0,
                   entry_score=0.7, entry_n_samples=150, entry_confidence="ok", notional_usd=100.0)
db2.open_position(coin="SOL", direction="long", entry_ts="2026-09-01 12:00:00", entry_price=20.0,
                   entry_score=-0.65, entry_n_samples=40, entry_confidence="provisional", notional_usd=100.0)

btc_id = next(p["id"] for p in db2.open_positions() if p["coin"] == "BTC")
eth_id = next(p["id"] for p in db2.open_positions() if p["coin"] == "ETH")
sol_id = next(p["id"] for p in db2.open_positions() if p["coin"] == "SOL")

# BTC: long que sube -> gana.
db2.close_position(btc_id, exit_ts="2026-09-01 16:00:00", exit_price=110.0, pnl_usd=10.0, pnl_pct=10.0,
                    status="closed", close_reason=None)
# ETH: short que sube -> pierde.
db2.close_position(eth_id, exit_ts="2026-09-01 16:00:00", exit_price=55.0, pnl_usd=-10.0, pnl_pct=-10.0,
                    status="closed", close_reason=None)
# SOL: nunca apareció un snapshot en el horizonte -> expira, sin resultado real.
db2.close_position(sol_id, exit_ts=None, exit_price=None, pnl_usd=None, pnl_pct=None,
                    status="expired_missing_price", close_reason="sin snapshot ±10min")

check("no quedan posiciones abiertas", db2.open_positions() == [])

counts = db2.counts()
check("counts distingue closed de expired", counts.get("closed") == 2 and counts.get("expired_missing_price") == 1,
      f"({counts})")

summary = db2.summary()
check("n_closed cuenta sólo closed, no expired", summary["n_closed"] == 2, f"({summary})")
check("total_pnl_usd suma ganancia y pérdida (0 neto acá)", summary["total_pnl_usd"] == 0.0, f"({summary})")
check("avg_pnl_pct promedia sólo closed (10 y -10 -> 0)", summary["avg_pnl_pct"] == 0.0, f"({summary})")
check("win_rate_pct es 50% (1 de 2 closed ganó)", summary["win_rate_pct"] == 50.0, f"({summary})")
check("n_expired_missing_price cuenta el hueco", summary["n_expired_missing_price"] == 1, f"({summary})")

# ── base vacía no rompe nada ──────────────────────────────────────────────────
print("\nbase vacía")
db3 = new_db()
s = db3.summary()
check("n_closed 0 sin romper", s["n_closed"] == 0)
check("avg_pnl_pct es None, no 0 (0 sería un resultado real inexistente)", s["avg_pnl_pct"] is None, f"({s})")
check("win_rate_pct es None sin closed", s["win_rate_pct"] is None, f"({s})")
check("counts vacío no rompe", db3.counts() == {})

print()
if fails:
    print(f"{len(fails)} PRUEBA(S) FALLARON: {fails}")
    sys.exit(1)
print("todas las pruebas pasaron")
