"""
Reglas de entrada/salida de la simulación v1.

Deliberadamente simples y SIN OPTIMIZAR: calibrar antes de validar es
exactamente el error que hyperliquid-monitor/README.md ya advierte no
cometer. Esta v1 usa tal cual la lectura que ese servicio ya documenta —
nada acá se ajustó mirando resultados, porque todavía no hay resultados.
"""

from __future__ import annotations

import statistics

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


def entry_direction(
    score: float | None,
    n_samples: int,
    threshold: float = ALERT_THRESHOLD,
) -> str | None:
    """
    'long' | 'short' | None.

    Lectura CONTRARIA al score (ver hyperliquid-monitor/README.md, sección
    "El proxy que se usa"): score alto = funding anormalmente alto = longs
    pagando de más = longs amontonados = lectura contraria bajista, por eso
    se abre CORTO. Score bajo/negativo es el espejo: se abre LARGO.

    `threshold` es parámetro y no la constante fija porque el backtest barre
    umbrales: si esta función ignorara ese barrido, el sweep reportaría
    resultados de un umbral distinto al que dice estar probando. En vivo se usa
    siempre el default.
    """
    if score is None or n_samples < MIN_SAMPLES:
        return None
    if score >= threshold:
        return "short"
    if score <= -threshold:
        return "long"
    return None


def pnl_pct(direction: str, entry_price: float, exit_price: float) -> float:
    """Retorno simulado en %. Un corto gana cuando el precio baja, por eso se
    invierte el signo del retorno crudo."""
    raw = (exit_price / entry_price - 1) * 100
    return raw if direction == "long" else -raw


# ── Filtros de entrada (v2) ──────────────────────────────────────────────────
# Ninguno de estos umbrales se eligió mirando qué maximiza el PnL: cada uno
# ataca una patología estructural medida en los datos. Ver config.py para los
# números concretos y el README para la evidencia.


def funding_deviation_ann_pct(funding_hourly: float | None, funding_history: list[float]) -> float | None:
    """
    Qué tan lejos está el funding de su propia media, en % ANUALIZADO.

    Es la contracara económica del z-score: el z dice "a cuántos desvíos está"
    (y explota cuando el desvío es ~0), esto dice "cuánto cuesta de verdad".
    Un activo con el funding clavado puede tener z=5 y una desviación real de
    0.07% anualizado — estadísticamente raro, económicamente nada.

    La tasa nativa de Hyperliquid es POR HORA (ver hyperliquid.py), de ahí el
    x24x365 para anualizar.
    """
    if funding_hourly is None or len(funding_history) < 2:
        return None
    return abs(funding_hourly - statistics.mean(funding_history)) * 24 * 365 * 100


def rejection_reason(
    volume_usd: float | None,
    funding_dev_ann_pct: float | None,
    min_volume_usd: float,
    min_funding_dev_ann_pct: float,
) -> str | None:
    """
    None si el candidato pasa los filtros; si no, por qué se rechazó.

    Devuelve el motivo en vez de un bool para que el log del ciclo diga qué se
    descartó y por qué — sin eso, "abrió 3 en vez de 14" es indistinguible de
    un bug.
    """
    if volume_usd is None:
        return "sin dato de volumen"
    if volume_usd < min_volume_usd:
        return f"volumen ${volume_usd/1e6:.1f}M < ${min_volume_usd/1e6:.0f}M"
    if funding_dev_ann_pct is None:
        return "sin historia de funding para medir la desviación"
    if funding_dev_ann_pct < min_funding_dev_ann_pct:
        return (
            f"desviación de funding {funding_dev_ann_pct:.1f}% anual "
            f"< {min_funding_dev_ann_pct:.0f}% (movimiento económicamente trivial)"
        )
    return None
