#!/usr/bin/env python3
"""
liq_heatmap.py — Heatmap DENSO de liquidaciones: un mapa por símbolo y timeframe.

SALIDA (en LIQ_DATA_DIR)
------------------------
    liq_heatmap_<SYMBOL>.json   un archivo por moneda (~170 KB cada uno)
    liq_heatmap_index.json      qué símbolos hay — lo lee el selector del front
    liq_heatmap.json            copia del símbolo principal, por compatibilidad
                                con lo que apuntaba ahí cuando esto era BTC-only

Un archivo por símbolo y no uno solo con todo: el frontend baja únicamente la
moneda que se está mirando (170 KB) en vez de los 3.8 MB de las 22.

Los símbolos se configuran con LIQ_HEATMAP_SYMBOLS (ver DEFAULT_SYMBOLS) y se
bajan en paralelo: en serie son ~3 min por corrida, con 4 hilos ~30 s.

DOS FUENTES EN EL MISMO MAPA
----------------------------
El mapa cubre TODO el gráfico, pero no con el mismo dato en todo el ancho:

    últimos ~30 días   ΔOI real (posiciones que de verdad se abrieron)
    antes de eso       estimado desde el VOLUMEN de cada vela

No es una decisión de diseño sino un límite duro de Binance, medido el
2026-10-14: `openInterestHist` rechaza cualquier `startTime` de más de 30 días
con error -1130, en todos los períodos (4h, 1d, da igual). Las klines, en
cambio, llegan a 2022. Sin la estimación, en 4h el mapa cubriría 30 de 250 días.

La parte estimada supone que el volumen de una vela es proporcional a las
posiciones que se abrieron ahí — es lo que hacen Coinglass y los mapas
parecidos, y es más flojo que el ΔOI: el volumen incluye cierres, y una vela
puede tener volumen enorme sin que cambie el interés abierto. Para que las dos
zonas sean comparables, el volumen se escala por un factor calibrado contra la
mediana del ΔOI del tramo reciente del mismo símbolo.

Cada timeframe informa en `oi_from_col` desde qué columna empieza el ΔOI real.
El frontend marca ese límite: lo que está a la izquierda se mira sabiendo que
es una estimación.

Esto NO reemplaza al heatmap de collector.py: convive con él. Son dos lecturas
distintas del mismo mercado y por eso tienen criterios distintos.

    collector.py            este módulo
    ------------            -----------
    celdas de 4h fijas      celdas de 5m / 15m / 1h / 4h
    sólo ΔOI en el top      TODA vela con ΔOI > 0
      30% (percentil 70)
    x3 x5 x10 x25           x10 x25 x50 x100
    grilla densa            segmentos (sparse)
    ~8% de celdas pintadas  ~50-73% de celdas pintadas

El de collector.py es el mapa conservador: pocos niveles, de alta confianza,
con scorecard midiendo si anticipan reversiones. Éste es el mapa de contexto:
todo lo que hay, al grano del timeframe que se está mirando. Uno sirve para
decidir, el otro para ver.

POR QUÉ SE PUEDE HACER DENSO (y por qué parecía que no)
-------------------------------------------------------
El mapa fue de 4h mucho tiempo "porque el OI de Binance es de 4h". Es falso:
/futures/data/openInterestHist acepta period=5m y además pagina con
startTime/endTime. Verificado en vivo el 2026-10-14:

    5m  -> 500 filas = 1.7 días por página
    15m -> 500 filas = 5.2 días
    1h  -> 500 filas = 20.8 días
    4h  -> 180 filas = 29.8 días (acá sí pega la retención real de ~30 días)

Una página por timeframe alcanza y sobra: 500 columnas es lo que se mira en
pantalla, y la ventana de calendario que resulta ya es la correcta para cada
escala (1.7 días en 5m, un mes en 4h). No hace falta paginar nada.

FORMATO SPARSE
--------------
Una cohorte vive en UNA fila de precio, desde la vela en que se abrió hasta la
vela en que el precio cruzó su nivel. O sea: un segmento horizontal. Guardar la
grilla densa de 120 filas × 500 columnas × 4 apalancamientos × 2 lados serían
480.000 números por timeframe (~3 MB de JSON); guardar los segmentos son ~1.800
tuplas (~40 KB). El frontend los expande a grilla al dibujar.

El decay NO viene aplicado en el valor del segmento, justamente para que ese
valor sea constante y el segmento sea un segmento. Se aplica al expandir, con
`half_life_days`, que viaja en el JSON.
"""

