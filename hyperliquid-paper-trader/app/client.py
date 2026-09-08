"""
Cliente HTTP delgado contra hyperliquid-monitor.

A propósito no hay nada más acá: este servicio nunca lee ni escribe el
SQLite del colector (son dos proyectos de Compose independientes, ver
README), sólo le habla por HTTP igual que hace nginx.
"""

from __future__ import annotations

import asyncio
import logging

import httpx

logger = logging.getLogger(__name__)

#: Tope de requests simultáneos contra hyperliquid-monitor. Es un servicio
#: chico con un solo worker uvicorn y su propio scheduler corriendo: si se le
#: tiran 30 requests de golpe se le encola el ciclo de recolección, que es el
#: dato del que depende TODO lo demás. 6 en paralelo sobre loopback ya trae el
#: universo entero en menos de un segundo.
MAX_CONCURRENT_SERIES = 6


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

    async def all_snapshots(self, client: httpx.AsyncClient) -> list[dict]:
        """
        Último ciclo COMPLETO, con score o sin él.

        Hace falta para el universo de referencia del retorno relativo al
        mercado: la mediana transversal tiene que calcularse sobre todo el
        mercado líquido, no sólo sobre los activos que además dispararon señal
        (esos son justamente los raros — usarlos como referencia de "mercado"
        sería circular).
        """
        r = await client.get(
            f"{self.base_url}/api/snapshots", params={"limit": 500}, timeout=self.timeout
        )
        r.raise_for_status()
        return r.json().get("assets", [])

    async def bulk_series(
        self, client: httpx.AsyncClient, coins: list[str], hours: int
    ) -> dict[str, list[dict]]:
        """
        Series de varios activos a la vez. Un activo que falle queda afuera del
        resultado en vez de tumbar el ciclo entero: perder la referencia de una
        moneda degrada la mediana del universo, no la invalida.
        """
        sem = asyncio.Semaphore(MAX_CONCURRENT_SERIES)

        async def one(coin: str):
            async with sem:
                try:
                    return coin, await self.series(client, coin, hours)
                except Exception as e:  # noqa: BLE001
                    logger.warning("serie de %s falló: %s", coin, e)
                    return coin, []

        results = await asyncio.gather(*(one(c) for c in coins))
        return {c: pts for c, pts in results if pts}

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
