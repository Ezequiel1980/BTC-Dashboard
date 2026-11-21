"""
Precio más cercano a un timestamp objetivo, dentro de una tolerancia.

Portado de hyperliquid-monitor/app/forward_returns.py (`_nearest`), que ya
resolvió esto con tests. No se importa directo porque son dos imágenes Docker
independientes (ver README, "Reutilización explícita"); se copia el mismo
algoritmo para no arriesgarse a repetir dos bugs ya pisados ahí:

  1. Comparar timestamps ISO8601 contra el formato nativo de SQLite
     ("...T10:00:00+00:00" vs "... 10:00:00") ordena mal como texto y
     corrompe cualquier filtro por fecha sin ningún síntoma visible.
  2. SQLite no admite referencias correlacionadas al query externo dentro
     del ORDER BY de un subquery — por eso el match "más cercano" se hace
     en Python, no en SQL.
"""

from __future__ import annotations

from datetime import datetime, timezone

#: Mismo formato que hyperliquid-monitor: "YYYY-MM-DD HH:MM:SS" UTC, NO
#: ISO8601. No es cosmético (ver motivo 1 arriba).
TS_FORMAT = "%Y-%m-%d %H:%M:%S"


def parse_ts(ts: str) -> datetime:
    return datetime.strptime(ts, TS_FORMAT).replace(tzinfo=timezone.utc)


def nearest_price(points: list[dict], target: datetime, tolerance_min: int):
    """
    `points` es la lista que devuelve /api/series/{coin} de hyperliquid-monitor
    (cada uno con al menos "ts" y "mark_px"). Devuelve (datetime, precio) del
    punto más cercano a `target` dentro de la tolerancia, o None si no hay
    ninguno — nunca "cualquiera de la ventana": si hay dos puntos dentro de
    la tolerancia, la selección tiene que ser determinista.
    """
    best = None
    best_delta = None
    for p in points:
        px = p.get("mark_px")
        if px is None:
            continue
        ts = parse_ts(p["ts"])
        delta = abs((ts - target).total_seconds())
        if delta > tolerance_min * 60:
            continue
        if best_delta is None or delta < best_delta:
            best, best_delta = (ts, px), delta
    return best
