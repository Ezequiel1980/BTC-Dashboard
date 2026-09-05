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
from .pricing import TS_FORMAT, nearest_price, parse_ts
from .strategy import EXIT_HORIZON_H, confidence_label, entry_direction, pnl_pct

logger = logging.getLogger(__name__)

#: Mismo valor y mismo motivo que forward_returns.py: tolera la deriva normal
#: del scheduler sin llegar a agarrar la hora de al lado.
TOLERANCE_MIN = 10


def _now_ts() -> str:
    return datetime.now(timezone.utc).strftime(TS_FORMAT)


async def _try_close(hlm: HlmClient, client: httpx.AsyncClient, db: Database, pos: dict, now: datetime) -> bool:
    """True si la posición quedó cerrada (con resultado o expirada), False si
    sigue abierta esperando su horizonte."""
    entry_dt = parse_ts(pos["entry_ts"])
    target = entry_dt + timedelta(hours=EXIT_HORIZON_H)
    deadline = target + timedelta(minutes=TOLERANCE_MIN)

    points = await hlm.series(client, pos["coin"], hours=EXIT_HORIZON_H + 2)
    hit = nearest_price(points, target, TOLERANCE_MIN)

    if hit is None:
        if now < deadline:
            return False  # todavía puede aparecer un snapshot que la resuelva
        # El horizonte ya pasó y nunca hubo un snapshot cerca: igual que
        # "missing" en forward_returns.py, esto no se va a resolver solo.
        db.close_position(
            pos["id"], exit_ts=None, exit_price=None, pnl_usd=None, pnl_pct=None,
            status="expired_missing_price", close_reason=f"sin snapshot ±{TOLERANCE_MIN}min (colector caído)",
        )
        return True

    exit_dt, exit_price = hit
    pct = pnl_pct(pos["direction"], pos["entry_price"], exit_price)
    usd = pos["notional_usd"] * pct / 100.0
    db.close_position(
        pos["id"], exit_ts=exit_dt.strftime(TS_FORMAT), exit_price=exit_price,
        pnl_usd=usd, pnl_pct=pct, status="closed", close_reason=None,
    )
    return True


async def run_cycle(db: Database) -> dict:
    started = time.monotonic()
    now = datetime.now(timezone.utc)
    opened = closed = 0
    error: str | None = None

    try:
        hlm = HlmClient(settings.hlm_base_url, timeout=settings.http_timeout_s)
        async with httpx.AsyncClient() as client:
            # 1) Cerrar lo que ya cumplió su horizonte (o expiró esperándolo).
            for pos in db.open_positions():
                if await _try_close(hlm, client, db, pos, now):
                    closed += 1

            # 2) Abrir nuevas donde la señal lo indique. Una posición por
            # activo a la vez: si ya hay una abierta (incluida una que se
            # acaba de cerrar en este mismo ciclo, por eso se relee acá y no
            # se usa el set de arriba) se la deja terminar antes de pisarla.
            open_coins = {p["coin"] for p in db.open_positions()}
            assets = await hlm.scored_snapshots(client)
            for a in assets:
                coin = a.get("coin")
                if not coin or coin in open_coins:
                    continue
                direction = entry_direction(a.get("divergence_score"), a.get("n_samples") or 0)
                if direction is None:
                    continue
                price = a.get("mark_px") or a.get("mid_px") or a.get("oracle_px")
                snapshot_ts = a.get("ts")
                if not price or not snapshot_ts:
                    continue
                # entry_ts es el timestamp del SNAPSHOT de hyperliquid-monitor
                # (a["ts"]), NUNCA el reloj local de este servicio. Los dos
                # corren su propio scheduler horario, cada uno anclado a
                # cuándo arrancó su contenedor — sus "en punto" quedan
                # desfasados entre sí por un corrimiento arbitrario (se vio en
                # producción: hasta 26 min). Si entry_ts fuera _now_ts(), el
                # target de salida (entry_ts + 4h) casi nunca cae a menos de
                # los ±10min de un snapshot real de hyperliquid-monitor —
                # que sí publica siempre en su propio "en punto" consistente
                # — y CADA posición terminaría en expired_missing_price sin
                # que el colector haya fallado ni una vez. Anclar entry_ts al
                # mismo reloj que van a usar todas las lecturas futuras es lo
                # que garantiza que +4h caiga cerca de otro snapshot real.
                db.open_position(
                    coin=coin,
                    direction=direction,
                    entry_ts=snapshot_ts,
                    entry_price=price,
                    entry_score=a["divergence_score"],
                    entry_n_samples=a.get("n_samples") or 0,
                    entry_confidence=confidence_label(a.get("n_samples") or 0),
                    notional_usd=settings.notional_usd,
                )
                opened += 1
                open_coins.add(coin)
    except Exception as e:  # noqa: BLE001 — se registra en `runs` y se sigue
        logger.exception("ciclo falló")
        error = str(e)

    duration = time.monotonic() - started
    db.record_run(_now_ts(), ok=error is None, opened=opened, closed=closed, error=error)
    return {"ok": error is None, "opened": opened, "closed": closed, "duration_s": duration, "error": error}
