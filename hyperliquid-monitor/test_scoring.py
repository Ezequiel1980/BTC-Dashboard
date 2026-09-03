"""
Pruebas de la lógica de scoring. Corren sin red y sin base de datos:
    python3 test_scoring.py

Cubren sobre todo los BORDES, que es donde este tipo de código falla en
silencio: historia insuficiente, desvío cero, división por cero, y el signo
del score (que si se invierte, invierte la lectura del mercado entera).
"""

import sys

from app.scoring import (
    ALERT_THRESHOLD,
    MIN_SAMPLES_FOR_SCORE,
    Z_SCALE,
    divergence_score,
    score_asset,
    venue_spread_hourly,
    volume_anomaly,
    zscore,
)

fails = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FALLA {name} {detail}")
        fails.append(name)


print("zscore")
check("historia vacía -> None", zscore(1.0, []) is None)
check("una sola muestra -> None", zscore(1.0, [1.0]) is None)
check("desvío cero -> None (no infinito)", zscore(5.0, [1.0] * 10) is None)
check("valor actual None -> None", zscore(None, [1.0, 2.0]) is None)
z = zscore(3.0, [1.0, 2.0, 3.0])
check("z conocido", z is not None and abs(z - 1.2247) < 1e-3, f"(z={z})")

print("\ndivergence_score")
check("sin funding_z -> None", divergence_score(None, 1.0) is None)
check("acotado a [-1,1] con z enorme", abs(divergence_score(50.0, 50.0)) <= 1.0)
check("signo positivo se preserva", divergence_score(2.0, 0.0) > 0)
check("signo negativo se preserva", divergence_score(-2.0, 0.0) < 0)
check("OI positivo AMPLIFICA un funding positivo",
      divergence_score(1.0, 2.0) > divergence_score(1.0, None))
check("OI positivo AMPLIFICA (más negativo) un funding negativo",
      divergence_score(-1.0, 2.0) < divergence_score(-1.0, None))
check("OI por debajo de su media NO invierte el signo",
      divergence_score(1.5, -3.0) > 0)

# El umbral de alerta tiene que corresponderse con la escala documentada:
# tanh(1.4 / 2.0) = 0.6 exacto. Si alguien cambia Z_SCALE sin querer, esto lo
# caza antes de que el dashboard alerte con otra sensibilidad.
s_at_threshold = divergence_score(ALERT_THRESHOLD * 2 / 0.7 * 0.7 / 2 * 2, None)
z_needed = 1.4
check(f"z={z_needed} con W_FUNDING mapea a ~{ALERT_THRESHOLD} (Z_SCALE={Z_SCALE})",
      abs(divergence_score(z_needed / 0.7, None) - 0.6) < 0.01,
      f"(dio {divergence_score(z_needed / 0.7, None):.4f})")

print("\nvolume_anomaly")
check("sin datos -> (None, False)", volume_anomaly(None, None) == (None, False))
check("volumen diario 0 -> no divide por cero", volume_anomaly(100.0, 0.0) == (None, False))
r, a = volume_anomaly(400.0, 2400.0)  # promedio horario = 100 -> ratio 4
check("ratio 4x detecta anomalía", a and abs(r - 4.0) < 1e-9, f"(r={r})")
r, a = volume_anomaly(200.0, 2400.0)  # ratio 2
check("ratio 2x NO es anomalía", not a and abs(r - 2.0) < 1e-9, f"(r={r})")
r, a = volume_anomaly(300.0, 2400.0)  # ratio 3 exacto -> es el umbral
check("ratio 3x exacto SÍ dispara (>=)", a, f"(r={r})")

print("\nscore_asset")
res = score_asset("BTC", 0.001, 100.0, [], [], None, None)
check("sin historia -> score None (NO 0)", res["divergence_score"] is None)
check("sin historia -> confianza sin_historia", res["confidence"] == "sin_historia")
check("sin historia -> n_samples 0", res["n_samples"] == 0)

pocos = [0.001] * (MIN_SAMPLES_FOR_SCORE - 1)
res = score_asset("BTC", 0.002, 100.0, pocos, pocos, None, None)
check(f"con {MIN_SAMPLES_FOR_SCORE - 1} muestras (1 menos del mínimo) -> None",
      res["divergence_score"] is None)

# Historia con variación real, para que el desvío no sea 0.
hist_f = [0.001 + (i % 5) * 0.0001 for i in range(MIN_SAMPLES_FOR_SCORE + 10)]
hist_o = [100.0 + (i % 7) for i in range(MIN_SAMPLES_FOR_SCORE + 10)]
res = score_asset("BTC", 0.010, 130.0, hist_f, hist_o, 400.0, 2400.0)
check("con historia suficiente -> score numérico", isinstance(res["divergence_score"], float))
check("funding muy por encima -> score positivo", res["divergence_score"] > 0)
check("marca provisional bajo el umbral de confianza", res["confidence"] == "provisional")
check("la anomalía de volumen se calcula igual", res["vol_anomaly"] is True)

# La anomalía de volumen NO debe depender de tener historia para el score:
# son dos mecanismos distintos y el volumen se puede evaluar desde el ciclo 1.
res = score_asset("NEW", 0.001, 5.0, [], [], 400.0, 2400.0)
check("anomalía de volumen funciona SIN historia", res["vol_anomaly"] is True and res["divergence_score"] is None)

print("\nvenue_spread_hourly")
check("sin venues -> None", venue_spread_hourly([]) is None)
check("sólo Hyperliquid -> None (no hay con qué comparar)",
      venue_spread_hourly([{"venue": "HlPerp", "funding_hourly": 1e-5}]) is None)
sp = venue_spread_hourly([
    {"venue": "HlPerp", "funding_hourly": 2e-5},
    {"venue": "BinPerp", "funding_hourly": 1e-5},
    {"venue": "BybitPerp", "funding_hourly": 1e-5},
])
check("spread = HL menos promedio de CEX", sp and abs(sp["spread_hourly"] - 1e-5) < 1e-12,
      f"({sp})")

print()
if fails:
    print(f"{len(fails)} PRUEBA(S) FALLARON: {fails}")
    sys.exit(1)
print("todas las pruebas pasaron")
