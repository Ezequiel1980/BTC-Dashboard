#!/usr/bin/env python3
"""
Convierte los pools del modelo por eventos al formato de segmentos que ya
dibuja el heatmap denso.

POR QUÉ REUSAR EL FORMATO EN VEZ DE HACER OTRO RENDERER
-------------------------------------------------------
El mapa actual dibuja bloques: `heatmapPrimitive.js` ya tiene recorte al
viewport, agregación por pixel, run-length y LUT de color, y es lo que hace
que 1.500 columnas × 200 filas se muevan fluido. Emitir los pools por eventos
en el MISMO formato —`[fila, col_inicio, col_fin, valor]`— hace que el modelo
nuevo se dibuje con bloques sin tocar una línea del renderer.

La alternativa era un primitive nuevo. Eso significaría reimplementar el
recorte y la agregación, y tener dos caminos de dibujo que se desincronizan
en el primer cambio de paleta.

LA DIFERENCIA QUE SÍ IMPORTA: EL SEGMENTO ES LA VIDA DEL POOL
-------------------------------------------------------------
En el mapa de cohortes un segmento es "este nivel pesa esto desde esta
columna", y el peso decae hacia la derecha. Acá un segmento es la VIDA de un
pool: nace en la columna de su vela y termina en la columna donde el precio lo
cruzó. Si nunca lo cruzó, llega al presente.

Por eso el bloque se ve como bloque: un pool que vivió seis horas ocupa 72
columnas de 5m con el mismo valor, en vez de un punto que se desvanece.

SEGMENTOS POR APALANCAMIENTO, NO SÓLO POR LADO
----------------------------------------------
La estructura es `segments[x10|x25|x50|x100][long|short]`, la misma que lee
`resolveLevels` en denseHeatmap.js. Emitirla así da gratis dos cosas que
Ezequiel pidió: los checkboxes por apalancamiento con su total, y el filtro
Longs/Shorts/Ambos. Agrupar sólo por lado habría obligado a reimplementar los
dos en el front.

CELDAS DE 0,1%, NO DE UN MONTO FIJO
-----------------------------------
El mapa de cohortes usa celdas de precio absoluto (125 USD en BTC). Eso hace
que la misma configuración se vea distinta en BTC y en DOGE, y que en BTC a
80.000 una celda sea 0,16% mientras en BTC a 20.000 sería 0,63%.

Acá la celda es 0,1% del precio, así que una celda significa lo mismo en todos
los símbolos y en cualquier nivel de precio: con BTC a 82.000 son ~82 USD.
Los apalancamientos que caen en la misma celda se SUMAN, que es lo que
convierte cuatro líneas finas en una pared.
"""

from __future__ import annotations

import argparse
from array import array
import json
import logging
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("eventos-render")

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ))

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))

MODEL_VERSION = "eventos-render-1"

# Ventana por timeframe, en horas. Son las que pidió Ezequiel: cada una
# muestra el tramo donde los pools de ese timeframe todavía dicen algo.
VENTANA_1H_H = int(os.environ.get("LIQ_EVENTOS_VENTANA_1H_H", "480"))
# 2026-11-22: 1h pasó de 120 h (5 días) a 480 h (20 días, igual que 4h). Es sólo lo que se DIBUJA: ver VENTANA_1H_BASE_H.
# 2026-11-30 (a pedido, varias veces): 5m pasó de 12 h a 72 h (3 días) y 15m de 36 h a 240 h (10 días), para ver el camino y los rastros.
# Igual que el 1h: es sólo lo que se DIBUJA; lo que se mide sigue saliendo de VENTANAS_H_BASE.
VENTANA_5M_H = int(os.environ.get("LIQ_EVENTOS_VENTANA_5M_H", "72"))
VENTANA_15M_H = int(os.environ.get("LIQ_EVENTOS_VENTANA_15M_H", "240"))
VENTANAS_H = {"5m": VENTANA_5M_H, "15m": VENTANA_15M_H, "1h": VENTANA_1H_H, "4h": 480,
              # 1D (2026-11-18): 28 días, el máximo que da el OI de Binance (el modelo guarda 28). Una columna por día.
              "1d": 672}

# Los timeframes que ya existían: la bitácora del imán (serie que se está midiendo) sigue anotando sólo estos.
TF_BITACORA = ("5m", "15m", "1h", "4h")

