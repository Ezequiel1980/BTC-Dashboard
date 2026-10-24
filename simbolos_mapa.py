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
# NO son los 25 del selector, y el motivo es de presupuesto de API.
#
# EL "~33 REQUESTS POR SÍMBOLO" DE LA VERSIÓN ANTERIOR DE ESTE COMENTARIO
# ERA UNA CUENTA DE CABEZA, NO UNA MEDICIÓN, Y ESTABA MAL: contaba klines
# de 5m y sub-precios de 1m pero se olvidaba de `oi_hist` y `ls_ratio`, que
# `construir()` también pide para cada símbolo. Medido de verdad el
# 2026-10-24, con el contador de peso aislado antes y después: los DOCE
# juntos cuestan 169 requests y 1729 de peso — no 33 por símbolo, sino
# ~14 requests y ~144 de peso por símbolo en promedio.
#
# El freno del cliente arranca al 70% de 2400 = 1680 de peso por minuto.
# 1729 > 1680, y aun así los doce entran: el ciclo tarda 68 s, más de un
# minuto no, pero las requests se reparten en dos minutos del reloj porque
# `liq_pools_eventos.py` las pide con 4 hilos en paralelo y cada request
# tarda lo que tarda la red — no caen todas en el mismo segundo.
#
# POR QUÉ NO SE PUEDE DAR UN NÚMERO EXACTO DE CUÁNTOS MÁS ENTRAN. El
# presupuesto de 2400/min es de LA IP, compartido con cada cron de la VM:
# `muestreador_libro.py` corre cada minuto, `cache_velas.py` cada 5,
# `niveles_del_dia.py` cada 30, el bot, el collector. Probar agregar
# símbolos en una corrida aislada mide contra lo que esos otros procesos
# estén gastando EN ESE MOMENTO, que cambia. Se probó con 16 y con 18 —
# los dos fallaron, 8/16 y 4/18— pero las dos corridas arrancaron con peso
# residual de una prueba anterior en la misma sesión, así que el número
# exacto en que empieza a fallar no quedó determinado, sólo que está
# entre 12 y 16.
#
# Doce es lo que está PROBADO en condiciones reales, repetido en el cron
# de producción: 34-90 s por ciclo contra los 270 s a los que avisa
# `ciclo_eventos.sh`. Agregar símbolos priorizados de a dos o tres y
# mirar varios ciclos reales del cron es más confiable que una corrida
# aislada.
#
# Los otros trece —NEARUSDT, HYPEUSDT, AAVEUSDT y el resto— NUNCA tuvieron
# mapa de eventos: el selector del terminal los ofrece igual y elegirlos
# muestra un gráfico vacío (con un aviso que explica por qué y ofrece
# Cohortes como alternativa, que sí los cubre). Para sumar alguno al
# núcleo hace falta sacar otro o probar con cuidado si entra, no
# agregarlo sin más — ver el comentario de arriba.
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
