"""
vigia.py — ¿el ciclo del bot sigue corriendo?

El ciclo corre por cron cada 15 minutos. Si el cron se rompe (un script con finales de línea de Windows,
un disco lleno, la VM caída) el bot deja de operar y NADIE se entera: lo único que cambia es que el panel
muestra datos viejos. Este vigía corre por su propio cron y mira el latido que el ciclo deja en
`bot_status.json` (`ultima_corrida.at`; si no está, la fecha del archivo).

  * Avisa UNA vez al caerse (pasó UMBRAL_MIN sin ciclo) y una vez al recuperarse. Estado en
    `bot_vigia.json`, para no mandar un mensaje cada 10 minutos.
  * No hace nada más: no frena ni reinicia. Que el bot esté caído es para que lo vea una persona.
  * Un archivo de estado ilegible no rompe el vigía: se trata como "sin aviso previo".
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

logger = logging.getLogger(__name__)

UMBRAL_MIN = 35          # el ciclo es cada 15: dos ciclos perdidos y un margen
CICLO_MIN = 15
HUECO_MIN = 45           # la propia vigía corre cada 10 min: más que esto entre dos corridas = la máquina estuvo parada


def _dir() -> Path:
    return Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))


def _parsear(texto) -> Optional[datetime]:
    if not texto:
        return None
    try:
        t = datetime.fromisoformat(str(texto).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def ultimo_latido(data_dir: Path) -> Optional[datetime]:
    ruta = data_dir / "bot_status.json"
    try:
        estado = json.loads(ruta.read_text(encoding="utf-8"))
        t = _parsear((estado.get("ultima_corrida") or {}).get("at"))
        if t:
            return t
    except (OSError, ValueError):
        pass
    try:
        return datetime.fromtimestamp(ruta.stat().st_mtime, tz=timezone.utc)
    except OSError:
        return None


def _leer(ruta: Path) -> Dict:
    try:
        d = json.loads(ruta.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def revisar(ahora: Optional[datetime] = None, data_dir: Optional[Path] = None,
            umbral_min: int = UMBRAL_MIN, enviar=None) -> Dict:
    from . import avisos

    ahora = ahora or datetime.now(timezone.utc)
    data_dir = data_dir or _dir()
    enviar = enviar or avisos.alarma
    ruta = data_dir / "bot_vigia.json"
    previo = _leer(ruta)

    latido = ultimo_latido(data_dir)
    edad = (ahora - latido).total_seconds() / 60 if latido else None
    caido = edad is None or edad > umbral_min
    estaba_caido = bool(previo.get("caido"))

    # ¿Hubo un hueco de actividad? Si pasó mucho desde la corrida anterior de la vigía, la que estuvo parada fue la
    # MÁQUINA (la PC se suspendió o se apagó, la VM se pausó), no sólo el bot: ni la vigía pudo avisar mientras duró.
    # Pasó el 13/11/2026 (13 h con la VM congelada por una suspensión de Windows) y nadie se enteró hasta mirar los logs.
    hueco_min = None
    try:
        anterior = datetime.fromisoformat(previo["revisado_at"]) if previo.get("revisado_at") else None
        if anterior is not None:
            if anterior.tzinfo is None:
                anterior = anterior.replace(tzinfo=timezone.utc)
            m = (ahora - anterior).total_seconds() / 60
            hueco_min = m if m > HUECO_MIN else None
    except (ValueError, TypeError):
        hueco_min = None

    accion = "nada"
    if hueco_min is not None:
        horas = hueco_min / 60
        enviar("Hubo un hueco de actividad",
               f"No se registró nada durante {horas:.1f} h (de {anterior.strftime('%Y-%m-%d %H:%M')} a "
               f"{ahora.strftime('%Y-%m-%d %H:%M')} UTC): la máquina estuvo parada. Si la VM corre en tu PC, "
               "lo más probable es que Windows se suspendió o se apagó.\n"
               "En ese período NO hay señales, ciclos del bot, flujos on-chain ni datos del mapa. "
               "Las posiciones abiertas siguen protegidas por su stop y objetivo en el exchange.")
        accion = "aviso_hueco"
        caido, estaba_caido = False, False        # los ciclos se reanudan en minutos: si siguen caídos, avisa el próximo ciclo
    elif caido and not estaba_caido:
        cuando = latido.strftime("%Y-%m-%d %H:%M UTC") if latido else "nunca"
        enviar("El bot dejó de correr",
               f"Hace {'más de ' + str(umbral_min) if edad is None else round(edad)} min que no hay ciclo "
               f"(el último fue {cuando}; debería haber uno cada {CICLO_MIN}). "
               "Mientras tanto NO está operando ni gestionando stops por su cuenta.\n"
               "Revisá el cron y <code>bot.log</code> en la VM.")
        accion = "aviso_caida"
    elif not caido and estaba_caido:
        enviar("El bot volvió a correr", f"Ciclo al día (último hace {round(edad)} min).")
        accion = "aviso_recuperado"

    estado = {"caido": caido, "hueco_min": None if hueco_min is None else round(hueco_min), "revisado_at": ahora.isoformat(timespec="seconds"),
              "edad_min": None if edad is None else round(edad, 1),
              "ultimo_latido": latido.isoformat(timespec="seconds") if latido else None,
              "umbral_min": umbral_min}
    try:
        tmp = ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(estado, indent=1), encoding="utf-8", newline="\n")
        os.replace(tmp, ruta)
        os.chmod(ruta, 0o644)
    except OSError as e:
        logger.warning("no se pudo guardar el estado del vigía: %s", e)
    return {**estado, "accion": accion}
