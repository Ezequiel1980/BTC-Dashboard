"""
Régimen y confluencias: qué direcciones se permiten y qué respalda la señal.

Dos cosas distintas que conviene no mezclar:

  RÉGIMEN       filtra. Decide qué direcciones están permitidas antes de
                mirar ningún setup. Es una puerta.

  CONFLUENCIAS  no filtran. Suman respaldo a una señal que ya pasó las
                reglas, y se guardan para poder preguntar después si
                sirvieron de algo.

La distinción importa porque una confluencia convertida en filtro reduce la
muestra sin evidencia de que mejore nada — y con n efectivo de 13, reducir la
muestra es lo último que conviene hacer.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Dict, List, Optional

import requests


import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# Las requests a Binance pasan por el cliente único: lee
# X-MBX-USED-WEIGHT-1M, frena al 70% del límite y respeta Retry-After. Acá
# el navegador, la VM y el desarrollo comparten IP, así que el límite es uno
# solo y cada proceso cuidándose por su cuenta no alcanza. Las URLs que no
# son de Binance pasan derecho.
from binance_cliente import get as _bget

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
BINANCE_REST = "https://fapi.binance.com"

# Distancia máxima entre una pared del libro y el nivel para contar como
# confluencia. 0,3% es el mismo umbral con el que el bot avisa proximidad.
DIST_PARED = 0.003


def _leer(nombre: str) -> Optional[Dict]:
    ruta = DATA_DIR / nombre
    try:
        if ruta.exists():
            return json.loads(ruta.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.debug(f"{nombre} ilegible: {e}")
    return None


# ── Régimen ────────────────────────────────────────────────────────────────

# El sesgo cuando no se pudo calcular. NO es None y no es "lateral": es su
# propio valor, porque las tres cosas tienen consecuencias distintas.
#
# "lateral" significa "miré y no hay tendencia clara" y habilita los dos
# lados. DESCONOCIDO significa "no pude mirar" y no habilita ninguno. Antes
# los dos caían en el mismo camino —`None` llegaba a
# `direcciones_permitidas` y volvía ["long", "short"]— así que una falla de
# la API de Binance abría el bot en las dos direcciones en vez de cerrarlo.
# Fail-open en el único filtro que decide la dirección de la operación.
DESCONOCIDO = "desconocido"


def sesgo_btc_4h() -> str:
    """
    Sesgo de BTC: precio contra la media de 50 velas de 4h.

    Deliberadamente simple y reproducible. Una definición más elaborada
    (estructura de máximos y mínimos, varias medias) tendría más parámetros
    que calibrar sin datos para calibrarlos, y el sesgo dejaría de ser
    verificable a ojo.

    Devuelve `DESCONOCIDO` —nunca None— cuando no se pudo calcular. Quien
    llama no puede confundir "sin tendencia" con "sin datos" por accidente:
    tiene que nombrar el caso.
    """
    try:
        r = _bget(f"{BINANCE_REST}/fapi/v1/klines",
                         params={"symbol": "BTCUSDT", "interval": "4h", "limit": 50},
                         timeout=20)
        r.raise_for_status()
        cierres = [float(v[4]) for v in r.json()]
    except Exception as e:  # noqa: BLE001
        logger.error(f"no se pudo calcular el sesgo de BTC: {e}")
        return DESCONOCIDO

    if not cierres:
        logger.error("las klines de BTC vinieron vacías")
        return DESCONOCIDO

    precio, media = cierres[-1], sum(cierres) / len(cierres)
    if not media:
        logger.error("media de BTC en cero")
        return DESCONOCIDO

    dist = 100 * (precio - media) / media
    return "alcista" if dist > 1 else "bajista" if dist < -1 else "lateral"


# Dónde buscar el informe diario, en orden. La primera ruta es la que usa el
# cron del informe en la VM; las otras son fallbacks para correr local.
RUTAS_INFORME = (
    "../informe-collector/data.json",
    "../informe/data.json",
    "informe_data.json",
)


def regimen_informe() -> Optional[str]:
    """
    RISK-ON / RISK-OFF del informe diario, si corrió hoy.

    NO filtra nada: se guarda en el contexto de la señal para poder medir
    después si filtrar por él habría mejorado algo. Por eso un None acá es
    aceptable y no cierra el bot, a diferencia del sesgo de BTC.

    Igual se loguea cuando no se encuentra: estuvo en None en las 251
    decisiones registradas hasta hoy, y un campo que siempre viene vacío es
    indistinguible de un campo que no se está leyendo bien.
    """
    for ruta in RUTAS_INFORME:
        d = _leer(ruta)
        if not d:
            continue

        crudo = d.get("regime") or d.get("regimen")
        if isinstance(crudo, dict):
            # El informe anida el valor bajo la MISMA clave que el bloque:
            # {"regime": {"regime": "NEUTRAL", "note": "..."}}. Buscar sólo
            # "label" devolvía None en las 251 decisiones registradas hasta
            # hoy — cuarto caso en este proyecto de un `.get()` con el nombre
            # equivocado que no se queja. Se prueban los nombres plausibles y
            # se avisa si ninguno está, en vez de devolver None en silencio.
            for clave in ("regime", "regimen", "label", "etiqueta"):
                valor = crudo.get(clave)
                if isinstance(valor, str) and valor:
                    return valor
            logger.warning(f"{ruta} tiene un bloque de régimen con claves "
                           f"{sorted(crudo)} y ninguna es el valor")
            return None

        if isinstance(crudo, str) and crudo:
            return crudo

        logger.warning(f"{ruta} existe pero no tiene campo de régimen")
        return None

    logger.info("no se encontró el informe diario en ninguna de las rutas "
                f"conocidas: {', '.join(RUTAS_INFORME)}")
    return None


def direcciones_permitidas(sesgo: Optional[str],
                           regimen: Optional[str] = None) -> List[str]:
    """
    Qué lados se pueden operar hoy.

    Con sesgo lateral se permiten los dos: no es indecisión del modelo, es que
    sin tendencia clara el nivel manda más que la dirección del fondo.

    Con sesgo DESCONOCIDO no se permite ninguno. Es la diferencia entre "miré
    y no hay tendencia" y "no pude mirar", y el bot no puede operar a ciegas
    el único filtro que decide la dirección de la operación. Una lista vacía
    hace que el motor rechace todas las señales con el motivo escrito.

    El régimen del informe NO veta por sí solo. Se guarda en el contexto de la
    señal para poder medir después si filtrar por él habría mejorado algo —
    antes de convertirlo en una regla que recorte la muestra.
    """
    if sesgo == "alcista":
        return ["long"]
    if sesgo == "bajista":
        return ["short"]
    if sesgo == "lateral":
        return ["long", "short"]

    # DESCONOCIDO, None, o cualquier valor que no reconocemos. El default es
    # cerrado: un sesgo que no entendemos no habilita nada.
    return []


# ── Confluencias ───────────────────────────────────────────────────────────

def pared_del_libro(symbol: str, precio_nivel: float) -> Optional[Dict]:
    """
    ¿Hay una pared de órdenes cerca del nivel?

    Usa el estado que ya escribe whale_listener.py. Sólo mira BTC: es el único
    símbolo del que se mantiene el libro.
    """
    if symbol not in ("BTCUSDT", "BTCUSDC"):
        return None

    estado = _leer("../whale-collector/whale_state.json")
    if not estado:
        return None

    for grupo in ("futures", "spot"):
        for pared in (estado.get(grupo) or {}).get("walls", []) or []:
            try:
                p = float(pared.get("price"))
            except (TypeError, ValueError):
                continue
            if abs(p - precio_nivel) / precio_nivel <= DIST_PARED:
                return {
                    "mercado": grupo,
                    "precio": p,
                    "tamaño": pared.get("qty") or pared.get("size"),
                    "distancia_pct": round(100 * (p - precio_nivel) / precio_nivel, 3),
                }
    return None


def consenso_ballenas(direccion: str) -> Optional[Dict]:
    """
    ¿El consenso de las ballenas de Hyperliquid contradice la señal?

    Se consulta por su valor de veto blando: no bloquea, pero que las ballenas
    estén cargadas del otro lado es información que después se puede cruzar
    con el resultado.
    """
    try:
        r = _bget("http://127.0.0.1:8090/api/consensus", timeout=10)
        r.raise_for_status()
        datos = r.json()
    except Exception:  # noqa: BLE001
        return None

    # El consenso viene por activo; para la confluencia alcanza el agregado.
    direccional = datos.get("directional") or datos.get("direccional") or {}
    if not isinstance(direccional, dict):
        return None

    neto = direccional.get("net_bias") or direccional.get("sesgo")
    if not neto:
        return None

    contrario = (
        (direccion == "long" and str(neto).lower().startswith("short"))
        or (direccion == "short" and str(neto).lower().startswith("long"))
    )
    return {"sesgo": neto, "contrario": contrario}


def divergence_alineado(symbol: str, direccion: str) -> Optional[Dict]:
    """
    ¿El divergence score de Hyperliquid apunta al mismo lado?

    Importante: este score está medido y NO supera la tasa base (+1h −1,2 pts,
    +4h +1,8 pts, +24h −13,7 pts, los tres sin evidencia). Se guarda como
    confluencia para poder medir si suma, no porque se sepa que suma.
    """
    base = symbol[:-4] if symbol.endswith("USDT") else symbol
    try:
        r = _bget("http://127.0.0.1:8088/api/forward-returns", timeout=10)
        r.raise_for_status()
        filas = r.json().get("rows") or []
    except Exception:  # noqa: BLE001
        return None

    for f in filas:
        if f.get("coin") != base:
            continue
        score = f.get("score")
        if score is None:
            continue
        alineado = (score > 0) == (direccion == "long")
        return {"score": score, "alineado": alineado}
    return None


# Qué confluencias tienen evidencia de servir. Mientras su scorecard no diga
# EDGE PROBABLE, se REGISTRAN pero no suman al puntaje.
#
# El divergence score está medido y NO supera la tasa base (+1h -1,2 pts,
# +4h +1,8 pts, +24h -13,7 pts, los tres sin evidencia). El consenso de
# ballenas nunca se midió. Dejarlos sumar sería darles un peso que no se
# ganaron — exactamente el error que el resto del proyecto evita con las
# señales.
CONFLUENCIAS_VALIDADAS = {
    # nombre: True cuando su scorecard diga EDGE PROBABLE
    "pared_libro": False,
    "ballenas": False,
    "divergence": False,
}


def _estado_confluencia(nombre: str) -> str:
    return "validada" if CONFLUENCIAS_VALIDADAS.get(nombre) else "sin_validar"


def confluencias_de(señal) -> List[Dict]:
    """
    Las confluencias de una señal, cada una con su estado de validación.

    Devuelve dicts y no texto suelto porque hace falta distinguir las que
    cuentan de las que sólo se registran: `suma` es True únicamente si esa
    confluencia tiene evidencia de servir.

    Cada una se busca por separado y los fallos se ignoran: una confluencia
    que no se pudo consultar no es una confluencia en contra, es un dato que
    falta.
    """
    out: List[Dict] = []
    ctx = señal.context or {}

    nivel = ctx.get("nivel_barrido") or ctx.get("nivel_objetivo")
    if nivel:
        pared = pared_del_libro(señal.symbol, nivel)
        if pared:
            ctx["pared"] = pared
            out.append({
                "nombre": "pared_libro",
                "detalle": f"pared {pared['mercado']} a {pared['distancia_pct']:+.2f}%",
                "estado": _estado_confluencia("pared_libro"),
                "suma": CONFLUENCIAS_VALIDADAS["pared_libro"],
            })

    ballenas = consenso_ballenas(señal.side)
    if ballenas:
        ctx["ballenas"] = ballenas
        out.append({
            "nombre": "ballenas",
            "detalle": (f"consenso {ballenas['sesgo']}"
                        + (" EN CONTRA" if ballenas["contrario"] else "")),
            "estado": _estado_confluencia("ballenas"),
            "suma": CONFLUENCIAS_VALIDADAS["ballenas"] and not ballenas["contrario"],
        })

    div = divergence_alineado(señal.symbol, señal.side)
    if div:
        ctx["divergence"] = div
        out.append({
            "nombre": "divergence",
            "detalle": (f"score {div['score']:+.2f} "
                        + ("alineado" if div["alineado"] else "en contra")),
            "estado": _estado_confluencia("divergence"),
            "suma": CONFLUENCIAS_VALIDADAS["divergence"] and div["alineado"],
        })

    return out
