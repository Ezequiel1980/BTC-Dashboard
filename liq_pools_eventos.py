#!/usr/bin/env python3
"""
Modelo de pools por EVENTOS: cada pool nace en una vela y muere cuando el
precio lo atraviesa.

EN QUÉ SE DIFERENCIA DEL MODELO ACTUAL
--------------------------------------
El modelo actual ("cohortes") reparte el interés abierto nuevo de cada vela
entre apalancamientos, calcula los niveles de liquidación y después aplica un
decay exponencial por tiempo: un pool de hace tres días pesa menos que uno de
hoy, sin importar qué hizo el precio en el medio.

Este modelo no usa decay. Un pool vale lo mismo el día cinco que el día uno,
y deja de valer de golpe cuando el precio lo toca. La diferencia es
conceptual: el decay dice "las posiciones viejas probablemente se cerraron",
y esto dice "las posiciones siguen ahí hasta que algo las saque".

Las dos son suposiciones. Cuál se parece más a la realidad es exactamente lo
que hay que medir, y para eso están los dos corriendo en paralelo.

CÓMO NACE UN POOL
-----------------
Por vela de 5m y por símbolo:

  0. El ΔOI de la vela se REPARTE entre las cinco velas de 1m que la
     componen, ponderado por el volumen de cada una. Cada sub-vela aporta su
     propio VWAP, así que una vela de 5m genera hasta cinco precios de
     entrada en vez de uno.

     Esto es lo que produce la textura del mapa. Concentrando todo el ΔOI en
     el VWAP de la vela de 5m, cada vela deja UNA fila por apalancamiento y
     el resultado son pocas bandas gruesas; repartiendo, deja hasta cinco, y
     el mapa pasa a tener la trama fina que se ve en Trading Different.

     No es sólo estético: dentro de una vela de 5m el precio puede recorrer
     varios décimos de porciento, y las posiciones que se abrieron en el
     extremo bajo no se liquidan al mismo nivel que las del extremo alto.
     El VWAP único las junta a todas en un nivel que no es el de ninguna.

  1. ΔOI > 0 → se abrieron posiciones. El notional nuevo es ΔOI × VWAP.
  2. Se reparte long/short con dos señales combinadas:
       - el delta taker de la vela (buy − sell), que dice quién fue agresor;
       - el long/short ratio medido de la cuenta, que dice cómo está parado
         el mercado.
  3. Para cada apalancamiento (10/25/50/100) con su peso, se calcula el
     precio de liquidación con el margen de mantenimiento.
  4. Nace un pool por (vela, apalancamiento, lado).

  ΔOI < 0 → se cerraron posiciones. Se reducen los pools vivos
  proporcionalmente a su tamaño, empezando por los más viejos.

CÓMO MUERE
----------
Cuando el high o el low de una vela posterior cruza su nivel. Se marca como
liquidado, se guarda el evento con la vela en que pasó, y deja de dibujarse
desde ahí.

Guardar el evento es lo que hace que este modelo sirva para el scorecard de
barridos: cada muerte es un barrido observado, con su precio, su tamaño y su
momento exacto.

SÓLO DATO MEDIDO
----------------
Se usa únicamente el tramo con interés abierto real de Binance (30 días de
retención). Nada de estimar aperturas desde el volumen: ese relleno existe en
el modelo de cohortes para que el mapa no quede corto, y acá se prefiere un
mapa más corto a un mapa inventado.
"""

from __future__ import annotations

import argparse
import bisect
import json
import logging
import os
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

from binance_cliente import Bloqueado, pedir
import modelo_cache as _cache

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("pools-eventos")

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
BINANCE_REST = "https://fapi.binance.com"

MODEL_VERSION = "eventos-1"

# Apalancamientos y su peso en el reparto del OI nuevo. Mismos valores que el
# mapa denso: el retail se concentra en apalancamiento alto.
LEVERAGES: Dict[int, float] = {10: 0.30, 25: 0.30, 50: 0.25, 100: 0.15}

# CADA TIER ES UN RANGO, NO UN NUMERO
# -----------------------------------
# Con cuatro apalancamientos exactos, un precio de entrada genera exactamente
# cuatro niveles de liquidacion: a -10%, -4%, -2% y -1%. Como todas las
# entradas de la ventana estan en una franja estrecha, los cuatro niveles de
# todas las velas se apilan en cuatro bandas y entre ellas no hay nada.
#
# Medido en BTC 5m el 2026-10-17: el mapa salia en bandas sueltas alrededor
# de 82.000, 81.050 y 80.700, con huecos a los costados del precio justo
# donde mas importa mirar.
#
# No es un artefacto del dibujo: es el modelo. Nadie abre con 10x exacto. El
# tier "x10" es una etiqueta para un grupo de gente que usa entre 5x y 15x,
# y cada uno de esos apalancamientos liquida en un precio distinto. Repartir
# el peso del tier en escalones dentro de su rango convierte las cuatro
# bandas en cuatro ZONAS continuas, que es lo que se ve en Trading Different.
#
# El tier sigue existiendo como etiqueta —los filtros, las tarjetas y el
# perfil siguen hablando de x10/x25/x50/x100— y el peso total de cada uno no
# cambia: se reparte uniforme entre sus escalones.
TIERS: Dict[int, Tuple[int, int]] = {
    10: (5, 15),
    25: (15, 35),
    50: (35, 75),
    100: (75, 125),
}

# Escalones por tier. Mas escalones es mas continuo y mas caro: el numero de
# pools del modelo crece lineal con esto. Seis llena los huecos sin que el
# archivo ni el render se vayan de escala; medido, ver PASOS_TIER en el
# changelog.
PASOS_TIER = int(os.environ.get("LIQ_EVENTOS_PASOS_TIER", "6"))


def _escalones(lo: float, hi: float, n: int) -> List[float]:
    """
    `n` apalancamientos repartidos en [lo, hi], en el CENTRO de n tramos
    iguales.

    En los centros y no en los extremos para que el borde entre tiers no se
    cuente dos veces: 15x es el final de x10 y el principio de x25, y con
    `linspace` clasico los dos tiers pondrian un escalon en 15x — una banda
    de doble peso justo en la frontera, que es el defecto que esto viene a
    arreglar.
    """
    if n <= 1:
        return [(lo + hi) / 2]
    paso = (hi - lo) / n
    return [lo + paso * (i + 0.5) for i in range(n)]


# El reparto ya resuelto, plano: [(tier, apalancamiento, peso)]. El peso de
# cada escalon es el del tier dividido por la cantidad de escalones, asi la
# suma por tier queda EXACTAMENTE igual que antes.
#
# Plano y no anidado por tier porque el bucle de nacimiento ya esta a cuatro
# niveles de indentacion: una lista de tuplas lo deja en uno.
SUB_LEVERAGES: List[Tuple[int, float, float]] = [
    (tier, lev, LEVERAGES[tier] / PASOS_TIER)
    for tier, (lo, hi) in TIERS.items()
    for lev in _escalones(lo, hi, PASOS_TIER)
]

# Margen de mantenimiento. El exacto depende del tier de notional; 0,4% es el
# tier 1 de BTCUSDT y la diferencia con los otros tiers mueve el nivel de
# liquidación menos que el ancho de una celda del mapa.
MMR = float(os.environ.get("LIQ_EVENTOS_MMR", "0.004"))

# Cuántas velas de 5m se piden. 1500 es el máximo de Binance por request y
# son 5,2 días; con paginación se cubre toda la ventana.
LIMITE_KLINES = 1500

