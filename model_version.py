#!/usr/bin/env python3
"""
model_version.py — Identidad de la configuración que produjo cada dato.

El problema que resuelve: el modelo cambia. El reparto long/short pasó de
`position_ratio` a `neutral`, el bucket de $600 fijos a 0,15% del precio, los
apalancamientos de x3-x25 a x10-x100. Cada uno de esos cambios altera qué
niveles existen y cuáles son "mayores".

Si el scorecard mezcla eventos de antes y después, está promediando dos
modelos distintos y el resultado no describe a ninguno. Peor: un cambio que
mejora el modelo puede verse peor durante meses, porque arrastra el historial
del anterior.

La versión es un hash corto de los parámetros que afectan los niveles. Dos
corridas con la misma configuración comparten versión y sus datos se pueden
sumar; en cuanto cambia un parámetro, los datos nuevos van a otra versión y
las estadísticas se separan solas.

NO entra en el hash nada que no cambie los NIVELES: el intervalo del cron, los
timeouts, el formato de salida. Eso partiría el historial sin motivo.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict

# Longitud del hash. Con 10 caracteres hexadecimales hay 2^40 combinaciones:
# de sobra para distinguir las pocas configuraciones que van a existir, y
# corto como para leerlo en un panel.
LARGO = 10


def calcular(parametros: Dict[str, Any]) -> str:
    """
    Hash estable de una configuración.

    `sort_keys` y separadores fijos para que el mismo contenido dé siempre el
    mismo hash, sin importar el orden en que se armó el diccionario ni la
    versión de Python.
    """
    texto = json.dumps(parametros, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()[:LARGO]


def describir(parametros: Dict[str, Any]) -> Dict[str, Any]:
    """La versión junto con los parámetros que la generaron.

    Los parámetros viajan con el hash a propósito: un hash suelto dice que
    algo cambió pero no qué, y seis meses después nadie se acuerda de qué
    configuración era `a3f9c1b2e4`.
    """
    return {"version": calcular(parametros), "parametros": parametros}


def parametros_collector(
    *,
    long_share_mode: str,
    price_bucket_pct: float,
    leverage_levels: list,
    leverage_weights: Dict[int, float],
    decay_half_life_days: float,
    oi_percentile: float,
    maintenance_margin_rate: float,
) -> Dict[str, Any]:
    """
    Los parámetros del modelo de pools que afectan qué niveles salen.

    Explícito y no `locals()`: así agregar un parámetro al collector obliga a
    decidir a mano si parte el historial o no, en vez de partirlo por
    accidente.
    """
    return {
        "long_share_mode": long_share_mode,
        "price_bucket_pct": round(float(price_bucket_pct), 6),
        "leverage_levels": sorted(leverage_levels),
        "leverage_weights": {str(k): round(float(v), 4)
                             for k, v in sorted(leverage_weights.items())},
        "decay_half_life_days": float(decay_half_life_days),
        "oi_percentile": float(oi_percentile),
        "maintenance_margin_rate": round(float(maintenance_margin_rate), 6),
    }


def agrupar_por_version(items: list, clave: str = "model_version") -> Dict[str, list]:
    """
    Separa una lista de eventos o trades por versión del modelo.

    Lo que no tiene versión va a "desconocida" y NO se mezcla con la actual:
    son datos de antes de que esto existiera, y asumir que son de la versión
    de hoy sería exactamente el error que este módulo evita.
    """
    grupos: Dict[str, list] = {}
    for it in items:
        grupos.setdefault(it.get(clave) or "desconocida", []).append(it)
    return grupos