# Minutos por columna de cada timeframe.
PASO_MIN = {"5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}

# Alto de una celda de precio, como FRACCIÓN del precio y no un monto fijo:
# así una celda significa lo mismo en BTC que en DOGE.
#
# 0,03% — con BTC a 81.400, unos 25 USD por celda y 667 filas en la banda de
# ±10% (267 dentro del ±4% que se ve). Se llegó bajando dos veces: con 0,1%
# eran 81 filas y el mapa salía en bandas gruesas; con 0,05% las filas
# vecinas daban casi el mismo valor y una zona se leía como un bloque plano.
# La variación entre filas contiguas es la trama de Trading Different, y para
# que exista la celda tiene que ser más chica que la zona.
#
# UNO POR TIMEFRAME, Y NO UN NÚMERO SOLO
# --------------------------------------
# Las cuatro ventanas no son la misma imagen a distinta escala. En 5m se ven
# 12 horas y el mapa tiene 145 columnas: las filas finas se leen como trama.
# En 1h se ven 5 días y en 4h veinte, con 121 columnas: a 0,03% las filas
# salen más finas que el detalle que la ventana puede sostener y el mapa se
# ve como un rayado en vez de como bandas. Una zona a esa distancia es una
# zona, no 40 niveles distinguibles.
#
# Los valores van creciendo con la ventana, que es lo que hace Trading
# Different: cuanto más lejos se mira, más grueso el grano.
#
# `liq_pools_eventos.py` agrupa los pools con el paso MÁS FINO de esta tabla.
# Tiene que ser el más fino: agrupar más fino que una celda no agrega un
# píxel, pero más grueso borra variación que el timeframe corto sí dibuja.
CELDA_PCT_POR_TF = {
    "5m": float(os.environ.get("LIQ_EVENTOS_CELDA_5M", "0.0003")),
    "15m": float(os.environ.get("LIQ_EVENTOS_CELDA_15M", "0.0005")),
    "1h": float(os.environ.get("LIQ_EVENTOS_CELDA_1H", "0.0008")),
    "4h": float(os.environ.get("LIQ_EVENTOS_CELDA_4H", "0.0015")),
    "1d": float(os.environ.get("LIQ_EVENTOS_CELDA_1D", "0.0025")),
}

# El de 5m, para lo que todavía no distingue por timeframe.
CELDA_PCT = CELDA_PCT_POR_TF["5m"]

# Rango vertical de los DATOS, como fracción del precio.
#
# ±20% y no ±4%, aunque la vista muestre ±4% por defecto. Dos motivos:
#
# 1) La banda se ancla al precio del momento de generar y el archivo vive
#    hasta 5 minutos: con un rango justo, un movimiento rápido deja el mapa
#    entero fuera de lo visible. Pasó medido — el render corrió con BTC en
#    84.347, el precio se fue a 81.136 y la banda quedó casi toda arriba de
#    la pantalla, con cero celdas visibles.
#
# 2) 2026-10-25: Ezequiel pidió ver más lejos, comparando contra Trading
#    Different (que al alejar la vista muestra pools bastante más allá del
#    precio actual). Con ±10% el archivo cortaba la banda MUCHO antes de
#    donde el propio modelo calcula pools de verdad: el tier x10 reparte
#    apalancamiento entre 5x y 15x (ver TIERS en liq_pools_eventos.py), y
#    5x liquida a un 20% de distancia. El dato ya existía — `construir()`
#    no tiene este corte, es sólo `armar_timeframe()` el que lo aplicaba
#    antes de escribir el JSON. Subir a ±20% no agrega cómputo nuevo, deja
#    de tirar a la basura lo que ya se calculó.
#
# El costo de ensanchar son filas de más en el archivo (el doble, a celda
# igual), que el front recorta al viewport igual. El costo de no hacerlo es
# un mapa en blanco cuando el precio se mueve rápido, o alejar la vista y no
# encontrar nada.
RANGO_PCT = float(os.environ.get("LIQ_EVENTOS_RANGO_PCT", "0.20"))

# 2026-11-22: 1h y 4h se DIBUJAN hasta ±60% del precio (el resto sigue en ±20%).
# Medido sobre el modelo vivo de BTC: ~670M de shorts vivos entre +20% y +60%,
# más que los ~430M que hay entre +10% y +20%. Con el corte en ±20% el mapa
# escondía cerca de la mitad de la liquidez de arriba. Trading Different llega a +50%.
# Lo que se MIDE (acumulados, paredes, imán) sigue saliendo de la pasada de ±20%.
RANGO_PCT_ANCHO = float(os.environ.get("LIQ_EVENTOS_RANGO_PCT_ANCHO", "0.60"))
# 2026-11-30: 5m y 15m también hasta ±60% (más visión arriba y abajo).
RANGO_PCT_POR_TF = {"5m": RANGO_PCT_ANCHO, "15m": RANGO_PCT_ANCHO, "1h": RANGO_PCT_ANCHO, "4h": RANGO_PCT_ANCHO, "1d": RANGO_PCT}

# Columnas que se proyecta un pool vivo más allá del presente. Mismo valor
# que COLUMNAS_EXTENSION_EVENTOS en layoutDerecha.js.
COLUMNAS_EXTENSION = 3

# ── El rayado horizontal ─────────────────────────────────────────────────
#
# Un pool cae en UNA fila, la de su precio de liquidación. Con los
# escalones de apalancamiento los niveles se acercaron mucho, pero siguen
# siendo discretos: en 5m, con celdas de 0,03%, dos escalones vecinos caen
# en filas separadas por una o dos, y la de en medio recibe menos. La
# diferencia de valor es chica —un 10%— pero la paleta tiene seis escalones
# y un 10% alcanza para saltar uno: el mapa se lee "fila sí, fila no".
#
# Medido sobre BTC, celdas cuyo escalón de paleta es menor que el de sus
# DOS vecinas verticales: 9,7% en 5m, 11,9% en 15m, 8,1% en 1h, 3,3% en 4h.
# Medirlo sobre el valor crudo no lo encuentra —da 0,2% en 5m— porque el
# hundimiento no está en el valor, está en el corte de color.
#
# El pool se reparte entonces en tres filas con pesos 25/50/25. No es
# suavizado cosmético: el nivel de liquidación de una posición real no es
# un número exacto —depende del margen de mantenimiento del tier de
# notional, de si la posición tiene margen agregado, del fee de cierre— y
# un bucket de ancho es una incertidumbre honesta. Lo que el kernel dice es
# "este pool está acá, más o menos una celda".
#
# Baja el rayado a 1,5% en 5m, 1,9% en 15m, 1,6% en 1h y 0,3% en 4h.
#
# Con una lista de un solo peso [1.0] se apaga.
KERNEL_FILAS = [0.25, 0.50, 0.25]

# ── La escala de color, en magnitud absoluta ──────────────────────────────
#
# EL PROBLEMA
# -----------
# La paleta del front corta por PERCENTIL de lo visible: la celda más grande
# del viewport sale roja siempre. Eso hace que el color conteste "cuál de
# estos pools es el más grande de los que estoy mirando", que es útil para
# explorar y es exactamente lo que uno NO quiere al comparar.
#
# Con los percentiles del viewport, el 6% de las celdas visibles es amarilla
# y el 3% roja POR CONSTRUCCIÓN, en cualquier zoom, en cualquier símbolo y
# en cualquier momento. Un mapa tranquilo y uno en pánico se ven igual, y al
# hacer zoom sobre una zona azul aparece un rojo que no estaba.
#
# LO QUE SE PUBLICA
# -----------------
# La curva de percentiles del valor de celda sobre 30 días del símbolo, por
# timeframe. El front busca el valor de una celda en esa curva y obtiene su
# percentil ABSOLUTO —"esta celda es más grande que el 92% de lo que hubo en
# este símbolo en un mes"— y con eso indexa la paleta.
#
# Se publica la curva y no los cortes porque el servidor no tiene por qué
# saber dónde están los escalones de la paleta ni dónde puso el usuario el
# control de umbral. La curva es el dato; los cortes son una decisión de
# dibujo.
#
# POR QUÉ POR TIMEFRAME
# ---------------------
# El valor de una celda es la suma de los pools que caen en su bucket de
# precio, y el bucket va de 0,03% en 5m a 0,15% en 4h. Una celda de 4h
# contiene cinco veces más precio que una de 5m, así que vale más por
# construcción. Una sola curva para los cuatro pintaría 4h de rojo y 5m de
# azul.
ESCALA_DIAS = int(os.environ.get("LIQ_EVENTOS_ESCALA_DIAS", "30"))

# El paso con el que se muestrea la ventana de 30 días para la curva.
#
# 1 hora: 720 columnas para 30 días. Estuvo en 4 horas, que parecía
# suficiente —la curva es una distribución, no un dibujo— y estaba MAL por
# un motivo que no tiene que ver con la resolución:
#
# UNA COLUMNA DE 4 h BORRA LOS POOLS QUE VIVEN MENOS DE 4 h. El acumulado
# por diferencias marca el nacimiento en `c0` y la muerte en `c1`, y un
# pool que nació y murió dentro de la misma columna tiene c0 == c1; con la
# regla de "la vela que mata al pool no lo pinta" queda c1 < c0 y el pool
# se saltea entero.
#
# Medido el 2026-10-22: la mediana del valor de celda de la curva quedaba
# 7,8 veces por debajo de la del mapa en BTC, 10,2 en SOL y 79,6 en ZEC. El
# factor sigue a la vida media de los pools —25 h en BTC, 11 h en ZEC—
# porque cuanto más corto viven, más se los come la columna. Con la curva
# hundida, casi todo lo visible caía arriba de p98 y el mapa salía rojo:
# 62,7% de las celdas de ZEC en 1h.
#
# A 1 hora el sesgo queda acotado a los pools de menos de una hora, y la
# regla de la vela ya no se aplica acá (ver más abajo).
ESCALA_PASO_MIN = int(os.environ.get("LIQ_EVENTOS_ESCALA_PASO_MIN", "60"))

# Cada cuánto se recalcula la curva, en horas.
#
# NO en cada corrida. Una escala de 30 días que cambia cada 5 minutos no es
# una escala: los colores titilarían de una corrida a la siguiente y se
# perdería justo la estabilidad que el cambio busca. Se cachea en disco y se
# rehace una vez por día.
ESCALA_TTL_H = float(os.environ.get("LIQ_EVENTOS_ESCALA_TTL_H", "24"))

# Los percentiles que viajan. De 2,5 en 2,5 hasta p90 y más fino arriba: la
# paleta tiene sus escalones altos en p92 y p98, y ahí un error de un punto
# de percentil se ve.
ESCALA_QS = ([round(0.025 * i, 3) for i in range(1, 37)]
             + [0.92, 0.94, 0.96, 0.97, 0.98, 0.99, 0.995, 1.0])

# LA FORMA SALE DE 30 DIAS, EL NIVEL DE LA VENTANA QUE SE DIBUJA
# --------------------------------------------------------------
# La curva son dos cosas multiplicadas: una FORMA —cuanto mas grande es el
# percentil 98 que la mediana— y un NIVEL en USD que la ancla.
#
# La forma tiene que venir de lejos: de 30 dias y de la columna tipica, o
# el color depende del dia. El nivel NO: tiene que venir de la misma
# ventana que el mapa dibuja —36 h en 15m, 120 h en 1h— porque si no los
# cortes quedan corridos respecto de los datos que tienen al lado.
#
# Estuvo en "las ultimas 24 h" para todos los timeframes, y en ZEC 1h eso
# dejaba la curva 1,5 veces por debajo del mapa en los tres percentiles a
# la vez: un desvio de nivel puro, porque la liquidez habia bajado en el
# ultimo dia y el mapa seguia mostrando los cinco anteriores.
#
# Con el nivel tomado de la ventana del timeframe esa parte cierra por
# construccion, y lo que quede de diferencia es forma — que es
# informacion: un tramo con mas cola que lo habitual TIENE que verse mas
# caliente.
# La ventana de 1h que se DIBUJA se puede ampliar (LIQ_EVENTOS_VENTANA_1H_H), pero el
# NIVEL de la escala de color sigue tomándose de las 120 h de siempre: así los colores
# de lo que ya se veía no cambian al mostrar más historia hacia atrás.
VENTANA_1H_BASE_H = 120
# Ventanas de siempre, de las que sale todo lo que se MIDE (y el nivel de la escala de color).
VENTANAS_H_BASE = {"5m": 12, "15m": 36, "1h": VENTANA_1H_BASE_H, "4h": 480, "1d": 672}
VENTANAS_H_ESCALA = {**VENTANAS_H, **VENTANAS_H_BASE}

# LA CALIBRACIÓN MIDE LA MISMA REGIÓN QUE SE DIBUJA
# -------------------------------------------------
# Esta tabla es la de `RANGO_VISTA` en LiquidationChart.jsx: cuánto muestra
# el eje de precios en cada timeframe, como fracción del precio.
#
# Está acá porque la curva de percentiles tiene que calcularse sobre la
# misma franja que el usuario ve. Si se calibra con todo el rango de datos
# —±10%— y se dibuja ±5%, la calibración incluye filas lejanas al precio,
# que valen poco, y los cortes bajan: todo lo que se ve sale caliente.
#
# Medido en 1H con la calibración sobre ±10% del precio de hoy, amarillo +
# rojo sobre las celdas pintadas:
#
#     BTC 11,0% + 0,0%     SOL 25,1% + 8,5%
#     ETH 21,7% + 10,3%    ZEC 26,7% + 10,5%
#
# El mismo corte de percentil en los cuatro y resultados que no se pueden
# comparar. Lo que cambia entre símbolos es cuánta de su liquidez cae
# dentro de la banda visible, y eso es justo lo que la calibración tiene
# que absorber.
#
# Y la banda se centra en el precio DE CADA COLUMNA, no en el de hoy: hace
# tres semanas el precio estaba en otro lado, y las filas que un usuario
# habría estado mirando entonces son otras. Para eso el modelo guarda
# `precios_4h`.
RANGO_VISTA_POR_TF = {
    "5m": float(os.environ.get("LIQ_EVENTOS_VISTA_5M", "0.015")),
    "15m": float(os.environ.get("LIQ_EVENTOS_VISTA_15M", "0.03")),
    "1h": float(os.environ.get("LIQ_EVENTOS_VISTA_1H", "0.05")),
    "4h": float(os.environ.get("LIQ_EVENTOS_VISTA_4H", "0.05")),
    "1d": float(os.environ.get("LIQ_EVENTOS_VISTA_1D", "0.10")),
}

# Rango vertical de la GRILLA de calibración, como fracción del precio de
# hoy. Más ancho que RANGO_PCT porque las filas se miran alrededor del
# precio de cada columna, y en 30 días el precio se mueve: con ±10% las
# columnas viejas quedaban fuera de la grilla y no aportaban muestras.
ESCALA_RANGO_PCT = float(os.environ.get("LIQ_EVENTOS_ESCALA_RANGO", "0.35"))

# Si la banda de calibracion SIGUE al precio de cada columna o se queda
# fija en la de hoy.
#
# Fija es lo que corresponde y cuesta verlo: el grafico muestra siempre la
# banda alrededor del precio ACTUAL, tambien en las columnas viejas. Mover
# la banda con el precio de cada momento calibra sobre una region que el
# usuario no esta mirando, y la diferencia no es chica — medido, dejaba los
# cortes entre 1,4 y 2 veces por debajo de la distribucion que se dibuja en
# ETH, SOL y ZEC, mientras en BTC daba 1,01.
ESCALA_BANDA_MOVIL = os.environ.get("LIQ_EVENTOS_ESCALA_BANDA_MOVIL", "0") not in (
    "0", "false", "no")

# EL LIBRO DE POOLS NO ES ESTACIONARIO, Y POR ESO LA CURVA SE DESTENDENCIA
# ------------------------------------------------------------------------
# Un percentil crudo sobre 30 días parecía la definición obvia de "magnitud
# absoluta". Medido sobre BTC con el bucket de 1h, la mediana del valor de
# celda por columna a lo largo de la ventana:
#
#     hace 27 días  0,11M      hace 12 días  1,37M
#     hace 24 días  0,35M      hace  6 días  1,28M
#     hace 19 días  0,63M      hace  1,7 d   1,95M
#     hace 15 días  1,01M      hoy           2,43M
#
# Son 22 veces de punta a punta, y no es mercado: es que el libro se llena.
# El modelo agrega los incrementos de OI de cada vela y sólo saca pools
# cuando el precio los barre o cuando el OI cae, así que al principio de
# cualquier ventana hay menos pools vivos que al final. Los dos primeros
# días están directamente vacíos, porque los datos arrancan hace 28.
#
# Con la curva cruda, la mediana de lo que se ve hoy caía en el percentil
# 82 de los 30 días (p75 en 1h, p60 en 4h) y el mapa salía amarillo y rojo
# entero. Y saldría así mañana también, y pasado: el sesgo no se va, es
# parte de cómo acumula el modelo.
#
# Lo que SÍ es estable es la FORMA de la distribución. El cociente p90/p50
# por columna se mueve entre 2,5 y 4 en los mismos 30 días, contra 22 del
# nivel. Entonces la curva se calcula sobre valores divididos por la
# mediana de SU columna —la forma, limpia de la rampa— y los cortes que se
# publican son esa forma multiplicada por la mediana de HOY.
#
# El resultado sigue siendo un corte en USD, el mismo para todo el mapa y
# para cualquier zoom, que es lo que se pedía. Lo que ya no hace es llamar
# extremo a hoy porque hace tres semanas el libro estaba vacío.
#
# Con 0 se publica la curva cruda, para poder comparar.
ESCALA_DETREND = os.environ.get("LIQ_EVENTOS_ESCALA_DETREND", "1") not in (
    "0", "false", "no")


def _cargar(symbol: str) -> Optional[Dict]:
    ruta = DATA_DIR / f"liq_pools_eventos_{symbol}.json"
    if not ruta.exists():
        logger.warning(f"falta {ruta.name} — corré liq_pools_eventos.py primero")
        return None
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"{ruta.name}: {e}")
        return None