# Ventana máxima de `openInterestHist`. Medido contra la API el 2026-10-16:
# con `period=5m`, un startTime de 29 días atrás responde 200 y uno de 30
# días devuelve 400 con código -1130 ("parameter 'startTime' is invalid").
#
# Se clampea a 28 y no a 29 porque el borde se mueve mientras el script corre:
# una corrida de los 12 símbolos tarda minutos, y el límite es relativo al
# momento de cada request. Un día de margen evita que los últimos símbolos
# fallen por haber empezado tarde.
#
# No es lo mismo que el límite de 30 días del heatmap de 4h: ahí la retención
# alcanza justo, y acá la granularidad de 5m la recorta.
DIAS_MAXIMOS = int(os.environ.get("LIQ_EVENTOS_DIAS_MAX", "28"))

# Cuánto peso tiene el delta taker contra el long/short ratio al repartir.
# 0,6 al taker porque es de la vela y el ratio es de la cuenta entera: el
# taker dice qué pasó en estos 5 minutos, el ratio cómo viene el mes.
PESO_TAKER = float(os.environ.get("LIQ_EVENTOS_PESO_TAKER", "0.6"))

# Pools por debajo de esta fracción del mayor se descartan al guardar. Sin
# esto el archivo lleva decenas de miles de pools de 20 USD que no cambian
# ninguna decisión.
MIN_FRACCION = float(os.environ.get("LIQ_EVENTOS_MIN_FRACCION", "0.002"))

# Cuántos pools agrupados se guardan. El render los convierte en el mapa;
# lo que se corte acá no se puede dibujar después.
#
# 250.000 y no 80.000. Con el reparto por escalones de apalancamiento BTC
# pasó a 123.820 grupos, y el tope de 80.000 cortaba el 35% — ordenando por
# notional, o sea cortando los más chicos, que son exactamente los que
# llenan los huecos entre las bandas. Cortar ahí deshacía el cambio que
# acababa de hacerse.
#
# El universo está acotado por construcción: buckets de 0,03% en un rango de
# ±10% × 4 tiers × 2 lados × las cohortes de la ventana, y las cohortes
# ahora se cuantizan por antigüedad (RESOLUCION_COHORTE). El tope es una red
# de seguridad, no el recorte que hace el trabajo.
MAX_POOLS = int(os.environ.get("LIQ_EVENTOS_MAX_POOLS", "250000"))

# Cuántos barridos agrupados se guardan, como red de seguridad. El recorte
# que hace el trabajo es el de la ventana, no éste.
MAX_BARRIDOS = int(os.environ.get("LIQ_EVENTOS_MAX_BARRIDOS", "200000"))

# Horas hacia atrás de barridos que se guardan: la ventana más larga que
# dibuja `liq_pools_eventos_render.py` (1D × 28 columnas = 672 h; antes se
# calculó con la de 4h, 480 h, y la última semana del 1D salía sin barridos)
# más un margen de un día por el desfase entre que se genera el modelo y se lee.
# 696 h son los 29 días que da openInterestHist: no hay barridos más viejos.
#
# Recortar por acá y no por tamaño. Un barrido que murió hace 25 días no
# entra en ninguna columna de ningún timeframe: guardarlo no dibuja nada.
# Ordenar por notional y cortar los más chicos, en cambio, saca pools que SÍ
# estaban en la foto, y justo los que forman el fondo de una zona.
BARRIDOS_VENTANA_H = int(os.environ.get("LIQ_EVENTOS_BARRIDOS_H", "696"))

# Una vela de 5m en milisegundos: el paso con el que el modelo observa.
VELA_MS = 300_000

# LA COHORTE SE GUARDA CON LA RESOLUCION QUE ALGUIEN PUEDA DIBUJAR
# ----------------------------------------------------------------
# Los pools vivos se agrupan por (bucket de precio, lado, tier, vela de
# nacimiento). La vela de nacimiento esta en la clave a proposito: sin ella
# todos los pools de un bucket se funden en uno con el `nacido_en` mas viejo
# y el nivel aparece con su notional final desde la primera columna, de un
# color fijo en toda la ventana.
#
# Pero guardarla siempre a 5m es mas precision de la que nadie puede usar.
# Cada timeframe tiene una ventana: 5m dibuja 12 h, 15m dibuja 36 h, 1h
# dibuja 120 h y 4h dibuja 480 h. Un pool que nacio hace 20 dias solo
# aparece en el mapa de 4h, cuyas columnas son de 240 minutos: su cohorte a
# 5m lleva 48 veces mas detalle del que el dibujo puede mostrar, y lo unico
# que hace ese detalle es multiplicar por 48 la cantidad de grupos.
#
# Entonces la cohorte se cuantiza al paso del timeframe MAS FINO cuya
# ventana todavia alcanza al pool. El error maximo es media columna de ese
# timeframe, que es invisible por construccion: mas fino que un pixel.
#
# (horas de antiguedad, minutos de resolucion), de mas fino a mas grueso.
RESOLUCION_COHORTE = [(12, 5), (36, 15), (120, 60), (None, 240)]


def resolucion_ms(edad_ms: int) -> int:
    """El paso de cuantizacion que le toca a un evento de esta antiguedad."""
    for horas, minutos in RESOLUCION_COHORTE:
        if horas is None or edad_ms <= horas * 3600_000:
            return minutos * 60_000
    return VELA_MS


def cuantizar(t_ms: int, ahora_ms: int) -> int:
    """Baja `t_ms` a la grilla que le corresponde por antiguedad."""
    paso = resolucion_ms(ahora_ms - t_ms)
    return t_ms // paso * paso

# Hilos en paralelo. Con el caché la descarga casi desaparece y lo que queda es CPU de Python puro, que los hilos no paralelizan (GIL):
# medido el 2026-11-16 sobre los 12 símbolos reales, 2 hilos tardan lo mismo que 4, 8 o 12 (92-98 s) y usan 0,85 GB contra 1,2 / 2,4 / 3,3 GB.
# Bajado de 4 a 2 (2026-11-16) tras pasar por la prueba de identidad byte a byte. Configurable con LIQ_EVENTOS_HILOS.
HILOS = int(os.environ.get("LIQ_EVENTOS_HILOS", "2"))

# Repartir el ΔOI entre las velas de 1m de cada vela de 5m. Es lo que da la
# textura fina del mapa; apagarlo vuelve al VWAP único por vela.
SUBPRECIOS_1M = os.environ.get("LIQ_EVENTOS_SUBPRECIOS", "1") not in (
    "0", "false", "no")


# ── Datos ──────────────────────────────────────────────────────────────────

# Códigos con los que Binance dice "pará": 429 avisa, 418 es la IP ya baneada,
# 451 es bloqueo por región.
HTTP_PARAR = (418, 429, 451)

# Fusible de ciclo: una vez que Binance bloqueó la IP, este script deja de
# pedir.
#
# Esta corrida son 12 símbolos por 4 timeframes, y con sub-precios de 1m cada
# símbolo pagina varias veces. Si la primera request vuelve 418, las que
# siguen también van a volver 418 — pero no gratis: el ban de Binance escala
# con la reincidencia, de 2 minutos hasta 3 días. Seguir el ciclo completo
# contra una IP marcada compra un castigo más largo a cambio de nada.
#
# Medido el 2026-10-16: la IP de la VM quedó con retry-after de 1169s
# mientras el peso usado era 5 sobre 2400. El ban no venía del tráfico de ese
# minuto: venía de haber insistido.
_bloqueado: List[str] = []


