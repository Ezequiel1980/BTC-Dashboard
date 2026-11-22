"""
FastAPI + APScheduler: Hyperliquid Whale Tracker.

Sólo lectura, siempre. No firma transacciones, no tiene wallet, no toca
claves privadas — sólo lee el leaderboard público y los fills públicos de
Hyperliquid, y avisa por Telegram. Ver README.md para qué se verificó en
vivo antes de escribir una sola línea de esto.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI, Query

from pathlib import Path

from datetime import datetime, timezone

from . import alerts, collector, leaderboard, positions, ranking, retencion
from .config import settings
from .db import Database

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)
TS_FORMAT = "%Y-%m-%d %H:%M:%S"

# httpx en INFO loguea la URL completa de cada request — para las llamadas a
# Telegram eso significa el bot token en texto plano en `docker logs`. Mismo
# hallazgo y mismo fix que en el radar-rhc ya cancelado.
logging.getLogger("httpx").setLevel(logging.WARNING)

db = Database(settings.db_path)
scheduler = AsyncIOScheduler(timezone="UTC")


def _on_alert(wallet: dict, fill: dict, result: dict) -> None:
    alerts.send_alert(db, wallet, fill, result)


async def _leaderboard_job() -> None:
    try:
        await asyncio.to_thread(leaderboard.refresh_tracked_wallets, db)
    except Exception:  # noqa: BLE001 — nunca tira el scheduler
        logger.exception("refresh de leaderboard falló")


async def _fills_job() -> None:
    try:
        await asyncio.to_thread(collector.run_poll_cycle, db, _on_alert)
    except Exception:  # noqa: BLE001
        logger.exception("ciclo de polling de fills falló")


async def _positions_job() -> None:
    try:
        await asyncio.to_thread(positions.run_positions_cycle, db)
    except Exception:  # noqa: BLE001
        logger.exception("ciclo de snapshots de posiciones falló")


RANKING_PATH = Path(settings.db_path).parent / "ranking.json"


def _calcular_ranking() -> None:
    """Aciertos de entrada por ballena (ver ranking.py). Pesado (recorre millones de fills): corre en un hilo,
    cada hora, y deja el resultado en disco; el endpoint sólo lo lee."""
    wallets = [w["address"] for w in db.active_wallets_for_polling()]
    with db.connect() as conn:
        datos = ranking.cargar(conn, wallets)
    ranking.guardar(ranking.calcular(datos), RANKING_PATH)


async def _retencion_job() -> None:
    """Una vez por día: archiva y agrega los fills anteriores a la ventana de crudos. Apagado con HLWT_FILLS_RETENCION_DIAS=0."""
    if settings.fills_retention_days < 1:
        return
    ahora = datetime.now(timezone.utc).strftime(TS_FORMAT)
    try:
        r = await asyncio.to_thread(retencion.retener, db, settings.fills_retention_days, settings.archive_dir)
        db.record_run(ahora, "fills_retention", ok=r["ok"],
                      detail=f"{r['dias']} día(s), {r['filas']} fills archivados y agregados" + (f", {r['tardios']} tardíos" if r["tardios"] else ""),
                      error="; ".join(r.get("errores") or []) or None)
    except Exception as e:  # noqa: BLE001 — nunca tira el scheduler
        logging.getLogger(__name__).exception("retención de fills falló")
        db.record_run(ahora, "fills_retention", ok=False, detail=None, error=str(e))


async def _ranking_job() -> None:
    try:
        await asyncio.to_thread(_calcular_ranking)
    except Exception:  # noqa: BLE001
        logger.exception("cálculo del ranking de ballenas falló")


async def _boot_job() -> None:
    """Arranque en frío: primero elegir wallets, después mirar sus posiciones.
    Al revés, el primer snapshot correría sobre una lista vacía y el panel
    quedaría sin consenso hasta el próximo ciclo."""
    await _leaderboard_job()
    await _positions_job()


@asynccontextmanager
async def lifespan(app: FastAPI):
    scheduler.add_job(
        _leaderboard_job, CronTrigger(hour=f"*/{settings.leaderboard_refresh_hours}", minute=0),
        id="hlwt_leaderboard", max_instances=1, coalesce=True, misfire_grace_time=600,
    )
    scheduler.add_job(
        _fills_job, CronTrigger(minute=f"*/{settings.fills_poll_minutes}"),
        id="hlwt_fills", max_instances=1, coalesce=True, misfire_grace_time=120,
    )
    scheduler.add_job(
        _positions_job, CronTrigger(minute=f"*/{settings.positions_poll_minutes}"),
        id="hlwt_positions", max_instances=1, coalesce=True, misfire_grace_time=300,
    )
    scheduler.add_job(
        _ranking_job, CronTrigger(minute=25),
        id="hlwt_ranking", max_instances=1, coalesce=True, misfire_grace_time=900,
    )
    scheduler.add_job(
        _retencion_job, CronTrigger(hour=3, minute=40),                       # una vez por día; sin efecto si HLWT_FILLS_RETENCION_DIAS=0
        id="hlwt_retencion", max_instances=1, coalesce=True, misfire_grace_time=3600,
    )
    scheduler.start()
    logger.info(
        "scheduler arrancado: leaderboard cada %d h, fills cada %d min, posiciones cada %d min",
        settings.leaderboard_refresh_hours, settings.fills_poll_minutes, settings.positions_poll_minutes,
    )

    if settings.run_on_start:
        # Encadenados: el snapshot de posiciones necesita que el leaderboard
        # ya haya elegido las wallets, si no arranca sobre una lista vacía.
        scheduler.add_job(_boot_job, id="hlwt_boot", max_instances=1)
        scheduler.add_job(_ranking_job, id="hlwt_ranking_boot", max_instances=1)
        logger.info("refresh de leaderboard + posiciones inicial encolado")

    yield
    scheduler.shutdown(wait=False)


app = FastAPI(
    title="Hyperliquid Whale Tracker",
    description="Alertas de movimientos grandes/cambios de sesgo de los traders más rentables de Hyperliquid. Sólo lectura.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/api/health")
def health():
    runs = db.recent_runs(10)
    counts = db.counts()
    recent_fills = db.recent_fills(5)
    return {
        "ok": True,
        "recent_runs": runs,
        "wallets": counts,
        "muestra_posiciones": db.contar_muestra(),
        "last_fills": recent_fills,
        "config": {
            "top_n": settings.top_n,
            "min_account_value_usd": settings.min_account_value_usd,
            "leaderboard_refresh_hours": settings.leaderboard_refresh_hours,
            "fills_poll_minutes": settings.fills_poll_minutes,
            "min_notional_usd": settings.min_notional_usd,
            "min_notional_pct_of_account": settings.min_notional_pct_of_account,
            "algo_turnover_threshold": settings.algo_turnover_threshold,
        },
    }


@app.get("/api/wallets")
def wallets():
    return {"wallets": db.active_wallets()}


@app.get("/api/positions")
def posiciones_de_ballenas():
    """Las ballenas que operan de verdad (sin market makers) y sus posiciones abiertas ahora."""
    return db.whale_positions()


@app.get("/api/muestra-posiciones")
def muestra_de_posiciones():
    """
    Las posiciones abiertas de las wallets que se siguen MÁS la muestra ampliada (cuentas grandes seguidas sólo por sus posiciones), para el
    mapa de liquidación real. Cada wallet trae `origen` ('curada' o 'muestra'). /api/positions no cambia.
    """
    return db.whale_positions(incluir_muestra=True)


@app.get("/api/ranking")
def ranking_ballenas():
    """Qué ballenas aciertan sus entradas (ventaja sobre entrar al azar), con prueba de persistencia."""
    r = ranking.leer(RANKING_PATH)
    return r or {"calculado_at": None, "wallets": [], "en_observacion": [],
                 "persistencia": {"disponible": False, "motivo": "todavía no se calculó"}}


@app.get("/api/fills")
def fills(
    limit: int = Query(50, ge=1, le=500),
    wallet: str | None = Query(None, description="Filtrar por una wallet específica"),
    only_flagged: bool = Query(False, description="Sólo fills que dispararon (o hubieran disparado) una alerta"),
):
    return {"fills": db.recent_fills(limit=limit, wallet=wallet, only_flagged=only_flagged)}


@app.get("/api/alerts")
def alerts_sent(limit: int = Query(50, ge=1, le=500)):
    return {"alerts": db.recent_alerts(limit)}


@app.get("/api/consensus")
def consensus(limit: int = Query(20, ge=1, le=100)):
    """
    Posicionamiento agregado por activo, con los libros de carry SEPARADOS de
    los direccionales — ver el docstring de `positions.py` para por qué
    mezclarlos daría una lectura falsa ("las ballenas están cortas" cuando en
    realidad están cobrando funding).
    """
    snapshot_at = db.latest_positions_snapshot_at()
    if not snapshot_at:
        return {
            "snapshot_at": None, "assets": [], "books": {},
            "note": "todavía no corrió ningún snapshot de posiciones",
        }

    books = db.wallet_books_at(snapshot_at)
    assets = positions.aggregate_consensus(books)

    by_style: dict[str, dict] = {}
    for b in books:
        s = by_style.setdefault(b["book_style"], {"n_wallets": 0, "long_usd": 0.0, "short_usd": 0.0,
                                                  "funding_collected": 0.0, "unrealized_pnl": 0.0})
        s["n_wallets"] += 1
        s["long_usd"] += b["long_usd"] or 0
        s["short_usd"] += b["short_usd"] or 0
        s["funding_collected"] += b["funding_collected"] or 0
        s["unrealized_pnl"] += b["unrealized_pnl"] or 0

    return {
        "snapshot_at": snapshot_at,
        "books": by_style,
        "assets": assets[:limit],
        "config": {
            "carry_one_sided_pct": settings.carry_one_sided_pct,
            "carry_min_positions": settings.carry_min_positions,
        },
    }


@app.post("/api/positions-now")
def positions_now():
    return positions.run_positions_cycle(db)


@app.post("/api/refresh-leaderboard")
def refresh_leaderboard_now():
    """Dispara un refresh del leaderboard a mano, sin esperar al scheduler."""
    return leaderboard.refresh_tracked_wallets(db)


@app.post("/api/poll-now")
def poll_now():
    return collector.run_poll_cycle(db, _on_alert)
