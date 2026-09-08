"""
FastAPI: API de snapshots + dashboard estático.

Sin ejecución de órdenes. Este servicio sólo lee la API pública de Hyperliquid
y muestra lo que juntó — la parte de trading es una fase posterior aparte, y
por eso acá no hay ni cliente firmado ni claves de ningún tipo.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .collector import run_cycle
from .config import settings
from .db import Database
from .forward_returns import HORIZONS_H, MIN_SAMPLES, TOLERANCE_MIN, forward_returns
from .scoring import (
    ALERT_THRESHOLD,
    FULL_CONFIDENCE_SAMPLES,
    MIN_SAMPLES_FOR_SCORE,
    VOLUME_ANOMALY_RATIO,
    confidence_label,
    venue_spread_hourly,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"
db = Database(settings.db_path)
scheduler = AsyncIOScheduler(timezone="UTC")


async def _job() -> None:
    try:
        await run_cycle(db)
    except Exception:  # noqa: BLE001
        # Ya quedó registrado en la tabla `runs` y logueado con traceback por
        # run_cycle. Se traga acá para que APScheduler no descarte el job.
        pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Anclado al RELOJ, no al arranque del contenedor.
    #
    # Con IntervalTrigger(minutes=60) el ciclo corre "cada hora desde que
    # arrancó", así que cada reinicio corre la cadencia a un minuto distinto.
    # Eso rompió posiciones del paper trader en producción (2026-09-08): un
    # deploy movió el horario de :14 a :00, y las posiciones abiertas con el
    # horario viejo buscaron su salida a +4h en un minuto donde ya no había
    # snapshot — quedaron como "sin dato" sin que nada hubiera fallado.
    #
    # Con CronTrigger la cadencia es siempre la misma hora redonda, sobreviva
    # los reinicios que sobreviva, y la tolerancia de ±10 min de quien consuma
    # estos datos alcanza de sobra.
    if settings.poll_minutes == 60:
        trigger = CronTrigger(minute=0)
    elif 60 % settings.poll_minutes == 0:
        # Divisores de 60 (5, 10, 15, 20, 30) también se pueden anclar.
        trigger = CronTrigger(minute=f"*/{settings.poll_minutes}")
    else:
        # Cualquier otro valor no cae en una grilla horaria; se acepta el
        # comportamiento viejo antes que fallar al arrancar.
        trigger = IntervalTrigger(minutes=settings.poll_minutes)

    scheduler.add_job(
        _job,
        trigger,
        id="hyperliquid_poll",
        max_instances=1,
        # Si el contenedor estuvo pausado, no encolar todas las corridas
        # perdidas de golpe: la que importa es la de ahora.
        coalesce=True,
        misfire_grace_time=600,
    )
    scheduler.start()
    logger.info("scheduler arrancado (%s), cada %d min", type(trigger).__name__, settings.poll_minutes)

    if settings.run_on_start:
        scheduler.add_job(_job, id="hyperliquid_boot", max_instances=1)
        logger.info("corrida inicial encolada")

    yield
    scheduler.shutdown(wait=False)


app = FastAPI(
    title="Hyperliquid Monitor",
    description="Recolección y visualización de funding/OI/volumen de Hyperliquid. Solo lectura.",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/api/health")
def health():
    runs = db.recent_runs(1)
    stats = db.stats()
    return {
        "ok": True,
        "last_run": runs[0] if runs else None,
        "snapshots": stats,
        "config": {
            "poll_minutes": settings.poll_minutes,
            "candle_volume_floor_usd": settings.candle_volume_floor_usd,
            "min_samples_for_score": MIN_SAMPLES_FOR_SCORE,
            "full_confidence_samples": FULL_CONFIDENCE_SAMPLES,
            "alert_threshold": ALERT_THRESHOLD,
            "volume_anomaly_ratio": VOLUME_ANOMALY_RATIO,
        },
    }


@app.get("/api/snapshots")
def snapshots(
    limit: int = Query(100, ge=1, le=500),
    min_volume_usd: float = Query(0, ge=0),
    only_scored: bool = Query(False, description="Excluir los que todavía no tienen historia suficiente"),
):
    """
    Último ciclo, ordenado por |divergence_score| descendente.

    Los activos sin score suficiente van al final y con score `null` — nunca 0,
    que se leería como "sin divergencia" en vez de "sin datos todavía".
    """
    rows = db.latest_snapshot()
    if not rows:
        return JSONResponse(
            {"ts": None, "count": 0, "assets": [], "note": "todavía no corrió ningún ciclo"},
            status_code=200,
        )

    ts = rows[0]["ts"]
    spreads = db.venue_spread(ts)

    out = []
    for r in rows:
        if (r.get("day_ntl_vlm") or 0) < min_volume_usd:
            continue
        score = r.get("divergence_score")
        if only_scored and score is None:
            continue
        r["confidence"] = confidence_label(r.get("n_samples") or 0)
        r["alert"] = score is not None and abs(score) >= ALERT_THRESHOLD
        r["vol_anomaly"] = bool(r.get("vol_anomaly"))
        r["venue_spread"] = venue_spread_hourly(spreads.get(r["coin"], []))
        out.append(r)

    # None al final: sin esto Python no puede comparar None con float.
    out.sort(key=lambda r: (r["divergence_score"] is None, -abs(r["divergence_score"] or 0)))
    return {"ts": ts, "count": len(out), "assets": out[:limit]}


@app.get("/api/series/{coin}")
def series(coin: str, hours: int = Query(168, ge=1, le=24 * 90)):
    data = db.series(coin.upper(), hours)
    if not data:
        raise HTTPException(404, f"sin datos para {coin.upper()} en las últimas {hours}h")
    return {"coin": coin.upper(), "hours": hours, "count": len(data), "points": data}


@app.get("/api/forward-returns")
def api_forward_returns(
    coin: str | None = Query(None, description="Filtrar por activo"),
    hours: int = Query(168, ge=1, le=24 * 90, description="Antigüedad máxima del snapshot base"),
    limit: int = Query(200, ge=1, le=1000),
    min_samples: int = Query(MIN_SAMPLES, ge=0, description="Historia mínima del score para evaluarlo"),
):
    """
    Retorno del precio 1h, 4h y 24h después de cada snapshot con score.

    Cada celda trae un `state` explícito — `ok`, `pending` o `missing` — en vez
    de un número que podría ser nulo por dos razones muy distintas. Ver
    forward_returns.py para por qué son tres estados y no dos.

    `tally` resume cuántas celdas cayó en cada estado por horizonte: es la
    forma rápida de ver si faltan datos por tiempo o por huecos del colector.
    """
    return forward_returns(db, coin=coin, hours=hours, limit=limit, min_samples=min_samples)


@app.get("/api/runs")
def runs(limit: int = Query(24, ge=1, le=200)):
    return {"runs": db.recent_runs(limit)}


@app.post("/api/collect")
async def collect_now():
    """Dispara un ciclo a mano, sin esperar al scheduler. Útil para probar el
    deploy sin quedarse una hora mirando un dashboard vacío."""
    try:
        return await run_cycle(db)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"el ciclo falló: {e}") from e


@app.get("/")
def dashboard():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
