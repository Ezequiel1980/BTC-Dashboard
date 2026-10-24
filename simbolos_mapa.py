#!/usr/bin/env python3
"""
Qué símbolos dibuja el MAPA. No es lo mismo que qué opera el bot.

POR QUÉ EXISTE ESTE ARCHIVO
---------------------------
`liq_pools_eventos.py` y su render elegían sus símbolos con
`signals.universo.WHITELIST`, que es la lista de lo que el BOT OPERA. Son
dos cosas distintas y el propio terminal lo dice en su panel: "el mapa
sigue mostrando los 25 símbolos; el bot sólo opera los de esta lista".

Mientras las dos listas coincidieron, el acoplamiento no se vio. El
2026-10-23 la whitelist del bot se achicó a BTC y ETH por una decisión de
riesgo —nada que ver con el mapa— y diez símbolos dejaron de regenerarse en
el acto: ZEC, SOL, LINK, ADA y el resto quedaron congelados en la hora del
cambio. Desde el navegador se veía como "el mapa de ZEC no funciona", que
es un síntoma que no se parece en nada a la causa.

Y había un segundo agujero, más viejo: el selector del terminal ofrece 26
símbolos y el modelo por eventos sólo cubría los 12 de la whitelist vieja.
NEARUSDT, HYPEUSDT y una docena más NUNCA tuvieron mapa de eventos —
elegirlos mostraba un gráfico vacío sin ninguna explicación.

LA REGLA
--------
Cambiar lo que el bot opera no puede cambiar lo que el mapa muestra. Si
alguna vez hace falta achicar el mapa, se achica acá y se ve que se está
tocando el mapa.
"""

from __future__ import annotations

import os
from typing import List


# Los que el modelo por eventos corre cada 5 minutos.
#
# NO son los 25 del selector, y el motivo es de presupuesto de API, medido:
# cada símbolo cuesta ~33 requests a Binance (6 de velas de 5m y 27 de
# sub-precios de 1m). Con 25 símbolos el cliente llega al freno del 70% del
# límite a mitad de camino, `_get` levanta el cortacircuitos y TODOS los
# símbolos que faltaban devuelven cero velas. Medido el 2026-10-24: 14 de
# 25 completados, once con "sólo 0 velas de 5m" en el mismo segundo.
#
# Doce entran con holgura: el ciclo completo tardaba 81 s contra los 270 s
# a los que avisa `ciclo_eventos.sh`.
#
# Los otros trece —NEARUSDT, HYPEUSDT, AAVEUSDT y el resto— NUNCA tuvieron
# mapa de eventos: el selector del terminal los ofrece igual y elegirlos
# muestra un gráfico vacío. Para cubrirlos hace falta otra cadencia, no
# agregarlos acá.
NUCLEO = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "ZECUSDT",
    "LTCUSDT", "LINKUSDT", "BCHUSDT", "ADAUSDT", "AVAXUSDT", "DOGEUSDT",
]


# POR QUÉ NO HAY UNA LISTA DE ROTACIÓN PARA LOS OTROS TRECE
# ---------------------------------------------------------
# Se probó: una segunda corrida con `--symbols` para NEARUSDT, HYPEUSDT,
# AAVEUSDT y el resto, cada 20 minutos, para que al menos existieran aunque
# con menos frescura que el núcleo.
#
# NO FUNCIONA, y el motivo es que comparten la cuota de API con el núcleo.
# Medido el 2026-10-24: mientras corría la tanda de rotación, el ciclo del
# núcleo de las 20:17 se salteó SEIS símbolos —LTC, LINK, BCH, ADA, AVAX y
# DOGE— por el freno de peso. La rotación no le saca tiempo al núcleo: le
# saca requests, y el cortacircuitos corta donde lo agarra.
#
# Un NEAR actualizado no vale romper los doce que funcionan.
#
# EL CAMINO REAL, si alguna vez se quiere: bajar el costo por símbolo. De
# los ~33 requests que cuesta cada uno, 27 son los sub-precios de 1m
# (`subprecios_1m`), que existen sólo para la textura fina del mapa. Sin
# ellos un símbolo cuesta 6 requests y los trece entrarían de sobra, con
# un mapa de grano más grueso. Eso es una decisión de producto —peor mapa
# para más símbolos— y no un ajuste de cadencia.


def simbolos_del_mapa() -> List[str]:
    """
    Los símbolos del mapa, en orden. `LIQ_EVENTOS_SYMBOLS` los pisa.

    Son una lista propia y no `liq_heatmap.SYMBOLS` ni
    `universo.WHITELIST`: la primera no entra en el presupuesto de API (ver
    NUCLEO) y la segunda es lo que opera el bot, que es justo el
    acoplamiento que este archivo existe para romper.
    """
    env = os.environ.get("LIQ_EVENTOS_SYMBOLS")
    if env:
        return [s.strip().upper() for s in env.split(",") if s.strip()]
    return list(NUCLEO)