import json
import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

import numpy as np
import pandas as pd
import requests

from binance_cliente import Bloqueado, pedir

# ============================================================================
# CONFIGURACIÓN
# ============================================================================

BINANCE_API = "https://fapi.binance.com"

# Símbolos del mapa. Todos verificados contra /futures/data/openInterestHist el
# 2026-10-14: devuelven datos. CROUSDT quedó afuera porque no cotiza en futuros
# de Binance (el endpoint responde con lista vacía, no con error).
#
# 2026-10-24: Ezequiel eligió estos doce de memoria, de un selector que antes
# ofrecía 25 (ver `simbolos_mapa.py` para el por qué de esa lista más grande y
# por qué el modelo por Eventos no la podía cubrir completa). Achicar ACÁ
# también, y no sólo en Eventos, importa: el selector del terminal sale de
# este archivo (`/api/liq-heatmap-index.json`), así que si éste siguiera
# ofreciendo 25 el aviso de "esto no tiene mapa por Eventos" volvería a
# aparecer para trece de ellos. Con las dos listas iguales, no hace falta.
#
# Mismo día, segundo ajuste: sale LINKUSDT, entra ZECUSDT (se había
# olvidado en la primera elección). Ver `simbolos_mapa.py`.
DEFAULT_SYMBOLS = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "NEARUSDT",
    "HYPEUSDT", "AAVEUSDT", "ARBUSDT", "XAUTUSDT", "ZECUSDT", "RUNEUSDT",
]

SYMBOLS = [
    s.strip().upper()
    for s in os.environ.get("LIQ_HEATMAP_SYMBOLS", ",".join(DEFAULT_SYMBOLS)).split(",")
    if s.strip()
]

# El primero es el que manda: es el que se sirve como /api/liq-heatmap.json
# para que nada que ya apunte ahí se entere del cambio.
PRIMARY_SYMBOL = SYMBOLS[0] if SYMBOLS else "BTCUSDT"

# Descargas en paralelo. Con 22 símbolos × 12 requests, en serie son ~3 min por
# corrida — más de la mitad del intervalo del cron. Con 4 hilos baja a ~1 min.
# No se sube más: estos endpoints no documentan su peso de rate limit, y 4
# hilos a ~0.7s por request son ~6 req/s, cómodo bajo cualquier supuesto.
MAX_WORKERS = int(os.environ.get("LIQ_HEATMAP_WORKERS", "4"))

# Apalancamientos del mapa denso. Son los altos a propósito: son los que dejan
# niveles cerca del precio y los que el retail usa de verdad. Los x3/x5 del
# collector dejan niveles tan lejos que en una ventana de 1.7 días (5m) ni
# llegan a entrar en pantalla.
LEVERAGES = [10, 25, 50, 100]

# Reparto del OI nuevo entre apalancamientos. Mismo criterio que
# LEVERAGE_WEIGHTS en collector.py (el retail se concentra en apalancamiento
# alto), extendido a 50x/100x. Sólo afecta la intensidad RELATIVA entre niveles
# cuando se muestran juntos: filtrando por un nivel solo, el peso se cancela.
LEVERAGE_WEIGHTS = {10: 0.30, 25: 0.30, 50: 0.25, 100: 0.15}

