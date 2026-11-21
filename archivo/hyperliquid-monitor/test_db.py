"""
Pruebas de la capa de base de datos, con foco en la ventana temporal.
    python3 test_db.py

La razón de existir de este archivo: el formato del timestamp NO es cosmético.
Guardarlo como ISO ('...T10:00:00+00:00') rompía silenciosamente el filtro de
7 días, porque SQLite compara texto y la 'T' ordena después del espacio que usa
`datetime('now')`. El bug no daba error: sólo z-scores calculados sobre una
ventana equivocada. Estas pruebas lo fijan.
"""

import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.collector import TS_FORMAT, _now_ts
from app.db import Database

fails = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FALLA {name} {detail}")
        fails.append(name)


def at(hours_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).strftime(TS_FORMAT)


tmp = Path(tempfile.mkdtemp()) / "t.db"
db = Database(tmp)

print("formato de timestamp")
ts = _now_ts()
check("sin 'T' (rompe la comparación de SQLite)", "T" not in ts, f"({ts})")
check("sin sufijo de zona", "+" not in ts and not ts.endswith("Z"), f"({ts})")
check("parseable con el formato declarado", bool(datetime.strptime(ts, TS_FORMAT)))

print("\nventana de historia")
# Mismo día pero ANTERIOR al corte: es el caso exacto que el bug dejaba pasar.
rows = [
    {"ts": at(2), "coin": "BTC", "funding_hourly": 0.001, "open_interest": 10.0, "n_samples": 0},
    {"ts": at(100), "coin": "BTC", "funding_hourly": 0.002, "open_interest": 20.0, "n_samples": 0},
    {"ts": at(200), "coin": "BTC", "funding_hourly": 0.003, "open_interest": 30.0, "n_samples": 0},
    {"ts": at(400), "coin": "BTC", "funding_hourly": 0.004, "open_interest": 40.0, "n_samples": 0},
]
db.insert_snapshots(rows)

h = db.history_for_scoring(168)
btc = h.get("BTC", [])
check("ventana 168h trae sólo lo de adentro (2h y 100h)", len(btc) == 2, f"(trajo {len(btc)})")

h24 = db.history_for_scoring(24)
check("ventana 24h trae sólo la de 2h", len(h24.get("BTC", [])) == 1, f"(trajo {len(h24.get('BTC', []))})")

h500 = db.history_for_scoring(500)
check("ventana 500h las trae todas", len(h500.get("BTC", [])) == 4)

check("ordenadas de más vieja a más nueva",
      [r["funding_hourly"] for r in btc] == [0.002, 0.001])

print("\nUNIQUE(ts, coin)")
same = at(2)
db.insert_snapshots([{"ts": same, "coin": "ETH", "funding_hourly": 0.01, "open_interest": 1.0, "n_samples": 0}])
db.insert_snapshots([{"ts": same, "coin": "ETH", "funding_hourly": 0.02, "open_interest": 2.0, "n_samples": 0}])
eth = db.history_for_scoring(168).get("ETH", [])
check("reinsertar el mismo (ts, coin) reemplaza, no duplica", len(eth) == 1, f"(hay {len(eth)})")
check("y se queda con el valor nuevo", eth and eth[0]["funding_hourly"] == 0.02)

print("\nNULL vs 0 en los derivados")
db.insert_snapshots([{"ts": at(1), "coin": "SIN", "funding_hourly": 0.001,
                      "open_interest": 5.0, "divergence_score": None, "n_samples": 0}])
snap = [r for r in db.latest_snapshot() if r["coin"] == "SIN"]
check("un score sin historia se guarda como NULL, no como 0",
      snap and snap[0]["divergence_score"] is None)

print("\nbitácora de corridas")
db.record_run(at(0), True, 177, 64, 31.5, None)
db.record_run(at(1), False, 0, 0, 2.0, "boom")
runs = db.recent_runs(5)
check("guarda ok y error", len(runs) == 2 and any(r["error"] == "boom" for r in runs))
check("más reciente primero", runs[0]["ok"] == 1)

print()
if fails:
    print(f"{len(fails)} PRUEBA(S) FALLARON: {fails}")
    sys.exit(1)
print("todas las pruebas pasaron")