def _get(ruta: str, params: Dict, intentos: int = 3) -> Optional[Dict]:
    if _bloqueado:
        return None
    for i in range(intentos):
        try:
            return pedir(ruta, params, timeout=30,
                         proceso="liq_pools_eventos")
        except Bloqueado as e:
            logger.warning(f"{e}. Se corta el ciclo; el cron vuelve en "
                           f"5 minutos.")
            _bloqueado.append("1")
            return None
        except Exception as e:  # noqa: BLE001
            if i == intentos - 1:
                logger.warning(f"{ruta} {params.get('symbol','')}: {e}")
            else:
                time.sleep(1 + i)
    return None


_PASO_MS = {"1m": 60_000, "5m": 300_000}


def _klines_tramo(symbol: str, intervalo: str, inicio_ms: int, fin: int) -> Tuple[List[List], bool]:
    """
    Velas desde `inicio_ms` hasta `fin`, paginando hacia adelante. Devuelve (filas, completo): `completo` es False si una request
    FALLÓ a mitad (no si la API simplemente no tiene más), y en ese caso no hay que guardar el resultado en el caché.
    """
    out: List[List] = []
    cursor = inicio_ms
    completo = True

    while cursor < fin:
        lote = _get("/fapi/v1/klines", {
            "symbol": symbol, "interval": intervalo,
            "startTime": cursor, "limit": LIMITE_KLINES,
        })
        if not lote:
            completo = lote is not None
            break
        out.extend(lote)
        ultimo = int(lote[-1][0])
        if ultimo <= cursor:
            break
        cursor = ultimo + 1
        if len(lote) < LIMITE_KLINES:
            break
        time.sleep(0.2)
    return out, completo


def klines(symbol: str, intervalo: str, desde: datetime, usar_cache: bool = False) -> List[List]:
    """
    Velas de un intervalo desde una fecha, paginando hacia adelante.

    A diferencia de `/futures/data/*`, el endpoint de klines SÍ respeta
    `startTime` para posicionarse, así que acá la paginación hacia adelante
    funciona.

    Con `usar_cache` (sólo lo pide `construir`) se guarda en disco lo bajado y el ciclo siguiente pide sólo las últimas velas: las
    cerradas no cambian, y la última está en curso, por eso se vuelven a pedir `REVISION_KLINES_VELAS`. Ver modelo_cache.py.
    """
    desde_ms = int(desde.timestamp() * 1000)
    fin = int(datetime.now(timezone.utc).timestamp() * 1000)
    if not (usar_cache and _cache.ACTIVO):
        return _klines_tramo(symbol, intervalo, desde_ms, fin)[0]

    nombre = f"klines_{symbol}_{intervalo}"
    c = _cache.cargar(DATA_DIR, nombre)
    previo: List[List] = []
    completo_ms = fin
    if (c and c.get("cubre_desde_ms") is not None and c["cubre_desde_ms"] <= desde_ms
            and fin - int(c.get("completo_ms", 0)) <= _cache.REFRESCO_COMPLETO_H * 3600_000):
        previo = [r for r in c["filas"] if int(r[0]) >= desde_ms]
        completo_ms = int(c["completo_ms"])

    if previo:
        inicio = max(desde_ms, int(previo[-1][0]) - _cache.REVISION_KLINES_VELAS * _PASO_MS[intervalo])
        nuevas, completo = _klines_tramo(symbol, intervalo, inicio, fin)
        filas = [r for r in previo if int(r[0]) < inicio] + nuevas
    else:
        filas, completo = _klines_tramo(symbol, intervalo, desde_ms, fin)
        completo_ms = fin

    if completo and filas:
        _cache.guardar(DATA_DIR, nombre, {"cubre_desde_ms": desde_ms, "completo_ms": completo_ms, "filas": filas})
    return filas


def klines_5m(symbol: str, desde: datetime, usar_cache: bool = False) -> List[List]:
    return klines(symbol, "5m", desde, usar_cache)


def subprecios_1m(symbol: str, desde: datetime, usar_cache: bool = False) -> Dict[int, List[Tuple[float, float]]]:
    """
    Los sub-precios de cada vela de 5m: (precio, peso) por vela de 1m.

    Cada minuto aporta tres: mínimo, VWAP y máximo, con pesos 25/50/25. El
    peso total de la vela de 1m es su fracción del volumen de la de 5m. Si
    una de 1m no tuvo volumen, no aporta sub-precio: un nivel de liquidación
    necesita que alguien haya abierto posición ahí.

    Devuelve un dict indexado por el timestamp de apertura de la vela de 5m,
    que es como lo consulta el modelo.

    Son 40.320 velas por símbolo en 28 días contra 8.064 de 5m: cinco veces
    más datos y 27 requests por símbolo en vez de 6. Es el costo de la
    textura.
    """
    v1 = klines(symbol, "1m", desde, usar_cache)
    if not v1:
        return {}

    PASO = 5 * 60 * 1000
    por_vela: Dict[int, List[Tuple[float, float]]] = defaultdict(list)

    for v in v1:
        try:
            t = int(v[0])
            alto = float(v[2])
            bajo = float(v[3])
            volumen = float(v[5])
            quote = float(v[7])
        except (IndexError, TypeError, ValueError):
            continue
        if volumen <= 0:
            continue
        vwap = quote / volumen

        # Cada minuto aporta TRES precios de entrada, no uno.
        #
        # Con el VWAP solo, todo el volumen de ese minuto genera un único
        # nivel de liquidación por apalancamiento, y el mapa sale como
        # líneas sueltas: medido sobre BTC, 264 de 282 filas tenían un solo
        # valor en toda la ventana, o sea color fijo por pool y ninguna
        # acumulación visible en el tiempo.
        #
        # Pero en ese minuto la gente no entró toda al mismo precio: entró a
        # lo largo del recorrido de la vela. Repartir en mínimo, VWAP y
        # máximo deja niveles en filas CONTIGUAS —el rango de un minuto de
        # BTC ronda el 0,05%, que es justo el bucket del mapa— y hace que
        # varias velas aporten a la misma fila, que es lo que hace que una
        # zona pase de azul a amarillo a medida que acumula.
        #
        # Los pesos son 25/50/25: el grueso del volumen se opera cerca del
        # VWAP, y los extremos del rango los toca menos gente.
        por_vela[(t // PASO) * PASO].extend((
            (bajo, volumen * 0.25),
            (vwap, volumen * 0.50),
            (alto, volumen * 0.25),
        ))

    # De volúmenes absolutos a pesos que suman 1.
    salida: Dict[int, List[Tuple[float, float]]] = {}
    for t5, subs in por_vela.items():
        total = sum(v for _, v in subs)
        if total <= 0:
            continue
        salida[t5] = [(p, v / total) for p, v in subs]
    return salida