# Tasa de margen de mantenimiento (MMR), que es lo que define a qué distancia
# del precio de entrada se liquida una posición:
#
#   liq_long  = entrada × (1 − 1/apalancamiento + MMR)
#   liq_short = entrada × (1 + 1/apalancamiento − MMR)
#
# El valor correcto depende del TIER de notional de cada símbolo, y Binance lo
# publica en /fapi/v1/leverageBracket — que **exige API key** (devuelve 401 sin
# firma, verificado 2026-10-15). El `maintMarginPercent` de /fapi/v1/exchangeInfo
# SÍ es público pero devuelve 2,5% genérico para todos los símbolos: usarlo
# sería peor que esto, porque a x100 daría una distancia negativa.
#
# Sin la key, 0,4% es el valor correcto del tier 1 de BTCUSDT (notional hasta
# 50.000 USDT) según la tabla pública de Binance, y es el tier donde cae el
# apalancamiento alto, que es el que este mapa dibuja. El 0,5% que había antes
# no salía de ninguna tabla.
#
# Impacto medido del cambio: ~0,1% del precio, menos de una fila del mapa.
MAINTENANCE_MARGIN_RATE = 0.004

# Nombre viejo, mantenido para no romper nada que lo importe.
SAFETY_MARGIN = MAINTENANCE_MARGIN_RATE

# Media vida del decay, en días. No se aplica acá (ver docstring): viaja en el
# JSON para que el frontend lo aplique al expandir los segmentos.
DECAY_HALF_LIFE_DAYS = 7

# Filas de precio. Más filas NO engordan el JSON — el formato es sparse y los
# segmentos son los mismos —, sólo dan más resolución vertical.
#
# ES LA FUENTE DE ERROR DOMINANTE DEL MAPA, por lejos. Cada nivel calculado se
# redondea a la fila que le toca, así que el alto de la fila es la precisión
# real con la que se puede ubicar un pool. Medido sobre BTCUSDT:
#
#   fuente de error            magnitud
#   fila del mapa (120 filas)  0,58% del precio en 4h   <- dominante
#   margen de mantenimiento    0,10%
#   precio de entrada (hlc3)   0,015% mediana, 0,14% peor caso
#
# Con 200 filas la fila pasa a 0,35% en 4h y a 0,06% en 5m, y el error de
# discretización deja de ser el que manda. El costo es un ~60% más de trabajo
# al expandir en el browser, que el renderer ya absorbe porque agrupa por
# píxel antes de dibujar.
ROWS = 200

# Ventana vertical por timeframe, como fracción del precio. Acompaña a la
# escala temporal: en 1.7 días el precio no se mueve ±35%, y usar ese rango
# desperdiciaría el 90% del alto de la pantalla.
SPAN_BY_PERIOD = {"5m": 0.06, "15m": 0.10, "1h": 0.20, "4h": 0.35}

# Techo de openInterestHist por request. La retención real corta mucho antes
# (~30 días), y pedir 500 no falla: devuelve lo que haya.
OI_LIMIT = 500

# Cuántas VELAS pedir por timeframe, o sea cuánto ancho cubre el mapa. El tope
# por request es 1500 (verificado: 2000 da error -1130). El diario se corta en
# 730 porque dos años ya exceden cualquier lectura útil de liquidaciones y
# cada columna de más engorda el JSON de los 22 símbolos.
#
#   5m  -> 1500 velas =   5.2 días
#   15m -> 1500 velas =  15.6 días
#   1h  -> 1500 velas =  62.5 días
#   4h  -> 1500 velas = 250.0 días
#
# Diario y semanal quedaron afuera: a esa escala el rango de precios es tan
# amplio que las 120 filas no distinguen niveles útiles.
CANDLES = {"5m": 1500, "15m": 1500, "1h": 1500, "4h": 1500}

PERIODS = ["5m", "15m", "1h", "4h"]

# Un segmento que vive menos columnas que esto no se dibuja: es una línea de
# uno o dos píxeles que no se distingue de nada, y en el JSON pesa igual que
# uno largo. Sacarlos baja el tamaño a la mitad sin cambiar lo que se ve.
MIN_SEGMENT_LIFE = 3

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
OUTPUT_PATH = DATA_DIR / "liq_heatmap.json"
INDEX_PATH = DATA_DIR / "liq_heatmap_index.json"
LOG_PATH = DATA_DIR / "liq_heatmap.log"

DATA_DIR.mkdir(parents=True, exist_ok=True)

