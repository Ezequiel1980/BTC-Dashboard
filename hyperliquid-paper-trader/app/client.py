"""
Cliente HTTP delgado contra hyperliquid-monitor.

A propósito no hay nada más acá: este servicio nunca lee ni escribe el
SQLite del colector (son dos proyectos de Compose independientes, ver
README), sólo le habla por HTTP igual que hace nginx.
"""

from __future__ import annotations

import httpx


class HlmClient:
    def __init__(self, base_url: str, timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def scored_snapshots(self, client: httpx.AsyncClient) -> list[dict]:
        """Último ciclo, sólo los activos con score (mismo filtro que usa el
        propio dashboard de hyperliquid-monitor)."""
        r = await client.get(
            f"{self.base_url}/api/snapshots",
            params={"only_scored": "true", "limit": 500},
            timeout=self.timeout,
        )
        r.raise_for_status()
        return r.json().get("assets", [])

    async def series(self, client: httpx.AsyncClient, coin: str, hours: int) -> list[dict]:
        """Serie histórica de un activo. 404 (sin datos para ese activo) se
        trata como lista vacía, no como error — un activo puede simplemente
        no tener historia todavía."""
        r = await client.get(f"{self.base_url}/api/series/{coin}", params={"hours": hours}, timeout=self.timeout)
        if r.status_code == 404:
            return []
        r.raise_for_status()
        return r.json().get("points", [])

    async def latest_prices(self, client: httpx.AsyncClient) -> dict[str, float]:
        """
        Precio más reciente de TODOS los activos del último ciclo, sin filtrar
        por score — a diferencia de scored_snapshots(), acá interesa el precio
        de cualquier activo que tengamos abierto, tenga o no score todavía.
        """
        r = await client.get(f"{self.base_url}/api/snapshots", params={"limit": 500}, timeout=self.timeout)
        r.raise_for_status()
        out: dict[str, float] = {}
        for a in r.json().get("assets", []):
            coin = a.get("coin")
            price = a.get("mark_px") or a.get("mid_px") or a.get("oracle_px")
            if coin and price:
                out[coin] = price
        return out
