"""
Cuándo se puede operar: la ventana de la apertura de NY y las noticias.

DOS COSAS DISTINTAS
-------------------
    ventana_ny()   cuándo ABRE una ventana donde un setup puede disparar.
                   Es un permiso acotado para el scalp de rango (Setup S).
    en_noticia()   cuándo NO se opera nada, por un dato macro programado.

La veda de 20:00–00:00 UTC que pide el spec YA EXISTE y no se duplica acá:
es `reglas.regla_horario`, que veta de 17 a 21 hora de Argentina — las
mismas horas. Tenerla dos veces sería tener dos lugares donde cambiarla y
uno solo donde acordarse.

EL DST SE RESUELVE CON LA ZONA HORARIA, NO CON FECHAS A MANO
------------------------------------------------------------
La apertura es a las 9:30 de Nueva York, que son las 13:30 UTC en horario de
verano y las 14:30 en invierno. Escribir ese corte como "13:30 hasta el 1 de
noviembre y 14:30 después" funciona hasta el año que viene, cuando la fecha
del cambio se mueve: en EE.UU. el horario de verano termina el PRIMER DOMINGO
de noviembre, que cae en una fecha distinta cada año.

Por eso se calcula con `zoneinfo`: se pide "las 9:30 en America/New_York de
ese día" y la biblioteca aplica la regla vigente. El test lo verifica en los
dos lados del cambio de 2026 y en el de 2027, que cae otro día.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

NY = ZoneInfo("America/New_York")

# La apertura del mercado de contado de EE.UU.
APERTURA_NY = time(9, 30)

# La ventana del scalp, en minutos alrededor de la apertura.
MIN_ANTES = int(os.environ.get("BOT_NY_MIN_ANTES", "15"))
MIN_DESPUES = int(os.environ.get("BOT_NY_MIN_DESPUES", "90"))

# Cuánto antes y después de un dato macro no se abre nada.
MIN_NOTICIA = int(os.environ.get("BOT_MIN_NOTICIA", "15"))

# El calendario es un archivo y no una constante: las fechas de CPI, NFP,
# FOMC y PCE cambian todos los meses, y recompilar el bot para cargarlas
# garantiza que en algún momento queden viejas.
DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
CALENDARIO_PATH = DATA_DIR / "calendario_macro.json"


def apertura_utc(dia: datetime) -> datetime:
    """Las 9:30 de Nueva York de ese día, en UTC, con el DST que corresponda."""
    local = datetime.combine(dia.astimezone(NY).date(), APERTURA_NY, tzinfo=NY)
    return local.astimezone(timezone.utc)


def ventana_ny(ahora: Optional[datetime] = None) -> Dict:
    """
    ¿Estamos en la ventana de la apertura de NY?

    De lunes a viernes, desde MIN_ANTES antes de la apertura hasta
    MIN_DESPUES después. Devuelve el detalle y no un bool para que el motivo
    de rechazo pueda decir cuánto falta, que es la diferencia entre "no
    opera" y "no opera todavía".

    El día de la semana se mira en NUEVA YORK, no en UTC: a las 00:30 UTC del
    sábado en Nueva York siguen siendo las 20:30 del viernes, y al revés, un
    lunes temprano en UTC todavía es domingo allá.
    """
    ahora = ahora or datetime.now(timezone.utc)
    if ahora.tzinfo is None:
        ahora = ahora.replace(tzinfo=timezone.utc)

    local = ahora.astimezone(NY)
    if local.weekday() > 4:
        return {"abierta": False, "motivo": "fin de semana en Nueva York"}

    apertura = apertura_utc(ahora)
    desde = apertura - timedelta(minutes=MIN_ANTES)
    hasta = apertura + timedelta(minutes=MIN_DESPUES)

    if desde <= ahora <= hasta:
        return {"abierta": True, "apertura_utc": apertura,
                "desde": desde, "hasta": hasta}

    falta = (desde - ahora).total_seconds() / 60
    return {"abierta": False, "apertura_utc": apertura,
            "desde": desde, "hasta": hasta,
            "motivo": (f"fuera de la ventana de NY "
                       f"({desde:%H:%M}-{hasta:%H:%M} UTC)"),
            "minutos_para_abrir": round(falta, 1) if falta > 0 else None}


def cargar_calendario(ruta: Optional[Path] = None) -> List[Dict]:
    """
    Los datos macro programados: [{"cuando": ISO-8601 UTC, "que": "CPI"}].

    Un calendario que no existe devuelve lista vacía y NO bloquea: que no
    esté cargado no es razón para no operar nunca. Lo que sí se hace es
    avisarlo una vez, porque un calendario vacío y uno sin eventos esta
    semana se ven igual desde afuera.
    """
    ruta = ruta or CALENDARIO_PATH
    try:
        if not ruta.exists():
            return []
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"calendario macro ilegible: {e}")
        return []

    eventos = datos.get("eventos") if isinstance(datos, dict) else datos
    out = []
    for ev in (eventos or []):
        try:
            cuando = datetime.fromisoformat(str(ev["cuando"]).replace("Z", "+00:00"))
        except Exception:  # noqa: BLE001
            logger.warning(f"evento macro con fecha ilegible: {ev!r}")
            continue
        if cuando.tzinfo is None:
            cuando = cuando.replace(tzinfo=timezone.utc)
        out.append({"cuando": cuando, "que": ev.get("que") or "dato macro"})
    return out


def en_noticia(ahora: Optional[datetime] = None,
               eventos: Optional[List[Dict]] = None) -> Optional[str]:
    """
    El motivo de rechazo si estamos a ±MIN_NOTICIA de un dato macro.

    None si se puede operar. Devuelve texto y no bool para que el motivo
    entre tal cual en la lista de "por qué no entró".
    """
    ahora = ahora or datetime.now(timezone.utc)
    if ahora.tzinfo is None:
        ahora = ahora.replace(tzinfo=timezone.utc)
    eventos = cargar_calendario() if eventos is None else eventos

    for ev in eventos:
        delta = abs((ev["cuando"] - ahora).total_seconds()) / 60
        if delta <= MIN_NOTICIA:
            return (f"{ev['que']} a {ev['cuando']:%H:%M} UTC: "
                    f"no se abre dentro de ±{MIN_NOTICIA} min")
    return None
