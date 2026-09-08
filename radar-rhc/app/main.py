"""
FastAPI + APScheduler: Radar RHC.

Sólo lectura, siempre. No firma transacciones, no tiene wallet, no toca
claves privadas — ni las necesita. Ver docs/radar_rhc_discovery.md en la raíz
del repo para cómo se verificaron las direcciones que usa este servicio.

Fase actual: 1-2 (ingesta + schema). Los endpoints reales del feed llegan en
Fase 5 — por ahora sólo hay `/api/health` para poder verificar que el
servicio está vivo y cuántos tokens lleva capturados.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI

from .collectors.onchain import discover_new_tokens, sync_snapshots
from .config import LAUNCHPADS, settings
from .db import Database
from .stock_tokens import registry

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

db = Database(settings.db_path)
scheduler = AsyncIOScheduler(timezone="UTC")


async def _discovery_job() -> None:
    try:
        # `discover_new_tokens` es sincrónico y hace I/O bloqueante (httpx.Client
        # + time.sleep() en el backoff). AsyncIOScheduler corre sus jobs en el
        # MISMO event loop que uvicorn — sin `to_thread`, un ciclo lento bajo
        # rate limit (se midió en vivo: 100+ segundos bajo carga real del RPC)
        # bloquea TODO el proceso, incluido `/api/health`, que es exactamente
        # lo que se necesitaría para diagnosticar que el ciclo está corriendo.
        await asyncio.to_thread(discover_new_tokens, db, registry)
    except Exception:  # noqa: BLE001 — nunca tira el scheduler
        logger.exception("ciclo de descubrimiento falló")


async def _snapshot_job() -> None:
    try:
        await asyncio.to_thread(sync_snapshots, db)
    except Exception:  # noqa: BLE001
        logger.exception("ciclo de snapshots falló")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Anclados al reloj (minuto fijo), no a "cada N minutos desde que
    # arrancó" — ver la lección de hyperliquid-monitor/paper-trader en este
    # mismo repo: con IntervalTrigger cada reinicio corre la cadencia, y para
    # un radar que depende de no perderse ventanas de tiempo eso importa
    # todavía más que para ellos.
    scheduler.add_job(
        _discovery_job, CronTrigger(minute=f"*/{settings.discovery_interval_min}"),
        id="rhc_discovery", max_instances=1, coalesce=True, misfire_grace_time=300,
    )
    scheduler.add_job(
        _snapshot_job, CronTrigger(minute=f"*/{settings.snapshot_interval_min}"),
        id="rhc_snapshot", max_instances=1, coalesce=True, misfire_grace_time=300,
    )
    scheduler.start()
    logger.info(
        "scheduler arrancado: descubrimiento cada %d min, snapshots cada %d min",
        settings.discovery_interval_min, settings.snapshot_interval_min,
    )

    if settings.run_on_start:
        scheduler.add_job(_discovery_job, id="rhc_discovery_boot", max_instances=1)
        logger.info("descubrimiento inicial encolado")

    yield
    scheduler.shutdown(wait=False)


app = FastAPI(
    title="Radar RHC",
    description="Detección de narrativas emergentes en tokens pareados con Stock Tokens en Robinhood Chain. Sólo lectura.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/api/health")
def health():
    runs = db.recent_runs(5)
    counts = db.counts()
    return {
        "ok": True,
        "recent_runs": runs,
        "tokens": counts,
        "config": {
            "rpc_url": settings.rpc_url,
            "discovery_interval_min": settings.discovery_interval_min,
            "snapshot_interval_min": settings.snapshot_interval_min,
            "launchpads": list(LAUNCHPADS.keys()),
        },
    }


@app.post("/api/collect")
def collect_now():
    """Dispara un ciclo de descubrimiento a mano, sin esperar al scheduler."""
    return discover_new_tokens(db, registry)


@app.post("/api/snapshot-now")
def snapshot_now():
    return sync_snapshots(db)