def _ts(s: str) -> int:
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
               .replace(tzinfo=timezone.utc).timestamp() * 1000)


# Los campos de una tupla de pool, por nombre, para no contar posiciones.
P_PRECIO, P_LADO, P_NIVEL, P_NOTIONAL, P_NACE, P_MUERE = range(6)


def _pools_con_vida(d: Dict) -> List[Tuple]:
    """
    Todos los pools con su ventana de vida: los vivos y los muertos.

    Los dos hacen falta para el render. Un pool que murió hace tres horas
    explica por qué el precio rebotó ahí, y dibujar sólo los vivos deja el
    mapa sin el historial que uno quiere leer.

    TUPLAS Y NO DICCIONARIOS
    ------------------------
    Son cientos de miles. Medido sobre BTC con 124.400 pools: armar la lista
    de dicts tardaba 0,65 s y la de tuplas 0,22 s, y el bucle que las
    consume también baja porque indexar una tupla es más barato que buscar
    una clave. Con el reparto por escalones de apalancamiento la lista se
    multiplica, así que el factor importa.
    """
    out: List[Tuple] = []

    for p in d.get("pools") or []:
        out.append((p["precio"], p["lado"], p["nivel"], p["notional_usd"],
                    p.get("nacido_en") or 0, None))

    for p in d.get("barridos") or []:
        muere = _ts(p["t"])
        out.append((p["precio"], p["lado"], p["nivel"], p["notional_usd"],
                    muere - (p.get("velas_vivo") or 0) * 300000, muere))

    return out


def _acumulados(acum: Dict[Tuple[int, str], float], prices: List[float],
                precio: float) -> Dict:
    """
    Notional por nivel y acumulado desde el precio, por lado.

    El acumulado es "cuánto se liquida si el precio llega hasta acá": para los
    shorts se suma de abajo hacia arriba desde el precio actual, y para los
    longs de arriba hacia abajo. Es la curva que convierte el perfil en algo
    que se lee como presión.

    Se usa la ÚLTIMA FOTO: el valor de cada celda en la última columna, no
    su máximo histórico ni la suma de columnas.

    Las tres dan números distintos y la elección importa. Sumar columnas
    contaría cien veces un pool que estuvo cien velas. El máximo contesta
    "cuánta liquidez LLEGÓ A HABER en la ventana", que incluye pools ya
    liquidados: en 4h daba 126,3M contra 67,4M de lo que seguía vivo.

    La pregunta que tiene que contestar el perfil —y la pared, que sale de
    acá— es "cuánto hay AHORA en este precio", porque es la que se usa para
    operar. Además el perfil del front usa la última foto, y con dos
    definiciones distintas la pared marcada podía no coincidir con la barra
    que se ve al lado.
    """
    por_fila = acum  # ya viene como {(fila, lado): notional} de la última foto

    out: Dict[str, List[Dict]] = {"long": [], "short": []}

    # Shorts: por encima del precio, acumulando hacia arriba.
    filas_arriba = sorted(
        [(f, v) for (f, lado), v in por_fila.items()
         if lado == "short" and prices[f] >= precio])
    acumulado = 0.0
    for f, v in filas_arriba:
        acumulado += v
        out["short"].append({"precio": prices[f], "notional": round(v, 2),
                             "acumulado": round(acumulado, 2)})

    # Longs: por debajo, acumulando hacia abajo.
    filas_abajo = sorted(
        [(f, v) for (f, lado), v in por_fila.items()
         if lado == "long" and prices[f] <= precio], reverse=True)
    acumulado = 0.0
    for f, v in filas_abajo:
        acumulado += v
        out["long"].append({"precio": prices[f], "notional": round(v, 2),
                            "acumulado": round(acumulado, 2)})

    return out


def _detectar_paredes(acumulados: Dict, precio: float,
                      por_nivel_celda: Dict, prices: List[float],
                      salto_min: float = 3.0,
                      ancho_max_pct: float = 0.005) -> Dict:
    """
    Las zonas donde el acumulado salta de golpe: las paredes.

    Una pared es un tramo de precio de a lo sumo `ancho_max_pct` donde el
    acumulado desde el precio se multiplica por `salto_min` o más. Eso es
    exactamente lo que un trader ve como muro: no el nivel más grande del
    mapa, sino el primer lugar donde la liquidez se amontona.

    Es la medida que explica la diferencia con Trading Different. En BTC, el
    acumulado de shorts pasa de 1,6M en 82.650 a 18,4M en 82.800 y 29,1M en
    83.000 — un salto de 18x en 350 USD. Por notional POR NIVEL esa zona es
    una banda del medio; por salto del acumulado es la primera pared.

    Devuelve las dos primeras de cada lado: la primera es la que importa y la
    segunda es a dónde va el precio si rompe la primera.
    """
    def buscar(curva: List[Dict], hacia_arriba: bool) -> List[Dict]:
        if len(curva) < 3:
            return []
        hallazgos = []
        i = 0
        while i < len(curva) - 1:
            base = curva[i]["acumulado"]
            if base <= 0:
                i += 1
                continue

            p0 = curva[i]["precio"]
            # Hasta dónde llega la ventana de ancho_max_pct.
            j = i + 1
            mejor = None
            while j < len(curva):
                if abs(curva[j]["precio"] - p0) / precio > ancho_max_pct:
                    break
                ratio = curva[j]["acumulado"] / base
                if ratio >= salto_min:
                    mejor = (j, ratio)
                    break
                j += 1

            if mejor:
                j, ratio = mejor
                # La pared es la ZONA de acumulación, no el punto donde se
                # cruzó el umbral. Encontrado el salto, se extiende mientras
                # siga dentro de la ventana de ancho_max_pct y el acumulado
                # siga creciendo: así "Pared ↑ 82.653–83.000" abarca el bloque
                # entero en vez de cortarlo en 82.735, donde el ratio llegó a
                # 3 por primera vez.
                k = j
                while k + 1 < len(curva):
                    if abs(curva[k + 1]["precio"] - p0) / precio > ancho_max_pct:
                        break
                    # Se extiende sólo si el tramo siguiente agrega algo: un
                    # nivel con notional despreciable no es parte de la pared.
                    if curva[k + 1]["notional"] < curva[j]["notional"] * 0.05:
                        break
                    k += 1
                j = k
                ratio = curva[j]["acumulado"] / base
                # Los apalancamientos que componen la pared.
                piso = min(p0, curva[j]["precio"])
                techo = max(p0, curva[j]["precio"])
                mix: Dict[str, float] = defaultdict(float)
                for (nivel, lado, f), v in por_nivel_celda.items():
                    if piso <= prices[f] <= techo:
                        mix[nivel] = max(mix[nivel], v)
                top = sorted(mix.items(), key=lambda kv: -kv[1])[:2]

                hallazgos.append({
                    "desde": round(piso, 8),
                    "hasta": round(techo, 8),
                    "notional": round(curva[j]["acumulado"], 2),
                    "salto": round(ratio, 2),
                    "ancho_pct": round(100 * (techo - piso) / precio, 3),
                    "niveles": [k for k, _ in top],
                    "etiqueta": (
                        f"Pared {'↑' if hacia_arriba else '↓'} "
                        f"{piso:,.0f}–{techo:,.0f} · "
                        f"{curva[j]['acumulado'] / 1e6:.1f}M · "
                        f"{'/'.join(k for k, _ in top)}"
                    ),
                })
                if len(hallazgos) >= 2:
                    break
                i = j + 1
                continue
            i += 1
        return hallazgos

    return {
        "arriba": buscar(acumulados.get("short") or [], True),
        "abajo": buscar(acumulados.get("long") or [], False),
        "umbrales": {"salto_min": salto_min,
                     "ancho_max_pct": ancho_max_pct * 100},
    }


