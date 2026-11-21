"""
Pruebas de retornos forward.
    python3 test_forward_returns.py

El foco está en los tres estados y, sobre todo, en el caso que pidió el spec:
un horizonte que cae justo en un hueco del colector. Ese caso NO debe romper
el endpoint ni disfrazarse de `pending` (que implicaría "esperá, ya viene"),
sino reportarse como `missing`: no va a llegar nunca.

El reloj se inyecta para poder evaluar el corte pending/missing sin esperar
24 horas reales.
"""

import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.db import Database
from app.forward_returns import TOLERANCE_MIN, classify, forward_returns

fails = []
TS = "%Y-%m-%d %H:%M:%S"


def check(name, cond, detail=""):
    print(("  ok    " if cond else "  FALLA ") + name + ("" if cond else "  " + detail))
    if not cond:
        fails.append(name)


# Base fija para que las cuentas sean verificables a mano.
T0 = datetime(2026, 9, 1, 12, 0, 0, tzinfo=timezone.utc)


def at(h=0, m=0):
    return (T0 + timedelta(hours=h, minutes=m)).strftime(TS)


def snap(ts, coin="BTC", px=100.0, score=0.8, n=30):
    return {"ts": ts, "coin": coin, "mark_px": px, "divergence_score": score, "n_samples": n,
            "funding_hourly": 0.00001, "open_interest": 1000.0}


# ── classify: la regla, aislada ──────────────────────────────────────────────
print("classify (los tres estados)")

r = classify(at(0), 100.0, 1, 105.0, now=T0 + timedelta(hours=2))
check("precio presente -> ok", r["state"] == "ok")
check("retorno +5% bien calculado", abs(r["pct"] - 5.0) < 1e-9, "(%.4f)" % r["pct"])

r = classify(at(0), 100.0, 24, None, now=T0 + timedelta(hours=2))
check("horizonte lejano sin transcurrir -> pending", r["state"] == "pending")
check("pending no inventa un número", r["pct"] is None)

r = classify(at(0), 100.0, 1, None, now=T0 + timedelta(hours=5))
check("horizonte pasado sin dato -> missing", r["state"] == "missing")
check("missing no inventa un número", r["pct"] is None)
check("missing explica por qué", "colector" in r["reason"])

# El borde exacto: dentro de la ventana de tolerancia todavía puede aparecer.
r = classify(at(0), 100.0, 1, None, now=T0 + timedelta(hours=1, minutes=TOLERANCE_MIN - 1))
check("justo ANTES de cerrar la tolerancia -> sigue pending", r["state"] == "pending")
r = classify(at(0), 100.0, 1, None, now=T0 + timedelta(hours=1, minutes=TOLERANCE_MIN + 1))
check("justo DESPUÉS de cerrar la tolerancia -> missing", r["state"] == "missing")

r = classify(at(0), None, 1, 105.0, now=T0 + timedelta(hours=5))
check("sin precio base -> missing (no se resuelve esperando)", r["state"] == "missing")

r = classify(at(0), 100.0, 1, 95.0, now=T0 + timedelta(hours=2))
check("retorno negativo se calcula", abs(r["pct"] + 5.0) < 1e-9, "(%.4f)" % r["pct"])

r = classify(at(0), 100.0, 1, 100.0, now=T0 + timedelta(hours=2))
check("retorno 0 REAL es ok, no missing", r["state"] == "ok" and r["pct"] == 0.0)

# ── Integración contra SQLite ────────────────────────────────────────────────
print("\nintegración con la base")

db = Database(Path(tempfile.mkdtemp()) / "fr.db")

# Serie horaria de BTC con un HUECO deliberado en +4h: el colector estuvo
# caído esa hora. Es exactamente el caso 5 del spec.
rows = [
    snap(at(0), px=100.0, score=0.85),   # base
    snap(at(1), px=102.0, score=0.10),   # +1h  -> ok
    snap(at(2), px=103.0, score=0.10),
    snap(at(3), px=104.0, score=0.10),
    # at(4) FALTA a propósito: hueco del colector
    snap(at(5), px=108.0, score=0.10),
    snap(at(24), px=120.0, score=0.10),  # +24h -> ok
]
db.insert_snapshots(rows)

# Reloj muy posterior a todos los horizontes: lo que falte es `missing`.
res = forward_returns(db, coin="BTC", hours=24 * 30, now=T0 + timedelta(days=3))
check("devuelve la fila base", res["count"] >= 1, "(count=%d)" % res["count"])

base = next((r for r in res["rows"] if r["ts"] == at(0)), None)
check("encuentra el snapshot base", base is not None)

