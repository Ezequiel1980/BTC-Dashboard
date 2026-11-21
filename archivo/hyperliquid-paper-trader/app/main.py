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
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import backtest as bt
from .config import settings
from .db import Database
from .engine import run_cycle
from .live_pnl import enrich_open_positions, open_unrealized_total
from .significance import permutation_test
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
    # Anclado al reloj y con 5 minutos de DESFASE respecto del colector, que
    # corre en el minuto :00 y tarda ~35s en completar su ciclo. Sin el
    # desfase los dos arrancarían juntos y este servicio leería el snapshot de
    # la hora ANTERIOR: las posiciones se abrirían fechadas una hora atrás, con
    # parte de su horizonte de 4h ya transcurrido.
    #
    # (Ver el comentario equivalente en hyperliquid-monitor: usar un intervalo
    # desde el arranque hacía que cada reinicio corriera la cadencia, lo que
    # dejó posiciones huérfanas en producción el 2026-09-08.)
    trigger = (
        CronTrigger(minute=5) if settings.poll_minutes == 60
        else IntervalTrigger(minutes=settings.poll_minutes)
    )

    scheduler.add_job(
        _job,
        trigger,
        id="paper_trader_poll",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=600,
    )
    scheduler.start()
    logger.info("scheduler arrancado (%s), cada %d min", type(trigger).__name__, settings.poll_minutes)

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
            "min_volume_usd": settings.min_volume_usd,
            "min_funding_dev_ann_pct": settings.min_funding_dev_ann_pct,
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


@app.get("/api/significance")
def significance():
    """
    ¿El PnL de las posiciones cerradas se explica por el score, o por la deriva
    del mercado? Ver significance.py — un promedio de retornos solo no puede
    distinguir esos dos casos.

    Los trades cerrados se agrupan por ciclo de entrada, que es la unidad de
    independencia real: en un mismo ciclo entran varios activos a la vez y sus
    retornos están correlacionados.
    """
    rows = db.closed_for_analysis()
    by_cycle: dict[str, list[dict]] = {}
    for r in rows:
        by_cycle.setdefault(r["entry_ts"], []).append(r)

    def run(field: str) -> dict:
        # El PnL guardado YA tiene la dirección aplicada. El test necesita el
        # retorno CRUDO del activo, porque su permutación reasigna los scores
        # (y con ellos las direcciones) dentro del ciclo. Pasarle el PnL ya
        # direccionado dejaría el test degenerado: al permutar no cambiaría
        # nada y el p-valor daría 1.00 siempre, con pinta de resultado válido.
        cycles = []
        for c in by_cycle.values():
            obs = []
            for x in c:
                v, s = x[field], x["entry_score"]
                if v is None or s is None:
                    continue
                obs.append({"score": s, "ret": -v if s > 0 else v})
            if obs:
                cycles.append(obs)
        return permutation_test(cycles, threshold=0.0)

    return {
        "raw": run("pnl_pct"),
        "market_relative": run("market_relative_pnl_pct"),
        "note": (
            "Con las posiciones YA cerradas sólo se puede permutar entre las que "
            "entraron, no contra el universo completo de cada ciclo — el test "
            "fuerte de selección es el de /api/backtest, que sí tiene el universo."
        ),
    }


@app.post("/api/backtest")
async def api_backtest(
    thresholds: str = Query("0.5,0.6,0.7,0.8", description="Umbrales de |score|, separados por coma"),
    volumes: str = Query("0,1000000,10000000,50000000", description="Pisos de volumen USD/día"),
    horizons: str = Query("1,4,24", description="Horizontes de salida en horas"),
    n_permutations: int = Query(500, ge=100, le=5000),
):
    """
    Barrido sobre la historia ya recolectada.

    **No elige parámetros**: devuelve un reporte con la corrección por testeo
    múltiple incluida. Ver el docstring de backtest.py para por qué tomar el
    mejor de la tabla sería ajustar a ruido.
    """
    try:
        ths = [float(x) for x in thresholds.split(",") if x.strip()]
        vols = [float(x) for x in volumes.split(",") if x.strip()]
        hrs = [int(x) for x in horizons.split(",") if x.strip()]
    except ValueError as e:
        raise HTTPException(400, f"parámetros inválidos: {e}") from e

    try:
        series = await bt.load_history()
        by_horizon = {h: bt.precompute(series, h) for h in hrs}
        return bt.sweep(by_horizon, ths, vols, n_permutations=n_permutations)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"el backtest falló: {e}") from e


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
