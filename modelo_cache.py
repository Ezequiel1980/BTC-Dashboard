"""
Caché en disco de lo que el modelo por eventos baja de Binance, para pedir sólo lo nuevo.

POR QUÉ
-------
Cada ciclo (5 min) el modelo volvía a bajar 28 días por símbolo: ~67 requests × 12 símbolos y ~125 s de los 209 s del modelo
(medido el 2026-11-15). Entre un ciclo y el siguiente cambia una vela. Acá se guarda lo bajado y se pide sólo el tramo reciente.

QUÉ NO PUEDE CAMBIAR
--------------------
La salida del modelo tiene que ser IDÉNTICA, byte a byte, a la de bajar todo de cero con los mismos datos (ver
`qa/modelo_identico.py`). Por eso el caché sólo guarda lo que no cambia y vuelve a pedir lo que sí puede cambiar:

  * velas de klines: la última vela está en curso (sus valores cambian hasta que cierra) → se vuelven a pedir las últimas
    `REVISION_KLINES_VELAS` velas; las cerradas no se modifican;
  * openInterestHist y topLongShortPositionRatio: Binance REVISA las muestras recientes → se vuelven a pedir las últimas
    `REVISION_SERIE_H` horas (por eso el tramo reciente SIEMPRE se baja de nuevo y pisa lo guardado);
  * cada `REFRESCO_COMPLETO_H` horas se ignora el caché y se baja todo (cura cualquier revisión más profunda que la ventana).

Si el caché está dañado, es de otra versión o no cubre la ventana pedida, se baja todo como antes. Un caché nunca es una
razón para no tener mapa.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

VERSION = 1
ACTIVO = os.environ.get("LIQ_EVENTOS_CACHE", "1") not in ("0", "false", "no")
REVISION_KLINES_VELAS = int(os.environ.get("LIQ_EVENTOS_REV_KLINES", "3"))
REVISION_SERIE_H = float(os.environ.get("LIQ_EVENTOS_REV_SERIE_H", "6"))
REFRESCO_COMPLETO_H = float(os.environ.get("LIQ_EVENTOS_REFRESCO_H", "24"))


def directorio(data_dir: Path) -> Path:
    return Path(data_dir) / "cache_modelo"


def cargar(data_dir: Path, nombre: str) -> Optional[Any]:
    """El objeto guardado, o None si no existe, está dañado o es de otra versión."""
    ruta = directorio(data_dir) / f"{nombre}.json"
    try:
        obj = json.loads(ruta.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        logger.warning(f"caché {nombre} ilegible ({type(e).__name__}): se baja todo")
        return None
    if not isinstance(obj, dict) or obj.get("version") != VERSION:
        return None
    return obj


def guardar(data_dir: Path, nombre: str, obj: dict) -> None:
    """Escritura atómica: un lector (otro hilo, otro proceso) nunca ve un archivo a medias. Un fallo no rompe el ciclo."""
    d = directorio(data_dir)
    try:
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / f"{nombre}.{os.getpid()}.tmp"
        tmp.write_text(json.dumps({"version": VERSION, **obj}, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, d / f"{nombre}.json")
    except OSError as e:
        logger.warning(f"no se pudo guardar el caché {nombre}: {e}")
        # Sin esto, un disco lleno dejaba un `<nombre>.<pid>.tmp` por ciclo (cada uno con otro pid) acumulándose sin límite.
        try:
            tmp.unlink(missing_ok=True)
        except (OSError, NameError):
            pass
