"""
Latido externo: un ping a un servicio que vive FUERA de la PC (p. ej. healthchecks.io) al terminar cada ciclo.

La vigía (`vigia.py`) corre en la misma VM que el bot: si la PC se suspende o se apaga, se callan las dos y nadie
avisa. Un servicio externo sí nota que dejaron de llegar pings y alerta (se configura allá: período 15 min, margen
5 min = alerta a los 20 min sin ciclo). No reemplaza a la vigía: la complementa.

LA URL ES UN SECRETO: cualquiera que la conozca puede mandar pings falsos y tapar una caída. Por eso vive sólo en la
variable de entorno `LIQ_HEARTBEAT_URL` (en ~/liq-bot/.env de la VM), nunca en el repo, y NADA de este módulo la
escribe en un log: las excepciones de `requests` incluyen la URL en su texto, así que sólo se registra el tipo.
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

VARIABLE = "LIQ_HEARTBEAT_URL"
TIMEOUT_SEG = 8


def ping() -> bool:
    """Manda el latido. False si no hay URL configurada o el ping falló; nunca lanza ni rompe el ciclo."""
    url = (os.environ.get(VARIABLE) or "").strip()
    if not url:
        logger.info(f"latido externo no configurado ({VARIABLE} vacía)")
        return False
    try:
        import requests
        r = requests.get(url, timeout=TIMEOUT_SEG)
        if r.status_code >= 400:
            logger.warning(f"latido externo: respondió HTTP {r.status_code}")
            return False
        logger.info("latido externo enviado")        # sin la URL: sólo para poder verificar que el ciclo lo manda
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning(f"latido externo falló: {type(e).__name__}")      # el texto de la excepción trae la URL
        return False
