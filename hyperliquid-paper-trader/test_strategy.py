"""
Pruebas de las reglas de entrada/salida y del match de precio más cercano.
    python3 test_strategy.py

Sin red ni DB: son funciones puras, igual que test_scoring.py en
hyperliquid-monitor.
"""

import sys
from datetime import datetime, timedelta, timezone

from app.live_pnl import open_unrealized_total
from app.market_relative import market_relative_pnl_pct
from app.pricing import nearest_price, parse_ts
from app.strategy import (
    ALERT_THRESHOLD,
    FULL_CONFIDENCE_SAMPLES,
    MIN_SAMPLES,
    confidence_label,
    entry_direction,
    funding_deviation_ann_pct,
    pnl_pct,
    rejection_reason,
)

fails = []


def check(name, cond, detail=""):
    print(("  ok    " if cond else "  FALLA ") + name + ("" if cond else "  " + detail))
    if not cond:
        fails.append(name)


# ── entry_direction ──────────────────────────────────────────────────────────
print("entry_direction")

check("score None -> sin entrada", entry_direction(None, 500) is None)
check("historia insuficiente -> sin entrada aunque el score sea extremo",
      entry_direction(0.99, MIN_SAMPLES - 1) is None)
check("score alto y positivo -> short (lectura contraria)",
      entry_direction(ALERT_THRESHOLD, MIN_SAMPLES) == "short")
check("score bajo y negativo -> long (lectura contraria)",
      entry_direction(-ALERT_THRESHOLD, MIN_SAMPLES) == "long")
check("justo debajo del umbral positivo -> sin entrada",
      entry_direction(ALERT_THRESHOLD - 0.01, MIN_SAMPLES) is None)
check("justo arriba del umbral negativo -> sin entrada",
      entry_direction(-ALERT_THRESHOLD + 0.01, MIN_SAMPLES) is None)
check("score en el borde exacto de historia mínima SÍ entra",
      entry_direction(ALERT_THRESHOLD, MIN_SAMPLES) == "short")

# ── confidence_label ─────────────────────────────────────────────────────────
print("\nconfidence_label")
check("por debajo del umbral de confianza plena -> provisional",
      confidence_label(FULL_CONFIDENCE_SAMPLES - 1) == "provisional")
check("en o por encima -> ok", confidence_label(FULL_CONFIDENCE_SAMPLES) == "ok")

# ── pnl_pct ───────────────────────────────────────────────────────────────────
# Comparación con tolerancia, no ==: 110/100 no es exactamente representable
# en binario y el resultado trae ruido de punto flotante en el último bit.
print("\npnl_pct")


def close(a, b, tol=1e-9):
    return abs(a - b) < tol


check("long con precio arriba gana", close(pnl_pct("long", 100, 110), 10.0))
check("long con precio abajo pierde", close(pnl_pct("long", 100, 90), -10.0))
check("short con precio abajo gana", close(pnl_pct("short", 100, 90), 10.0))
check("short con precio arriba pierde", close(pnl_pct("short", 100, 110), -10.0))
check("sin movimiento, pnl 0 para cualquier lado",
      close(pnl_pct("long", 100, 100), 0.0) and close(pnl_pct("short", 100, 100), 0.0))

# ── nearest_price / tolerancia ───────────────────────────────────────────────
print("\nnearest_price")

TS = "%Y-%m-%d %H:%M:%S"
T0 = datetime(2026, 9, 1, 12, 0, 0, tzinfo=timezone.utc)


