"""
Un ciclo de la simulación: cerrar posiciones que llegaron a su horizonte,
abrir nuevas donde la señal lo indique.

Nunca toca hyperliquid-monitor más que por HTTP de lectura, y nunca toca
dinero real — no hay claves de Hyperliquid en ningún lado de este servicio.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone

import httpx

from .client import HlmClient
from .config import settings
from .db import Database
from .market_relative import market_relative_pnl_pct, market_return_pct
from .pricing import TS_FORMAT, nearest_price, parse_ts
from .strategy import (
    EXIT_HORIZON_H,
    confidence_label,
    entry_direction,
    funding_deviation_ann_pct,
    pnl_pct,
    rejection_reason,
)

logger = logging.getLogger(__name__)

#: Mismo valor y mismo motivo que forward_returns.py: tolera la deriva normal
#: del scheduler sin llegar a agarrar la hora de al lado.
TOLERANCE_MIN = 10

#: Horas de serie a traer por activo. Cubre el horizonte de salida más margen
#: para el cálculo de la mediana del mercado y la media de funding.
SERIES_HOURS = 24 * 8


def _now_ts() -> str:
    return datetime.now(timezone.utc).strftime(TS_FORMAT)


def _try_close(db: Database, pos: dict, now: datetime, series: dict[str, list[dict]]) -> bool:
    """
    True si la posición quedó cerrada (con resultado o expirada), False si
    sigue abierta esperando su horizonte.
    """
    entry_dt = parse_ts(pos["entry_ts"])
    target = entry_dt + timedelta(hours=EXIT_HORIZON_H)
    deadline = target + timedelta(minutes=TOLERANCE_MIN)

    hit = nearest_price(series.get(pos["coin"], []), target, TOLERANCE_MIN)

    if hit is None:
        if now < deadline:
            return False  # todavía puede aparecer un snapshot que la resuelva
        # El horizonte ya pasó y nunca hubo un snapshot cerca: igual que
        # "missing" en forward_returns.py, esto no se va a resolver solo.
        db.close_position(
            pos["id"], exit_ts=None, exit_price=None, pnl_usd=None, pnl_pct=None,
            status="expired_missing_price",
            close_reason=f"sin snapshot ±{TOLERANCE_MIN}min (colector caído)",
        )
        return True

    exit_dt, exit_price = hit
    pct = pnl_pct(pos["direction"], pos["entry_price"], exit_price)
    usd = pos["notional_usd"] * pct / 100.0

    # Cuánto se movió el mercado entero en la MISMA ventana, para poder separar
    # "elegimos bien" de "estábamos del lado correcto de la deriva".
    mkt = market_return_pct(series, entry_dt, exit_dt, TOLERANCE_MIN)
    rel = market_relative_pnl_pct(pos["direction"], pos["entry_price"], exit_price, mkt)

    db.close_position(
        pos["id"], exit_ts=exit_dt.strftime(TS_FORMAT), exit_price=exit_price,
        pnl_usd=usd, pnl_pct=pct, status="closed", close_reason=None,
        market_ret_pct=mkt, market_relative_pnl_pct=rel,
    )
    return True


async def run_cycle(db: Database) -> dict:
    started = time.monotonic()
    now = datetime.now(timezone.utc)
    opened = closed = 0
    rejected: dict[str, int] = {}
    error: str | None = None

    try:
        hlm = HlmClient(settings.hlm_base_url, timeout=settings.http_timeout_s)
        async with httpx.AsyncClient() as client:
            assets = await hlm.all_snapshots(client)

            # El universo de referencia son los activos LÍQUIDOS, tengan señal
            # o no: la mediana del mercado tiene que salir del mercado entero,
            # no de los pocos que dispararon (esos son justamente los raros —
            # usarlos como referencia sería circular). Se trae una sola vez y
            # sirve para los cierres, la mediana transversal y la media de
            # funding del filtro de desviación.
            universe = [
                a["coin"] for a in assets
                if a.get("coin") and (a.get("day_ntl_vlm") or 0) >= settings.min_volume_usd
            ]
            open_coins_now = {p["coin"] for p in db.open_positions()}
            series = await hlm.bulk_series(
                client, sorted(set(universe) | open_coins_now), SERIES_HOURS
            )

            # 1) Cerrar lo que ya cumplió su horizonte (o expiró esperándolo).
            for pos in db.open_positions():
                if _try_close(db, pos, now, series):
                    closed += 1

            # 2) Abrir nuevas donde la señal lo indique. Una posición por activo
            # a la vez: se relee la lista de abiertas porque recién se cerraron
            # algunas en este mismo ciclo.
            open_coins = {p["coin"] for p in db.open_positions()}
            for a in assets:
                coin = a.get("coin")
                if not coin or coin in open_coins:
                    continue

                direction = entry_direction(a.get("divergence_score"), a.get("n_samples") or 0)
                if direction is None:
                    continue

                funding_hist = [
                    p["funding_hourly"] for p in series.get(coin, [])
                    if p.get("funding_hourly") is not None
                ]
                dev_ann = funding_deviation_ann_pct(a.get("funding_hourly"), funding_hist)

                why = rejection_reason(
                    a.get("day_ntl_vlm"), dev_ann,
                    settings.min_volume_usd, settings.min_funding_dev_ann_pct,
                )
                if why:
                    # Se cuenta el motivo agregado, no una línea por activo:
                    # sin esto "abrió 3 en vez de 14" es indistinguible de un
                    # bug, pero loguear 130 rechazos por ciclo tapa todo lo demás.
                    key = why.split(" ")[0]
                    rejected[key] = rejected.get(key, 0) + 1
                    continue

                price = a.get("mark_px") or a.get("mid_px") or a.get("oracle_px")
                snapshot_ts = a.get("ts")
                if not price or not snapshot_ts:
                    continue

                # entry_ts es el timestamp del SNAPSHOT de hyperliquid-monitor
                # (a["ts"]), NUNCA el reloj local de este servicio. Los dos
                # corren su propio scheduler horario, cada uno anclado a cuándo
                # arrancó su contenedor — sus "en punto" quedan desfasados entre
                # sí por un corrimiento arbitrario (se vio en producción: hasta
                # 26 min). Si entry_ts fuera _now_ts(), el target de salida
                # (entry_ts + 4h) casi nunca caería a menos de los ±10min de un
                # snapshot real, y CADA posición terminaría en
                # expired_missing_price sin que el colector haya fallado.
                db.open_position(
                    coin=coin,
                    direction=direction,
                    entry_ts=snapshot_ts,
                    entry_price=price,
                    entry_score=a["divergence_score"],
                    entry_n_samples=a.get("n_samples") or 0,
                    entry_confidence=confidence_label(a.get("n_samples") or 0),
                    notional_usd=settings.notional_usd,
                    entry_volume_usd=a.get("day_ntl_vlm"),
                    entry_funding_dev_ann=dev_ann,
                )
                opened += 1
                open_coins.add(coin)

            if rejected:
                logger.info(
                    "descartados por filtros: %s",
                    ", ".join(f"{k}={v}" for k, v in sorted(rejected.items())),
                )
    except Exception as e:  # noqa: BLE001 — se registra en `runs` y se sigue
        logger.exception("ciclo falló")
        error = str(e)

    duration = time.monotonic() - started
    db.record_run(_now_ts(), ok=error is None, opened=opened, closed=closed, error=error)
    return {
        "ok": error is None, "opened": opened, "closed": closed,
        "rejected": rejected, "duration_s": duration, "error": error,
    }
