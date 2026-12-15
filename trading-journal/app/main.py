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
import ipaddress
import logging
import os
from contextlib import asynccontextmanager
from typing import Optional
from urllib.parse import urlsplit

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import alertas, bot_import, metrics, plan, secretos, sync
from . import cuentas as cuentas_mod
from .bitunix import EXCHANGE, BitunixClient, BitunixError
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
        await asyncio.to_thread(sync.sync_todas, db)
        await asyncio.to_thread(_avisar)
    except Exception:  # noqa: BLE001 — nunca tira el scheduler
        logger.exception("ciclo de sync falló")


async def _sync_bot_job() -> None:
    """Los trades del bot, desde el feed de sólo lectura. Independiente de Bitunix y de Telegram."""
    try:
        await asyncio.to_thread(bot_import.importar, db)
    except Exception:  # noqa: BLE001 — nunca tira el scheduler
        logger.exception("importación de los trades del bot falló")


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

    # El feed del bot corre aunque no haya credenciales de Bitunix.
    scheduler.add_job(_sync_bot_job, IntervalTrigger(minutes=5), id="sync_bot", max_instances=1, coalesce=True)
    if not scheduler.running:
        scheduler.start()
    asyncio.create_task(_sync_bot_job())

    yield

    if scheduler.running:
        scheduler.shutdown(wait=False)


app = FastAPI(title="Trading Journal", version="1.0.0", lifespan=lifespan)


# ── defensa contra DNS rebinding: sólo se atiende a un Host conocido ────────

# Nombres (no IP) con los que se puede llegar al servicio. Las IP se aceptan siempre (ver host_permitido). Se pueden agregar
# más con JOURNAL_ALLOWED_HOSTS="nombre1,nombre2" (se lee en cada petición, así que no hace falta reconstruir para probar).
_HOSTS_POR_DEFECTO = {"localhost", "openclaw-vm2"}


def host_permitido(host: str) -> bool:
    """
    ¿Este Host (con o sin puerto) es uno de los nuestros?

    EL PROBLEMA. La defensa de abajo (solo_mismo_origen) compara el Origin de una escritura con el Host. Un atacante que
    controla un dominio (evil.example) puede hacer que ese nombre resuelva, primero a su servidor y después a la IP de la VM
    ("DNS rebinding"): la página sigue en evil.example, así que el navegador manda Origin: http://evil.example y
    Host: evil.example, que COINCIDEN, y la escritura pasa. También podría LEER todos los datos con un GET.

    LA SALIDA. Un navegador siempre manda como Host el nombre con el que se navegó. Si es una IP, el atacante no puede
    haberlo logrado por rebinding (el nombre es lo que controla); si es un nombre, tiene que ser uno de los nuestros.
    """
    h = (host or "").strip().lower()
    if not h:
        return False
    if h.startswith("["):                       # [::1]:8091
        fin = h.find("]")
        if fin == -1:
            return False
        h = h[1:fin]
    elif h.count(":") == 1:                     # nombre:puerto o 1.2.3.4:puerto
        h = h.split(":", 1)[0]
    try:
        ipaddress.ip_address(h)
        return True
    except ValueError:
        pass
    extra = {x.strip().lower() for x in os.environ.get("JOURNAL_ALLOWED_HOSTS", "").split(",") if x.strip()}
    return h in (_HOSTS_POR_DEFECTO | extra)


@app.middleware("http")
async def solo_host_conocido(request: Request, call_next):
    """Rechaza (403) cualquier petición, de lectura o escritura, cuyo Host no sea uno de los nuestros."""
    host = request.headers.get("host") or ""
    if not host_permitido(host):
        logger.warning("host no permitido: %s %s host=%r", request.method, request.url.path, host)
        return JSONResponse({"detail": "host no permitido (agregarlo a JOURNAL_ALLOWED_HOSTS si es legítimo)"},
                            status_code=403)
    return await call_next(request)


# ── defensa contra escrituras de otro origen ──────────────────────────────

_METODOS_SOLO_LECTURA = {"GET", "HEAD", "OPTIONS"}


@app.middleware("http")
async def solo_mismo_origen(request: Request, call_next):
    """
    Toda escritura (POST, PATCH, DELETE) tiene que venir de esta misma página.

    Este servicio no tiene autenticación: lo protege estar en la red de casa. Eso
    no alcanza contra una página ajena abierta en el navegador de alguien de la
    red, que puede mandar un POST sin cuerpo (/api/sync, /api/marcar-sin-stop,
    /api/test-alerta) y se ejecuta. El navegador SIEMPRE manda `Origin` en las
    escrituras, y una página ajena no puede falsearlo: acá se exige que exista
    y que su host coincida con el `Host` de la petición (nginx lo pasa tal como
    llegó, con el puerto). Sin Origin se rechaza: los clientes que no son un
    navegador (curl desde la VM) tienen que mandarlo a propósito.
    """
    if request.method not in _METODOS_SOLO_LECTURA:
        origen = request.headers.get("origin") or ""
        host = request.headers.get("host") or ""
        if not host or urlsplit(origen).netloc != host:
            logger.warning("escritura rechazada: %s %s origen=%r host=%r",
                           request.method, request.url.path, origen, host)
            return JSONResponse({"detail": "origen no permitido"}, status_code=403)
    return await call_next(request)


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


class NuevaCuenta(BaseModel):
    """Una cuenta cargada desde la pantalla de Cuentas."""

    label: str = Field(min_length=1, max_length=60)
    api_key: str = Field(min_length=8, max_length=256)
    secret_key: str = Field(min_length=8, max_length=256)


