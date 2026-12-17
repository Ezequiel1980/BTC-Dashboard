"""
vivo.py — las posiciones y órdenes pendientes del panel, refrescadas entre ciclo y ciclo.

El panel consulta cada 30 s, pero `bot_status.json` lo escribe el ciclo (cada 15 min): lo que se veía de una orden
(abierta, pendiente, su stop y su objetivo, el PnL) tenía hasta 15 min de edad. Esto corre por su propio cron cada minuto
y deja un archivo APARTE, `bot_vivo.json`, con SÓLO esas dos secciones.

Es una capa de panel, de sólo lectura:
  * No escribe `bot_trades.json`, `bot_status.json` ni ningún estado del bot; no coloca, cancela ni registra nada.
  * No manda avisos.
  * No toma el candado del ciclo: no hay nada que proteger, sólo se leen el exchange y el registro.
  * Usa las mismas funciones que arman esas secciones en el ciclo (`reporte.posiciones_vivas` y
    `reporte.ordenes_pendientes`), así que el formato y el criterio de privacidad (`_oculto`) son idénticos.

Si el exchange no responde NO se escribe nada: `posiciones_vivas()` y `ordenes_pendientes()` devuelven [] ante un fallo, y
un [] publicado se vería como "no hay posiciones". El archivo anterior queda como está y el panel ignora los que tienen
más de `MAX_EDAD_S` de antigüedad (vuelve a mostrar lo del ciclo). El resultado oficial de un cierre (R neto, comisiones,
historial) sigue siendo el del ciclo.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

logger = logging.getLogger(__name__)

ARCHIVO = "bot_vivo.json"
MAX_EDAD_S = 300         # el panel descarta un archivo más viejo que esto (el cron es cada 60 s)


def _dir() -> Path:
    return Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))


def _exchange_responde() -> bool:
    """True sólo si todo lo que alimenta las dos secciones respondió bien (ver el docstring del módulo)."""
    from signals.exchange import bybit_auth, es_bitunix

    if not bybit_auth.posiciones().get("ok"):
        return False
    if not bybit_auth.ordenes_abiertas().get("ok"):
        return False
    if es_bitunix():
        from signals import bitunix_auth as A
        if not (A.posiciones().get("ok") and A.tpsl_pendientes().get("ok")):
            return False
    return True


def armar() -> Optional[Dict]:
    """Las dos secciones, o None si el exchange no respondió."""
    from . import reporte

    if not _exchange_responde():
        return None
    return {
        "generado_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "publico": reporte.PUBLICO,
        "posiciones": reporte.posiciones_vivas(),
        "pendientes": reporte.ordenes_pendientes(),
    }


def publicar(data_dir: Optional[Path] = None) -> Dict:
    """Escribe `bot_vivo.json` de forma atómica. Devuelve un resumen para el log."""
    d = armar()
    if d is None:
        logger.warning("vivo: el exchange no respondió; se deja el archivo anterior")
        return {"escrito": False, "motivo": "exchange sin respuesta"}

    carpeta = data_dir or _dir()
    ruta = carpeta / ARCHIVO
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, ruta)
    try:
        os.chmod(ruta, 0o644)       # nginx corre como www-data
    except OSError:
        pass
    return {"escrito": True, "generado_at": d["generado_at"],
            "posiciones": len(d["posiciones"]), "pendientes": len(d["pendientes"])}
