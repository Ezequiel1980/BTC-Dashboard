"""
FastAPI + APScheduler: Trading Journal.

SÓLO LECTURA contra el exchange. Este servicio no manda órdenes, no cancela
nada y no mueve fondos: el único endpoint de Bitunix que consume es el
historial de posiciones. Las credenciales que necesita son de lectura, y no
hay una sola ruta de código que pueda usarlas para otra cosa.

Lo que SÍ escribe es local: las anotaciones del que operó (notas, confianza,
mentalidad, estrategia, etiquetas), en su propia tabla, separadas de los datos
verificados del exchange. Ver db.py para por qué están separadas.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from . import alertas, metrics, plan, sync
from .config import settings
from .db import Database

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

# httpx en INFO loguea la URL completa de cada request. Acá las URLs llevan
# parámetros de la cuenta y los headers la api-key: a WARNING.
logging.getLogger("httpx").setLevel(logging.WARNING)

db = Database(settings.db_path)
scheduler = AsyncIOScheduler(timezone="UTC")


async def _sync_job() -> None:
    try:
        await asyncio.to_thread(sync.sync_bitunix, db)
        await asyncio.to_thread(_avisar)
    except Exception:  # noqa: BLE001 — nunca tira el scheduler
        logger.exception("ciclo de sync falló")


def _avisar() -> None:
    """Avisa por las operaciones que rompieron el stop. Se corre después del
    sync, sobre las últimas operaciones: el historial viejo ya quedó marcado
    como avisado en el arranque."""
    if not settings.has_telegram:
        return
    rows = db.trades(limit=50)
    plan.aplicar(rows, settings)
    alertas.avisar_perdidas(db, rows)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.has_bitunix_credentials:
        scheduler.add_job(
            _sync_job,
            IntervalTrigger(minutes=settings.sync_minutes),
            id="sync",
            max_instances=1,
            coalesce=True,
        )
        scheduler.start()

        # Las alertas arrancan "al día": el historial que ya existe se marca
        # como avisado sin mandar nada. Si no, el primer ciclo dispararía un
        # mensaje por cada pérdida vieja de la cuenta.
        if settings.has_telegram:
            from .plan import STOP_NO_RESPETADO
            marcadas = db.marcar_avisado_todo(STOP_NO_RESPETADO)
            if marcadas:
                logger.info("alertas al día: %d operaciones previas marcadas", marcadas)

        if settings.run_on_start:
            asyncio.create_task(_sync_job())
        logger.info("sync activo cada %d min", settings.sync_minutes)
    else:
        # Sin credenciales el servicio arranca igual y sirve lo que tenga. Es
        # el estado normal mientras no haya cuenta conectada, no un error.
        logger.warning("sin credenciales de Bitunix: el sync queda apagado")

    yield

    if scheduler.running:
        scheduler.shutdown(wait=False)


app = FastAPI(title="Trading Journal", version="1.0.0", lifespan=lifespan)


# ── modelos ────────────────────────────────────────────────────────────────

class NotePayload(BaseModel):
    notes: Optional[str] = Field(default=None, max_length=10_000)
    confidence: Optional[int] = Field(default=None, ge=1, le=5)
    mindset: Optional[str] = Field(default=None, max_length=120)
    strategy: Optional[str] = Field(default=None, max_length=120)
    tags: Optional[list[str]] = None
    # El plan con el que se entró. Son los datos que el exchange no tiene y
    # sin los cuales no se puede evaluar la disciplina (ver plan.py).
    stop_planeado: Optional[float] = Field(default=None, gt=0)
    target_planeado: Optional[float] = Field(default=None, gt=0)
    setup: Optional[str] = Field(default=None, max_length=120)
    checklist_btc: Optional[bool] = None
    # Declarar que se entró sin stop. Es distinto de dejar stop_planeado
    # vacío: eso es "no lo cargué", esto es "no lo tenía".
    sin_stop: Optional[bool] = None


# ── endpoints ──────────────────────────────────────────────────────────────

@app.get("/api/health")
def health() -> dict:
    accounts = db.accounts()
    return {
        "ok": True,
        "credentials": settings.has_bitunix_credentials,
        "telegram": settings.has_telegram,
        "timezone": settings.tz,
        "plan": settings.as_plan(),
        "sync_minutes": settings.sync_minutes,
        "accounts": accounts,
        "trades": sum(a["trades"] for a in accounts),
    }


@app.get("/api/accounts")
def accounts() -> dict:
    return {"accounts": db.accounts(), "credentials": settings.has_bitunix_credentials}


@app.get("/api/trades")
def trades(
    account_id: Optional[int] = None,
    period: str = "all",
    symbol: Optional[str] = None,
    side: Optional[str] = None,
    outcome: Optional[str] = None,
    status: Optional[str] = None,
    strategy: Optional[str] = None,
    mindset: Optional[str] = None,
    setup: Optional[str] = None,
    confidence: Optional[int] = None,
    alerta: Optional[str] = Query(default=None, description="clave de alerta de plan.py"),
    tags: Optional[str] = Query(default=None, description="separadas por coma; se exigen todas"),
    limit: int = Query(default=500, le=5000),
) -> dict:
    since, until = metrics.period_bounds(period, settings.tz)
    rows = db.trades(
        account_id=account_id, symbol=symbol, side=(side or "").upper() or None,
        outcome=outcome, status=status, strategy=strategy, mindset=mindset,
        setup=setup, confidence=confidence,
        tags=(tags or "").split(",") if tags else None,
        since=since, until=until, limit=limit,
    )
    plan.aplicar(rows, settings)

    # El filtro por alerta se aplica después de evaluar: las alertas no viven
    # en la base, se derivan del plan y de los parámetros, que pueden cambiar.
    if alerta:
        rows = [r for r in rows if alerta in r["alertas"]]

    pending = sum(1 for r in rows if not r["reviewed"])
    return {
        "trades": rows,
        "count": len(rows),
        "pending_review": pending,
        "reviewed": len(rows) - pending,
        "timezone": settings.tz,
        "plan": settings.as_plan(),
        "etiquetas_alertas": plan.ETIQUETAS,
    }


@app.get("/api/summary")
def summary(
    account_id: Optional[int] = None,
    period: str = "all",
    symbol: Optional[str] = None,
    side: Optional[str] = None,
) -> dict:
    since, until = metrics.period_bounds(period, settings.tz)
    rows = db.trades(
        account_id=account_id, symbol=symbol, side=(side or "").upper() or None,
        since=since, until=until,
    )
    plan.aplicar(rows, settings)
    return metrics.summarize(rows, settings.tz, settings)


@app.get("/api/filters")
def filters() -> dict:
    """Valores ya usados, para poblar los selectores sin inventar opciones."""
    return db.distinct_values()


@app.patch("/api/trades/{trade_id}")
def save_note(trade_id: str, payload: NotePayload) -> dict:
    updated = db.save_note(trade_id, payload.model_dump(exclude_unset=False))
    if updated is None:
        raise HTTPException(status_code=404, detail="Esa operación no existe")
    return updated


@app.post("/api/marcar-sin-stop")
def marcar_sin_stop(hasta: Optional[str] = None) -> dict:
    """
    Declara que las operaciones existentes se tomaron SIN stop definido.

    Es un hecho que sólo sabe quien operó, y hace la diferencia entre "no
    cargué el dato" y "no tenía stop". Sin esto, cincuenta operaciones sin
    stop quedan como "sin plan" y la tabla de cumplimiento no mide nada.

    `hasta` acota a lo cerrado antes de esa fecha (formato YYYY-MM-DD), para
    poder marcar el historial viejo sin tocar lo que venga después.
    """
    n = db.marcar_sin_stop(hasta)
    return {"marcadas": n, "hasta": hasta}


@app.post("/api/test-alerta")
def test_alerta() -> dict:
    """Manda un mensaje de prueba, para verificar el canal sin tener que
    esperar a perder plata."""
    if not settings.has_telegram:
        raise HTTPException(status_code=400, detail="Telegram no está configurado")
    ok = alertas.enviar(
        "✅ <b>Journal conectado</b>\n\n"
        "Las alertas de disciplina van a llegar acá. Se avisa cuando una "
        f"operación cierra con más de {settings.max_loss_r}R de pérdida."
    )
    return {"enviado": ok}


@app.post("/api/sync")
def run_sync() -> dict:
    """Sync manual, para no esperar al scheduler después de conectar la cuenta."""
    return sync.sync_bitunix(db)