if base:
    h1, h4, h24 = base["returns"]["h1"], base["returns"]["h4"], base["returns"]["h24"]
    check("+1h  -> ok", h1["state"] == "ok", "(%s)" % h1["state"])
    check("+1h  retorno +2%", h1["pct"] is not None and abs(h1["pct"] - 2.0) < 1e-9)
    check("+4h  cae en el hueco -> missing (NO pending, NO 0)",
          h4["state"] == "missing", "(%s, pct=%s)" % (h4["state"], h4["pct"]))
    check("+4h  no devuelve número", h4["pct"] is None)
    check("+24h -> ok", h24["state"] == "ok", "(%s)" % h24["state"])
    check("+24h retorno +20%", h24["pct"] is not None and abs(h24["pct"] - 20.0) < 1e-9)

check("el tally cuenta el hueco", res["tally"]["h4"]["missing"] >= 1, "(%s)" % res["tally"]["h4"])

# Mismo dato, reloj TEMPRANO. Además de comprobar el estado, esto verifica la
# protección contra look-ahead: la fila de +24h EXISTE en la base (se insertó
# arriba), pero con el reloj en +2h no debe usarse — un backtest que tome un
# precio fechado en el futuro del momento evaluado queda invalidado entero.
res2 = forward_returns(db, coin="BTC", hours=24 * 30, now=T0 + timedelta(hours=2))
base2 = next((r for r in res2["rows"] if r["ts"] == at(0)), None)
check("con reloj temprano, +24h es pending aunque el dato ya esté en la base "
      "(sin look-ahead)",
      base2 and base2["returns"]["h24"]["state"] == "pending",
      "(%s)" % (base2["returns"]["h24"]["state"] if base2 else "?"))
check("y +1h sigue siendo ok (ya transcurrió)",
      base2 and base2["returns"]["h1"]["state"] == "ok")

# Tolerancia: un snapshot corrido 8 minutos SÍ cuenta; uno corrido 25 NO.
db2 = Database(Path(tempfile.mkdtemp()) / "tol.db")
db2.insert_snapshots([
    snap(at(0), coin="TOL", px=100.0, score=0.9),
    snap(at(1, 8), coin="TOL", px=110.0, score=0.1),    # dentro de ±10min
    snap(at(4, 25), coin="TOL", px=130.0, score=0.1),   # fuera de ±10min
])
res3 = forward_returns(db2, coin="TOL", hours=24 * 30, now=T0 + timedelta(days=3))
b3 = next((r for r in res3["rows"] if r["ts"] == at(0)), None)
check("snapshot a +1h08min entra por tolerancia",
      b3 and b3["returns"]["h1"]["state"] == "ok", "(%s)" % (b3["returns"]["h1"]["state"] if b3 else "?"))
check("snapshot a +4h25min queda fuera -> missing",
      b3 and b3["returns"]["h4"]["state"] == "missing", "(%s)" % (b3["returns"]["h4"]["state"] if b3 else "?"))

# Un score provisional (n_samples bajo) no debe entrar en la evaluación.
db3 = Database(Path(tempfile.mkdtemp()) / "ns.db")
db3.insert_snapshots([
    snap(at(0), coin="LOW", px=100.0, score=0.9, n=5),
    snap(at(0), coin="HIGH", px=100.0, score=0.9, n=50),
])
res4 = forward_returns(db3, hours=24 * 30, now=T0 + timedelta(days=3), min_samples=24)
coins = {r["coin"] for r in res4["rows"]}
check("excluye score con historia insuficiente", "LOW" not in coins)
check("incluye score con historia suficiente", "HIGH" in coins)

# Base vacía: el endpoint no debe romper.
db4 = Database(Path(tempfile.mkdtemp()) / "empty.db")
res5 = forward_returns(db4, now=T0)
check("base vacía no rompe", res5["count"] == 0 and res5["rows"] == [])

# Orden por |score| descendente, con negativos incluidos.
db5 = Database(Path(tempfile.mkdtemp()) / "ord.db")
db5.insert_snapshots([
    snap(at(0), coin="A", score=0.3),
    snap(at(0), coin="B", score=-0.9),
    snap(at(0), coin="C", score=0.6),
])
res6 = forward_returns(db5, hours=24 * 30, now=T0 + timedelta(days=3))
check("ordena por |score| desc (negativo grande primero)",
      [r["coin"] for r in res6["rows"]] == ["B", "C", "A"],
      "(%s)" % [r["coin"] for r in res6["rows"]])

print()
if fails:
    print("%d PRUEBA(S) FALLARON: %s" % (len(fails), fails))
    sys.exit(1)
print("todas las pruebas pasaron")