# El StreamHandler va sólo cuando hay terminal. Bajo cron, stdout ya está
# redirigido al MISMO archivo del FileHandler, y cada línea salía dos veces.
_handlers = [logging.FileHandler(LOG_PATH, encoding="utf-8")]
if sys.stderr.isatty():
    _handlers.append(logging.StreamHandler())

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=_handlers,
)
logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ============================================================================
# FETCH
# ============================================================================

HTTP_PARAR = (418, 429, 451)

# Mismo fusible que en liq_pools_eventos: 25 símbolos insistiendo contra una
# IP baneada alargan el ban en vez de traer datos.
_bloqueado: list = []


def fetch_with_retry(url: str, params: dict, max_retries: int = 3) -> Optional[list]:
    """GET con backoff. Devuelve None en vez de tirar: un timeframe que falla
    no tiene que llevarse puestos a los otros tres.

    No reintenta ante 418/429/451 y corta el resto del ciclo: el backoff
    sirve para errores de red, pero contra un bloqueo de IP cada reintento es
    otro golpe que escala el castigo.
    """
    if _bloqueado:
        return None
    # El cliente recibe la ruta, no la URL completa: es el único que sabe
    # con qué host hablar y cuánto peso queda.
    ruta = url.split("fapi.binance.com", 1)[-1] if "binance" in url else url
    for attempt in range(max_retries):
        try:
            return pedir(ruta, params, timeout=20, proceso="liq_heatmap")
        except Bloqueado as e:
            logger.warning(f"{e}. Se corta el ciclo.")
            _bloqueado.append("1")
            return None
        except Exception as e:
            if attempt == max_retries - 1:
                endpoint = url.rsplit("/", 1)[-1]
                grain = params.get("period") or params.get("interval")
                logger.warning(f"{endpoint} {grain}: {e}")
                return None
            time.sleep(2 ** attempt)
    return None


def fetch_oi(symbol: str, period: str) -> Optional[pd.DataFrame]:
    """Open Interest por período. El campo es `sumOpenInterest` (BTC), NO
    `openInterest` — ese otro nombre pertenece a /fapi/v1/openInterest, que da
    sólo el valor actual."""
    data = fetch_with_retry(
        f"{BINANCE_API}/futures/data/openInterestHist",
        {"symbol": symbol, "period": period, "limit": OI_LIMIT},
    )
    if not data:
        return None
    df = pd.DataFrame(data)
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df["open_interest"] = df["sumOpenInterest"].astype(float)
    return df[["timestamp", "open_interest"]].sort_values("timestamp")


def fetch_klines(symbol: str, interval: str) -> Optional[pd.DataFrame]:
    """Velas del intervalo. Son las que fijan el ancho del mapa: el OI sólo
    cubre los últimos 30 días, pero el mapa llega hasta donde lleguen éstas."""
    data = fetch_with_retry(
        f"{BINANCE_API}/fapi/v1/klines",
        {"symbol": symbol, "interval": interval, "limit": CANDLES.get(interval, 1500)},
    )
    if not data:
        return None
    df = pd.DataFrame(data, columns=[
        "timestamp", "open", "high", "low", "close", "volume",
        "close_time", "quote_volume", "trades", "taker_buy_vol",
        "taker_buy_quote_vol", "ignore",
    ])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df["close_time"] = pd.to_datetime(df["close_time"], unit="ms", utc=True)
    for c in ("open", "high", "low", "close", "volume", "quote_volume"):
        df[c] = df[c].astype(float)

    # Precio de entrada = VWAP REAL de la vela, no hlc3.
    #
    # hlc3 es una construcción geométrica: el promedio de tres puntos del
    # rango. El VWAP es el precio al que de verdad se operó, ponderado por
    # volumen, y las klines de Binance lo dan gratis (quote_volume / volume).
    # Si el grueso del volumen se hizo en una punta de la vela, hlc3 apunta al
    # medio y el VWAP apunta donde estuvo el dinero.
    #
    # Medido sobre 200 velas de 5m de BTCUSDT: difieren 0,015% en la mediana
    # y hasta 0,14% en el peor caso — más de una fila del mapa.
    df["hlc3"] = (df["high"] + df["low"] + df["close"]) / 3
    vwap = df["quote_volume"] / df["volume"].replace(0, pd.NA)
    # Sin volumen no hay VWAP (vela vacía): ahí hlc3 sigue siendo lo mejor.
    df["entry_price"] = vwap.fillna(df["hlc3"]).astype(float)
    df["is_closed"] = df["close_time"] <= pd.Timestamp(utc_now())
    cols = ["timestamp", "high", "low", "close", "volume", "hlc3",
            "entry_price", "is_closed"]
    return df[cols].sort_values("timestamp")


