"""
PnL no realizado de las posiciones ABIERTAS, valuadas al precio actual.

No se persiste en ningún lado a propósito: es un número que cambia en cada
consulta, igual que forward_returns.py en hyperliquid-monitor calcula sus
retornos al vuelo en vez de guardarlos. `pnl_usd`/`pnl_pct` en la tabla
`positions` siguen significando exclusivamente el resultado REALIZADO al
cerrar — mezclar ahí un número que todavía puede cambiar sería confundir
"lo que pasó" con "lo que está pasando ahora".
"""

from __future__ import annotations

import httpx

from .client import HlmClient
from .strategy import pnl_pct


async def enrich_open_positions(hlm_base_url: str, timeout: float, positions: list[dict]) -> list[dict]:
    """
    Agrega `mark_px`, `unrealized_pnl_pct` y `unrealized_pnl_usd` a cada
    posición con status='open'. Si hyperliquid-monitor no responde o el activo
    no aparece en su último ciclo, esos campos quedan en None — nunca en 0,
    que se leería como "sin cambio" en vez de "no se pudo valuar ahora".
    """
    open_coins = {p["coin"] for p in positions if p.get("status") == "open"}
    if not open_coins:
        return positions

    prices: dict[str, float] = {}
    try:
        hlm = HlmClient(hlm_base_url, timeout=timeout)
        async with httpx.AsyncClient() as client:
            prices = await hlm.latest_prices(client)
    except Exception:  # noqa: BLE001 — sin precio no rompe el endpoint, sólo queda sin valuar
        pass

    for p in positions:
        if p.get("status") != "open":
            continue
        price = prices.get(p["coin"])
        p["mark_px"] = price
        if price is None:
            p["unrealized_pnl_pct"] = None
            p["unrealized_pnl_usd"] = None
            continue
        pct = pnl_pct(p["direction"], p["entry_price"], price)
        p["unrealized_pnl_pct"] = pct
        p["unrealized_pnl_usd"] = p["notional_usd"] * pct / 100.0

    return positions


def open_unrealized_total(positions: list[dict]) -> float | None:
    """
    Suma del PnL no realizado de las posiciones abiertas que se pudieron
    valuar. None si no hay ninguna abierta (distinto de 0: acá "sin dato" y
    "empatado" son cosas distintas) — 0.0 sólo cuando SÍ hay abiertas pero su
    suma da justo cero.
    """
    open_pos = [p for p in positions if p.get("status") == "open"]
    if not open_pos:
        return None
    return sum(p.get("unrealized_pnl_usd") or 0.0 for p in open_pos)