def _curva_valores(pools: List[Tuple], precio: float, celda_pct: float,
                   inicio: int, fin: int, paso_ms: int,
                   precios: Optional[List[List]] = None,
                   vista_pct: float = 1.0,
                   horas_nivel: float = 24.0) -> List[float]:
    """
    Los percentiles de ESCALA_QS del valor de celda en la ventana dada.

    Es el mismo acumulado por diferencias que usa `construir` —un pool suma
    su notional desde la columna en que nace hasta la que lo mata— pero sin
    emitir segmentos: sólo interesa la distribución de los valores.

    Cada valor cuenta una vez POR COLUMNA que ocupa. Una pared que estuvo
    cien columnas tiene que contar cien veces contra una celda que duró
    una, o el percentil diría que las paredes son comunes.

    Con ESCALA_DETREND —el default— cada valor se divide por la mediana de
    su columna antes de sacar el percentil, y el resultado se multiplica por
    la mediana de la ventana que dibuja el timeframe. Ver el comentario de
    ESCALA_DETREND para por qué.

    `precios` es el recorrido del precio —[[t_ms, cierre], ...]— y
    `vista_pct` la banda que muestra el timeframe. Con los dos, cada
    columna aporta sólo las filas que habrían estado en pantalla en ese
    momento. Ver RANGO_VISTA_POR_TF.
    """
    por_col, medianas = _grilla_calibracion(
        pools, precio, celda_pct, inicio, fin, paso_ms, precios, vista_pct)
    return _curva_desde_grilla(por_col, medianas, horas_nivel)