def fetch_long_share(symbol: str, period: str) -> Optional[pd.DataFrame]:
    """Posicionamiento real de las cuentas top, por vela. Es la mejor fuente
    para repartir el OI nuevo entre longs y shorts; si falla, el llamador cae a
    50/50 (ver build_timeframe)."""
    data = fetch_with_retry(
        f"{BINANCE_API}/futures/data/topLongShortPositionRatio",
        {"symbol": symbol, "period": period, "limit": OI_LIMIT},
    )
    if not data:
        return None
    df = pd.DataFrame(data)
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df["long_share"] = df["longAccount"].astype(float)
    return df[["timestamp", "long_share"]]


# ============================================================================
# CÁLCULO
# ============================================================================

def liquidation_price(entry: np.ndarray, leverage: int, is_long: bool) -> np.ndarray:
    """Precio de liquidación aproximado, vectorizado.

    Misma fórmula que collector.calculate_liquidation_price — si una cambia, la
    otra tiene que cambiar igual. Está duplicada a propósito: este módulo corre
    en su propio cron y no importa collector.py, que al importarse crea
    directorios y se adueña del logging.
    """
    if is_long:
        return entry * (1 - 1 / leverage + MAINTENANCE_MARGIN_RATE)
    return entry * (1 + 1 / leverage - MAINTENANCE_MARGIN_RATE)


