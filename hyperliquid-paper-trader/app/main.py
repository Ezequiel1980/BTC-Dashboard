"""
FastAPI: paper trading simulado sobre la señal de hyperliquid-monitor.

Sin claves de Hyperliquid, sin firma de órdenes, sin dinero real en ningún
lado de este servicio. Ver README, sección "Qué hace falta para pasar a
ejecución real" para lo que falta y por qué deliberadamente no está acá.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .db import Database
from .engine import run_cycle
from .live_pnl import enrich_open_positions, open_unrealized_total
from .strategy import ALERT_THRESHOLD, EXIT_HORIZON_H, MIN_SAMPLES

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
    scheduler.add_job(
        _job,
        IntervalTrigger(minutes=settings.poll_minutes),
        id="paper_trader_poll",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=600,
    )
    scheduler.start()
    logger.info("scheduler arrancado, cada %d min", settings.poll_minutes)

    if settings.run_on_start:
        scheduler.add_job(_job, id="paper_trader_boot", max_instances=1)
        logger.info("corrida inicial encolada")

    yield
    scheduler.shutdown(wait=False)


app = FastAPI(
    title="Hyperliquid Paper Trader",
    description="Simulación de trades sobre el divergence score de hyperliquid-monitor. Sin dinero real.",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/api/health")
def health():
    runs = db.recent_runs(1)
    return {
        "ok": True,
        "last_run": runs[0] if runs else None,
        "positions": db.counts(),
        "config": {
            "poll_minutes": settings.poll_minutes,
            "notional_usd": settings.notional_usd,
            "alert_threshold": ALERT_THRESHOLD,
            "min_samples": MIN_SAMPLES,
            "exit_horizon_h": EXIT_HORIZON_H,
            "hlm_base_url": settings.hlm_base_url,
        },
    }


@app.get("/api/positions")
async def positions(
    status: str | None = Query(None, description="open | closed | expired_missing_price"),
    limit: int = Query(200, ge=1, le=1000),
):
    """
    Las posiciones 'open' vienen valuadas al precio ACTUAL (`mark_px`,
    `unrealized_pnl_usd`, `unrealized_pnl_pct`) — no persistido, calculado en
    esta misma consulta contra hyperliquid-monitor. Ver live_pnl.py para por
    qué no se guarda: es un número que cambia en cada request, distinto del
    `pnl_usd`/`pnl_pct` REALIZADO que sí queda fijo una vez que la posición
    cierra.
    """
    rows = db.recent_positions(status=status, limit=limit)
    rows = await enrich_open_positions(settings.hlm_base_url, settings.http_timeout_s, rows)
    return {"positions": rows}


@app.get("/api/summary")
async def summary():
    """Agregado para el dashboard y para el resumen que lee el bot de
    Telegram. Ver Database.summary() para qué entra y qué no en el PnL
    REALIZADO; `open_unrealized_pnl_usd` es aparte, valuado al momento."""
    s = db.summary()
    open_positions = await enrich_open_positions(
        settings.hlm_base_url, settings.http_timeout_s, db.open_positions()
    )
    s["open_unrealized_pnl_usd"] = open_unrealized_total(open_positions)
    return s


@app.get("/api/runs")
def runs(limit: int = Query(24, ge=1, le=200)):
    return {"runs": db.recent_runs(limit)}


@app.post("/api/run")
async def run_now():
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
