"""
Cliente de la API pública de Hyperliquid.

Todo lo de acá está verificado contra la API real (2026-09-03), no inferido de
documentación. Los nombres de campo son los que devuelve Hyperliquid, que NO
coinciden con los de Binance para el mismo concepto:

    dayNtlVlm    volumen notional 24h en USD (rolling, no del día calendario)
    dayBaseVlm   el mismo volumen en unidades del activo
    openInterest en unidades del activo (BTC), NO en USD
    funding      tasa POR HORA, no por 8h como Binance

Endpoints que se probaron y NO sirven, para que nadie los vuelva a intentar:

    clearinghouseState  -> exige una `user` address. Es el estado de UNA
                           cuenta, no un agregado del exchange. No existe
                           endpoint público de posicionamiento por cohorte
                           (ver README, sección del proxy de divergencia).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

API_URL = "https://api.hyperliquid.xyz/info"


class HyperliquidError(RuntimeError):
    pass


class HyperliquidClient:
    def __init__(self, timeout: float = 20.0, max_retries: int = 3):
        self._timeout = timeout
        self._max_retries = max_retries

    async def _post(self, client: httpx.AsyncClient, payload: dict) -> Any:
        last: Exception | None = None
        for attempt in range(self._max_retries):
            try:
                r = await client.post(API_URL, json=payload, timeout=self._timeout)
                r.raise_for_status()
                return r.json()
            except Exception as e:  # noqa: BLE001 - se reintenta cualquier fallo de red
                last = e
                if attempt < self._max_retries - 1:
                    # Backoff exponencial. La API tolera bien los reintentos;
                    # lo que la molesta es el volumen sostenido, no un retry.
                    await asyncio.sleep(2**attempt)
        raise HyperliquidError(f"{payload.get('type')} falló tras {self._max_retries} intentos: {last}")

    async def meta_and_asset_ctxs(self, client: httpx.AsyncClient) -> list[dict]:
        """
        Un solo request trae open interest, funding y volumen 24h de TODOS los
        activos. Devuelve [meta, ctxs], dos listas paralelas por índice — no
        vienen unidas, hay que hacer el zip acá.
        """
        data = await self._post(client, {"type": "metaAndAssetCtxs"})
        if not isinstance(data, list) or len(data) != 2:
            raise HyperliquidError(f"metaAndAssetCtxs con forma inesperada: {type(data)}")

        meta, ctxs = data
        universe = meta.get("universe") or []
        if len(universe) != len(ctxs):
            raise HyperliquidError(f"universe ({len(universe)}) y ctxs ({len(ctxs)}) no coinciden")

        out: list[dict] = []
        for u, c in zip(universe, ctxs):
            # Los delistados siguen apareciendo en el universe con contexto
            # vacío: ensucian el ranking y nunca van a tener volumen.
            if u.get("isDelisted"):
                continue
            out.append(
                {
                    "coin": u["name"],
                    "max_leverage": u.get("maxLeverage"),
                    "funding_hourly": _f(c.get("funding")),
                    "open_interest": _f(c.get("openInterest")),
                    "mark_px": _f(c.get("markPx")),
                    "oracle_px": _f(c.get("oraclePx")),
                    "mid_px": _f(c.get("midPx")),
                    "prev_day_px": _f(c.get("prevDayPx")),
                    "premium": _f(c.get("premium")),
                    "day_ntl_vlm": _f(c.get("dayNtlVlm")),
                    "day_base_vlm": _f(c.get("dayBaseVlm")),
                }
            )
        return out

    async def predicted_fundings(self, client: httpx.AsyncClient) -> dict[str, list[dict]]:
        """
        Funding del MISMO activo en varios exchanges (HlPerp, BinPerp,
        BybitPerp). Un solo request para todos los activos.

        Ojo con el intervalo: Hyperliquid cobra funding cada 1h y Binance/Bybit
        cada 4-8h, así que las tasas crudas NO son comparables entre sí. Se
        normalizan todas a "por hora" usando el `fundingIntervalHours` que
        viene en la misma respuesta.
        """
        data = await self._post(client, {"type": "predictedFundings"})
        out: dict[str, list[dict]] = {}
        for entry in data or []:
            if not isinstance(entry, list) or len(entry) != 2:
                continue
            coin, venues = entry
            rows = []
            for v in venues or []:
                if not isinstance(v, list) or len(v) != 2 or not isinstance(v[1], dict):
                    continue
                name, info = v
                rate = _f(info.get("fundingRate"))
                hours = _f(info.get("fundingIntervalHours")) or 1.0
                if rate is None:
                    continue
                rows.append(
                    {
                        "venue": name,
                        "raw_rate": rate,
                        "interval_hours": hours,
                        "funding_hourly": rate / hours,
                    }
                )
            if rows:
                out[coin] = rows
        return out

    async def hourly_candle(self, client: httpx.AsyncClient, coin: str, now_ms: int) -> dict | None:
        """
        Volumen de la última hora CERRADA.

        Hace falta porque metaAndAssetCtxs sólo da `dayNtlVlm`, que es una
        ventana móvil de 24h: restar dos lecturas consecutivas NO da el volumen
        de la última hora (da el volumen de la hora nueva menos el de la hora
        que salió de la ventana). Esto es 1 request por activo, por eso se
        limita a los que superan el piso de volumen (ver config).

        Se piden 3 horas y se descarta la última vela porque está EN FORMACIÓN
        — usarla compararía una hora incompleta contra horas completas y daría
        anomalías falsas hacia abajo todo el tiempo.
        """
        start = now_ms - 3 * 3_600_000
        data = await self._post(
            client,
            {
                "type": "candleSnapshot",
                "req": {"coin": coin, "interval": "1h", "startTime": start, "endTime": now_ms},
            },
        )
        if not data or len(data) < 2:
            return None
        candle = data[-2]  # la penúltima: la última todavía se está formando
        base_vlm = _f(candle.get("v"))
        close = _f(candle.get("c"))
        if base_vlm is None or close is None:
            return None
        return {
            "hour_base_vlm": base_vlm,
            "hour_ntl_vlm": base_vlm * close,
            "hour_trades": candle.get("n"),
            "candle_start_ms": candle.get("t"),
        }


def _f(v: Any) -> float | None:
    """La API manda TODOS los números como string. Un None acá es dato
    faltante, no cero: un cero se sumaría a los promedios y los ensuciaría."""
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None