def build_timeframe(symbol: str, period: str) -> Optional[Dict]:
    """
    Arma el heatmap de un timeframe. Devuelve None si no se pudo.

    Dos diferencias de fondo con collector.build_heatmap:

      - NO hay filtro de percentil. Toda vela que abrió posiciones deja su
        nivel; el filtro P70 del collector es lo que dejaba su mapa con 8% de
        celdas pintadas.
      - El ancho lo fijan las VELAS, no el OI. Como el OI de Binance sólo
        llega 30 días atrás, el tramo anterior se estima desde el volumen
        (ver el docstring del módulo). `oi_from_col` dice dónde termina la
        estimación y empieza el dato real.
    """
    k_df = fetch_klines(symbol, period)
    if k_df is None or len(k_df) < 10:
        logger.warning(f"{symbol} {period}: sin velas")
        return None

    # LEFT desde las klines, no INNER: las velas sin OI son justamente las que
    # hay que conservar para que el mapa cubra todo el gráfico.
    oi_df = fetch_oi(symbol, period)
    df = k_df.copy()
    if oi_df is not None and len(oi_df) >= 3:
        df = pd.merge(df, oi_df, on="timestamp", how="left")
    else:
        df["open_interest"] = np.nan

    ls_df = fetch_long_share(symbol, period)
    if ls_df is not None:
        df = pd.merge(df, ls_df, on="timestamp", how="left")
        df["long_share"] = df["long_share"].ffill().bfill()
    else:
        df["long_share"] = np.nan
    # Sin dato de posicionamiento no se inventa sesgo: 50/50. En el tramo viejo
    # nunca lo hay — ese endpoint tiene la misma retención de 30 días.
    df["long_share"] = df["long_share"].fillna(0.5)

    df = df.sort_values("timestamp").reset_index(drop=True)
    df["oi_delta"] = df["open_interest"].diff()

    n = len(df)
    if n < 3:
        logger.warning(f"{symbol} {period}: quedaron {n} filas")
        return None

    highs = df["high"].to_numpy()
    lows = df["low"].to_numpy()
    # El precio al que se supone que se abrieron las posiciones de cada vela.
    hlc3 = df["entry_price"].to_numpy()
    long_share = df["long_share"].to_numpy()
    closed = df["is_closed"].to_numpy()
    volume = df["volume"].to_numpy()
    price = float(df["close"].iloc[-1])

    # ── Tamaño de posición abierta por vela: dos fuentes ───────────────────
    # Donde hay OI, el ΔOI positivo. Antes de eso, el volumen escalado para que
    # tenga la misma magnitud que el ΔOI del tramo reciente — sin calibrar, el
    # volumen (que es un orden de magnitud mayor) haría que todo el pasado se
    # viera incandescente y el presente apagado.
    oi_mask = df["open_interest"].notna().to_numpy()
    oi_from_col = int(np.argmax(oi_mask)) if oi_mask.any() else n

    delta = np.nan_to_num(df["oi_delta"].to_numpy())
    size = np.where(delta > 0, delta, 0.0)

    if 0 < oi_from_col < n:
        d_pos = delta[oi_from_col:]
        d_pos = d_pos[d_pos > 0]
        vol_rec = volume[oi_from_col:]
        vol_med = float(np.median(vol_rec)) if len(vol_rec) else 0.0
        factor = (float(np.median(d_pos)) / vol_med) if len(d_pos) and vol_med else 0.0
        size[:oi_from_col] = volume[:oi_from_col] * factor
    elif oi_from_col >= n:
        # Sin nada de OI (par nuevo, o el endpoint caído): el mapa entero es
        # estimación. Se usa el volumen crudo, que al normalizar por percentil
        # en el frontend queda en una escala razonable igual.
        size = volume.copy()

    # Centro de la ventana vertical: el medio del rango RECORRIDO, no el precio
    # actual. Centrar en el precio de ahora deja fuera de pantalla el principio
    # de la ventana cada vez que hubo tendencia — justo cuando más interesa ver
    # de dónde viene el precio.
    hi, lo_ = float(highs.max()), float(lows.min())
    center = (hi + lo_) / 2
    # El span lo manda la escala del timeframe, con un piso: si el precio se
    # movió más que eso, el mapa se ensancha para no cortar la acción al medio.
    span = max(price * SPAN_BY_PERIOD[period], (hi - lo_) * 0.65)
    row_lo = center - span
    step = 2 * span / ROWS

    segments = {f"x{L}": {"long": [], "short": []} for L in LEVERAGES}

    for L in LEVERAGES:
        for is_long in (True, False):
            side = "long" if is_long else "short"
            liq = liquidation_price(hlc3, L, is_long)
            share = long_share if is_long else 1 - long_share
            vol = size * LEVERAGE_WEIGHTS[L] * share
            rows = np.floor((liq - row_lo) / step).astype(int)

            for i in range(1, n):
                # La vela en formación no genera cohortes: su ΔOI todavía no es
                # definitivo. Sí participa como columna de destino.
                if vol[i] <= 0 or not closed[i]:
                    continue
                r = int(rows[i])
                if not 0 <= r < ROWS:
                    continue

                # Primera vela desde i en la que el precio toca el nivel. Basta
                # mirar el low/high de cada vela por separado: el mínimo corrido
                # cruza el nivel exactamente cuando lo cruza algún low suelto.
                hit = lows[i:] <= liq[i] if is_long else highs[i:] >= liq[i]
                end = i + int(np.argmax(hit)) if hit.any() else n
                # Los segmentos de una o dos columnas no se distinguen en
                # pantalla y pesan lo mismo que uno largo en el JSON.
                if end - i < MIN_SEGMENT_LIFE:
                    continue

                segments[f"x{L}"][side].append([r, i, end, round(float(vol[i]), 3)])

    prices = [round(row_lo + step * (r + 0.5), 2) for r in range(ROWS)]
    n_segs = sum(len(s) for sides in segments.values() for s in sides.values())
    logger.debug(
        f"{symbol} {period}: {n} columnas × {ROWS} filas, {n_segs} segmentos, "
        f"ventana ±{100 * span / price:.1f}%, "
        f"{100 * oi_from_col / n:.0f}% del ancho estimado por volumen"
    )

    return {
        "times": [iso_z(t.to_pydatetime()) for t in df["timestamp"]],
        "prices": prices,
        "bucket": round(step, 2),
        "price": round(price, 2),
        # Columna donde arranca el ΔOI real. Todo lo anterior está estimado
        # desde el volumen, y el frontend lo marca.
        "oi_from_col": oi_from_col,
        "segments": segments,
    }


