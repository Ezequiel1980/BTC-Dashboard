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

def sesgo_btc_4h() -> Optional[str]:
    """
    Sesgo de BTC: precio contra la media de 50 velas de 4h.

    Deliberadamente simple y reproducible. Una definición más elaborada
    (estructura de máximos y mínimos, varias medias) tendría más parámetros
    que calibrar sin datos para calibrarlos, y el sesgo dejaría de ser
    verificable a ojo.
    """
    try:
        r = requests.get(f"{BINANCE_REST}/fapi/v1/klines",
                         params={"symbol": "BTCUSDT", "interval": "4h", "limit": 50},
                         timeout=20)
        r.raise_for_status()
        cierres = [float(v[4]) for v in r.json()]
    except Exception as e:  # noqa: BLE001
        logger.warning(f"sesgo de BTC: {e}")
        return None

    if not cierres:
        return None

    precio, media = cierres[-1], sum(cierres) / len(cierres)
    if not media:
        return None

    dist = 100 * (precio - media) / media
    return "alcista" if dist > 1 else "bajista" if dist < -1 else "lateral"


def regimen_informe() -> Optional[str]:
    """RISK-ON / RISK-OFF del informe diario, si corrió hoy."""
    d = _leer("../informe-collector/data.json") or _leer("informe_data.json")
    if not d:
        return None
    return (d.get("regime") or d.get("regimen") or {}).get("label") if isinstance(
        d.get("regime") or d.get("regimen"), dict
    ) else d.get("regime") or d.get("regimen")


def direcciones_permitidas(sesgo: Optional[str],
                           regimen: Optional[str] = None) -> List[str]:
    """
    Qué lados se pueden operar hoy.

    Con sesgo lateral se permiten los dos: no es indecisión del modelo, es que
    sin tendencia clara el nivel manda más que la dirección del fondo.

    El régimen del informe NO veta por sí solo. Se guarda en el contexto de la
    señal para poder medir después si filtrar por él habría mejorado algo —
    antes de convertirlo en una regla que recorte la muestra.
    """
    if sesgo == "alcista":
        return ["long"]
    if sesgo == "bajista":
        return ["short"]
    return ["long", "short"]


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
        r = requests.get("http://127.0.0.1:8090/api/consensus", timeout=10)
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
        r = requests.get("http://127.0.0.1:8088/api/forward-returns", timeout=10)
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
