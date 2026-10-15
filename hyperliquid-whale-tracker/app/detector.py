"""
Lógica pura de detección — sin DB ni red, testeable aislado (mismo criterio
que `scoring.py` en los módulos hermanos de este repo: la matemática vive
separada de la orquestación con I/O, que está en `collector.py`).

Un fill de Hyperliquid trae `startPosition`: el tamaño de la posición en ese
activo INMEDIATAMENTE ANTES de este fill (ya lo da la API, verificado en
vivo). Eso alcanza para saber, sin ningún request extra, si el fill fue una
apertura, un cierre parcial/total, o una reversión de signo (long→short o
short→long) — que se marca aparte como "cambio de sesgo", distinto de "fill
grande" aunque puedan coincidir. `side` es 'B' (compra) o 'A' (venta),
confirmado en vivo contra fills reales (`side: 'B'` + `dir: 'Close Short'`,
`side: 'A'` + `dir: 'Open Short'` — consistente con B=compra, A=venta).
"""

from __future__ import annotations

from typing import Optional


def notional_usd(sz: float, px: float) -> float:
    return abs(sz) * px


def is_large(
    notional: float,
    account_value: Optional[float],
    min_notional_usd: float,
    min_notional_pct_of_account: float,
) -> bool:
    """
    Dos umbrales, cualquiera dispara:
    - Absoluto: no perderse un movimiento grande de una wallet relativamente
      chica dentro del top N.
    - Relativo al capital conocido de esa wallet: no perderse un movimiento
      grande RELATIVO de una wallet gigante, donde el piso absoluto sería una
      fracción menor de su cuenta.
    `account_value` puede ser None (wallet sin dato de leaderboard todavía) —
    en ese caso sólo se evalúa el piso absoluto, nunca se asume un capital.
    """
    if notional >= min_notional_usd:
        return True
    if account_value and account_value > 0 and notional >= account_value * min_notional_pct_of_account:
        return True
    return False


def is_bias_flip(start_position: float, sz: float, side: str) -> bool:
    """
    Reversión de signo en UN activo: la posición neta pasa de largo a corto
    (o viceversa) con este fill. Abrir una posición nueva desde cero
    (`start_position == 0`) NO cuenta como "flip" — es una apertura, no una
    reversión; no hay sesgo previo que invertir.
    """
    if start_position == 0:
        return False
    delta = sz if side == "B" else -sz
    end_position = start_position + delta
    return (start_position > 0) != (end_position > 0) and end_position != 0


def classify_fill(
    fill: dict,
    account_value: Optional[float],
    min_notional_usd: float,
    min_notional_pct_of_account: float,
) -> dict:
    sz = abs(float(fill["sz"]))
    px = float(fill["px"])
    start_position = float(fill.get("startPosition") or 0)
    side = fill["side"]

    notional = notional_usd(sz, px)
    large = is_large(notional, account_value, min_notional_usd, min_notional_pct_of_account)
    bias_flip = is_bias_flip(start_position, sz, side)

    return {
        "notional_usd": notional,
        "is_large": large,
        "is_bias_flip": bias_flip,
        "should_alert": large or bias_flip,
    }