def _serie_hacia_atras(ruta: str, symbol: str, campo: str,
                       desde: datetime, por_pagina: int = 500, usar_cache: bool = False) -> Dict[int, float]:
    """
    Serie de los endpoints `/futures/data/*`, paginada HACIA ATRÁS.

    Estos endpoints ignoran `startTime` para posicionarse: devuelven las
    últimas `limit` muestras del rango, terminando en ahora. Verificado el
    2026-10-16 con `period=5m`:

        startTime=-28d, limit=500          -> 10-14 11:00 .. 10-16 04:35
        startTime=-28d, endTime=-20d, 500  -> 09-24 11:00 .. 09-26 04:35
        endTime=-20d, limit=500            -> 09-24 11:00 .. 09-26 04:35

    O sea: el que manda es `endTime`. Paginar hacia adelante incrementando
    `startTime` no avanza — devuelve siempre la misma ventana final, y la
    primera versión de esto se quedaba con 500 muestras (41,7 h) creyendo que
    cubría 28 días. Los pools nacían y morían dentro de ese tramo corto, lo
    que explicaba el "100% tocados antes de 24 h": no había pools más viejos
    que pudieran sobrevivir.

    Así que se camina hacia atrás: se pide la ventana que termina en `cursor`,
    se guarda, y `cursor` pasa a ser la muestra más vieja recibida.

    Con `usar_cache` (sólo `construir`): Binance REVISA las muestras recientes, así que lo guardado se usa sólo para lo más viejo
    que `REVISION_SERIE_H` horas; el tramo reciente se baja SIEMPRE de nuevo y pisa lo guardado.
    """
    ahora_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    piso = int(desde.timestamp() * 1000)
    if not (usar_cache and _cache.ACTIVO):
        return _bajar_serie(ruta, symbol, campo, piso, por_pagina, ahora_ms)[0]

    nombre = f"serie_{ruta.rsplit('/', 1)[-1]}_{symbol}"
    c = _cache.cargar(DATA_DIR, nombre)
    previo: Dict[int, float] = {}
    completo_ms = ahora_ms
    frontera = piso
    if (c and c.get("campo") == campo and c.get("cubre_desde_ms") is not None and c["cubre_desde_ms"] <= piso
            and ahora_ms - int(c.get("completo_ms", 0)) <= _cache.REFRESCO_COMPLETO_H * 3600_000):
        previo = {int(t): v for t, v in c["datos"] if int(t) >= piso}
        completo_ms = int(c["completo_ms"])
        if previo:
            frontera = max(piso, max(previo) - int(_cache.REVISION_SERIE_H * 3600_000))

    reciente, completo = _bajar_serie(ruta, symbol, campo, frontera, por_pagina, ahora_ms)
    if previo:
        # Completo: lo guardado vale sólo por debajo de la frontera (arriba mandan las muestras recién bajadas, que Binance pudo
        # revisar). Incompleto (una request falló): lo guardado vale hasta donde llegó lo nuevo, para no dejar un hueco.
        corte = frontera if completo else (min(reciente) if reciente else float("inf"))
        out = {t: v for t, v in previo.items() if t < corte}
        out.update(reciente)
    else:
        out, completo_ms = reciente, ahora_ms

    if completo and out:
        _cache.guardar(DATA_DIR, nombre, {"campo": campo, "cubre_desde_ms": piso, "completo_ms": completo_ms,
                                          "datos": sorted(out.items())})
    return out


def _bajar_serie(ruta: str, symbol: str, campo: str, piso: int, por_pagina: int,
                 cursor: int) -> Tuple[Dict[int, float], bool]:
    """Camina hacia atrás desde `cursor` hasta `piso`. Devuelve (muestras con t >= piso, completo); completo es False si una request falló."""
    out: Dict[int, float] = {}
    completo = True
    paginas = 0

    while cursor > piso and paginas < 40:
        lote = _get(ruta, {
            "symbol": symbol, "period": "5m",
            "endTime": cursor, "limit": por_pagina,
        })
        paginas += 1
        if not lote:
            completo = lote is not None
            break

        mas_viejo = cursor
        nuevos = 0
        for fila in lote:
            try:
                t = int(fila["timestamp"])
                v = float(fila[campo])
            except (KeyError, TypeError, ValueError):
                continue
            if t < piso:
                continue
            if t not in out:
                nuevos += 1
            out[t] = v
            mas_viejo = min(mas_viejo, t)

        # Sin muestras nuevas o sin retroceder: no hay más historia hacia
        # atrás y seguir pidiendo sería un lazo.
        if mas_viejo >= cursor or nuevos == 0:
            break
        cursor = mas_viejo - 1
        time.sleep(0.2)
    else:
        completo = completo and cursor <= piso

    return out, completo


def oi_hist(symbol: str, desde: datetime, usar_cache: bool = False) -> Dict[int, float]:
    """
    Interés abierto por vela de 5m, indexado por timestamp de apertura.

    El campo es `sumOpenInterest` —no `openInterest`, que pertenece a
    /fapi/v1/openInterest y da sólo el valor actual.
    """
    return _serie_hacia_atras("/futures/data/openInterestHist", symbol,
                              "sumOpenInterest", desde, usar_cache=usar_cache)


def ls_ratio(symbol: str, desde: datetime, usar_cache: bool = False) -> Dict[int, float]:
    """
    Long/short ratio de cuentas top, por vela de 5m.

    El de POSICIONES y no el de cuentas: lo que importa para los pools es
    cuánto notional está de cada lado, no cuántas cuentas.
    """
    return _serie_hacia_atras("/futures/data/topLongShortPositionRatio",
                              symbol, "longShortRatio", desde, usar_cache=usar_cache)


# ── El modelo ──────────────────────────────────────────────────────────────

def precio_liquidacion(entrada: float, lado: str, lev: float) -> float:
    """
    Precio al que se liquida una posición, margen aislado.

        long  = entrada × (1 − 1/lev + MMR)
        short = entrada × (1 + 1/lev − MMR)

    El MMR acerca el nivel a la entrada: la posición se cierra cuando el
    margen restante baja del de mantenimiento, no cuando llega a cero.
    """
    if lado == "long":
        return entrada * (1 - 1 / lev + MMR)
    return entrada * (1 + 1 / lev - MMR)


def _reparto(delta_taker: float, volumen: float, ratio: Optional[float]) -> float:
    """
    Qué fracción del OI nuevo es de LONGS.

    Dos señales que se combinan:

      - El delta taker normalizado por el volumen de la vela. Si el 70% del
        volumen fue compra agresiva, la fracción long tira a 0,7.
      - El long/short ratio de posiciones, convertido a fracción.

    Si falta el ratio se usa sólo el taker; si falta el volumen, 50/50. El
    default de 0,5 es deliberadamente neutro: inventar un sesgo cuando no hay
    datos pondría pools de un lado que nadie observó.
    """
    frac_taker = 0.5
    if volumen > 0:
        # delta_taker va de -volumen a +volumen; se lleva a [0, 1].
        frac_taker = max(0.0, min(1.0, 0.5 + 0.5 * (delta_taker / volumen)))

    if ratio is None or ratio <= 0:
        return frac_taker

    frac_ratio = ratio / (1 + ratio)
    return PESO_TAKER * frac_taker + (1 - PESO_TAKER) * frac_ratio


