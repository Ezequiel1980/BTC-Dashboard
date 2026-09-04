"""
Reglas de entrada/salida de la simulación v1.

Deliberadamente simples y SIN OPTIMIZAR: calibrar antes de validar es
exactamente el error que hyperliquid-monitor/README.md ya advierte no
cometer. Esta v1 usa tal cual la lectura que ese servicio ya documenta —
nada acá se ajustó mirando resultados, porque todavía no hay resultados.
"""

from __future__ import annotations

# Mismos valores que hyperliquid-monitor/app/scoring.py (ALERT_THRESHOLD,
# MIN_SAMPLES_FOR_SCORE, FULL_CONFIDENCE_SAMPLES). Se duplican en vez de
# importarse porque son dos imágenes Docker independientes — ver README,
# sección "Reutilización explícita".
ALERT_THRESHOLD = 0.6
MIN_SAMPLES = 24
FULL_CONFIDENCE_SAMPLES = 120

# Mismo horizonte "+4h" que ya mide hyperliquid-monitor/app/forward_returns.py:
# los resultados de acá quedan directamente comparables con esa tabla, en vez
# de ser una medida paralela con otra vara.
EXIT_HORIZON_H = 4


def confidence_label(n_samples: int) -> str:
    return "provisional" if n_samples < FULL_CONFIDENCE_SAMPLES else "ok"


def entry_direction(score: float | None, n_samples: int) -> str | None:
    """
    'long' | 'short' | None.

    Lectura CONTRARIA al score (ver hyperliquid-monitor/README.md, sección
    "El proxy que se usa"): score alto = funding anormalmente alto = longs
    pagando de más = longs amontonados = lectura contraria bajista, por eso
    se abre CORTO. Score bajo/negativo es el espejo: se abre LARGO.
    """
    if score is None or n_samples < MIN_SAMPLES:
        return None
    if score >= ALERT_THRESHOLD:
        return "short"
    if score <= -ALERT_THRESHOLD:
        return "long"
    return None


def pnl_pct(direction: str, entry_price: float, exit_price: float) -> float:
    """Retorno simulado en %. Un corto gana cuando el precio baja, por eso se
    invierte el signo del retorno crudo."""
    raw = (exit_price / entry_price - 1) * 100
    return raw if direction == "long" else -raw