def build_symbol(symbol: str) -> Optional[Dict]:
    """El mapa completo de un símbolo. None si no se pudo armar ninguno."""
    out = {
        "generated_at": iso_z(utc_now()),
        "symbol": symbol,
        "rows": ROWS,
        "leverages": [f"x{L}" for L in LEVERAGES],
        "half_life_days": DECAY_HALF_LIFE_DAYS,
        "timeframes": {},
    }

    for period in PERIODS:
        try:
            tf = build_timeframe(symbol, period)
        except Exception as e:  # noqa: BLE001 — un timeframe no tumba al resto
            logger.error(f"{symbol} {period}: {e!r}")
            tf = None
        if tf:
            out["timeframes"][period] = tf

    if not out["timeframes"]:
        return None

    out["price"] = out["timeframes"][next(iter(out["timeframes"]))]["price"]
    return out


def build_all() -> Dict[str, Dict]:
    """
    Todos los símbolos, en paralelo.

    Cada símbolo es independiente: uno que falle (un par que dejó de cotizar,
    un timeout) no puede impedir que se escriban los demás. Por eso el
    resultado es un dict y no una lista — el llamador escribe lo que haya.
    """
    results: Dict[str, Dict] = {}

    def work(symbol: str) -> None:
        try:
            data = build_symbol(symbol)
        except Exception as e:  # noqa: BLE001
            logger.error(f"{symbol}: {e!r}")
            return
        if data:
            results[symbol] = data
            tfs = len(data["timeframes"])
            segs = sum(
                len(side)
                for tf in data["timeframes"].values()
                for lev in tf["segments"].values()
                for side in lev.values()
            )
            logger.info(f"{symbol}: {tfs}/{len(PERIODS)} timeframes, {segs} segmentos")
        else:
            logger.warning(f"{symbol}: sin datos, se deja el JSON anterior")

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        list(pool.map(work, SYMBOLS))

    return results


def symbol_path(symbol: str) -> Path:
    return DATA_DIR / f"liq_heatmap_{symbol}.json"


def save_json(path: Path, data: Dict):
    """Escritura atómica: primero .tmp, después rename. Evita que el frontend
    lea un JSON a medio escribir."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def main() -> int:
    logger.info("=" * 60)
    t0 = time.time()

    data = build_all()
    if not data:
        logger.error("Ningún símbolo se pudo construir. No se pisa nada.")
        return 1

    total_kb = 0.0
    for symbol, payload in data.items():
        path = symbol_path(symbol)
        save_json(path, payload)
        total_kb += path.stat().st_size / 1024

        # El símbolo principal se escribe TAMBIÉN en la ruta sin sufijo, que es
        # la que ya existía antes de que esto fuera multi-símbolo. Así nada que
        # apunte a /api/liq-heatmap.json se entera del cambio.
        if symbol == PRIMARY_SYMBOL:
            save_json(OUTPUT_PATH, payload)

    # Índice: qué símbolos hay y cuándo se generó cada uno. Es lo que lee el
    # frontend para poblar el selector, en vez de traerse una lista hardcodeada
    # que se desincroniza en cuanto se agrega o saca una moneda.
    index = {
        "generated_at": iso_z(utc_now()),
        "primary": PRIMARY_SYMBOL,
        "symbols": [
            {
                "symbol": s,
                "price": data[s].get("price"),
                "timeframes": sorted(data[s]["timeframes"]),
                "generated_at": data[s]["generated_at"],
            }
            for s in SYMBOLS
            if s in data
        ],
    }
    save_json(INDEX_PATH, index)

    faltantes = [s for s in SYMBOLS if s not in data]
    if faltantes:
        logger.warning(f"sin datos esta corrida: {', '.join(faltantes)}")

    logger.info(
        f"OK: {len(data)}/{len(SYMBOLS)} símbolos, {total_kb:.0f} KB "
        f"en {time.time() - t0:.1f}s -> {DATA_DIR}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