def construir(symbol: str, dias: int = DIAS_MAXIMOS) -> Optional[Dict]:
    """
    Corre el modelo completo para un símbolo. Devuelve pools y métricas.

    El orden importa: se recorren las velas en orden cronológico, y en cada
    una primero se MATAN los pools que el precio atravesó y después nacen los
    nuevos. Al revés, un pool podría nacer y morir en su propia vela por el
    rango de esa misma vela, que es un artefacto: el nivel se calcula desde el
    VWAP de la vela, así que su propio rango no debería contarlo como tocado.
    """
    if dias > DIAS_MAXIMOS:
        logger.info(f"{symbol}: {dias} días pedidos, se clampea a "
                    f"{DIAS_MAXIMOS} (retención de openInterestHist)")
        dias = DIAS_MAXIMOS

    desde = datetime.now(timezone.utc) - timedelta(days=dias)

    velas = klines_5m(symbol, desde, usar_cache=True)
    if len(velas) < 50:
        # SE DISTINGUE "no hay datos" de "la API me frenó".
        #
        # Las dos daban el mismo "sólo 0 velas de 5m", y son cosas
        # opuestas: la primera es un símbolo sin historia, la segunda es el
        # cortacircuitos de `_get` cortando el ciclo. El 2026-10-24, once
        # símbolos fallaron en el MISMO segundo por el freno y el log los
        # mostró como si Binance no tuviera velas de ZEC — buscar la causa
        # en el lugar equivocado costó un rato.
        if _bloqueado:
            logger.warning(
                f"{symbol}: no se pidió, el cliente de Binance está frenado "
                f"por peso. No es falta de datos: el cron reintenta en 5 min")
        else:
            logger.warning(f"{symbol}: sólo {len(velas)} velas de 5m")
        return None

    oi = oi_hist(symbol, desde, usar_cache=True)
    if not oi:
        logger.warning(f"{symbol}: sin interés abierto medido")
        return None

    ratios = ls_ratio(symbol, desde, usar_cache=True)

    # Los sub-precios de 1m. Si no se pudieron traer, el modelo cae al VWAP
    # de la vela de 5m: pierde textura pero sigue funcionando, que es mejor
    # que no generar mapa.
    subs = subprecios_1m(symbol, desde, usar_cache=True) if SUBPRECIOS_1M else {}
    if SUBPRECIOS_1M and not subs:
        logger.warning(f"{symbol}: sin velas de 1m, se usa el VWAP de 5m")

    # Sólo el tramo con OI medido: desde la primera vela que tiene dato.
    primer_oi = min(oi)
    velas = [v for v in velas if int(v[0]) >= primer_oi]
    if len(velas) < 50:
        logger.warning(f"{symbol}: el tramo con OI medido tiene {len(velas)} velas")
        return None

    # Cuánto cubrió de verdad. Se reporta siempre, porque las métricas de
    # vida de los pools dependen enteramente del largo de la ventana: con 42
    # horas, "100% tocados antes de 24 h" es casi tautológico.
    horas = (int(velas[-1][0]) - int(velas[0][0])) / 3600000
    logger.info(f"{symbol}: {len(velas)} velas, {len(oi)} muestras de OI, "
                f"ventana real {horas / 24:.1f} días de {dias} pedidos")

    # Los pools vivos, indexados por BIN de precio.
    #
    # Tres estructuras probadas para esto, en orden:
    #
    #   1. Una lista y recorrerla entera en cada vela. Con el reparto en
    #      sub-precios de 1m son hasta 68.000 vivos por 8.064 velas: 550
    #      millones de comparaciones, 194 s por símbolo.
    #
    #   2. Lista ordenada por precio con bisect para el rango de la vela. La
    #      búsqueda es O(log n) pero `list.insert` en el medio es O(n), y con
    #      158.920 nacimientos eso son miles de millones de corrimientos de
    #      memoria: 318 s, PEOR que recorrer todo.
    #
    #   3. Esto: un dict de bin → lista de pools. Insertar es un append al
    #      bin, y la muerte toca sólo los bins que cruza la vela, que son dos
    #      o tres porque el rango de una vela de 5m es de décimos de por
    #      ciento.
    #
    # El paso del bin se fija con el primer precio y no se recalcula: si
    # cambiara, los pools ya guardados quedarían en bins que nadie consulta.
    PASO_BIN = max(float(velas[0][4]) * 0.0003, 1e-9)

    def bin_de(precio: float) -> int:
        return int(precio / PASO_BIN)

    # LOS POOLS SE AGRUPAN AL NACER, NO AL GUARDAR
    # --------------------------------------------
    # Cada bin guarda un dict {(tier, lado, cohorte): pool} y no una lista.
    # La diferencia es de memoria, y es la que decide si el modelo corre.
    #
    # Con un escalon por tier nacian ~480.000 slices por simbolo y el
    # agrupado final las dejaba en ~49.000. Con seis escalones nacen
    # 2.866.581, y mantener ese millon largo de dicts vivos hasta el final
    # hizo que el proceso llegara a 2,7 GB de RSS: el kernel lo mato en las
    # cinco corridas seguidas del cron —"Out of memory: Killed process"— y
    # el mapa dejo de actualizarse.
    #
    # Agrupar al nacer con la MISMA clave con la que se guardaba al final
    # deja ~124.000 grupos vivos y el pico en una fraccion de eso. El
    # agrupado de `_resumir` queda igual, como red por si las claves se
    # separan: con las de hoy no encuentra nada que juntar.
    #
    # Lo que cambia de semantica: dos pools del mismo bin, tier, lado y
    # cohorte ahora comparten precio —el promedio ponderado— y mueren
    # juntos. Antes podian morir en velas distintas si sus precios caian a
    # los dos lados del rango de una vela. El bin mide 0,03%, menos que una
    # celda del mapa, asi que esa distincion no se podia dibujar.
    por_bin: Dict[int, Dict[Tuple, Dict]] = defaultdict(dict)
    n_vivos = 0
    muertos: List[Dict] = []
    # Slices de nacimiento antes de agrupar, solo para el log.
    n_slices = 0

    # El final de la ventana, para cuantizar la cohorte de cada pool con la
    # antiguedad que va a tener cuando se guarde. Ver RESOLUCION_COHORTE.
    t_fin = int(velas[-1][0])

    # Factor de escala acumulado por los cierres.
    #
    # Cada vela con ΔOI < 0 cierra una fracción del libro. Aplicarla pool por
    # pool es O(n) y pasa en el 48% de las velas: con 68.000 vivos y 3.900
    # velas negativas son 265 millones de multiplicaciones, y era el 60% del
    # tiempo de la corrida.
    #
    # En vez de eso se multiplica UN número. Cada pool guarda la escala que
    # había cuando nació, y su notional efectivo es
    #
    #     base × (escala_actual / escala_al_nacer)
    #
    # que es exactamente el producto de todas las fracciones de cierre que
    # vivió. El resultado es idéntico; lo que cambia es cuándo se calcula.
    #
    # El costo es que el notional guardado NO es el efectivo: hay que
    # resolverlo al leer. Se hace en un solo lugar, al cerrar la corrida.
    #
    # El pool guarda `norm` = notional / escala_al_nacer, y su efectivo es
    # `norm × escala_actual`. Es la misma cuenta escrita al reves, y asi dos
    # pools nacidos con escalas distintas se pueden SUMAR: la division ya
    # esta hecha. Con el campo `_escala` por pool no se podian agrupar al
    # nacer, que es lo que hace falta para que el modelo entre en memoria.
    escala = 1.0
    oi_previo: Optional[float] = None

    nacidos_por_dia: Dict[str, int] = {}
    muertos_por_dia: Dict[str, int] = {}
    # Pools que desaparecieron por cierres (ΔOI < 0), no por barrido. Se
    # cuentan aparte porque son dos cosas distintas y la contabilidad tiene
    # que cerrar: nacidos = muertos + cerrados + vivos. Sin este contador la
    # primera corrida reportaba 31.520 nacidos contra 6.724 muertos y 588
    # vivos, y los 24.000 restantes no aparecían en ninguna parte.
    cerrados_por_oi = 0
    notional_cerrado = 0.0

    for v in velas:
        try:
            t = int(v[0])
            alto, bajo, cierre = float(v[2]), float(v[3]), float(v[4])
            volumen = float(v[5])
            quote = float(v[7])
            taker_buy_quote = float(v[10])
        except (IndexError, TypeError, ValueError):
            continue

        dia = datetime.fromtimestamp(t / 1000, tz=timezone.utc).strftime("%Y-%m-%d")

        # ── 1. Muertes: el precio atravesó el nivel ──────────────────────
        #
        # Los vivos se mantienen ORDENADOS POR PRECIO y el rango cruzado se
        # busca con bisect. Antes se recorrían todos en cada vela: con el
        # reparto en sub-precios de 1m son hasta 68.000 pools vivos por
        # 8.064 velas, o sea 550 millones de comparaciones, y una corrida
        # pasó de 25 a 194 segundos por símbolo — 39 minutos para los doce,
        # con un cron de cinco.
        #
        # Con el índice se tocan sólo los pools dentro del rango de la vela,
        # que son unos pocos.
        for b in range(bin_de(bajo), bin_de(alto) + 1):
            lista = por_bin.get(b)
            if not lista:
                continue
            # Dentro del bin todavía hay que filtrar por precio exacto: un
            # bin cubre 0,03% y la vela puede cruzar sólo parte de él.
            siguen = {}
            for clave, p in lista.items():
                if bajo <= p["precio"] <= alto:
                    p["muerto_en"] = t
                    p["velas_vivo"] = (t - p["nacido_en"]) // 300000
                    # El notional que tenía al morir: ahí se congela, porque
                    # los cierres posteriores ya no lo tocan.
                    p["notional_usd"] = round(p.pop("norm") * escala, 2)
                    muertos.append(p)
                    muertos_por_dia[dia] = muertos_por_dia.get(dia, 0) + 1
                    n_vivos -= 1
                else:
                    siguen[clave] = p
            if siguen:
                por_bin[b] = siguen
            else:
                del por_bin[b]

        # ── 2. ΔOI ───────────────────────────────────────────────────────
        oi_actual = oi.get(t)
        # Una muestra en cero (o negativa) es un hueco de la API, no un mercado sin posiciones: tomarla
        # como dato mandaba fraccion=1 y dejaba `escala` en 0, y el siguiente nacimiento dividía por 0
        # (el símbolo entero fallaba). Se trata como muestra faltante. Con OI sano no cambia nada.
        if oi_actual is None or oi_actual <= 0:
            oi_previo = oi_previo if oi_previo is not None else None
            continue
        if oi_previo is None:
            oi_previo = oi_actual
            continue

        delta = oi_actual - oi_previo
        # El OI de referencia para la fracción es el ANTERIOR al cambio: es
        # contra ese stock que se mide qué porcentaje se cerró.
        oi_previo_para_fraccion = oi_previo
        oi_previo = oi_actual

        if delta > 0:
            # VWAP de la vela: quote / base. Es el precio al que se abrieron
            # las posiciones de esta vela, mejor que el cierre — una vela de
            # rango grande no abrió todo en su último tick.
            vwap = (quote / volumen) if volumen > 0 else cierre
            notional_nuevo = delta * vwap

            taker_sell_quote = quote - taker_buy_quote
            frac_long = _reparto(taker_buy_quote - taker_sell_quote, quote,
                                 ratios.get(t))

            # Los precios de entrada de esta vela: los sub-precios de 1m con
            # su peso, o el VWAP único si no hay velas de 1m.
            entradas = subs.get(t) or [(vwap, 1.0)]

            for entrada, peso_sub in entradas:
                if entrada <= 0 or peso_sub <= 0:
                    continue
                for tier, lev, peso in SUB_LEVERAGES:
                    for lado, frac in (("long", frac_long),
                                       ("short", 1 - frac_long)):
                        tam = notional_nuevo * peso * frac * peso_sub
                        if tam <= 0:
                            continue
                        nivel_precio = round(
                            precio_liquidacion(entrada, lado, lev), 8)
                        # Un pool no nace dentro del rango de su propia vela.
                        #
                        # Las muertes corren ANTES que los nacimientos en
                        # cada vela, para que el nivel —que sale del VWAP de
                        # esa vela— no se cuente como tocado por el rango que
                        # lo genera. El efecto lateral era que un nivel
                        # DENTRO de [bajo, alto] sobrevivía su propia vela y
                        # se quedaba vivo hasta que otra lo cruzara.
                        #
                        # Pero si el precio ya estuvo ahí, la posición se
                        # liquidó en el momento: el pool nunca llegó a
                        # existir. Dejarlo vivo pinta una celda debajo de la
                        # vela que la habría matado, que es lo que se ve como
                        # "la vela se mezcla con el pool".
                        #
                        # Pasa con los apalancamientos altos: x100 liquida a
                        # 1% de la entrada, y una vela de 5m con 1% de rango
                        # lo contiene.
                        if bajo <= nivel_precio <= alto:
                            continue

                        n_slices += 1
                        norm = tam / escala
                        b = bin_de(nivel_precio)
                        cohorte = cuantizar(t, t_fin)
                        clave = (tier, lado, cohorte)
                        g = por_bin[b].get(clave)
                        if g:
                            # El precio del grupo es el centro de masa de lo
                            # que hay en el bin, igual que al guardar.
                            total = g["norm"] + norm
                            if total > 0:
                                g["precio"] = (g["precio"] * g["norm"]
                                               + nivel_precio * norm) / total
                            g["norm"] = total
                            continue

                        por_bin[b][clave] = {
                            "nacido_en": cohorte,
                            "precio": nivel_precio,
                            "lado": lado,
                            # El TIER, no el escalon: los filtros, las
                            # tarjetas y el perfil hablan de x10/x25/x50/x100.
                            "nivel": f"x{tier}",
                            # El notional dividido por la escala al nacer.
                            # Ver el comentario de `escala`.
                            "norm": norm,
                        }
                        n_vivos += 1
                        nacidos_por_dia[dia] = nacidos_por_dia.get(dia, 0) + 1

        elif delta < 0:
            # Cierres: se reduce el libro en la MISMA FRACCIÓN en que cayó el
            # interés abierto.
            #
            # La primera versión calculaba `cerrar = |ΔOI| × vwap` —un
            # notional absoluto— y lo comparaba contra la suma de los pools
            # vivos. Los dos números no son comparables: el libro de pools
            # sólo acumula los INCREMENTOS de OI de la ventana (~2,9 M USD en
            # ETH), mientras que el OI en pie es tres órdenes de magnitud
            # mayor (~5.500 M). Cualquier caída de OI con sentido excedía el
            # libro entero, la fracción se clampeaba a 1,0 y el libro se
            # borraba completo: 24 veces en ETH y 29 en SOL en 7 días.
            #
            # El síntoma era que ETH quedaba con 8 pools vivos y SOL con
            # 1.100 habiendo nacido una cantidad parecida. `vivos` no medía
            # los pools vivos: medía los nacidos desde el último borrado.
            #
            # Dividir por el OI previo es dimensionalmente correcto —fracción
            # contra fracción— y no puede pasar de 1 salvo que el OI se vaya
            # a cero.
            fraccion = min(1.0, abs(delta) / oi_previo_para_fraccion)                 if oi_previo_para_fraccion > 0 else 0.0
            if fraccion > 0 and n_vivos:
                # O(1): sólo se mueve el factor. El notional efectivo de cada
                # pool se resuelve al leerlo.
                notional_cerrado += 0.0   # se computa al cerrar, con la base
                escala *= (1 - fraccion)

    ultimo_precio = float(velas[-1][4])

    # Resolver el notional efectivo de los vivos y podar los que quedaron en
    # nada. Es el único recorrido completo de la corrida, y pasa una vez.
    vivos = []
    for grupos in por_bin.values():
        for p in grupos.values():
            norm = p.pop("norm")
            efectivo = norm * escala
            # Lo que se llevaron los cierres: el notional nominal —el que
            # tendria sin ningun cierre, o sea con escala 1— menos lo que
            # queda.
            notional_cerrado += norm - efectivo
            if efectivo > 1:
                p["notional_usd"] = round(efectivo, 2)
                vivos.append(p)
            else:
                cerrados_por_oi += 1
    # El long/short ratio más reciente, para que el panel "Longs" del
    # terminal pueda mostrar un número real en cualquiera de los doce
    # símbolos y no sólo en BTC —que lo saca de otro pipeline,
    # collector.py, que no corre para el resto. El dato ya se pedía (lo usa
    # `_reparto` para repartir cada delta de OI entre longs y shorts) y se
    # tiraba apenas se consumía; acá se guarda el último antes de que eso
    # pase.
    ratio_actual = ratios[max(ratios)] if ratios else None

    return _resumir(symbol, velas, vivos, muertos, nacidos_por_dia,
                    muertos_por_dia, ultimo_precio, dias,
                    cerrados_por_oi, notional_cerrado, n_slices,
                    ratio_actual=ratio_actual)