def _grilla_calibracion(pools: List[Tuple], precio: float, celda_pct: float,
                        inicio: int, fin: int, paso_ms: int,
                        precios: Optional[List[List]] = None,
                        vista_pct: float = 1.0,
                        ) -> Tuple[List[List[float]], List[float]]:
    """
    Los valores de celda visibles de cada columna, y la mediana de cada una.

    Está separado de la curva para que el diagnóstico de la calibración
    —`diagnostico_curva`— mida sobre EXACTAMENTE la misma grilla que se
    usa para calibrar. Cuando los dos armaban la grilla por su cuenta no
    había forma de saber si una diferencia con el mapa dibujado venía del
    método o de que se estaba mirando otra cosa.
    """
    alto_celda = precio * celda_pct
    piso = precio * (1 - ESCALA_RANGO_PCT)
    techo = precio * (1 + ESCALA_RANGO_PCT)
    n_rows = max(int((techo - piso) / alto_celda) + 1, 2)
    n_cols = max(int((fin - inicio) // paso_ms) + 1, 1)

    # La banda de filas visible en cada columna, del recorrido del precio.
    # Sin recorrido se usa el precio de hoy en todas, que es lo que hacía
    # la versión anterior.
    def fila_de(p: float) -> int:
        return min(max(int((p - piso) / alto_celda), 0), n_rows - 1)

    banda = [(0, n_rows - 1)] * n_cols
    if vista_pct < 1.0 and not ESCALA_BANDA_MOVIL:
        # La banda de HOY, en todas las columnas: es la que el grafico
        # dibuja siempre.
        banda = [(fila_de(precio * (1 - vista_pct)),
                  fila_de(precio * (1 + vista_pct)))] * n_cols
    elif precios and vista_pct < 1.0:
        serie = sorted(precios)
        j = 0
        for c in range(n_cols):
            t = inicio + c * paso_ms
            while j + 1 < len(serie) and serie[j + 1][0] <= t:
                j += 1
            pc = serie[j][1] if serie else precio
            banda[c] = (fila_de(pc * (1 - vista_pct)),
                        fila_de(pc * (1 + vista_pct)))

    # LA CALIBRACION TIENE QUE MEDIR LO QUE SE COLOREA
    # ------------------------------------------------
    # El mapa no colorea el valor de un tier: colorea el MAXIMO entre
    # tiers, despues de sumar los dos lados dentro de cada tier. Es lo que
    # hace `eventosPrimitive.js` —convierte el valor de cada tier a
    # percentil y se queda con el mayor— y como el percentil es monotono,
    # equivale a tomar el percentil del maximo.
    #
    # La version anterior juntaba un valor por cada (tier, lado, fila) y
    # sacaba la mediana de todos juntos. Medido en ZEC: la banda visible
    # tiene 127 filas y la calibracion contaba 757 valores por columna —
    # seis por fila, uno por combinacion— casi todos chicos. La mediana de
    # las partes queda muy por debajo de la mediana de su maximo, y por eso
    # la curva daba 32 veces mas baja que el mapa y todo salia rojo.
    #
    # El lado NO va en la clave: dos pools del mismo tier en la misma fila,
    # uno long y otro short, se suman, que es lo que hace `expandirEventos`.
    difs: Dict[Tuple[str, int], List[Tuple[int, float]]] = defaultdict(list)
    for p in pools:
        pr = p[P_PRECIO]
        if pr < piso or pr > techo:
            continue
        f = fila_de(pr)
        muerto_en = p[P_MUERE]
        muere = muerto_en if muerto_en else fin
        if muere < inicio or p[P_NACE] > fin:
            continue
        c0 = max(0, int((max(p[P_NACE], inicio) - inicio) // paso_ms))
        c1 = min(n_cols - 1, int((muere - inicio) // paso_ms))
        # NO se aplica el `c1 -= 1` de `construir`.
        #
        # Esa regla existe para el DIBUJO: la columna donde el precio cruzo
        # el nivel no se pinta, porque pintarla dejaria una celda encima de
        # la vela que la explica. Aca no se dibuja nada, se mide una
        # distribucion, y restarla borra entero a todo pool que vivio menos
        # que una columna. Con columnas de 4 h eso hundia la curva 80 veces
        # en ZEC, cuya vida media de pool es de 11 h.
        if c1 < c0:
            continue

        # El mismo kernel que el dibujo. Cualquier cosa que cambie el valor
        # de una celda tiene que estar en los dos lados o la curva calibra
        # sobre una distribucion que no existe.
        medio_k = len(KERNEL_FILAS) // 2
        for k, peso in enumerate(KERNEL_FILAS):
            fk = f + k - medio_k
            if fk < 0 or fk >= n_rows:
                continue
            n = p[P_NOTIONAL] * peso
            difs[(p[P_NIVEL], fk)].append((c0, n))
            difs[(p[P_NIVEL], fk)].append((c1 + 1, -n))

    # El maximo entre tiers, por (fila, columna). Se guarda solo la franja
    # de filas que alguna banda llega a usar: con +-35% de rango y una
    # banda de +-5%, reservar la grilla entera serian megabytes de ceros.
    f_lo = min(b[0] for b in banda)
    f_hi = max(b[1] for b in banda)
    alto_franja = f_hi - f_lo + 1
    grid = array("d", bytes(8 * alto_franja * n_cols))

    for (_, f), eventos in difs.items():
        if f < f_lo or f > f_hi:
            continue
        base = (f - f_lo) * n_cols
        eventos.sort()
        valor = 0.0
        c_ini = eventos[0][0]
        i = 0
        while i < len(eventos):
            c = eventos[i][0]
            if valor > 0 and c > c_ini:
                for cc in range(c_ini, min(c, n_cols)):
                    if valor > grid[base + cc]:
                        grid[base + cc] = valor
            while i < len(eventos) and eventos[i][0] == c:
                valor += eventos[i][1]
                i += 1
            c_ini = c
        if valor > 0 and c_ini < n_cols:
            for cc in range(c_ini, n_cols):
                if valor > grid[base + cc]:
                    grid[base + cc] = valor

    por_col: List[List[float]] = [[] for _ in range(n_cols)]
    for cc in range(n_cols):
        lo, hi = banda[cc]
        for f in range(max(lo, f_lo), min(hi, f_hi) + 1):
            v = grid[(f - f_lo) * n_cols + cc]
            if v > 0:
                por_col[cc].append(v)

    medianas = []
    for v in por_col:
        if not v:
            medianas.append(0.0)
            continue
        v.sort()
        medianas.append(v[len(v) // 2])

    return por_col, medianas


def _curva_desde_grilla(por_col: List[List[float]], medianas: List[float],
                        horas_nivel: float) -> List[float]:
    """Los percentiles de ESCALA_QS a partir de la grilla de calibración."""
    # El nivel de hoy: la mediana de las medianas de las últimas columnas.
    # De las últimas y no de la última sola porque una columna es una foto y
    # puede caer en un momento raro.
    cols_hoy = max(1, int(horas_nivel * 60 / ESCALA_PASO_MIN))
    ultimas = [m for m in medianas[-cols_hoy:] if m > 0]
    if not ultimas:
        return []
    ultimas.sort()
    hoy = ultimas[len(ultimas) // 2]

    # EL PERCENTIL DE UNA PANTALLA TIPICA
    # -----------------------------------
    # Esta cuenta se hizo mal dos veces, en las dos direcciones, y las dos
    # fallas tienen la misma forma: la poblacion que se mide no es la que
    # se colorea.
    #
    # (1) LOS 30 DIAS EN UNA BOLSA. El percentil 98 de todo el mes responde
    #     "cuanto vale el 2% mas grande del mes", y ese 2% vive en los dias
    #     volatiles: en un dia normal NADA lo alcanza. Medido sobre cuatro
    #     simbolos en 15m y 1h: rojo 0% en los ocho casos.
    #
    # (2) LA COLUMNA TIPICA. Sacar el percentil DENTRO de cada columna y
    #     promediar entre columnas arregla el nivel pero borra la variacion
    #     ENTRE columnas — y esa variacion es exactamente lo que hace que
    #     una pared se vea. El sintoma: la curva daba casi la misma cola en
    #     los cuatro timeframes (p99,5 / p50 entre 3,0 y 3,4) mientras los
    #     mapas dibujados tenian colas de 2,5 a 5,3. En BTC 15m eso dejaba
    #     el 12,5% de las celdas por encima del p99,5 —rojo -- y en 1h, 0%.
    #     Trading Different, mirando el mismo BTC 15m en el mismo momento,
    #     mostraba 2,5% de rojo contra nuestro 26,7% de la pantalla.
    #
    # (3) LA VENTANA DE PANTALLA. Se probo sacar el percentil sobre una
    #     ventana de `cols_hoy` columnas seguidas —el ancho que dibuja el
    #     timeframe— destendenciando por la mediana de la ventana, para que
    #     la cola incluyera la variacion entre columnas. Es mas fiel: la
    #     ventana de hoy en BTC 15m dio cola 5,78 contra 5,51 del mapa
    #     dibujado, o sea que mide la poblacion correcta.
    #
    #     Y ASI Y TODO DA UN MAPA PEOR, que es el dato que importa:
    #
    #                       5m      15m     1h      4h
    #         por columna   3,8%   11,9%   0,0%    3,1%   <- rojo
    #         por ventana  18,3%   13,0%   0,0%    0,0%
    #
    #     Medir la poblacion exacta no acota cuanto rojo sale, porque lo
    #     que manda es cuanto varia la cola de un dia a otro: entre las 673
    #     ventanas del mes el cociente p99,5/p50 va de 2 a 6. Ser mas fiel
    #     ensancha esa variacion en vez de absorberla.
    #
    # Queda la columna tipica, que es la que menos se mueve. `cols_hoy`
    # sigue definiendo el NIVEL (de que momento se toma la referencia) y no
    # la forma.
    por_columna: List[List[float]] = []
    for c, v in enumerate(por_col):
        m = medianas[c]
        if not v or (ESCALA_DETREND and m <= 0):
            continue
        ratios = sorted(x / m for x in v) if ESCALA_DETREND else sorted(v)
        por_columna.append(ratios)

    if not por_columna:
        return []

    escala = hoy if ESCALA_DETREND else 1.0
    salida: List[float] = []
    for q in ESCALA_QS:
        porQ = []
        for ratios in por_columna:
            n = len(ratios)
            porQ.append(ratios[min(int(q * n), n - 1)])
        porQ.sort()
        salida.append(round(porQ[len(porQ) // 2] * escala, 2))

    # La curva tiene que ser monotona: es un mapa valor -> percentil y la
    # busqueda binaria del front lo asume. Tomar la mediana columna por
    # columna no lo garantiza por si solo, asi que se fuerza.
    for i in range(1, len(salida)):
        if salida[i] < salida[i - 1]:
            salida[i] = salida[i - 1]
    return salida


def diagnostico_curva(pools: List[Tuple], precio: float, tf: str,
                      precios: Optional[List[List]] = None) -> Dict:
    """
    Dónde cae la ventana de HOY entre las 30 días de ventanas.

    Separa las dos explicaciones posibles de "se ve demasiado rojo", que
    piden arreglos opuestos:

      - hoy tiene de verdad más cola que lo habitual  -> la curva está bien
      - la curva mide una distribución que no es la que se dibuja -> no

    Sin este número las dos se ven igual desde afuera, y ya se eligió mal
    una vez: con BTC 15m en 30% de rojo se concluyó "pared real" cuando
    Trading Different, mirando el mismo símbolo en el mismo minuto, tenía
    2,5%.
    """
    celda_pct = CELDA_PCT_POR_TF[tf]
    paso_ms = ESCALA_PASO_MIN * 60 * 1000
    fin = int(time.time() * 1000) // paso_ms * paso_ms
    inicio = fin - ESCALA_DIAS * 24 * 3600 * 1000

    por_col, medianas = _grilla_calibracion(
        pools, precio, celda_pct, inicio, fin, paso_ms, precios,
        RANGO_VISTA_POR_TF.get(tf, 0.05))

    cols = max(1, min(int(VENTANAS_H_ESCALA.get(tf, 24) * 60 / ESCALA_PASO_MIN),
                      len(por_col)))
    ratios = []
    for ini in range(0, max(1, len(por_col) - cols + 1)):
        juntos: List[float] = []
        for c in range(ini, min(ini + cols, len(por_col))):
            juntos.extend(por_col[c])
        if len(juntos) < 20:
            continue
        juntos.sort()
        m = juntos[len(juntos) // 2]
        if m <= 0:
            continue
        ratios.append((juntos[min(int(0.995 * len(juntos)), len(juntos) - 1)] / m,
                       juntos[min(int(0.97 * len(juntos)), len(juntos) - 1)] / m))
    if not ratios:
        return {}

    hoy = ratios[-1]
    p995 = sorted(r[0] for r in ratios)
    p97 = sorted(r[1] for r in ratios)
    def pos(v, xs):
        return sum(1 for x in xs if x <= v) / len(xs)
    return {
        "tf": tf, "ventanas": len(ratios), "cols_por_ventana": cols,
        "hoy_p995_sobre_p50": round(hoy[0], 2),
        "mediana_p995_sobre_p50": round(p995[len(p995) // 2], 2),
        "hoy_esta_en_el_percentil": round(pos(hoy[0], p995), 3),
        "hoy_p97_sobre_p50": round(hoy[1], 2),
        "mediana_p97_sobre_p50": round(p97[len(p97) // 2], 2),
    }


def escala_absoluta(symbol: str, d: Dict, pools: List[Tuple]) -> Dict:
    """
    La curva de percentiles por timeframe, cacheada en disco.

    Se rehace cuando el caché no existe, es de otra versión del modelo o
    tiene más de ESCALA_TTL_H horas. Ver el comentario de ESCALA_TTL_H para
    por qué no se recalcula en cada corrida.
    """
    ruta = DATA_DIR / f"liq_eventos_escala_{symbol}.json"
    # `con_precios` entra en la firma: una curva calculada sin el recorrido
    # del precio mide otra región que una calculada con él, y el caché dura
    # 24 h. Sin esto, la primera corrida después de agregar `precios_4h`
    # dejaba cacheada la curva vieja por un día.
    firma = {
        # El metodo con el que se calcula la curva. Va en la firma porque
        # cambiarlo cambia la curva sin cambiar ninguna constante, y el
        # cache dura 24 h: sin esto, el dia de un cambio de metodo el mapa
        # se sigue coloreando con la curva vieja y la medicion no muestra
        # nada. Subirlo a mano al cambiar el calculo.
        "metodo": "columna-tipica-v2",
        "con_precios": bool(d.get("precios_4h")),
        "qs": ESCALA_QS,
        "dias": ESCALA_DIAS,
        "paso_min": ESCALA_PASO_MIN,
        "celdas": CELDA_PCT_POR_TF,
        "detrend": ESCALA_DETREND,
        "horas_nivel": VENTANAS_H_ESCALA,
        "vista": RANGO_VISTA_POR_TF,
        "banda_movil": ESCALA_BANDA_MOVIL,
        "rango": ESCALA_RANGO_PCT,
    }
    try:
        cache = json.loads(ruta.read_text(encoding="utf-8"))
        edad_h = (time.time() - cache.get("_t", 0)) / 3600
        if edad_h < ESCALA_TTL_H and cache.get("_firma") == firma:
            return cache
    except Exception:  # noqa: BLE001
        pass

    precio = d.get("precio") or 0
    if not precio or not pools:
        return {}

    paso_ms = ESCALA_PASO_MIN * 60 * 1000
    fin = int(time.time() * 1000) // paso_ms * paso_ms
    inicio = fin - ESCALA_DIAS * 24 * 3600 * 1000

    precios = d.get("precios_4h") or None
    curvas = {}
    for tf, celda_pct in CELDA_PCT_POR_TF.items():
        v = _curva_valores(pools, precio, celda_pct, inicio, fin, paso_ms,
                           precios=precios,
                           vista_pct=RANGO_VISTA_POR_TF.get(tf, 0.05),
                           horas_nivel=VENTANAS_H_ESCALA.get(tf, 24))
        if v:
            curvas[tf] = v

    salida = {"_t": time.time(), "_firma": firma, "qs": ESCALA_QS,
              "precio": precio, "curvas": curvas}
    try:
        tmp = ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(salida, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, ruta)
        os.chmod(ruta, 0o644)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo guardar {ruta.name}: {e}")
    return salida


def construir(symbol: str, timeframe: str,
              d: Optional[Dict] = None,
              pools: Optional[List[Tuple]] = None,
              ventana_h: Optional[int] = None,
              rango_pct: Optional[float] = None) -> Optional[Dict]:
    """
    El mapa de un timeframe: precios, tiempos y segmentos por lado.

    Los segmentos salen en el formato `[fila, col_inicio, col_fin, valor]`,
    el mismo que lee `denseHeatmap.js`. Un pool produce UN segmento que va de
    su columna de nacimiento a la de su muerte — y los pools que caen en la
    misma fila y se solapan en el tiempo se suman columna por columna, que es
    lo que forma la pared.

    `d` y `pools` se pueden pasar ya cargados. Son los mismos para los cuatro
    timeframes del símbolo, y cargarlos acá significaba parsear 20 MB de JSON
    y rearmar 124.000 pools cuatro veces: medido, 0,85 s de los 1,0 s que
    tardaba cada timeframe. Se dejan opcionales para que llamar
    `construir(symbol, tf)` suelto —desde un test o la consola— siga
    funcionando.
    """
    if d is None:
        d = _cargar(symbol)
    if not d:
        return None

    precio = d.get("precio")
    if not precio:
        return None

    ratio_largos = d.get("ratio_largos")

    paso_ms = PASO_MIN[timeframe] * 60 * 1000
    ventana_ms = (ventana_h or VENTANAS_H[timeframe]) * 3600 * 1000

    ahora = datetime.now(timezone.utc)
    # Las columnas se alinean al paso del timeframe para que coincidan con las
    # velas del gráfico: si no, cada bloque queda medio corrido.
    fin = int(ahora.timestamp() * 1000) // paso_ms * paso_ms
    inicio = fin - ventana_ms
    n_cols = int(ventana_ms // paso_ms) + 1

    # Filas de precio: celdas del alto que le toca a este timeframe.
    celda_pct = CELDA_PCT_POR_TF.get(timeframe, CELDA_PCT)
    alto_celda = precio * celda_pct
    rango = rango_pct if rango_pct is not None else RANGO_PCT_POR_TF.get(timeframe, RANGO_PCT)
    piso = precio * (1 - rango)
    techo = precio * (1 + rango)
    n_rows = max(int((techo - piso) / alto_celda) + 1, 2)
    prices = [round(piso + i * alto_celda, 8) for i in range(n_rows)]

    def fila_de(p: float) -> Optional[int]:
        if p < piso or p > techo:
            return None
        return min(int((p - piso) / alto_celda), n_rows - 1)

    def col_de(t: int) -> int:
        return int((t - inicio) // paso_ms)

    # Acumulador por (lado, fila, columna). Un dict y no una matriz densa:
    # con 480 columnas × 80 filas × 2 lados la matriz son 76.800 celdas y la
    # mayoría quedan en cero.
    # Clave (nivel, lado, fila, columna). El nivel entra en la clave para que
    # los segmentos salgan separados por apalancamiento: así el front filtra
    # con el código que ya tiene.
    # Diferencias por (nivel, lado, fila): en vez de sumar el notional en
    # cada columna que el pool vive, se anota +n donde nace y -n donde
    # muere, y después se recorre una sola vez acumulando.
    #
    # El bucle por columna era O(pools × columnas). Con el agrupado por
    # bucket son hasta 20.000 pools por 480 columnas: 9,6 millones de
    # incrementos por timeframe, y hay cuatro timeframes por símbolo y doce
    # símbolos en un cron de cinco minutos. Así es O(pools + columnas) y de
    # paso salen los segmentos sin un paso intermedio.
    difs: Dict[Tuple[str, str, int], List[Tuple[int, float]]] = defaultdict(list)
    dentro = 0
    fuera_rango = 0
    fuera_ventana = 0
    # Totales por apalancamiento, para los checkboxes.
    por_nivel: Dict[str, float] = defaultdict(float)
    # Metadata por celda para el tooltip: de qué pool viene y si vive.
    meta: Dict[Tuple[int, str], Dict] = {}

    if pools is None:
        pools = _pools_con_vida(d)

    for p in pools:
        f = fila_de(p[P_PRECIO])
        if f is None:
            fuera_rango += 1
            continue

        nace = p[P_NACE]
        muerto_en = p[P_MUERE]
        # Un pool vivo llega al presente más la extensión; uno muerto termina
        # donde murió.
        muere = muerto_en if muerto_en else fin + COLUMNAS_EXTENSION * paso_ms

        if muere < inicio or nace > fin + COLUMNAS_EXTENSION * paso_ms:
            fuera_ventana += 1
            continue

        c0 = max(0, col_de(max(nace, inicio)))
        c1 = min(n_cols - 1 + COLUMNAS_EXTENSION, col_de(muere))

        # La vela que mata al pool NO lo pinta.
        #
        # `col_de(muere)` es la columna donde el precio cruzó el nivel, así
        # que el nivel está dentro de su [low, high] por definición. Pintarlo
        # ahí dibuja una celda justo encima de la vela que la explica, que es
        # lo que se ve como "las velas se mezclan con los pools".
        #
        # Es la causa principal: medido sobre BTC, 111 celdas en 5m, 181 en
        # 15m y 708 en 1h caían dentro del rango de su vela, y casi todas
        # eran la columna de la muerte. Se nota más cuanto más gruesa la
        # vela —en 1h el rango de la columna es la unión de doce velas de
        # 5m— y por eso 1h tenía seis veces más que 5m.
        #
        # El pool existió durante esa vela, hasta que el precio llegó. Pero
        # la unidad de dibujo es la vela entera: no hay forma de pintar
        # "los primeros dos tercios de la columna", y de las dos opciones
        # —pintarla entera o no pintarla— la que no miente es la segunda.
        if muerto_en:
            c1 -= 1

        if c1 < c0:
            continue

        nivel = p[P_NIVEL]
        notional = p[P_NOTIONAL]
        lado = p[P_LADO]
        # El pool se reparte en las filas vecinas. Ver KERNEL_FILAS.
        medio = len(KERNEL_FILAS) // 2
        for k, peso in enumerate(KERNEL_FILAS):
            fk = f + k - medio
            if fk < 0 or fk >= n_rows:
                continue
            n = notional * peso
            clave = (nivel, lado, fk)
            difs[clave].append((c0, n))
            difs[clave].append((c1 + 1, -n))
        por_nivel[nivel] += notional
        dentro += 1

        # El tooltip muestra el pool MÁS GRANDE de la celda: con cuatro
        # apalancamientos y cientos de velas, listar todos sería ilegible, y
        # el mayor es el que explica por qué la celda está encendida.
        clave = (f, p[P_LADO])
        previo = meta.get(clave)
        if not previo or notional > previo["notional"]:
            meta[clave] = {
                "notional": round(notional, 2),
                "nivel": nivel,
                "nacio": datetime.fromtimestamp(nace / 1000, tz=timezone.utc)
                         .strftime("%Y-%m-%dT%H:%M:%SZ"),
                "liquidado_at": (
                    datetime.fromtimestamp(muerto_en / 1000, tz=timezone.utc)
                    .strftime("%Y-%m-%dT%H:%M:%SZ") if muerto_en else None),
                "vivo": muerto_en is None,
            }

    if not difs:
        logger.warning(f"{symbol} {timeframe}: sin pools en la ventana "
                       f"({fuera_rango} fuera de rango, "
                       f"{fuera_ventana} fuera de ventana)")
        return None

    # De diferencias a segmentos: se recorre cada fila en orden de columna
    # acumulando, y se emite un segmento cada vez que el valor cambia. Un
    # pool de seis horas sigue siendo un segmento y no 72, pero ahora si en
    # el medio nace otro en la misma fila, el tramo se parte y el segundo
    # vale más: eso es lo que hace que la zona cambie de color con el
    # tiempo en vez de quedar de un color fijo desde que nació.
    col_max = n_cols - 1 + COLUMNAS_EXTENSION
    segments: Dict[str, Dict[str, List[List]]] = {}
    # La última foto: lo que vale cada fila en la última columna. Es la base
    # del perfil y de las paredes.
    ultima_foto: Dict[Tuple[int, str], float] = defaultdict(float)
    # La misma foto pero abierta por apalancamiento, para decir de qué tier
    # está hecha una pared.
    ultima_por_tier: Dict[Tuple[str, str, int], float] = {}
    totales_lado_nivel: Dict[str, Dict[str, float]] = {}

    for (nivel, lado, f), eventos in difs.items():
        eventos.sort()
        destino = segments.setdefault(nivel, {"long": [], "short": []})[lado]
        # La última foto se anota al EMITIR el segmento que cubre la última
        # columna, no al terminar el recorrido.
        #
        # Al terminar, el valor acumulado es cero por construcción: cada
        # pool aporta un +n donde nace y un -n donde muere, así que las
        # diferencias siempre cierran en cero. La versión anterior anotaba
        # la foto en esa rama final y por eso salía vacía: el panel mostraba
        # 0.0 BTC en todos los apalancamientos con el mapa lleno al lado.
        def emitir(c0: int, c1: int, v: float) -> None:
            if v <= 0 or c0 > col_max:
                return
            c1 = min(c1, col_max)
            destino.append([f, c0, c1, round(v, 2)])
            if c0 <= col_max <= c1:
                ultima_foto[(f, lado)] += v
                ultima_por_tier[(nivel, lado, f)] = v
                # Lo mismo por apalancamiento y lado, que es lo que consume
                # el panel "Liquidez por lado": arriba del precio son shorts
                # y abajo son longs.
                lt = totales_lado_nivel.setdefault(
                    nivel, {"long": 0.0, "short": 0.0})
                lt[lado] += v

        valor = 0.0
        c_ini = eventos[0][0]
        i = 0
        while i < len(eventos):
            c = eventos[i][0]
            if valor > 0 and c > c_ini:
                emitir(c_ini, c - 1, valor)
            # Todas las diferencias de esta misma columna se aplican juntas:
            # si un pool muere y otro nace en la misma vela, el valor salta
            # una vez y no dos.
            while i < len(eventos) and eventos[i][0] == c:
                valor += eventos[i][1]
                i += 1
            c_ini = c
        if valor > 0:
            emitir(c_ini, col_max, valor)

    times = [
        datetime.fromtimestamp((inicio + i * paso_ms) / 1000, tz=timezone.utc)
        .strftime("%Y-%m-%dT%H:%M:%SZ")
        for i in range(n_cols)
    ]

    valores = [x[3] for nivel in segments for lado in segments[nivel]
               for x in segments[nivel][lado]]
    valores.sort()

    def pct(q: float) -> float:
        if not valores:
            return 0.0
        return valores[min(int(len(valores) * q), len(valores) - 1)]

    acumulados = _acumulados(ultima_foto, prices, precio)
    paredes = _detectar_paredes(acumulados, precio,
                                por_nivel_celda=ultima_por_tier,
                                prices=prices)

    return {
        "timeframe": timeframe,
        "times": times,
        "prices": prices,
        # El front lo necesita para el decay: en este modelo no hay, así que
        # va en 0 y `buildDecayLUT` devuelve pesos de 1.
        "half_life_days": 0,
        # Todo es medido: no hay tramo estimado desde volumen, así que la
        # frontera está en la columna 0 y la línea no se dibuja.
        "oi_from_col": 0,
        "totales_por_nivel": {k: round(v, 2) for k, v in
                              sorted(por_nivel.items())},
        "meta": {f"{f}|{lado}": m for (f, lado), m in meta.items()},
        "acumulados": acumulados,
        # La última foto por apalancamiento y lado, en USD. El front la usa
        # para que los paneles laterales hablen del mismo modelo que el mapa.
        "totales_lado_nivel": {
            k: {"long": round(v["long"], 2), "short": round(v["short"], 2)}
            for k, v in sorted(totales_lado_nivel.items())
        },
        "paredes": paredes,
        "bucket": round(alto_celda, 8),
        "bucket_pct": celda_pct * 100,
        "price": precio,
        # longAccount/shortAccount de Binance (ver liq_pools_eventos.py): el
        # front lo convierte a fracción de longs con ratio/(1+ratio). Es el
        # mismo dato que usa la tarjeta "Longs" de BTC, pero por este
        # pipeline llega a los doce símbolos del núcleo, no sólo a BTC.
        "ratio_largos": ratio_largos,
        "rango_pct": rango * 100,
        "segments": segments,
        "pools_en_ventana": dentro,
        # Los percentiles viajan calculados para que el front tenga un punto
        # de partida sin recorrer todo. Igual los recalcula sobre lo visible
        # al hacer zoom: un pool enorme y lejano no tiene que apagar a los
        # cercanos, y eso sólo se puede decidir mirando el viewport.
        "percentiles": {
            "p50": round(pct(0.50), 2),
            "p75": round(pct(0.75), 2),
            "p90": round(pct(0.90), 2),
            "p97": round(pct(0.97), 2),
            "max": round(valores[-1], 2) if valores else 0,
        },
        # Sin decay: el valor es notional en USD, no una intensidad relativa.
        # El front normaliza por percentil del viewport.
        "decay": False,
        "unidad": "usd",
    }


# Dónde se anota la lectura del imán en cada ciclo. Una línea por símbolo y
# por corrida, que es lo que después permite preguntarle al histórico si el
# imán anticipaba algo.
BITACORA_IMAN = DATA_DIR / "iman_bitacora.jsonl"

# Distancia de referencia del modelo de gravedad, igual que en collector.py:
# un pool al 2% pesa la cuarta parte de uno pegado al precio.
IMAN_D0 = float(os.environ.get("LIQ_IMAN_D0", "0.02"))


def iman(acumulados: Dict, precio: float, d0: float = IMAN_D0) -> Dict:
    """
    Hacia dónde tira la liquidez cercana, ponderando volumen Y cercanía.

    Misma fórmula de gravedad que `collector.magnet_score` —peso ∝
    1/(1+d/d0)²— pero sobre los acumulados del modelo por eventos, que
    existen para los doce símbolos. La de collector.py es sólo de BTC y
    sale de otro modelo; se replica en vez de importarse porque los dos
    pipelines no comparten proceso ni dependencias.

    score > 0: tira hacia arriba (hay más shorts para barrer cerca).
    """
    pull_up = pull_down = 0.0
    for lado, niveles in (acumulados or {}).items():
        for n in niveles:
            p = n.get("precio")
            v = n.get("notional") or 0.0
            if not p or v <= 0:
                continue
            d = abs(p - precio) / precio
            w = v / (1 + d / d0) ** 2
            if p > precio:
                pull_up += w
            else:
                pull_down += w

    total = pull_up + pull_down
    return {
        "score": round((pull_up - pull_down) / total, 4) if total > 0 else 0.0,
        "pull_up": round(pull_up, 2),
        "pull_down": round(pull_down, 2),
    }


# ── Variantes del imán registradas HACIA ADELANTE (2026-11-22, paso 2 del plan del imán) ─────────────────────────────────────────
#
# Se anotan junto al score de siempre, SIN tocarlo, para tener la única fuente "as-of" limpia con los 12 símbolos y la definición
# exacta: reconstruir el pasado desde la salida del modelo tiene anticipación (notional final y muertes cuantizadas; ver
# investigacion/iman_sesgo_snapshots.py). Se evalúan una sola vez, el 2027-03-23 (plan en memoria: iman-relevancia-estudio).
#
#   a5      gravedad (d0=2%) sobre TODOS los pools vivos hasta ±5%
#   b5      la misma gravedad sólo sobre ZONAS RELEVANTES de ±5% (ventana de 0,5%, >= 35% de la mayor zona), por su borde cercano
#   naive   (shorts − longs) / total sin ponderar, ±5%
#   bnear   +1/-1: lado de la zona relevante más cercana (arriba/abajo);  dnear: lo mismo con cualquier zona >= 1% de la mayor
#   ref     liquidez de la mayor zona de ±5%;  bnear_dist / bnear_notional: dónde está y cuánto pesa la relevante más cercana
#
# Debe coincidir con `predictores_en` de investigacion/iman_relevancia.py (lo verifica tests/test_iman_relevancia_registro.py).
ZONA_BANDA = 0.05
ZONA_BIN = 0.0004
ZONA_ANCHO = 0.005
ZONA_FRAC_RELEVANTE = 0.35
ZONA_FRAC_CUALQUIERA = 0.01


def _zonas_de_un_lado(h: List[float], ventana: int, maximo: int = 40) -> List[Tuple[float, int]]:
    """Zonas de un lado de mayor a menor, sin pisarse. h = liquidez por bin desde el precio hacia afuera. [(liquidez, bin del borde cercano)]."""
    h = list(h)
    out: List[Tuple[float, int]] = []
    for _ in range(maximo):
        mejor, i_mejor = 0.0, -1
        for i in range(len(h)):
            w = sum(h[i:i + ventana])
            if w > mejor:
                mejor, i_mejor = w, i
        if i_mejor < 0:
            break
        borde = next(i for i in range(i_mejor, min(len(h), i_mejor + ventana)) if h[i] > 0)
        out.append((mejor, borde))
        for i in range(i_mejor, min(len(h), i_mejor + ventana)):
            h[i] = 0.0
    return out


def variantes_iman(pools: List[Tuple], precio: float, d0: float = IMAN_D0) -> Dict:
    """a5 / b5 / naive / bnear / dnear (ver el bloque de arriba) sobre los pools VIVOS (`muere` None) de `_pools_con_vida`."""
    cortos: List[Tuple[float, float]] = []      # (distancia relativa, notional)
    largos: List[Tuple[float, float]] = []
    for p in pools:
        if p[P_MUERE] is not None:
            continue
        px, lado, nt = p[P_PRECIO], p[P_LADO], p[P_NOTIONAL]
        if not nt or not precio:
            continue
        d = abs(px - precio) / precio
        if d > ZONA_BANDA:
            continue
        if lado == "short" and px > precio:
            cortos.append((d, nt))
        elif lado == "long" and px < precio:
            largos.append((d, nt))
    vacio = {"a5": None, "b5": None, "naive": None, "bnear": None, "dnear": None, "ref": 0.0, "bnear_dist": None, "bnear_notional": None}
    if not cortos and not largos:
        return vacio
    up = sum(nt / (1 + d / d0) ** 2 for d, nt in cortos)
    dn = sum(nt / (1 + d / d0) ** 2 for d, nt in largos)
    sc, sl = sum(nt for _, nt in cortos), sum(nt for _, nt in largos)
    res = dict(vacio)
    res["a5"] = (up - dn) / (up + dn) if up + dn > 0 else None
    res["naive"] = (sc - sl) / (sc + sl) if sc + sl > 0 else None

    nb = int(ZONA_BANDA / ZONA_BIN) + 1
    ventana = max(1, int(round(ZONA_ANCHO / ZONA_BIN)))
    zonas: List[Tuple[float, float, bool]] = []         # (liquidez, distancia del borde, es_short)
    for es_short, lista in ((True, cortos), (False, largos)):
        h = [0.0] * nb
        for d, nt in lista:
            h[min(int(d // ZONA_BIN), nb - 1)] += nt
        for liq, borde in _zonas_de_un_lado(h, ventana):
            zonas.append((liq, borde * ZONA_BIN + ZONA_BIN / 2, es_short))
    if not zonas:
        return res
    ref = max(z[0] for z in zonas)
    rel = [z for z in zonas if z[0] >= ZONA_FRAC_RELEVANTE * ref]
    cua = [z for z in zonas if z[0] >= ZONA_FRAC_CUALQUIERA * ref]

    def _grav(lista):
        u = sum(z[0] / (1 + z[1] / d0) ** 2 for z in lista if z[2])
        v = sum(z[0] / (1 + z[1] / d0) ** 2 for z in lista if not z[2])
        return (u - v) / (u + v) if u + v > 0 else None

    cerca = min(rel, key=lambda z: z[1])
    res["b5"] = _grav(rel)
    res["bnear"] = 1 if cerca[2] else -1
    res["dnear"] = 1 if min(cua, key=lambda z: z[1])[2] else -1
    res["ref"] = round(ref, 2)
    res["bnear_dist"] = round(cerca[1] * 100, 3)
    res["bnear_notional"] = round(cerca[0], 2)
    for k in ("a5", "b5", "naive"):
        if res[k] is not None:
            res[k] = round(res[k], 4)
    return res


def _anotar_iman(symbol: str, precio: float, tfs: Dict, pools: Optional[List[Tuple]] = None) -> None:
    """
    Deja la lectura del imán en la bitácora, con el precio del momento.

    POR QUÉ SE GUARDA EN VEZ DE CALCULARSE CUANDO HAGA FALTA
    --------------------------------------------------------
    El imán se viene calculando cada cinco minutos para el panel y se tira.
    Sin registro no hay forma de preguntar si anticipaba algo: el modelo
    reconstruye el pasado de los pools, pero reconstruir la lectura de hace
    un mes exigiría correrlo una vez por cada momento. Anotar la línea cuesta
    microsegundos y es lo único que convierte esto en una serie medible.

    Falla en silencio a propósito: que no se pueda anotar la bitácora no es
    motivo para perder el render, que es lo que la página necesita.
    """
    if not precio:
        return
    try:
        fila = {
            "symbol": symbol,
            "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "precio": precio,
            "model_version": MODEL_VERSION,
            # v2 = el score incluye los pools lejanos en 1h/4h; v3 = v2 + `ext` (variantes de relevancia, sólo registro: no tocan el score).
            "iman_v": 3 if pools is not None else 2,
        }
        alcance = {}
        for tf, m in tfs.items():
            if tf not in TF_BITACORA:
                continue
            # Versión 2 (2026-11-22): el imán de 1h y 4h incluye los pools hasta ±60% del precio
            # (`acumulados_ancho`). Las filas anteriores no tienen `iman_v` = versión 1, ±20%.
            fila[tf] = iman(m.get("acumulados_ancho") or m.get("acumulados") or {}, precio)
            # El alcance de lo MEDIDO: el del archivo sólo si el imán usó las acumulaciones anchas; si no, el de siempre.
            alcance[tf] = RANGO_PCT * 100 if (tf in ("5m", "15m") and not m.get("acumulados_ancho")) else m.get("rango_pct")
        fila["iman_rango_pct"] = alcance
        if pools is not None:
            try:
                fila["ext"] = variantes_iman(pools, precio)
            except Exception as e:  # noqa: BLE001  el registro adicional nunca debe costar la fila ni el render
                fila["iman_v"] = 2
                logger.warning(f"{symbol}: no se pudieron anotar las variantes del imán: {e}")
        with BITACORA_IMAN.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(fila, ensure_ascii=False) + "\n")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"{symbol}: no se pudo anotar el imán: {e}")


def correr(symbol: str) -> Optional[Dict]:
    # Una sola carga para los cuatro timeframes: son los mismos pools.
    d = _cargar(symbol)
    if not d:
        return None
    pools = _pools_con_vida(d)

    try:
        escala = escala_absoluta(symbol, d, pools)
    except Exception as e:  # noqa: BLE001
        logger.error(f"{symbol} escala absoluta: {e!r}")
        escala = {}

    tfs = {}
    for tf in VENTANAS_H:
        try:
            m = construir(symbol, tf, d=d, pools=pools)
            vent_base = VENTANAS_H_BASE[tf]
            if m and (VENTANAS_H[tf] != vent_base or RANGO_PCT_POR_TF[tf] != RANGO_PCT):
                # Ventana y rango anchos SÓLO para dibujar: lo que se mide
                # (acumulados, paredes, totales por lado, imán de la bitácora)
                # sigue saliendo de la ventana y el rango de siempre, así la
                # serie no cambia ni un centavo al mostrar más hacia atrás
                # y más lejos del precio.
                base = construir(symbol, tf, d=d, pools=pools, ventana_h=vent_base, rango_pct=RANGO_PCT)
                if base:
                    # El imán SÍ incluye los pools lejanos (2026-11-22, a pedido): las
                    # acumulaciones anchas viajan aparte y alimentan el imán. El resto de lo
                    # medido sigue saliendo de la pasada de siempre.
                    # 5m y 15m (2026-11-30) se dibujan más anchos pero su imán sigue en ±20%: la serie no cambia.
                    if tf in ("1h", "4h"):
                        m["acumulados_ancho"] = m["acumulados"]
                    for k in ("acumulados", "paredes", "totales_lado_nivel"):
                        m[k] = base[k]
        except Exception as e:  # noqa: BLE001
            logger.error(f"{symbol} {tf}: {e!r}")
            m = None
        if m:
            curva = (escala.get("curvas") or {}).get(tf)
            if curva:
                # La curva de percentiles absolutos de ESTE timeframe, para
                # que el front pueda colorear por magnitud y no por posición
                # dentro del viewport. Ver ESCALA_DIAS.
                m["escala_abs"] = {"qs": escala["qs"], "v": curva,
                                   "dias": ESCALA_DIAS}
            tfs[tf] = m

    if not tfs:
        return None

    _anotar_iman(symbol, d.get("precio"), tfs, pools=pools)

    # `generado_at` es la fecha del MODELO (la que trae su archivo), no la del render: si el modelo
    # falla y este paso sigue corriendo cada 5 minutos sobre un archivo viejo, estampar la hora de
    # ahora lo hacía pasar por recién calculado. La del render va aparte, en `renderizado_at`.
    ahora_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    salida = {
        "symbol": symbol,
        "model_version": MODEL_VERSION,
        "modelo": "eventos",
        "generado_at": d.get("generado_at") or ahora_iso,
        "renderizado_at": ahora_iso,
        "precio": d.get("precio"),
        "ventanas_h": VENTANAS_H,
        "timeframes": tfs,
        "metricas": d.get("metricas"),
    }

    ruta = DATA_DIR / f"liq_eventos_mapa_{symbol}.json"
    try:
        tmp = ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(salida, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, ruta)
        os.chmod(ruta, 0o644)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo guardar {ruta.name}: {e}")

    def n_seg(m):
        return sum(len(v) for nivel in m["segments"]
                   for v in m["segments"][nivel].values())

    resumen = " · ".join(
        f"{tf}: {m['pools_en_ventana']} pools, {n_seg(m)} segmentos, "
        f"{len(m['paredes']['arriba'])}↑/{len(m['paredes']['abajo'])}↓ paredes"
        for tf, m in tfs.items()
    )
    logger.info(f"{symbol} -> {resumen}")
    return salida


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=None)
    args = ap.parse_args()

    if args.symbols:
        simbolos = [s.strip().upper() for s in args.symbols.split(",")]
    else:
        # Los del MAPA, no los que opera el bot: son dos listas distintas
        # y confundirlas dejó diez símbolos congelados el 2026-10-23. Ver
        # simbolos_mapa.py.
        from simbolos_mapa import simbolos_del_mapa
        simbolos = simbolos_del_mapa()

    t0 = time.time()
    hechos = [s for s in simbolos if correr(s)]

    # EL ÍNDICE SE FUSIONA, NO SE REEMPLAZA.
    #
    # El núcleo corre cada 5 minutos y los símbolos de rotación cada 20, en
    # corridas separadas con `--symbols`. Si cada corrida pisara el índice
    # entero, el de las 20:05 borraría del listado a los que renovó la de
    # las 20:00 y el índice diría que existen doce o trece según el minuto
    # en que se lo mire.
    ruta = DATA_DIR / "liq_eventos_mapa_index.json"
    previos = []
    try:
        if ruta.exists():
            previos = (json.loads(ruta.read_text(encoding="utf-8"))
                       .get("symbols") or [])
    except Exception:  # noqa: BLE001
        previos = []

    vivos = {s.get("symbol") for s in previos if isinstance(s, dict)}
    vivos.update(hechos)
    # Sólo los que de verdad tienen archivo: así un símbolo que se saca de
    # la lista desaparece del índice cuando su mapa se borra, en vez de
    # quedar anunciado para siempre.
    existentes = sorted(
        x for x in vivos
        if x and (DATA_DIR / f"liq_eventos_mapa_{x}.json").exists())

    indice = {
        "generado_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "model_version": MODEL_VERSION,
        "ventanas_h": VENTANAS_H,
        "symbols": [{"symbol": s} for s in existentes],
    }
    try:
        # Atómica (tmp + replace): el front lee este índice para el selector de símbolos y no debe verlo a medias.
        tmp = ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(indice, ensure_ascii=False, indent=1), encoding="utf-8")
        os.chmod(tmp, 0o644)
        os.replace(tmp, ruta)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"índice: {e}")

    logger.info(f"{len(hechos)}/{len(simbolos)} símbolos en {time.time() - t0:.0f}s")
    return 0 if hechos else 1


if __name__ == "__main__":
    sys.exit(main())