def at(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


def point(minutes: int, px: float) -> dict:
    return {"ts": at(minutes).strftime(TS), "mark_px": px}


points = [point(-5, 99.0), point(8, 101.0), point(65, 105.0)]

# Target = T0 (minuto 0): el único punto dentro de ±10min es el de -5min.
hit = nearest_price(points, target=T0, tolerance_min=10)
check("elige el más cercano dentro de la tolerancia", hit is not None and hit[1] == 99.0, f"({hit})")

# Target = minuto 60: el punto de 65min queda a 5min, dentro de tolerancia.
hit2 = nearest_price(points, target=at(60), tolerance_min=10)
check("65min queda a 5min de destino 60min -> entra", hit2 is not None and hit2[1] == 105.0, f"({hit2})")

# Target = minuto 30: nada queda dentro de ±10min de ningún punto.
hit3 = nearest_price(points, target=at(30), tolerance_min=10)
check("nada dentro de la tolerancia -> None", hit3 is None, f"({hit3})")

check("puntos sin mark_px se ignoran",
      nearest_price([{"ts": T0.strftime(TS), "mark_px": None}], target=T0, tolerance_min=10) is None)

check("lista vacía -> None", nearest_price([], target=T0, tolerance_min=10) is None)

check("parse_ts es simétrico con el formato nativo", parse_ts(T0.strftime(TS)) == T0)

# ── open_unrealized_total ─────────────────────────────────────────────────────
print("\nopen_unrealized_total")

check("sin posiciones abiertas -> None (no 0: no es lo mismo 'sin dato' que 'empatado')",
      open_unrealized_total([{"status": "closed", "unrealized_pnl_usd": None}]) is None)

check("suma sólo las abiertas, ignora cerradas y expiradas",
      open_unrealized_total([
          {"status": "open", "unrealized_pnl_usd": 5.0},
          {"status": "open", "unrealized_pnl_usd": -2.0},
          {"status": "closed", "unrealized_pnl_usd": None},
          {"status": "expired_missing_price", "unrealized_pnl_usd": None},
      ]) == 3.0)

check("una abierta sin precio (None) no rompe la suma, cuenta como 0",
      open_unrealized_total([
          {"status": "open", "unrealized_pnl_usd": 5.0},
          {"status": "open", "unrealized_pnl_usd": None},
      ]) == 5.0)

check("abiertas que suman exactamente 0 siguen siendo 0.0, no None",
      open_unrealized_total([{"status": "open", "unrealized_pnl_usd": 0.0}]) == 0.0)

# ── Filtros de entrada v2 ─────────────────────────────────────────────────────
print("\nfiltros de entrada (volumen y desviación económica)")

MIN_VOL = 10_000_000
MIN_DEV = 10.0

check("un activo de $5M/día se rechaza por volumen",
      "volumen" in (rejection_reason(5e6, 50.0, MIN_VOL, MIN_DEV) or ""))
check("uno de $50M/día pasa", rejection_reason(50e6, 50.0, MIN_VOL, MIN_DEV) is None)
check("justo en el piso de volumen pasa", rejection_reason(MIN_VOL, 50.0, MIN_VOL, MIN_DEV) is None)
check("sin dato de volumen se rechaza (no se asume que pasa)",
      rejection_reason(None, 50.0, MIN_VOL, MIN_DEV) is not None)

# El caso XRP: líquido pero con el funding clavado, así que su z-score explota
# por movimientos económicamente triviales. Es la patología que el volumen
# solo NO detecta.
check("XRP-like: mucho volumen pero desviación de 0.07% anual -> se rechaza",
      "funding" in (rejection_reason(2e9, 0.07, MIN_VOL, MIN_DEV) or ""),
      "(%s)" % rejection_reason(2e9, 0.07, MIN_VOL, MIN_DEV))
check("justo en el piso de desviación pasa",
      rejection_reason(50e6, MIN_DEV, MIN_VOL, MIN_DEV) is None)
check("sin historia de funding se rechaza (no se asume que pasa)",
      rejection_reason(50e6, None, MIN_VOL, MIN_DEV) is not None)

# funding_deviation_ann_pct: la tasa nativa es POR HORA
check("desviación anualizada: +1e-5/hora sobre media 0 -> 8.76% anual",
      abs(funding_deviation_ann_pct(1e-5, [0.0, 0.0]) - 8.76) < 1e-9,
      "(%.4f)" % funding_deviation_ann_pct(1e-5, [0.0, 0.0]))
check("es valor absoluto: da igual el lado",
      funding_deviation_ann_pct(-1e-5, [0.0, 0.0]) == funding_deviation_ann_pct(1e-5, [0.0, 0.0]))
check("sin historia suficiente devuelve None, no 0",
      funding_deviation_ann_pct(1e-5, []) is None)

# ── entry_direction con umbral parametrizado (lo usa el barrido) ─────────────
print("\numbral parametrizado")
check("con umbral 0.9, un score de 0.7 NO entra",
      entry_direction(0.7, 100, threshold=0.9) is None)
check("con umbral 0.5, ese mismo score SÍ entra",
      entry_direction(0.7, 100, threshold=0.5) == "short")
check("el default sigue siendo el umbral de alerta",
      entry_direction(ALERT_THRESHOLD, 100) == "short")

# ── retorno relativo al mercado ──────────────────────────────────────────────
print("\nretorno relativo al mercado")

# Long que sube 5% mientras el mercado sube 5%: en crudo gana, pero no aportó
# nada — todo el movimiento fue del mercado.
check("long que sigue exactamente al mercado -> 0 relativo",
      abs(market_relative_pnl_pct("long", 100, 105, 5.0)) < 1e-9,
      "(%.4f)" % market_relative_pnl_pct("long", 100, 105, 5.0))
check("pero en crudo sí ganaba 5%", abs(pnl_pct("long", 100, 105) - 5.0) < 1e-9)
check("long que sube más que el mercado -> relativo positivo",
      market_relative_pnl_pct("long", 100, 108, 5.0) > 0)
# Short mientras todo cae: el crudo gana, pero si cayó MENOS que el mercado
# la selección fue mala.
check("short en activo que cae menos que el mercado -> relativo negativo",
      market_relative_pnl_pct("short", 100, 97, -5.0) < 0,
      "(%.4f)" % market_relative_pnl_pct("short", 100, 97, -5.0))
check("sin dato de mercado devuelve None, no 0",
      market_relative_pnl_pct("long", 100, 105, None) is None)

print()
if fails:
    print(f"{len(fails)} PRUEBA(S) FALLARON: {fails}")
    sys.exit(1)
print("todas las pruebas pasaron")