def _agrupar_barridos(muertos: List[Dict], precio: float) -> List[Dict]:
    """
    Los pools ya barridos, agrupados con el mismo criterio que los vivos.

    POR QUÉ NO VAN CRUDOS
    ---------------------
    Son 269.014 contra 207.254 vivos. En crudo no entran en el JSON, y por eso
    durante un tiempo se guardaban los 2.000 más grandes: el 0,7%.

    Eso vaciaba la mitad izquierda del mapa. El render pinta cada columna con
    los pools que estaban vivos en ese momento, y un pool que murió ayer forma
    parte de la foto de anteayer. Medido sobre la ventana de 4h: 217 celdas
    ocupadas en la primera columna contra 739 en la última. Leído de lejos
    parecía que el mapa "arrancaba" a mitad del gráfico.

    EL MISMO AGRUPADO QUE LOS VIVOS
    -------------------------------
    Bucket de 0,03% —el de una celda del mapa, agrupar más fino no aporta un
    píxel— junto con el lado, el apalancamiento y las velas de nacimiento y de
    muerte. Esa tupla es exactamente lo que el render necesita de un barrido:
    dos pools que coinciden en las cinco cosas dibujan el mismo rectángulo, y
    sumarlos no pierde nada.

    El precio del grupo es el promedio ponderado por notional, igual que en
    los vivos: el centro de masa del bucket y no el primero que llegó.
    """
    paso_bin = max(precio * 0.0003, 1e-9)
    ahora_ms = int(time.time() * 1000)
    corte = ahora_ms - BARRIDOS_VENTANA_H * 3600 * 1000
    agrupados: Dict[Tuple, Dict] = {}

    for p in muertos:
        muerto_en = p.get("muerto_en")
        if not muerto_en or muerto_en < corte:
            continue
        # Muerte y vida se cuantizan con el mismo paso que las cohortes de
        # los vivos, y por el mismo motivo: dos barridos que dibujan el
        # mismo rectangulo son un barrido. `velas_vivo` es el campo de mas
        # cardinalidad de la clave —un pool puede haber vivido entre 1 y
        # 6.000 velas— asi que redondearlo es lo que de verdad agrupa.
        paso = resolucion_ms(ahora_ms - muerto_en)
        muerto_q = muerto_en // paso * paso
        paso_velas = max(1, paso // VELA_MS)
        velas = ((p.get("velas_vivo") or 0) // paso_velas) * paso_velas
        clave = (int(p["precio"] / paso_bin), p["lado"], p["nivel"],
                 muerto_q, velas)
        g = agrupados.get(clave)
        if g:
            total = g["notional_usd"] + p["notional_usd"]
            if total > 0:
                g["precio"] = (g["precio"] * g["notional_usd"]
                               + p["precio"] * p["notional_usd"]) / total
            g["notional_usd"] = total
        else:
            agrupados[clave] = {
                "muerto_en": muerto_q, "precio": p["precio"],
                "lado": p["lado"], "nivel": p["nivel"],
                "notional_usd": p["notional_usd"], "velas_vivo": velas,
            }

    lista = sorted(agrupados.values(), key=lambda x: -x["notional_usd"])
    lista = lista[:MAX_BARRIDOS]
    return [
        {
            "t": datetime.fromtimestamp(g["muerto_en"] / 1000,
                                        tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "precio": round(g["precio"], 8),
            "lado": g["lado"],
            "nivel": g["nivel"],
            "notional_usd": round(g["notional_usd"], 2),
            "velas_vivo": g["velas_vivo"],
        }
        for g in lista
    ]


def _muestrear_precios(velas, cada: int) -> List[List]:
    """
    El cierre de una de cada `cada` velas, como [[t_ms, cierre], ...].

    Con `cada=48` son velas de 5m cada 4 horas: 180 puntos para 30 días.
    """
    out = []
    for i in range(0, len(velas), cada):
        try:
            out.append([int(velas[i][0]), round(float(velas[i][4]), 8)])
        except (IndexError, TypeError, ValueError):
            continue
    return out


def _resumir(symbol, velas, vivos, muertos, nacidos_por_dia, muertos_por_dia,
             precio, dias, cerrados_por_oi=0, notional_cerrado=0.0,
             n_slices=0, ratio_actual: Optional[float] = None) -> Dict:
    """Agrupa, poda y calcula las métricas del modelo."""
    # Agrupar por BUCKET de precio y COHORTE de nacimiento.
    #
    # Antes la clave era el precio exacto redondeado a 6 decimales. Con el
    # reparto intra-minuto cada vela produce precios distintos, así que casi
    # nunca coincidían: de 159.895 pools vivos quedaban 500 grupos tras la
    # poda, el 0,3%. En pantalla eso son líneas sueltas en vez de zonas.
    #
    # Ahora la clave es el bucket de 0,05% —el mismo que dibuja el mapa, así
    # que agrupar más fino no aporta un píxel— junto con la vela en la que
    # nació el pool.
    #
    # La cohorte tiene que estar en la clave. Sin ella, todos los pools de
    # un bucket se funden en uno con `nacido_en` = el más viejo, y el nivel
    # aparece con su notional final desde la primera vela: color fijo en
    # toda la ventana. Medido: 264 de 282 filas tenían un único valor en el
    # tiempo. Separando por cohorte, el render suma en cada columna las que
    # ya nacieron, y la zona pasa de azul a teal y a amarillo a medida que
    # acumula, que es lo que se ve en Trading Different.
    # El mismo bucket que dibuja el mapa (CELDA_PCT del render, 0,03%):
    # agrupar más fino que una celda no aporta un píxel, y más grueso
    # borraría variación que el mapa sí puede mostrar.
    paso_bin = max(precio * 0.0003, 1e-9)

    # La cohorte, cuantizada por antiguedad: ver RESOLUCION_COHORTE.
    ahora_ms = int(datetime.now(timezone.utc).timestamp() * 1000)

    agrupados: Dict[Tuple, Dict] = {}
    for p in vivos:
        b = int(p["precio"] / paso_bin)
        clave = (b, p["lado"], p["nivel"],
                 cuantizar(p["nacido_en"], ahora_ms))
        g = agrupados.get(clave)
        if g:
            # El precio del grupo es el promedio ponderado por notional: el
            # centro de masa de lo que hay en el bucket, no el primero que
            # llegó.
            total = g["notional_usd"] + p["notional_usd"]
            if total > 0:
                g["precio"] = (g["precio"] * g["notional_usd"]
                               + p["precio"] * p["notional_usd"]) / total
            g["notional_usd"] = total
            g["cohortes"] += 1
        else:
            # El `nacido_en` guardado es el de la clave, no el del primero
            # que llego: si no, dos pools del mismo grupo quedarian con un
            # nacimiento que no es el que los agrupo.
            agrupados[clave] = {**p, "nacido_en": clave[3], "cohortes": 1}

    lista = sorted(agrupados.values(), key=lambda x: -x["notional_usd"])
    if lista:
        tope = lista[0]["notional_usd"]
        lista = [p for p in lista if p["notional_usd"] >= tope * MIN_FRACCION]

    for p in lista:
        p["distancia_pct"] = round(100 * (p["precio"] - precio) / precio, 4)
        p["medido"] = True

    # ── Métricas ──────────────────────────────────────────────────────────
    n_dias = max(len(set(nacidos_por_dia) | set(muertos_por_dia)), 1)
    vidas = [p["velas_vivo"] for p in muertos if p.get("velas_vivo") is not None]
    vidas.sort()

    # % tocados antes de 24 h: 288 velas de 5m.
    antes_24h = sum(1 for v in vidas if v <= 288)
    total_resueltos = len(vidas)

    distancias = [abs(p["distancia_pct"]) for p in lista]

    return {
        "symbol": symbol,
        "model_version": MODEL_VERSION,
        "generado_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "precio": precio,
        "dias": dias,
        # longAccount/shortAccount de Binance, no longAccount solo: por eso
        # el front lo convierte con ratio/(1+ratio) y no lo usa directo
        # como fracción. Ver el comentario en `construir()`.
        "ratio_largos": round(ratio_actual, 4) if ratio_actual is not None else None,
        "velas": len(velas),
        "desde": datetime.fromtimestamp(int(velas[0][0]) / 1000,
                                        tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        # EL RECORRIDO DEL PRECIO, UNA MUESTRA CADA 4 HORAS
        #
        # 180 números para 30 días. Lo necesita la calibración de la escala
        # de color del render: los cortes se sacan de la distribución de 30
        # días, pero la vista muestra una banda alrededor del precio DE CADA
        # MOMENTO, y sin saber dónde estaba el precio hace tres semanas la
        # calibración mide una región distinta de la que se dibuja.
        #
        # Medido: con la calibración sobre ±10% del precio de HOY, en 1H el
        # amarillo + rojo daba 11% en BTC y 32-37% en ETH, SOL y ZEC. El
        # mismo corte de percentil, resultados incomparables, porque la
        # banda visible es una parte distinta de la distribución en cada
        # símbolo.
        "precios_4h": _muestrear_precios(velas, 48),
        # 500 era un tope pensado para pools agrupados por precio exacto, y
        # recortaba el mapa al 0,3% de lo que el modelo encuentra. Con el
        # agrupado por bucket el universo posible está acotado por
        # construcción —401 buckets × 4 apalancamientos × 2 lados en el
        # rango que el mapa dibuja— y lo que varía es cuántas cohortes
        # distintas aportan. 20.000 entra cómodo y deja el archivo en pocos
        # MB, que vive en la VM y no viaja al browser.
        "pools": lista[:MAX_POOLS],
        "pools_totales": len(agrupados),
        "metricas": {
            "nacidos": sum(nacidos_por_dia.values()),
            # Los nacimientos ANTES de agrupar por cohorte. No entra en la
            # contabilidad —que cuenta grupos— pero dice cuanto esta
            # agrupando el modelo, que es lo que lo mantiene en memoria.
            "slices": n_slices,
            "muertos": sum(muertos_por_dia.values()),
            # Cerrados por ΔOI negativo: el precio nunca los tocó, las
            # posiciones se cerraron. No son barridos y no entran al
            # scorecard.
            "cerrados_por_oi": cerrados_por_oi,
            "notional_cerrado_usd": round(notional_cerrado, 2),
            # La contabilidad tiene que cerrar. Si no cierra, algún pool se
            # está perdiendo en el camino.
            "cuadra": (sum(nacidos_por_dia.values())
                       == sum(muertos_por_dia.values()) + cerrados_por_oi
                       + len(vivos)),
            "nacidos_por_dia": round(sum(nacidos_por_dia.values()) / n_dias, 1),
            "muertos_por_dia": round(sum(muertos_por_dia.values()) / n_dias, 1),
            "vivos_ahora": len(vivos),
            "vivos_agrupados": len(agrupados),
            # Vida media en HORAS, que es más legible que en velas de 5m.
            "vida_media_h": round(vidas[len(vidas) // 2] * 5 / 60, 2) if vidas else None,
            "vida_promedio_h": round(sum(vidas) / len(vidas) * 5 / 60, 2) if vidas else None,
            "pct_tocados_antes_24h": round(100 * antes_24h / total_resueltos, 1)
            if total_resueltos else None,
            "distancia_media_pct": round(sum(distancias) / len(distancias), 3)
            if distancias else None,
            "distancia_mediana_pct": round(sorted(distancias)[len(distancias) // 2], 3)
            if distancias else None,
        },
        # Los barridos: cada muerte es un nivel que el precio atravesó, con su
        # tamaño y su momento. Es el insumo del scorecard, y también la mitad
        # pasada del mapa: una columna de hace tres días tiene que mostrar los
        # pools que existían ENTONCES, no sólo los que siguen vivos hoy.
        "barridos": _agrupar_barridos(muertos, precio),
    }


def correr(symbol: str, dias: int = DIAS_MAXIMOS) -> Optional[Dict]:
    try:
        d = construir(symbol, dias)
    except Exception as e:  # noqa: BLE001
        logger.error(f"{symbol}: {e!r}")
        return None
    if not d:
        return None

    ruta = DATA_DIR / f"liq_pools_eventos_{symbol}.json"
    try:
        tmp = ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, ruta)
        os.chmod(ruta, 0o644)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo guardar {ruta.name}: {e}")

    m = d["metricas"]
    logger.info(
        f"{symbol}: {m['slices']} slices -> {m['nacidos']} nacidos, "
        f"{m['muertos']} muertos, "
        f"{m['vivos_agrupados']} vivos agrupados · "
        f"vida media {m['vida_media_h']}h · "
        f"{m['pct_tocados_antes_24h']}% tocados <24h · "
        f"dist mediana {m['distancia_mediana_pct']}%"
    )
    # SÓLO lo que el índice necesita. Antes se devolvía `d` entero y `main` guardaba los 12 resultados completos (cientos de miles de
    # pools cada uno) hasta escribir el índice: ese era el pico de 1,7 GB. El archivo del símbolo ya quedó escrito arriba.
    return {"symbol": d["symbol"], "metricas": m}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=None,
                    help="lista separada por comas; por defecto, la whitelist")
    ap.add_argument("--dias", type=int, default=DIAS_MAXIMOS)
    args = ap.parse_args()

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    if args.symbols:
        simbolos = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    else:
        # Los del MAPA, no los que opera el bot: son dos listas distintas
        # y confundirlas dejó diez símbolos congelados el 2026-10-23. Ver
        # simbolos_mapa.py.
        from simbolos_mapa import simbolos_del_mapa
        simbolos = simbolos_del_mapa()

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=HILOS) as pool:
        resultados = list(pool.map(lambda s: correr(s, args.dias), simbolos))

    ok = sum(1 for r in resultados if r)
    indice = {
        "generado_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "model_version": MODEL_VERSION,
        "symbols": [
            {"symbol": r["symbol"], **r["metricas"]}
            for r in resultados if r
        ],
    }
    try:
        # Atómica (tmp + replace) como el resto de los JSON: el front lee este índice para el selector de símbolos y no debe verlo a medias.
        destino = DATA_DIR / "liq_pools_eventos_index.json"
        tmp = destino.with_suffix(".tmp")
        tmp.write_text(json.dumps(indice, ensure_ascii=False, indent=1), encoding="utf-8")
        os.chmod(tmp, 0o644)
        os.replace(tmp, destino)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"índice: {e}")

    logger.info(f"{ok}/{len(simbolos)} símbolos en {time.time() - t0:.0f}s")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
