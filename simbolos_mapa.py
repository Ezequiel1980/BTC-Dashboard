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
# 2026-10-24: Ezequiel eligió esta lista a mano —no es "los primeros doce
# que entraron", es la que le importa de verdad— y reemplazó al núcleo
# viejo (BTC, ETH, SOL, BNB, XRP, ZEC, LTC, LINK, BCH, ADA, AVAX, DOGE).
# Mismo tamaño, doce, así que el presupuesto de API no cambia de golpe:
# lo que cambiaba antes de costo por símbolo era la cantidad de requests
# que pide `construir()` (klines 5m + sub-precios 1m + oi_hist + ls_ratio),
# no qué tan líquido es el símbolo. Pero NEARUSDT, HYPEUSDT, AAVEUSDT,
# ARBUSDT, XAUTUSDT y RUNEUSDT nunca corrieron en este modelo —estaban en
# los trece sin mapa de eventos— así que hay que confirmarlo contra el
# cron real, no asumirlo por el conteo.
#
# `liq_heatmap.py` (Cohortes) se achicó a la MISMA lista de doce: el
# selector del terminal sale de ahí, y si seguía ofreciendo 25 el aviso de
# "esto no tiene mapa por Eventos" iba a reaparecer para seis de éstos.
#
# EL COSTO MEDIDO (ver commit aaa72df): 169 requests y 1729 de peso para
# los doce del núcleo viejo, ~14 requests y ~144 de peso por símbolo en
# promedio. El freno del cliente arranca al 70% de 2400 = 1680/min; aun
# así los doce entran porque el ciclo tarda más de un minuto y las
# requests se reparten en dos minutos del reloj (4 hilos en paralelo).
#
# VERIFICADO contra el cron real el 2026-10-24: 241s (modelo 209s + render
# 32s) contra el tope de 270s de `ciclo_eventos.sh` — prácticamente el mismo
# costo que el núcleo viejo (~210s de modelo, documentado ahí desde el
# 2026-10-17). Los seis símbolos nuevos no salen más caros.
#
# 2026-10-24 (segundo cambio, mismo día): Ezequiel se había olvidado ZEC en
# la elección de arriba. Sale LINKUSDT, entra ZECUSDT. ZEC YA estaba en el
# núcleo viejo —no es un símbolo nuevo para este modelo, a diferencia de los
# otros seis— así que no hace falta volver a medir el ciclo por esto.
#
# Lo que SÍ costaba de más —y lo que hacía parecer que este núcleo era un
# 3x más lento en una prueba aislada— era un bug viejo y sin relación con
# esta lista: el crontab tenía DOS entradas corriendo `liq_pools_eventos.py`
# en el mismo minuto, una envuelta en `ciclo_eventos.sh` (con `flock`) y
# otra suelta, sin flock, compitiendo por el mismo presupuesto de peso.
# Se sacó la suelta el 2026-10-24; si una corrida futura vuelve a tardar el
# triple de esto, revisar el crontab antes que el conteo de requests.
NUCLEO = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "NEARUSDT",
    "HYPEUSDT", "AAVEUSDT", "ARBUSDT", "XAUTUSDT", "ZECUSDT", "RUNEUSDT",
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
# EL CAMINO REAL, si alguna vez se quiere: bajar el costo por símbolo.
# `subprecios_1m` es la parte más cara —son 27 de los ~169/12≈14 requests
# promedio de cada símbolo— y existe sólo para la textura fina del mapa.
# Sin ella un símbolo cuesta mucho menos y entrarían más, con un mapa de
# grano más grueso. Es una decisión de producto —peor mapa para más
# símbolos— y no un ajuste de cadencia.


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