# ── endpoints ──────────────────────────────────────────────────────────────

def _estado_cuentas() -> dict:
    """
    Lo que la UI necesita saber de las cuentas, de las dos fuentes.

    Se arma en una función y no en cada endpoint para que /api/health y
    /api/accounts no puedan contestar cosas distintas sobre lo mismo.
    """
    lista, conflictos, rotas = cuentas_mod.todas(db)
    return {
        "credentials": bool(lista),
        "cuentas_configuradas": [
            {"label": c.label, "variable": c.variable, "origen": c.origen,
             "cred_id": c.cred_id, "mask": c.mask}
            for c in lista
        ],
        "cuentas_incompletas": list(settings.cuentas_incompletas),
        # Etiquetas cargadas desde la UI que una de entorno está pisando.
        "cuentas_en_conflicto": conflictos,
        # Credenciales que ya no se pueden descifrar: cambió la clave
        # maestra. Sin esto la cuenta desaparecería de la pantalla sin que
        # nada diga por qué.
        "cuentas_ilegibles": rotas,
        "clave_en_el_entorno": secretos.clave_en_el_entorno(),
    }


@app.get("/api/health")
def health() -> dict:
    accounts = db.accounts()
    return {
        "ok": True,
        **_estado_cuentas(),
        "telegram": settings.has_telegram,
        "timezone": settings.tz,
        "plan": settings.as_plan(),
        "sync_minutes": settings.sync_minutes,
        "accounts": accounts,
        "trades": sum(a["trades"] for a in accounts),
    }


@app.get("/api/accounts")
def accounts() -> dict:
    return {"accounts": db.accounts(), **_estado_cuentas()}


@app.post("/api/cuentas")
def agregar_cuenta(cuenta: NuevaCuenta) -> dict:
    """
    Agrega una cuenta desde la UI.

    LA CLAVE SE PRUEBA ANTES DE GUARDARLA. Se pide una página de historial
    contra la API real; si no responde, no se guarda nada y el error vuelve
    tal cual. Guardar primero y descubrir el problema en el sync de dentro
    de diez minutos deja al usuario mirando una cuenta que parece cargada y
    no trae nada, sin forma de saber si es la clave, los permisos o que no
    hay operaciones.
    """
    label = cuenta.label.strip()
    if not label:
        raise HTTPException(status_code=400, detail="La etiqueta no puede estar vacía")

    lista, _c, _r = cuentas_mod.todas(db)
    if any(c.label == label for c in lista):
        raise HTTPException(
            status_code=409,
            detail=f'Ya hay una cuenta con la etiqueta "{label}". Las '
                   f'operaciones de las dos quedarían mezcladas: poné otra.')

    cliente = BitunixClient(cuenta.api_key.strip(), cuenta.secret_key.strip())
    try:
        cliente.history_positions()
    except BitunixError as e:
        raise HTTPException(status_code=400, detail=f"Bitunix rechazó la clave: {e}")
    except Exception as e:  # noqa: BLE001 — red, DNS, timeouts
        raise HTTPException(status_code=502, detail=f"No se pudo verificar: {e!r}")

    clave = secretos.clave_maestra(settings.db_path)
    cred_id = db.agregar_credencial(
        exchange=EXCHANGE,
        label=label,
        api_key_enc=secretos.cifrar(cuenta.api_key.strip(), clave),
        secret_enc=secretos.cifrar(cuenta.secret_key.strip(), clave),
        api_key_mask=secretos.enmascarar(cuenta.api_key.strip()),
    )

    # Sincroniza enseguida: el usuario acaba de cargar la cuenta y lo que
    # quiere ver es si trae algo, no esperar al scheduler.
    resultado = sync.sync_todas(db)
    return {"ok": True, "cred_id": cred_id, "sync": resultado}


@app.delete("/api/cuentas/{cred_id}")
def borrar_cuenta(cred_id: int) -> dict:
    """
    Saca la credencial. Las operaciones ya sincronizadas se quedan.

    Es lo que uno espera de "quitar la clave" y no de "borrar la cuenta":
    el historial anotado es trabajo del usuario, no de la clave con la que
    se bajó. Para que desaparezca del todo hay que borrar la cuenta, y eso
    no tiene botón en esta ruta: está en `DELETE /api/accounts/{id}`.
    """
    if not db.borrar_credencial(cred_id):
        raise HTTPException(status_code=404, detail="No existe esa credencial")
    return {"ok": True}


@app.delete("/api/accounts/{account_id}")
def borrar_cuenta_entera(account_id: int) -> dict:
    """
    Borra la cuenta con todo su historial. No se puede deshacer.

    Si la cuenta sigue configurada por variables de entorno se rechaza: el
    próximo sync la volvería a crear y a bajar entera, y el usuario vería
    que el botón "no funcionó". Hay que sacar la variable primero.
    """
    cuenta = next((a for a in db.accounts() if a["id"] == account_id), None)
    if not cuenta:
        raise HTTPException(status_code=404, detail="No existe esa cuenta")
    lista, _c, _r = cuentas_mod.todas(db)
    if any(c.label == cuenta["label"] and c.origen != "ui" for c in lista):
        raise HTTPException(
            status_code=409,
            detail=f'"{cuenta["label"]}" sigue configurada en las variables de '
                   f'entorno del servicio: sacala del .env y reiniciá, o el '
                   f'próximo sync la vuelve a crear.')
    borrado = db.borrar_cuenta(account_id)
    return {"ok": True, **(borrado or {})}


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
    resultado = sync.sync_todas(db)
    resultado["bot"] = bot_import.importar(db)
    return resultado
