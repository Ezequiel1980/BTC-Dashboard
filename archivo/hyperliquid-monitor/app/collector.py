"""
El ciclo horario: pide, puntúa, guarda.

Diseñado para degradar por partes y no en bloque. Si fallan las velas horarias,
se guardan igual open interest y funding (que son el insumo del score
principal) con `hour_ntl_vlm` en NULL. Si falla el funding multi-exchange, se
guarda el resto. Lo único que aborta la corrida entera es que falle
metaAndAssetCtxs, porque sin eso no hay absolutamente nada que guardar.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone

import httpx

from .config import settings
from .db import Database
from .hyperliquid import HyperliquidClient
from .scoring import LOOKBACK_HOURS, score_asset

logger = logging.getLogger(__name__)


#: Formato nativo de SQLite: 'YYYY-MM-DD HH:MM:SS', SIEMPRE UTC.
#:
#: NO se usa isoformat() y esto no es cosmético. isoformat() da
#: '2026-09-03T10:00:00+00:00', y las consultas de historia comparan contra
#: `datetime('now', '-168 hours')`, que devuelve '2026-09-03 15:43:02'. SQLite
#: compara esos dos como TEXTO, y la 'T' (0x54) ordena DESPUÉS del espacio
#: (0x20): con el formato ISO, cualquier fila del mismo día pasaba el filtro
#: aunque su hora fuera anterior al corte. Verificado en SQLite:
#:
#:     '2026-09-03T10:00:00+00:00' >= '2026-09-03 15:43:02'  ->  1  (mal)
#:     '2026-09-03 10:00:00'       >= '2026-09-03 15:43:02'  ->  0  (bien)
#:
#: Efecto real: metía hasta 24h de más en la ventana de referencia de 7 días y
#: corrompía los z-scores sin ningún síntoma visible.
TS_FORMAT = "%Y-%m-%d %H:%M:%S"


def _now_ts() -> str:
    # Al segundo: el ts es la CLAVE que agrupa una corrida entera.
    return datetime.now(timezone.utc).strftime(TS_FORMAT)


async def run_cycle(db: Database) -> dict:
    started = time.monotonic()
    ts = _now_ts()
    client = HyperliquidClient(timeout=settings.http_timeout_s, max_retries=settings.max_retries)

    assets: list[dict] = []
    candles_ok = 0
    error: str | None = None

    try:
        async with httpx.AsyncClient(headers={"Content-Type": "application/json"}) as http:
            # 1. Estado de todos los activos: un solo request, es el insumo
            #    imprescindible. Si esto falla, no hay corrida.
            assets = await client.meta_and_asset_ctxs(http)
            logger.info("metaAndAssetCtxs: %d activos vivos", len(assets))

            # 2. Funding multi-exchange (complementario, no bloqueante).
            venue_rows: list[dict] = []
            try:
                predicted = await client.predicted_fundings(http)
                for coin, rows in predicted.items():
                    for r in rows:
                        venue_rows.append({"ts": ts, "coin": coin, **r})
                logger.info("predictedFundings: %d filas de %d activos", len(venue_rows), len(predicted))
            except Exception as e:  # noqa: BLE001
                logger.warning("predictedFundings falló (se sigue igual): %s", e)

            # 3. Velas horarias, sólo para los activos con volumen real.
            #    Es 1 request por activo — de ahí el piso y la pausa.
            targets = [
                a for a in assets
                if (a.get("day_ntl_vlm") or 0) >= settings.candle_volume_floor_usd
            ]
            logger.info(
                "velas 1h: %d de %d activos superan el piso de $%.0fM/día",
                len(targets), len(assets), settings.candle_volume_floor_usd / 1e6,
            )
            now_ms = int(time.time() * 1000)
            by_coin = {a["coin"]: a for a in assets}
            for a in targets:
                try:
                    c = await client.hourly_candle(http, a["coin"], now_ms)
                    if c:
                        by_coin[a["coin"]].update(c)
                        candles_ok += 1
                except Exception as e:  # noqa: BLE001
                    # Un activo sin vela pierde sólo su detección de anomalía;
                    # el resto de su fila se guarda igual.
                    logger.debug("vela de %s falló: %s", a["coin"], e)
                await asyncio.sleep(settings.candle_delay_s)

        # 4. Scoring contra la historia ya guardada. La historia se lee ANTES
        #    de insertar la corrida actual, para que el valor de ahora no entre
        #    en su propia referencia.
        history = db.history_for_scoring(LOOKBACK_HOURS)

        rows = []
        for a in assets:
            hist = history.get(a["coin"], [])
            f_hist = [h["funding_hourly"] for h in hist if h["funding_hourly"] is not None]
            o_hist = [h["open_interest"] for h in hist if h["open_interest"] is not None]

            s = score_asset(
                coin=a["coin"],
                funding_now=a.get("funding_hourly"),
                oi_now=a.get("open_interest"),
                funding_hist=f_hist,
                oi_hist=o_hist,
                hour_ntl_vlm=a.get("hour_ntl_vlm"),
                day_ntl_vlm=a.get("day_ntl_vlm"),
            )

            oi = a.get("open_interest")
            px = a.get("mark_px") or a.get("mid_px") or a.get("oracle_px")
            rows.append(
                {
                    "ts": ts,
                    "coin": a["coin"],
                    "funding_hourly": a.get("funding_hourly"),
                    "open_interest": oi,
                    "open_interest_usd": (oi * px) if (oi is not None and px) else None,
                    "mark_px": a.get("mark_px"),
                    "oracle_px": a.get("oracle_px"),
                    "mid_px": a.get("mid_px"),
                    "premium": a.get("premium"),
                    "day_ntl_vlm": a.get("day_ntl_vlm"),
                    "hour_ntl_vlm": a.get("hour_ntl_vlm"),
                    "hour_trades": a.get("hour_trades"),
                    "vol_ratio": s["vol_ratio"],
                    "vol_anomaly": 1 if s["vol_anomaly"] else 0,
                    "funding_z": s["funding_z"],
                    "oi_z": s["oi_z"],
                    "divergence_score": s["divergence_score"],
                    "n_samples": s["n_samples"],
                }
            )

        db.insert_snapshots(rows)
        db.insert_venue_funding(venue_rows)

        scored = sum(1 for r in rows if r["divergence_score"] is not None)
        anomalies = sum(r["vol_anomaly"] for r in rows)
        duration = time.monotonic() - started
        db.record_run(ts, True, len(rows), candles_ok, duration, None)
        logger.info(
            "ciclo OK en %.1fs: %d activos, %d con velas, %d con score, %d anomalías de volumen",
            duration, len(rows), candles_ok, scored, anomalies,
        )
        return {"ts": ts, "assets": len(rows), "candles": candles_ok, "scored": scored, "anomalies": anomalies}

    except Exception as e:  # noqa: BLE001
        error = str(e)
        duration = time.monotonic() - started
        db.record_run(ts, False, len(assets), candles_ok, duration, error)
        logger.exception("ciclo FALLÓ tras %.1fs: %s", duration, error)
        raise
