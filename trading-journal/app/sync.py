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
from .config import settings
from .db import Database

logger = logging.getLogger(__name__)

SYNC_OVERLAP_MINUTES = 120


def _ms(dt: datetime) -> int:
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def sync_bitunix(db: Database, client: Optional[BitunixClient] = None) -> dict:
    """
    Una pasada de sincronización. Nunca tira: devuelve el resultado, con
    `error` cuando algo falló, para que el scheduler siga vivo y la UI pueda
    mostrar qué pasó en la pantalla de Cuentas.
    """
    if client is None:
        if not settings.has_bitunix_credentials:
            return {"ok": False, "skipped": True,
                    "error": "Sin credenciales: definí JOURNAL_BITUNIX_API_KEY y "
                             "JOURNAL_BITUNIX_SECRET_KEY"}
        client = BitunixClient(settings.bitunix_api_key, settings.bitunix_secret_key)

    account_id = db.ensure_account(EXCHANGE, settings.bitunix_label)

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

    logger.info("sync Bitunix: %d posiciones recibidas, %d nuevas", len(rows), new)
    return {"ok": True, "received": len(rows), "new": new,
            "since": start.strftime("%Y-%m-%d %H:%M:%S")}
