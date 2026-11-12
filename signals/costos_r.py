"""
La definición ÚNICA de R, para todos los seguidores de trades.

EL PROBLEMA QUE ESTO ARREGLA
----------------------------
Había dos R distintos en el mismo scorecard:

    trades REALES      R = PnL realizado del exchange / riesgo planeado
                       -> incluye comisiones y deslizamiento. Un stop perfecto da -1,2R.
    trades SIMULADOS   R = distancia de precios / distancia al stop
    (virtual, paper)   -> sin comisiones ni deslizamiento. Un stop da -1,000R.

Medido sobre los 10 trades reales cerrados: las comisiones cuestan entre 0,10R y
0,27R por operación (0,18R en promedio) y los stops se ejecutan en promedio a
-1,03R de precio (deslizamiento de 0,03R). Los simulados ignoraban todo eso, así que
cada expectativa calculada con ellos estaba inflada ~0,18R por operación: justo la
que alimenta el veredicto que decide si un setup merece pasar a LIVE.

LA REGLA
--------
R de un trade, en cualquiera de los seguidores:

    R neto = R de precios - comisiones en R - deslizamiento en R

    comisiones en R   = comisión ida y vuelta (0,075% del nocional: límite 0,02% de
                        entrada + mercado 0,055% de salida) / distancia al stop en %
    deslizamiento     = 0,03R en la fracción que sale por STOP (medido en los
                        stops reales); un objetivo no se desliza en contra

`r_bruto` queda guardado aparte: es el R de precios, lo que servía antes.
"""

from __future__ import annotations

import os
from typing import Dict

COMISION_IDA_VUELTA = float(os.environ.get("BOT_COMISION_IDA_VUELTA", "0.00075"))
DESLIZAMIENTO_STOP_R = float(os.environ.get("BOT_DESLIZAMIENTO_STOP_R", "0.03"))

DEFINICION = "neto"


def comisiones_en_r(entrada: float, stop: float) -> float:
    """Las comisiones de ida y vuelta, en R. Cero si no hay distancia al stop."""
    if not entrada or entrada <= 0:
        return 0.0
    distancia = abs(float(entrada) - float(stop)) / float(entrada)
    return COMISION_IDA_VUELTA / distancia if distancia > 0 else 0.0


def a_neto(r_bruto: float, entrada: float, stop: float, fraccion_stop: float = 0.0) -> Dict:
    """
    Pasa un R de precios a R neto.

    `fraccion_stop` es qué parte de la posición salió por stop (1 si todo, 0,5 si la
    otra mitad ya había salido en el objetivo, 0 si salió toda en el objetivo o por
    tiempo). Sólo esa parte paga deslizamiento.
    """
    comisiones = comisiones_en_r(entrada, stop)
    desliz = DESLIZAMIENTO_STOP_R * max(0.0, min(1.0, fraccion_stop)) if comisiones > 0 else 0.0
    return {
        "r_bruto": round(float(r_bruto), 4),
        "r_multiple": round(float(r_bruto) - comisiones - desliz, 4),
        "costo_comisiones_r": round(comisiones, 4),
        "costo_deslizamiento_r": round(desliz, 4),
        "r_definicion": DEFINICION,
    }
