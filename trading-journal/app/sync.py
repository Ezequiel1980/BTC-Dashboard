"""
Sincronización del historial de operaciones.

Es incremental: la primera corrida trae `backfill_days` hacia atrás y las
siguientes arrancan en la última operación conocida, con un solape de
SYNC_OVERLAP_MINUTES.

El solape no es paranoia: una posición con cierres parciales sigue cambiando
después de aparecer por primera vez (cambia `mtime`, el P&L realizado y las
fees). Pidiendo sólo lo estrictamente nuevo, esa posición quedaría congelada
en la base con los números del primer cierre parcial. Como el upsert es por
`positionId`, reprocesar un rango ya visto no duplica nada: actualiza.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from .bitunix import EXCHANGE, BitunixClient, BitunixError, normalize_position
from .config import CuentaBitunix, settings
from .db import Database

logger = logging.getLogger(__name__)

SYNC_OVERLAP_MINUTES = 120


def _ms(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def sync_bitunix(db: Database, client: Optional[BitunixClient] = None,
                 cuenta: Optional[CuentaBitunix] = None) -> dict:
    """
    Una pasada de sincronización de UNA cuenta. Nunca tira: devuelve el
    resultado, con `error` cuando algo falló, para que el scheduler siga
    vivo y la UI pueda mostrar qué pasó en la pantalla de Cuentas.

    Sin `cuenta` usa la primera configurada, que es el caso de siempre.
    `sync_todas` es la que recorre todas.
    """
    if cuenta is None and client is None:
        if not settings.bitunix_cuentas:
            return {"ok": False, "skipped": True,
                    "error": "Sin credenciales: definí JOURNAL_BITUNIX_API_KEY y "
                             "JOURNAL_BITUNIX_SECRET_KEY"}
        cuenta = settings.bitunix_cuentas[0]

    if client is None:
        client = BitunixClient(cuenta.api_key, cuenta.secret_key)

    # Con `client` inyectado y sin `cuenta` —el caso de los tests— la cuenta
    # es la primera configurada, y "Bitunix" si no hay ninguna.
    if cuenta is not None:
        label = cuenta.label
    elif settings.bitunix_cuentas:
        label = settings.bitunix_cuentas[0].label
    else:
        label = "Bitunix"

    account_id = db.ensure_account(EXCHANGE, label)

    last = db.latest_closed_at(account_id)
    if last:
        start = datetime.strptime(last, "%Y-%m-%d %H:%M:%S") - timedelta(
            minutes=SYNC_OVERLAP_MINUTES
        )
    else:
        start = datetime.now(tz=timezone.utc).replace(tzinfo=None) - timedelta(
            days=settings.backfill_days
        )

    try:
        raw = client.history_positions(start_ms=_ms(start))
    except BitunixError as e:
        logger.warning("sync de Bitunix falló: %s", e)
        db.mark_sync(account_id, error=str(e))
        return {"ok": False, "error": str(e)}
    except Exception as e:  # noqa: BLE001 — red, DNS, timeouts
        logger.exception("sync de Bitunix falló")
        db.mark_sync(account_id, error=repr(e))
        return {"ok": False, "error": repr(e)}

    # Posiciones todavía abiertas: el endpoint de historial no debería
    # devolverlas, pero si alguna viene sin cierre no entra al journal — una
    # operación sin resultado no se puede medir ni revisar.
    rows = [
        normalize_position(p, account_id)
        for p in raw
        if p.get("mtime") and p.get("ctime")
    ]

    new = db.upsert_trades(rows)
    db.mark_sync(account_id, error=None)

    logger.info("sync Bitunix [%s]: %d posiciones recibidas, %d nuevas",
                label, len(rows), new)
    return {"ok": True, "cuenta": label, "received": len(rows), "new": new,
            "since": start.strftime("%Y-%m-%d %H:%M:%S")}


def sync_todas(db: Database) -> dict:
    """
    Una pasada por cada cuenta configurada.

    Una cuenta que falla NO corta a las demás. Con una sola cuenta la
    distinción no existía; con varias, que la API de una devuelva 401 por
    una clave vencida no puede dejar sin sincronizar a las otras — y el
    error tiene que quedar asociado a SU cuenta, que es lo que `mark_sync`
    guarda y la pantalla de Cuentas muestra.

    El resultado agregado es `ok` sólo si lo fueron todas: así el botón
    "Sincronizar ahora" no dice que salió bien cuando una se rompió.
    """
    from .cuentas import todas

    cuentas, _conflictos, _rotas = todas(db)
    if not cuentas:
        return {"ok": False, "skipped": True,
                "error": "Sin credenciales: agregá una cuenta desde la "
                         "pantalla de Cuentas, o definí "
                         "JOURNAL_BITUNIX_API_KEY y JOURNAL_BITUNIX_SECRET_KEY"}

    resultados = [sync_bitunix(db, cuenta=c) for c in cuentas]
    return {
        "ok": all(r.get("ok") for r in resultados),
        "cuentas": resultados,
        "received": sum(r.get("received", 0) for r in resultados),
        "new": sum(r.get("new", 0) for r in resultados),
    }
