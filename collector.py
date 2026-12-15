#!/usr/bin/env python3
"""
Liquidation Pools Collector - Binance BTC/USDT

Recolecta Open Interest, estima dónde se abrieron posiciones, proyecta sus
precios de liquidación por apalancamiento, y mantiene un estado acumulado
con decay exponencial y limpieza cuando el precio cruza un nivel.

Corre cada 15 min como cron job. Salida: ~/liq-collector/liq_levels.json

Complemento: liq_listener.py (daemon systemd) escucha el WebSocket forceOrder
y escribe liq_events.jsonl, que este script lee para las liquidaciones reales.
"""

import json
import time
import logging
import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

from binance_cliente import Bloqueado, pedir
import numpy as np
import pandas as pd

# ============================================================================
# CONFIGURACIÓN
# ============================================================================

BINANCE_API = "https://fapi.binance.com"
SYMBOL = "BTCUSDT"
# Apalancamientos de los pools.
#
# x50 y x100 entran porque son los que importan para scalping: sus niveles
# caen a 1-2% del precio, que es la distancia a la que se opera. x3 y x5 se
# siguen calculando pero quedan OCULTOS por defecto en la UI (ver
# LEVERAGE_LEVELS_DESTACADOS): sus niveles están a más del 10% del precio, o
# sea fuera de cualquier operación intradiaria, y ensucian la lectura.
# x3 y x5 se eliminaron del modelo, no sólo de la vista: sus niveles de
# liquidación caen a más del 10% del precio, fuera de cualquier operación
# intradiaria, y su volumen inflaba los percentiles con los que se decide qué
# nivel es "mayor" — distorsionando la clasificación de los que sí importan.
LEVERAGE_LEVELS = [10, 25, 50, 100]
# Tasa de margen de mantenimiento. 0,4% es el tier 1 documentado de BTCUSDT,
# el tier donde cae el apalancamiento alto que este modelo dibuja. El 0,5%
# que había antes no salía de ninguna tabla. Mismo valor que liq_heatmap.py:
# si difieren, los dos mapas ponen el mismo nivel en precios distintos.
SAFETY_MARGIN = 0.004
DECAY_HALF_LIFE_DAYS = 7   # Media vida del volumen acumulado
OI_PERCENTILE = 70         # Sólo períodos con apertura de OI en el top 30%
PERIOD = "4h"              # Timeframe de OI y klines
# Antes había UNA sola constante (HISTORY_LIMIT) compartida por los tres
# fetches de abajo, con el comentario "180 = máximo que da Binance" — falso,
# nadie lo había probado, y además los tres endpoints ni siquiera comparten
# el mismo máximo real. Separados y verificados en vivo el 2026-09-08:
#
#   /fapi/v1/klines                        -> 1500 funciona, 2000 tira -1130
#   /futures/data/openInterestHist         -> 1500 tira -1130; 500 sí, pero
#   /futures/data/topLongShortPositionRatio-> nunca devuelve más de ~186 filas
#                                              (~30 días) pidas lo que pidas —
#                                              es la retención real del
#                                              endpoint, no el parámetro.
#
# Pedirle a los dos de OI/ratio más de lo que aceptan no da más historia, sólo
# rompe el request (400) y tira abajo esos dos datos del ciclo entero.
KLINES_HISTORY_LIMIT = 1500   # ≈ 250 días. Con esto las cohortes vivas dejan
                              # de perderse del heatmap sólo por ser más
                              # viejas que 30 días — ver build_heatmap().
OI_RATIO_HISTORY_LIMIT = 500  # Techo real de Binance para estos dos endpoints
                              # (la data de verdad se corta antes, en ~30 días,
                              # pero pedir 500 nunca falla y trae todo lo que
                              # exista).

# Reparto del OI nuevo entre niveles de apalancamiento.
#
# El retail se concentra en apalancamiento alto. Al sumar x50 y x100 el
# reparto se recalibra conservando la forma: la masa sigue en 10-25x, que es
# donde está el grueso del interés abierto retail, y los extremos pesan menos.
# Los pesos suman 1 y son una suposición, no un dato — nadie publica el
# reparto real de apalancamiento por posición.
# Reparto del OI nuevo entre apalancamientos, renormalizado al sacar x3/x5.
# Siguen siendo una suposición: nadie publica el reparto real por posición.
LEVERAGE_WEIGHTS = {10: 0.33, 25: 0.33, 50: 0.21, 100: 0.13}

# ── Reparto long/short ────────────────────────────────────────────────────
#
# De acá sale el sesgo direccional del modelo entero. Medido el 2026-10-15
# (ver docs/VALIDACION_LIQUIDEZ.md): con el modo `position_ratio` (65% largo
# de media), los barridos detectados salieron 16 long / 0 short. No porque el
# mercado lo pidiera, sino por aritmética: con sesgo largo, cada vela deja más
# volumen en el pool de longs, ese pool supera el filtro de percentil y el de
# shorts no.
#
# Prueba de que el mecanismo es el filtro y no la presión: desactivando el
# percentil, los tres modos dan resultados IDÉNTICOS.
#
#   neutral         50/50. No decide la dirección antes de mirar el precio.
#   position_ratio  cuentas top (lo que había). Sesgo medido: 65%.
#   funding         derivado del funding rate.
#
# Queda en `neutral` por defecto. La muestra (12-16 eventos) no alcanza para
# afirmar que acierte más — el argumento es estructural, no estadístico.
LONG_SHARE_MODE = os.environ.get("LIQ_LONG_SHARE_MODE", "neutral")

# Skew long/short derivado del funding rate. Sólo se usa como FALLBACK si
# falla el endpoint de posicionamiento real (ver fetch_long_short_ratio).
FUNDING_SCALE = 0.0005     # 5 bps de funding = skew máximo
MAX_SKEW = 0.25            # long_share ∈ [0.25, 0.75]

MIN_DECAY_WEIGHT = 0.01    # Debajo de esto la cohorte se descarta

# Heatmap precio × tiempo
# El recorte temporal del heatmap YA NO es un número fijo de columnas: es
# dinámico, arranca en la cohorte viva más vieja (ver build_heatmap). Esta
# constante es sólo el fallback para el caso borde de que ninguna cohorte
# contribuya nada (no debería pasar en producción, cubre el borde igual).
HEATMAP_MIN_CANDLES = 30   # Últimas 30 velas de 4h (= 5 días) si no hay pools
HEATMAP_ROWS = 50          # Filas de precio

# --- Buckets adaptativos por volatilidad --------------------------------
# PRICE_BUCKET/PRICE_RANGE fijos no significan lo mismo con ATR de $400 que
# de $2.000: en calma sobre-agrupan, en pánico sub-agrupan. Se derivan del
# ATR de cada corrida; estos son sólo el fallback si no hay klines
# suficientes para calcularlo, y los multiplicadores/límites del cálculo.
ATR_PERIOD = 14

# Alto del nivel de precio, como FRACCIÓN del precio y no en dólares.
#
# El bucket salía del ATR y terminaba en valores absolutos ($600 medidos en
# producción). Eso tiene dos problemas: en BTC a 80.000 son 0,75% del precio
# y en una alt de $0,19 un bucket de $600 no significa nada — el modelo no
# sobrevive a cambiar de símbolo. Y aunque el ATR se adapte a la volatilidad,
# lo que define si dos niveles son "el mismo nivel" para operar es la
# distancia relativa, no la absoluta.
#
# 0,15% a 80.000 son $120: suficientemente fino para distinguir niveles de
# x50 y x100, que caen a 1-2% del precio.
PRICE_BUCKET_PCT = float(os.environ.get("LIQ_BUCKET_PCT", "0.0015"))

PRICE_BUCKET_FALLBACK = 250
PRICE_RANGE_FALLBACK = 0.40
BUCKET_ATR_MULT = 0.6      # bucket ≈ 60% del ATR de 4h
BUCKET_ROUND_TO = 25       # redondeo a múltiplos de $25, legible en el eje
BUCKET_MIN, BUCKET_MAX = 50, 2000
# range = RANGE_ATR_MULT × (ATR/precio). Recalibrado contra 164 días reales
# de BTC: la mediana de ATR(14,4h)/precio es 1.15%, no el ~0.9% que suponía
# el multiplicador anterior (45). Con 45 y techo 0.60 el rango quedaba
# clampeado en el techo el 33% del tiempo — o sea que un tercio de las
# corridas la "adaptatividad" era una constante disfrazada. Con 35 y techo
# 0.70 la mediana da 40% (el valor que el diseño siempre quiso) y se clampea
# sólo el 7% del tiempo.
RANGE_ATR_MULT = 35
RANGE_MIN, RANGE_MAX = 0.15, 0.70
# El heatmap siempre usó una ventana más angosta que PRICE_RANGE (0.25/0.40
# ≈ 0.625); se mantiene la misma proporción al adaptar.
HEATMAP_RANGE_RATIO = 0.625

# --- Scorecard: ¿los barridos de niveles mayores anticipan reversiones? ---
# Mismo criterio que backtest.py (percentil de volumen, umbral de reversión),
# pero aplicado EN VIVO: el collector corre cada 15 min, no vela por vela,
# así que no puede confirmar "cerró de vuelta en la vela siguiente" como el
# backtest. En cambio, cuando detecta que se cruzó un nivel mayor, lo anota
# como "evaluación pendiente" y la resuelve SCORECARD_HORIZON_HOURS después,
# mirando si el precio revirtió lo suficiente en ese lapso.
MAJOR_PERCENTILE = 80
SCORECARD_HORIZON_HOURS = 24     # ~6 velas de 4h, igual que el backtest
SCORECARD_REVERSAL_TARGET = 0.005
# Era 50 cuando sólo se observaban barridos mayores (P80+). Al ensanchar la
# observación a todos los cruces, 50 se llenaría de menores en semanas y
# desalojaría a los mayores — que son los más escasos y los que más importa
# conservar. 400 a ~3-4 cruces/día es un rolling de ~3-4 meses.
SCORECARD_MAX_LEN = 400

# --- Simulador de cascadas -------------------------------------------------
# Si se barre el pool más cercano, ¿el impacto de precio de ese volumen
# alcanza al siguiente? Modelo de impacto de raíz cuadrada (Kyle /
# Almgren-Chriss) porque es el estándar cuando no hay order book profundo
# real disponible — y no lo hay: se probó el endpoint de profundidad de
# Binance y sólo cubre ±0.37% alrededor del precio (máx 1000 niveles por
# lado), mientras los pools mayores viven a 1.5%-60%. Confluencia con order
# book real, tal como se había planeado, NO es viable con este endpoint.
CASCADE_IMPACT_K = 0.5      # coeficiente de la literatura, NO calibrado contra este mercado
CASCADE_ADV_DAYS = 7        # ventana para el volumen diario promedio
CASCADE_MAX_DEPTH = 8       # tope de niveles por cadena, evita loops patológicos

# --- Zonas de concentración (candidatas a squeeze) -------------------------
# Pregunta distinta a la del simulador de cascada de arriba: no "¿el impacto
# de UN nivel alcanza al siguiente?" (que necesita un modelo de impacto), sino
# "¿cuántos niveles hay amontonados en este tramo, tal vez de apalancamientos
# distintos?" — sin asumir nada sobre si uno empuja al otro. Encontrado a mano
# (2026-08-26): niveles de distinto apalancamiento pueden apilarse muy cerca
# entre sí (ej. $84.175 / $84.825 / $85.475, separados por ~0.8% cada uno) sin
# que el simulador de cascada lo viera, porque a esa distancia su propio
# criterio de impacto no los encadenaba.
CONCENTRATION_MAX_GAP_PCT = 0.015  # separación máx. entre niveles consecutivos, como % del precio

# Ancho máximo de una zona completa, como % del precio.
#
# El agrupamiento sólo miraba la distancia entre niveles CONSECUTIVOS, así que
# una cadena de niveles separados por 1,4% cada uno formaba una sola "zona" de
# 10% de ancho. Eso no es una zona de concentración: es media pantalla pintada
# de un color. Una zona tiene que ser algo a lo que se le pueda poner una
# orden.
CONCENTRATION_MAX_WIDTH_PCT = 0.015

# ── Versión del modelo ────────────────────────────────────────────────────
#
# Hash de los parámetros que determinan QUÉ niveles salen. Viaja en cada
# snapshot y en cada evento del scorecard para que las estadísticas se puedan
# separar por configuración: mezclar eventos de antes y después de un cambio
# promedia dos modelos distintos y no describe a ninguno.
try:
    import model_version as _mv

    MODEL_PARAMS = _mv.parametros_collector(
        long_share_mode=LONG_SHARE_MODE,
        price_bucket_pct=PRICE_BUCKET_PCT,
        leverage_levels=LEVERAGE_LEVELS,
        leverage_weights=LEVERAGE_WEIGHTS,
        decay_half_life_days=DECAY_HALF_LIFE_DAYS,
        oi_percentile=OI_PERCENTILE,
        maintenance_margin_rate=SAFETY_MARGIN,
    )
    MODEL_VERSION = _mv.calcular(MODEL_PARAMS)
except Exception:  # noqa: BLE001 — sin versionado el collector igual corre
    MODEL_PARAMS = {}
    MODEL_VERSION = None

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
OUTPUT_PATH = DATA_DIR / "liq_levels.json"
CACHE_PATH = DATA_DIR / "liq_cache.json"
STATE_PATH = DATA_DIR / "liq_state.json"
LOG_PATH = DATA_DIR / "collector.log"
# Escrito por liq_listener.py, un daemon separado (systemd) que mantiene
# la conexión WebSocket abierta entre ejecuciones de este cron job.
EVENTS_PATH = DATA_DIR / "liq_events.jsonl"

DATA_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH, encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_z(dt: datetime) -> str:
    """ISO 8601 con sufijo Z, siempre en UTC."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))

# ============================================================================
# UTILIDADES DE REQUESTS
# ============================================================================

# Códigos con los que Binance dice "pará": 429 es el aviso, 418 es la IP ya
# baneada, 451 es bloqueo por región. Ninguno se arregla reintentando.
HTTP_PARAR = (418, 429, 451)


def fetch_with_retry(url: str, params: dict = None, max_retries: int = 3) -> Optional[dict]:
    """
    Fetch con backoff exponencial. Retorna None si falla.

    NO reintenta ante 418/429/451.

    El backoff servía para los errores de red, y para esos sigue. Pero ante
    un 418 cada reintento es otro golpe a una IP que Binance ya marcó, y el
    ban escala con la reincidencia: 2 minutos la primera vez, hasta 3 días si
    se insiste. Con varios crons en la misma IP, tres reintentos por script
    por ciclo renuevan el castigo en vez de esperarlo.

    Medido el 2026-10-16: la IP de la VM quedó con `retry-after: 1169` (más
    de 19 minutos) mientras el peso usado era de 5 sobre 2400 — es decir, el
    ban seguía corriendo sin que hiciera falta nada de tráfico. El collector
    perdió la corrida completa de las 19:45.

    Se corta y se devuelve None: el cron vuelve a pasar en minutos, y esa
    espera es más corta que el ban que ahorra.
    """
    ruta = url.split("fapi.binance.com", 1)[-1] if "binance" in url else None
    for attempt in range(max_retries):
        try:
            if ruta:
                return pedir(ruta, params, timeout=10, proceso="collector")
            resp = requests.get(url, params=params, timeout=10)
            resp.raise_for_status()
            return resp.json()
        except Bloqueado as e:
            logger.warning(f"{e}. No se reintenta.")
            return None
        except requests.exceptions.RequestException as e:
            # Después del último intento no hay nada que esperar: dormir acá
            # sólo retrasaba el fallo definitivo sin cambiar el resultado.
            if attempt == max_retries - 1:
                logger.warning(f"Request falló (intento {attempt+1}): {e}")
                break
            wait = 2 ** attempt
            logger.warning(f"Request falló (intento {attempt+1}): {e}. Reintentando en {wait}s...")
            time.sleep(wait)
    logger.error(f"Falló después de {max_retries} intentos: {url}")
    return None

# ============================================================================
# FETCH DE DATOS BINANCE
# ============================================================================

def fetch_open_interest_history(limit: int = OI_RATIO_HISTORY_LIMIT) -> Optional[pd.DataFrame]:
    """
    Histórico de Open Interest en velas de 4h (máx 30 días en Binance).

    OJO: el endpoint /futures/data/openInterestHist devuelve el campo
    'sumOpenInterest' (BTC) y 'sumOpenInterestValue' (USDT), NO 'openInterest'
    — ese nombre lo usa /fapi/v1/openInterest, que es sólo el valor actual.
    """
    url = f"{BINANCE_API}/futures/data/openInterestHist"
    params = {"symbol": SYMBOL, "period": PERIOD, "limit": limit}

    data = fetch_with_retry(url, params)
    if not data:
        logger.warning("No se pudo obtener OI histórico")
        return None

    df = pd.DataFrame(data)
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df["open_interest"] = df["sumOpenInterest"].astype(float)
    df["open_interest_value"] = df["sumOpenInterestValue"].astype(float)
    return df[["timestamp", "open_interest", "open_interest_value"]].sort_values("timestamp")


def fetch_klines(limit: int = KLINES_HISTORY_LIMIT) -> Optional[pd.DataFrame]:
    """
    Klines de 4h: necesarias para el precio de entrada y para saber si el
    precio ya cruzó (y por lo tanto liquidó) un nivel.

    Devuelve además `is_closed`, comparando close_time contra ahora. La última
    vela que da /klines sin endTime está SIEMPRE en formación, y esa distinción
    importa en dos lugares distintos:
      - las cohortes nuevas no pueden derivarse de ella (su ΔOI todavía no es
        definitivo, y el dedup por cohort_key congelaría el valor parcial);
      - el watermark de update_extremes tiene que quedarse en la última vela
        CERRADA, o cada vela se lee una sola vez, a los pocos minutos de abrir.
    Se calcula por close_time y no como "la última fila" para que siga siendo
    correcto si alguna vez Binance devuelve sólo velas cerradas.
    """
    url = f"{BINANCE_API}/fapi/v1/klines"
    params = {"symbol": SYMBOL, "interval": PERIOD, "limit": limit}

    data = fetch_with_retry(url, params)
    if not data:
        logger.warning("No se pudo obtener klines")
        return None

    df = pd.DataFrame(data, columns=[
        "timestamp", "open", "high", "low", "close", "volume",
        "close_time", "quote_volume", "trades", "taker_buy_vol",
        "taker_buy_quote_vol", "ignore"
    ])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df["close_time"] = pd.to_datetime(df["close_time"], unit="ms", utc=True)
    df[["open", "high", "low", "close", "volume"]] = \
        df[["open", "high", "low", "close", "volume"]].astype(float)
    df["is_closed"] = df["close_time"] <= pd.Timestamp(utc_now())
    # Precio típico: proxy del precio medio de entrada durante la vela
    df["hlc3"] = (df["high"] + df["low"] + df["close"]) / 3
    cols = ["timestamp", "open", "high", "low", "close", "volume", "hlc3", "is_closed"]
    return df[cols].sort_values("timestamp")


def fetch_funding_rate() -> float:
    """
    Último funding rate. Sirve para inferir el sesgo long/short del mercado:
    funding positivo => los longs le pagan a los shorts => hay más longs.

    OJO: el campo es 'fundingTime', no 'fundTime'.
    """
    url = f"{BINANCE_API}/fapi/v1/fundingRate"
    params = {"symbol": SYMBOL, "limit": 8}  # últimas ~24h (funding cada 8h)

    data = fetch_with_retry(url, params)
    if not data:
        logger.warning("No se pudo obtener funding rate. Asumiendo 0 (neutral).")
        return 0.0

    rates = [float(d["fundingRate"]) for d in data]
    return float(np.mean(rates))


def fetch_long_short_history(limit: int = OI_RATIO_HISTORY_LIMIT) -> Optional[pd.DataFrame]:
    """
    Serie histórica de la fracción de posiciones long entre traders "top"
    (por tamaño de posición, no por cantidad de cuentas) — dato REAL de
    Binance, no inferido.

    Reemplaza a long_share_from_funding() como fuente principal: el funding
    rate es una señal indirecta y ruidosa del desbalance del mercado; esto es
    el desbalance mismo, medido. Se usa la posición (no la cuenta) porque nos
    interesa cuánto VOLUMEN está de cada lado, que es lo que alimenta a los
    pools — un trader con 50 BTC pesa lo que pesa, no lo mismo que uno con 0.01.

    Se pide la SERIE y no sólo el último valor porque cada cohorte tiene que
    repartirse con el sentimiento de SU vela, no con el de hoy: aplicar el
    long_share actual a 30 días de historia reescribe el pasado, y hacía que
    el heatmap contara una historia distinta de la de los pools.
    """
    url = f"{BINANCE_API}/futures/data/topLongShortPositionRatio"
    params = {"symbol": SYMBOL, "period": PERIOD, "limit": limit}

    data = fetch_with_retry(url, params)
    if not data:
        logger.warning("No se pudo obtener ratio long/short real. Fallback a funding.")
        return None

    try:
        df = pd.DataFrame(data)
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
        df["long_share"] = df["longAccount"].astype(float)
        return df[["timestamp", "long_share"]].sort_values("timestamp")
    except (KeyError, ValueError) as e:
        logger.warning(f"Ratio long/short con formato inesperado: {e}")
        return None


def fetch_current_price() -> Optional[float]:
    """Precio actual de BTC/USDT perpetual."""
    url = f"{BINANCE_API}/fapi/v1/ticker/price"
    params = {"symbol": SYMBOL}

    data = fetch_with_retry(url, params)
    if not data:
        return None
    return float(data["price"])

def compute_atr(klines_df: pd.DataFrame, period: int = ATR_PERIOD) -> Optional[float]:
    """
    ATR simple (SMA del True Range) en USDT, sobre velas de 4h.

    True Range = max(high-low, |high-close_prev|, |low-close_prev|). Captura
    gaps entre velas, no sólo el rango intra-vela — importante en cripto,
    que no cierra nunca y puede saltar entre velas de 4h.
    """
    if klines_df is None or len(klines_df) < period + 1:
        return None

    prev_close = klines_df["close"].shift(1)
    tr = pd.concat([
        klines_df["high"] - klines_df["low"],
        (klines_df["high"] - prev_close).abs(),
        (klines_df["low"] - prev_close).abs(),
    ], axis=1).max(axis=1)

    atr = tr.tail(period).mean()
    return float(atr) if pd.notna(atr) else None


def adaptive_bucket_and_range(atr: Optional[float], current_price: float) -> tuple:
    """
    Deriva PRICE_BUCKET y PRICE_RANGE del ATR de la corrida. Con poca
    volatilidad, buckets finos y rango angosto (más resolución donde hay
    señal); con mucha, buckets gruesos y rango amplio (evita ruido de
    sobre-fragmentar niveles que en la práctica son el mismo).
    """
    if atr is None or atr <= 0:
        return PRICE_BUCKET_FALLBACK, PRICE_RANGE_FALLBACK

    # El bucket es un porcentaje del precio; el ATR ya no lo define. Se
    # redondea para que el eje quede legible, pero el redondeo nunca lo deja
    # en cero (una alt de $0,19 tiene un bucket de fracciones de centavo).
    bucket_crudo = current_price * PRICE_BUCKET_PCT
    if bucket_crudo >= BUCKET_ROUND_TO:
        bucket = round(bucket_crudo / BUCKET_ROUND_TO) * BUCKET_ROUND_TO
    else:
        # Para precios chicos se conservan tres cifras significativas.
        import math as _math
        exp = _math.floor(_math.log10(bucket_crudo)) if bucket_crudo > 0 else 0
        paso = 10 ** (exp - 2)
        bucket = round(bucket_crudo / paso) * paso
    bucket = float(np.clip(bucket, 1e-8, BUCKET_MAX))

    range_frac = (atr / current_price) * RANGE_ATR_MULT
    range_frac = float(np.clip(range_frac, RANGE_MIN, RANGE_MAX))

    return bucket, range_frac

# ============================================================================
# LÓGICA DE POOLS DE LIQUIDACIÓN
# ============================================================================

def calculate_liquidation_price(entry_price: float, leverage: int, is_long: bool) -> float:
    """
    Precio al que una posición apalancada queda liquidada.

    LONG:  liq = entry * (1 - 1/L + margen)   -> por DEBAJO de la entrada
    SHORT: liq = entry * (1 + 1/L - margen)   -> por ENCIMA de la entrada

    Con L=10 y entrada 78.000: long liq = 78.000 * 0.905 = 70.590
                               short liq = 78.000 * 1.095 = 85.410

    A mayor apalancamiento, menor el movimiento necesario para liquidar,
    por eso los niveles x25 se apiñan cerca del precio y los x3 quedan lejos.
    El margen de 0.5% aproxima fees + maintenance margin de Binance.
    """
    if is_long:
        return entry_price * (1 - 1 / leverage + SAFETY_MARGIN)
    return entry_price * (1 + 1 / leverage - SAFETY_MARGIN)


def long_share_from_funding(funding_rate: float) -> float:
    """
    Convierte el funding rate en la fracción del OI nuevo que son longs.

    funding = 0      -> 0.50 (mercado equilibrado)
    funding = +5bps  -> 0.75 (fuertemente long)
    funding = -5bps  -> 0.25 (fuertemente short)
    """
    skew = np.clip(funding_rate / FUNDING_SCALE, -1.0, 1.0) * MAX_SKEW
    return float(0.5 + skew)


def build_new_cohorts(
    oi_df: pd.DataFrame,
    klines_df: pd.DataFrame,
    long_share: float,
    ls_df: Optional[pd.DataFrame] = None,
) -> List[Dict]:
    """
    Convierte el histórico de OI en "cohortes": grupos de posiciones abiertas
    en un mismo período, con su precio de entrada, lado y apalancamiento.

    PASO A PASO:

    1. Merge OI + klines por timestamp. Cada fila = una vela de 4h con su
       Open Interest al cierre y su rango de precio.

    2. ΔOI = OI(t) - OI(t-1). Esto es la clave: el OI *total* alto no dice
       que se abrieron posiciones a ese precio — dice que hay posiciones
       abiertas de antes. Las posiciones NUEVAS son el *incremento*.
       Sólo nos quedamos con ΔOI > 0 (apertura neta).

    3. Filtro de significancia: percentil 70 de ΔOI. Nos quedamos con las
       velas donde de verdad entró tamaño, que son las que dejan pools.

    4. Precio de entrada = hlc3 de la vela (precio típico del período).

    5. Reparto long/short con el ratio real de posicionamiento de LA VELA
       (ls_df). Si esa serie no está disponible, se cae al escalar
       `long_share` que resuelve el llamador (dato actual, o funding).

    6. Reparto por apalancamiento según LEVERAGE_WEIGHTS.

    La vela en formación queda EXCLUIDA de generar cohortes: su ΔOI todavía
    no es definitivo y el dedup por cohort_key congelaría para siempre ese
    valor parcial. Sí participa del cálculo de extremos, donde su rango
    parcial es información legítima.

    Resultado: una cohorte por (vela, apalancamiento, lado), con su volumen
    en BTC y su precio de liquidación proyectado.
    """
    if oi_df is None or klines_df is None or len(oi_df) < 3:
        return []

    df = pd.merge(oi_df, klines_df, on="timestamp", how="inner").sort_values("timestamp")
    if len(df) < 3:
        logger.warning("Merge OI+klines dejó muy pocas filas")
        return []

    # Sentimiento por vela; ffill/bfill cubre huecos puntuales de la serie
    if ls_df is not None:
        df = pd.merge(df, ls_df, on="timestamp", how="left")
        df["long_share"] = df["long_share"].ffill().bfill()
    else:
        df["long_share"] = np.nan
    df["long_share"] = df["long_share"].fillna(long_share)

    # 2. Apertura neta de posiciones por período
    df["oi_delta"] = df["open_interest"].diff()
    # El percentil se calcula sólo sobre velas cerradas: el ΔOI parcial de la
    # vela en curso es sistemáticamente chico y bajaría el umbral.
    opened = df[(df["oi_delta"] > 0) & df["is_closed"]].copy()
    if opened.empty:
        logger.warning("No hay períodos cerrados con apertura neta de OI")
        return []

    # 3. Sólo aperturas significativas
    threshold = opened["oi_delta"].quantile(OI_PERCENTILE / 100)
    significant = opened[opened["oi_delta"] >= threshold]
    if significant.empty:
        return []

    # Extremos de precio DESDE cada vela hasta el presente, calculados hacia
    # atrás: el mínimo/máximo que vio una cohorte abierta en la vela i es el
    # de las velas i..final. Sin esto, una cohorte nueva heredaría el rango
    # de precio de los 30 días previos a su apertura y se marcaría como
    # liquidada por un movimiento que ocurrió antes de que existiera.
    df["low_since"] = df["low"][::-1].cummin()[::-1]
    df["high_since"] = df["high"][::-1].cummax()[::-1]
    significant = df.loc[significant.index]

    cohorts = []
    for _, row in significant.iterrows():
        entry_price = float(row["hlc3"])
        new_oi = float(row["oi_delta"])
        opened_at = row["timestamp"].to_pydatetime()
        row_long_share = float(row["long_share"])

        for leverage, weight in LEVERAGE_WEIGHTS.items():
            # 6. El OI nuevo de esta vela se reparte entre apalancamientos
            #    y entre lados.
            for is_long, side_share in ((True, row_long_share), (False, 1 - row_long_share)):
                volume = new_oi * weight * side_share
                if volume <= 0:
                    continue
                cohorts.append({
                    "opened_at": iso_z(opened_at),
                    "entry_price": round(entry_price, 2),
                    "leverage": leverage,
                    "side": "long" if is_long else "short",
                    "liq_price": round(
                        calculate_liquidation_price(entry_price, leverage, is_long), 2
                    ),
                    "volume": round(volume, 4),
                    # Extremos de precio vistos desde que se abrió la cohorte.
                    # Se inicializan con las velas posteriores y se van
                    # actualizando en cada corrida.
                    "low_since": float(row["low_since"]),
                    "high_since": float(row["high_since"]),
                })

    return cohorts


def decay_weight(opened_at: datetime, now: datetime) -> float:
    """
    Decay exponencial: peso = 0.5 ^ (edad_en_días / media_vida)

    A los 7 días una cohorte pesa la mitad, a los 14 un cuarto, etc.
    Modela que las posiciones viejas se cierran, se ajustan o agregan margen,
    así que su pool de liquidación se va disolviendo.
    """
    age_days = (now - opened_at).total_seconds() / 86400
    if age_days < 0:
        return 1.0
    return float(0.5 ** (age_days / DECAY_HALF_LIFE_DAYS))


def cohort_key(c: Dict) -> str:
    """Identidad de una cohorte, para no contarla dos veces entre corridas."""
    return f"{c['opened_at']}|{c['leverage']}|{c['side']}"


def update_extremes(state: Dict, klines_df: pd.DataFrame) -> None:
    """
    Actualiza low_since / high_since de cada cohorte con las velas nuevas
    desde la última corrida. Necesario para saber si el precio ya tocó
    (y por lo tanto ejecutó) un nivel de liquidación.

    Dos detalles que parecen cosméticos y no lo son:

    1. El watermark apunta a la última vela CERRADA, no a la última vela que
       devolvió la API. Guardarlo en la vela en formación era un bug real: la
       corrida siguiente la excluía con `>` y, cuando esa vela por fin
       cerraba, el watermark ya había saltado a la siguiente. Resultado: cada
       vela se leía UNA sola vez, a los minutos de abrir. Medido contra velas
       de 15m: se veía el 25% del rango real de cada vela de 4h. Los cruces
       se detectaban tarde y quedaban pools fantasma en el mapa. Y cuanto más
       puntual el cron, peor — saltearse una vela entera la leía completa.

    2. La comparación es `>=`, no `>`: hay que volver a leer la vela del
       watermark, que la vez anterior estaba a medio formar. Re-leerla es
       idempotente (esto es un min y un max), así que el costo es cero.
    """
    if klines_df is None or klines_df.empty:
        return

    last_seen = state.get("last_kline_ts")
    if last_seen:
        cutoff = parse_iso(last_seen)
        fresh = klines_df[klines_df["timestamp"] >= cutoff]
    else:
        fresh = klines_df

    if not fresh.empty:
        new_low = float(fresh["low"].min())
        new_high = float(fresh["high"].max())
        for c in state["cohorts"]:
            c["low_since"] = min(c["low_since"], new_low)
            c["high_since"] = max(c["high_since"], new_high)

    closed = klines_df[klines_df["is_closed"]]
    if not closed.empty:
        state["last_kline_ts"] = iso_z(closed["timestamp"].max().to_pydatetime())


def prune_cohorts(state: Dict, now: datetime) -> Dict[str, int]:
    """
    Limpia el estado:
      - CRUZADAS: si el precio ya tocó el nivel, esas posiciones ya fueron
        liquidadas. El pool desapareció, no se dibuja más.
      - EVAPORADAS: decay por debajo del mínimo (≈46 días).

    Las cruzadas se anotan en 'retired' (lápidas). Sin eso, la corrida
    siguiente las vuelve a derivar del mismo histórico de OI —que sigue
    conteniendo esas velas— y el pool resucita inflando el volumen.

    Devuelve también la lista de cohortes cruzadas (no sólo el conteo): el
    scorecard las necesita para decidir cuáles eran "mayores" y merecen
    quedar en observación.
    """
    kept, crossed_cohorts, expired = [], [], 0
    retired = set(state.get("retired", []))

    for c in state["cohorts"]:
        # Un long se liquida cuando el precio CAE hasta su nivel
        # Un short se liquida cuando el precio SUBE hasta su nivel
        is_crossed = (
            (c["side"] == "long" and c["low_since"] <= c["liq_price"]) or
            (c["side"] == "short" and c["high_since"] >= c["liq_price"])
        )
        if is_crossed:
            crossed_cohorts.append(c)
            retired.add(cohort_key(c))
            continue

        if decay_weight(parse_iso(c["opened_at"]), now) < MIN_DECAY_WEIGHT:
            expired += 1
            continue

        kept.append(c)

    # Las lápidas sólo importan mientras Binance siga sirviendo esa vela
    # en el histórico de OI (30 días). Más viejas, se descartan.
    cutoff = now - timedelta(days=35)
    state["retired"] = sorted(
        k for k in retired if parse_iso(k.split("|")[0]) >= cutoff
    )
    state["cohorts"] = kept
    return {
        "crossed": len(crossed_cohorts),
        "expired": expired,
        "kept": len(kept),
        "crossed_cohorts": crossed_cohorts,
    }


# ============================================================================
# SCORECARD: ¿los barridos de niveles mayores anticipan reversiones?
# ============================================================================

def register_pending_evaluations(
    state: Dict,
    crossed_cohorts: List[Dict],
    all_volumes: List[float],
    major_threshold: float,
    current_price: float,
    now: datetime,
    skip_keys: Optional[set] = None,
    regimen: Optional[str] = None,
) -> List[Dict]:
    """
    TODA cohorte recién cruzada entra en observación (con su percentil de
    volumen como etiqueta): se evalúa SCORECARD_HORIZON_HOURS después,
    mirando si el precio efectivamente revirtió. reference_price es el precio
    actual en el momento de la detección — una aproximación razonable a
    "dónde estaba el precio cuando esto se confirmó", dado que el collector
    corre cada 15 min y no puede saber la vela exacta de cruce como sí hace
    el backtest.

    Devuelve TODAS las entradas agregadas; el que llama filtra las mayores
    (is_major, P80+) para publicarlas como "new_major_sweeps" — el disparador
    de Setup B en signal_tracker.py NO cambia con el ensanchamiento del
    scorecard: sigue operando sólo niveles mayores. Lo que cambia es qué se
    OBSERVA para juntar evidencia. sweep_extreme es el low_since/high_since
    de la cohorte en el momento del cruce: aproxima "hasta dónde llegó el
    barrido", que el stop de Setup B necesita.

    skip_keys son las cohortes DERIVADAS EN ESTA MISMA CORRIDA. Se excluyen
    porque el umbral de significancia de ΔOI se mueve entre corridas: una vela
    vieja puede calificar hoy por primera vez, generar una cohorte que ya nace
    cruzada, y salir publicada como "barrido nuevo". Setup B abriría entonces
    contra una liquidación de hace semanas. Un barrido sólo es noticia si la
    cohorte existía antes de que el precio la cruzara.
    """
    pending = state.setdefault("pending_evaluations", [])
    skip_keys = skip_keys or set()
    sorted_vols = sorted(all_volumes) if all_volumes else []
    added = []
    for c in crossed_cohorts:
        if cohort_key(c) in skip_keys:
            continue
        # Percentil del volumen de esta cohorte dentro del mapa de esta
        # corrida. Antes acá había un `continue` para todo lo sub-P80: se
        # tiraba el 80% de la evidencia ANTES de saber si el volumen del
        # nivel importa para la predicción. Con niveles grandes lejos del
        # precio, eso dejaba al scorecard acumulando ~1-2 evaluaciones por
        # mes — más de un año para juntar una muestra testeable. Ahora se
        # observa TODO cruce y se filtra al analizar, no al recolectar.
        if sorted_vols:
            rank = sum(1 for v in sorted_vols if v <= c["volume"])
            volume_percentile = round(100.0 * rank / len(sorted_vols), 1)
        else:
            volume_percentile = None
        entry = {
            "detected_at": iso_z(now),
            "resolves_at": iso_z(now + timedelta(hours=SCORECARD_HORIZON_HOURS)),
            "side": c["side"],
            "leverage": c["leverage"],
            "volume": round(c["volume"], 4),
            "volume_percentile": volume_percentile,
            "is_major": c["volume"] >= major_threshold,
            "reference_price": round(current_price, 2),
            # Régimen al momento del barrido, no al de la resolución: lo que
            # importa es en qué mercado se disparó la señal.
            "regimen": regimen,
            # Y con qué modelo se detectó: un barrido de antes de cambiar el
            # reparto long/short no es comparable con uno de después.
            "model_version": MODEL_VERSION,
            "liq_price": c["liq_price"],
            "sweep_extreme": c["low_since"] if c["side"] == "long" else c["high_since"],
        }
        pending.append(entry)
        added.append(entry)
    return added


def reversal_race(window: pd.DataFrame, ref: float, side: str, target: float) -> Dict:
    """
    ¿Llegó primero la excursión FAVORABLE o la ADVERSA?

    Esta función existe porque el criterio anterior — "el precio tocó
    +target en algún momento del horizonte" — no distinguía señal de ruido.
    Medido sobre 493 ventanas de 24h tomadas al azar, sin ningún barrido de
    por medio, BTC toca +0.5% el 79% de las veces y -0.5% el 74%. Un
    scorecard con ese criterio marca ~75% de acierto sin tener nada de edge:
    estaba midiendo la volatilidad de BTC, no el valor predictivo del mapa.

    Exigir que la favorable llegue ANTES que la adversa convierte esto en una
    carrera simétrica, con tasa base ~50% — un benchmark contra el que un
    número sí significa algo.

    Empate dentro de la misma vela (ambos umbrales tocados en la misma vela
    de 4h): cuenta como fallo. No hay forma de saber el orden con esta
    granularidad, y el pesimismo es el único sesgo que no infla el resultado.

    Devuelve además mfe/mae (excursión máxima favorable y adversa del período
    completo) como contexto: sirven para ver CUÁNTO se movió, no sólo si ganó.
    """
    favorable_up = (side == "long")  # cohorte long barrida -> se espera rebote
    up_target = ref * (1 + target)
    down_target = ref * (1 - target)

    hit = False
    for _, c in window.iterrows():
        up_hit = c["high"] >= up_target
        down_hit = c["low"] <= down_target
        fav = up_hit if favorable_up else down_hit
        adv = down_hit if favorable_up else up_hit
        if adv:
            break        # la adversa llegó primero, o empataron: fallo
        if fav:
            hit = True
            break

    hi = float(window["high"].max())
    lo = float(window["low"].min())
    mfe = (hi - ref) / ref if favorable_up else (ref - lo) / ref
    mae = (ref - lo) / ref if favorable_up else (hi - ref) / ref

    return {"hit": hit, "mfe": round(float(mfe), 5), "mae": round(float(mae), 5)}


def resolve_pending_evaluations(state: Dict, klines_df: Optional[pd.DataFrame], now: datetime) -> None:
    """
    Resuelve evaluaciones cuyo horizonte ya pasó, con el criterio de
    reversal_race: ¿la reversión esperada llegó antes que el movimiento en
    contra? Actualiza el scorecard rodante (últimas SCORECARD_MAX_LEN).

    Si todavía no hay velas nuevas para juzgar una evaluación vencida, se la
    deja pendiente una corrida más en vez de forzar un veredicto sin datos.
    """
    pending = state.get("pending_evaluations", [])
    scorecard = state.setdefault("scorecard", [])
    still_pending = []

    for p in pending:
        if now < parse_iso(p["resolves_at"]):
            still_pending.append(p)
            continue

        if klines_df is None or klines_df.empty:
            still_pending.append(p)
            continue

        detected_at = parse_iso(p["detected_at"])
        window = klines_df[klines_df["timestamp"] >= detected_at]
        if window.empty:
            still_pending.append(p)
            continue

        race = reversal_race(window, p["reference_price"], p["side"], SCORECARD_REVERSAL_TARGET)
        scorecard.append({
            "resolved_at": iso_z(now),
            "side": p["side"],
            "leverage": p["leverage"],
            # El percentil viaja hasta el scorecard resuelto: es la etiqueta
            # que va a permitir, con muestra acumulada, preguntar si los
            # barridos de niveles grandes predicen mejor que los chicos — en
            # vez de haberlo decidido a priori tirando los chicos.
            "volume_percentile": p.get("volume_percentile"),
            "is_major": p.get("is_major", True),
            "regimen": p.get("regimen"),
            "model_version": p.get("model_version"),
            **race,
        })

    state["pending_evaluations"] = still_pending
    state["scorecard"] = scorecard[-SCORECARD_MAX_LEN:]


def unconditional_base_rate(
    klines_df: Optional[pd.DataFrame], horizon_candles: int, target: float
) -> Dict[str, Optional[float]]:
    """
    ¿Con qué frecuencia gana la carrera cada lado SIN ninguna señal de por
    medio? Es el número contra el que hay que leer el hit_rate del scorecard.

    Tentador suponer 50% por simetría, y es incorrecto: la carrera tiene TRES
    resultados, no dos — favorable primero, adversa primero, o ninguna de las
    dos dentro del horizonte. El reparto además depende del régimen. Medido
    sobre el mismo histórico que estamos mirando da una comparación honesta;
    asumido, no.
    """
    if klines_df is None or len(klines_df) < horizon_candles + 2:
        return {"long": None, "short": None}

    closes = klines_df["close"].to_numpy()
    highs = klines_df["high"].to_numpy()
    lows = klines_df["low"].to_numpy()
    n = len(closes)
    out: Dict[str, Optional[float]] = {}

    for label, favorable_up in (("long", True), ("short", False)):
        wins = total = 0
        for i in range(n - horizon_candles - 1):
            ref = closes[i]
            up_t, dn_t = ref * (1 + target), ref * (1 - target)
            won = False
            for k in range(i + 1, i + horizon_candles + 1):
                up_hit = highs[k] >= up_t
                dn_hit = lows[k] <= dn_t
                adv = dn_hit if favorable_up else up_hit
                fav = up_hit if favorable_up else dn_hit
                if adv:
                    break
                if fav:
                    won = True
                    break
            wins += won
            total += 1
        out[label] = round(wins / total, 4) if total else None

    return out


def regimen_btc(klines_df: Optional[pd.DataFrame]) -> Optional[str]:
    """
    Sesgo de BTC en 4h: precio contra la media de 50 velas.

    La misma señal puede andar en tendencia y fallar en rango, y promediarlas
    tapa las dos. Se guarda EN EL EVENTO y no se recalcula después, porque lo
    que importa es el régimen que había cuando la señal se disparó, no el de
    hoy.
    """
    if klines_df is None or len(klines_df) < 50:
        return None
    cierres = klines_df["close"].tail(50)
    media = float(cierres.mean())
    precio = float(cierres.iloc[-1])
    if not media:
        return None
    dist = 100 * (precio - media) / media
    return "alcista" if dist > 1 else "bajista" if dist < -1 else "lateral"


def veredicto_senal(state: Dict, base_rates: Dict) -> Optional[Dict]:
    """
    Evalúa el scorecard con el marco común (signal_scorecard) y devuelve el
    veredicto que la UI muestra como badge.

    Lo importante que agrega sobre el hit_rate suelto es el n EFECTIVO: los
    eventos que caen el mismo día y para el mismo lado comparten movimiento de
    mercado y no son observaciones independientes. Medido el 2026-10-15, 89
    eventos del scorecard ocurrieron en 11 días: n efectivo 13, p = 0,267.
    Con eso, un 23,6% contra una base de 39,9% NO demuestra que la señal falle.
    """
    try:
        import signal_scorecard as S
    except ImportError:
        return None

    eventos = [
        {
            "acierto": bool(e.get("hit")),
            "direccion": e.get("side"),
            "fecha": (e.get("resolved_at") or "")[:10],
            "regimen": e.get("regimen"),
        }
        for e in (state.get("scorecard") or [])
        if e.get("hit") is not None
    ]
    if not eventos:
        return None

    base = base_rates if isinstance(base_rates, dict) else 0.5
    return S.evaluar(eventos, base, nombre="barridos de pools")


def scorecard_summary(state: Dict, klines_df: Optional[pd.DataFrame] = None) -> Dict:
    """
    Resumen para publicar en metadata: n resuelto, hit_rate, cuántas
    evaluaciones siguen esperando su horizonte, y — explícito, para que nadie
    lea el hit_rate sin contexto — la tasa base medida contra la que hay que
    compararlo, ya ponderada por la mezcla de lados que tienen los eventos
    realmente resueltos.
    """
    sc = state.get("scorecard", [])
    n = len(sc)
    horizon_candles = max(1, SCORECARD_HORIZON_HOURS // 4)
    base_rate = unconditional_base_rate(klines_df, horizon_candles, SCORECARD_REVERSAL_TARGET)

    summary = {
        "n": n,
        "hit_rate": None,
        # Desglose por tamaño de nivel: el scorecard ahora observa TODOS los
        # cruces, así que el hit_rate global mezcla mayores y menores. Los
        # mayores (P80+, lo único que se observaba antes y lo único que
        # dispara Setup B) se reportan aparte para que el número que importa
        # a la estrategia no quede diluido en el agregado.
        "n_major": 0,
        "hit_rate_major": None,
        "criterion": "mfe_before_mae",
        "target": SCORECARD_REVERSAL_TARGET,
        "horizon_hours": SCORECARD_HORIZON_HOURS,
        "base_rate_by_side": base_rate,
        "base_rate": None,
        "pending": len(state.get("pending_evaluations", [])),
    }
    if n == 0:
        return summary

    summary["hit_rate"] = round(sum(1 for s in sc if s["hit"]) / n, 4)

    majors = [s for s in sc if s.get("is_major")]
    summary["n_major"] = len(majors)
    if majors:
        summary["hit_rate_major"] = round(sum(1 for s in majors if s["hit"]) / len(majors), 4)

    sides = [s["side"] for s in sc]
    weighted = [base_rate[s] for s in sides if base_rate.get(s) is not None]
    if weighted:
        summary["base_rate"] = round(sum(weighted) / len(weighted), 4)

    return summary


def aggregate_pools(
    state: Dict,
    current_price: float,
    now: datetime,
    price_bucket: int,
    price_range: float,
) -> Dict[str, List[Dict]]:
    """
    Colapsa las cohortes en el output final: por apalancamiento, agrupadas
    en buckets de precio, con el volumen ya afectado por decay.

    {"x3": [{"price": 77000, "volume": 150.2, "side": "long"}, ...], ...}

    price_bucket y price_range vienen del ATR de la corrida (ver
    adaptive_bucket_and_range) — no son constantes fijas.
    """
    lo, hi = current_price * (1 - price_range), current_price * (1 + price_range)
    pools: Dict[str, List[Dict]] = {}

    for leverage in LEVERAGE_LEVELS:
        rows = []
        for c in state["cohorts"]:
            if c["leverage"] != leverage:
                continue
            if not (lo <= c["liq_price"] <= hi):
                continue
            w = decay_weight(parse_iso(c["opened_at"]), now)
            rows.append({
                "bucket": int(c["liq_price"] // price_bucket),
                "side": c["side"],
                "volume": c["volume"] * w,
            })

        if not rows:
            pools[f"x{leverage}"] = []
            continue

        df = pd.DataFrame(rows)
        agg = df.groupby(["bucket", "side"], as_index=False)["volume"].sum()
        # El precio del nivel es el CENTRO del bucket, no un valor arbitrario
        agg["price"] = agg["bucket"] * price_bucket + price_bucket / 2

        levels = [
            {
                "price": round(float(r["price"]), 2),
                "volume": round(float(r["volume"]), 4),
                "side": r["side"],
            }
            for _, r in agg.iterrows()
            if r["volume"] > 0
        ]
        levels.sort(key=lambda x: x["price"])
        pools[f"x{leverage}"] = levels

    return pools


def magnet_score(pools: Dict[str, List[Dict]], current_price: float, d0: float = 0.02) -> Dict:
    """
    Score de imán: hacia dónde tira la liquidez cercana, ponderando cada
    nivel por volumen Y cercanía (modelo de gravedad, peso ∝ 1/(1+d/d0)²).

    El desbalance simple (arriba - abajo) trata igual un pool a 3% que uno a
    30%, y no es lo mismo: el de 3% es el que el precio puede alcanzar en
    horas. Este score sí distingue eso.

    score > 0: la liquidez cercana tira hacia arriba (más shorts para barrer
               cerca). score < 0: tira hacia abajo. Rango [-1, 1].

    pull_up / pull_down son las magnitudes SIN normalizar (la puja bruta de
    cada lado) — score es su diferencia relativa. Con pull_up=pull_down=0
    (ningún pool en rango) el score es 0 por convención, no indefinido.
    """
    pull_up = 0.0
    pull_down = 0.0

    for levels in pools.values():
        for lvl in levels:
            d = abs(lvl["price"] - current_price) / current_price
            w = lvl["volume"] / (1 + d / d0) ** 2
            if lvl["price"] > current_price:
                pull_up += w
            else:
                pull_down += w

    total = pull_up + pull_down
    score = (pull_up - pull_down) / total if total > 0 else 0.0

    return {
        "score": round(score, 4),
        "pull_up": round(pull_up, 2),
        "pull_down": round(pull_down, 2),
    }


def compute_sigma_daily_and_adv(klines_df: Optional[pd.DataFrame]) -> Tuple[Optional[float], Optional[float]]:
    """
    Volatilidad diaria y volumen diario promedio, insumos del simulador de
    cascadas. Sólo hay velas de 4h, así que:
      - sigma_daily: desvío de los retornos log de 4h, escalado a diario por
        raíz de 6 (6 velas de 4h por día) — el escalado estándar bajo el
        supuesto de retornos ~i.i.d., una aproximación razonable, no exacta.
      - ADV: volumen (BTC) de los últimos CASCADE_ADV_DAYS días, promediado
        por día.
    """
    if klines_df is None or len(klines_df) < 10:
        return None, None

    closes = klines_df["close"].to_numpy()
    log_ret = np.diff(np.log(closes))
    if len(log_ret) == 0:
        return None, None
    sigma_daily = float(np.std(log_ret)) * np.sqrt(6)

    candles_per_day = 6
    window = candles_per_day * CASCADE_ADV_DAYS
    recent = klines_df.tail(window)
    days_covered = len(recent) / candles_per_day
    adv_btc = float(recent["volume"].sum() / days_covered) if days_covered > 0 else None

    return sigma_daily, adv_btc


def detect_concentration_zones(
    pools: Dict[str, List[Dict]],
    current_price: float,
    direction: str,
    max_gap_pct: float = CONCENTRATION_MAX_GAP_PCT,
) -> List[Dict]:
    """
    Agrupa niveles consecutivos (ordenados por precio, cruzando todos los
    apalancamientos) en una misma zona cuando la distancia al siguiente es
    menor a `max_gap_pct` del precio actual. Ver el comentario de
    Además del hueco entre niveles, se limita el ANCHO total de la zona a
    CONCENTRATION_MAX_WIDTH_PCT: sin ese tope, una cadena de niveles separados
    por poco menos del hueco máximo formaba una zona de medio gráfico.

    direction: 'up' (pools de shorts, arriba del precio — candidatas a short
    squeeze) o 'down' (pools de longs, abajo — candidatas a liquidación en
    cadena de longs).

    Devuelve las zonas ordenadas por interés: primero las que mezclan más
    apalancamientos distintos (señal más fuerte de que es una concentración
    real y no una coincidencia de un solo apalancamiento con niveles
    seguidos), después por volumen total dentro de la zona.
    """
    candidates = [
        {"price": lvl["price"], "volume": lvl["volume"], "leverage": lev}
        for lev, levels in pools.items() for lvl in levels
        if (lvl["price"] > current_price) == (direction == "up")
    ]
    candidates.sort(key=lambda l: l["price"])

    zones: List[List[Dict]] = []
    current: List[Dict] = []
    for lvl in candidates:
        if current:
            hueco = abs(lvl["price"] - current[-1]["price"]) / current_price
            ancho = abs(lvl["price"] - current[0]["price"]) / current_price
            # Se corta por cualquiera de las dos: el nivel está lejos del
            # anterior, o la zona ya es demasiado ancha para ser una zona.
            if hueco > max_gap_pct or ancho > CONCENTRATION_MAX_WIDTH_PCT:
                zones.append(current)
                current = []
        current.append(lvl)
    if current:
        zones.append(current)

    out = []
    for zone in zones:
        prices = [l["price"] for l in zone]
        leverages = sorted(set(l["leverage"] for l in zone))
        lo, hi = min(prices), max(prices)
        mid = (lo + hi) / 2
        out.append({
            "price_low": round(lo, 2),
            "price_high": round(hi, 2),
            "mid_price": round(mid, 2),
            "distance_pct": round((mid / current_price - 1) * 100, 2),
            "total_volume": round(sum(l["volume"] for l in zone), 2),
            "leverages": leverages,
            "n_levels": len(zone),
        })

    out.sort(key=lambda z: (-len(z["leverages"]), -z["total_volume"]))
    return out

# ============================================================================
# HEATMAP TEMPORAL (precio × tiempo)
# ============================================================================

def build_heatmap(
    cohorts: List[Dict],
    klines_df: pd.DataFrame,
    current_price: float,
    price_bucket: int,
    price_range: float,
) -> Optional[Dict]:
    """
    Reconstruye cómo se veía el mapa de pools desde la cohorte viva más
    vieja hasta ahora: eje X = tiempo, eje Y = precio, color = volumen de
    liquidación acumulado y todavía vivo en ese momento.

    price_bucket/price_range son los mismos adaptativos que aggregate_pools;
    la ventana vertical del heatmap usa HEATMAP_RANGE_RATIO de price_range
    para mantener la misma proporción que tenía cuando ambos eran fijos.

    Por qué se calcula desde `cohorts` (derivadas del histórico completo) y
    no desde el estado acumulado: el estado ya podó las cohortes liquidadas,
    y para el eje temporal justamente queremos VER esos pools existir y
    después desaparecer cuando el precio los barrió.

    Para cada vela j, una cohorte abierta en la vela i aporta volumen si:
      - i <= j                       (ya existía)
      - el precio no la cruzó entre i y j  (todavía no fue liquidada)
      - decay evaluado a la fecha de la vela j

    ANTES esto se recortaba a una cantidad fija de columnas recientes
    (HEATMAP_CANDLES), así que un pool que seguía sin liquidarse desaparecía
    del mapa igual, sólo por ser más viejo que la ventana — se leía como si
    el pool "se hubiera ido" cuando en realidad seguía ahí. El
    recorte real ahora es dinámico: arranca en la cohorte viva más antigua que
    de verdad aporta algo, nunca antes. Así se ve TODO pool no liquidado,
    sin importar su edad, y sin arrastrar meses de columnas vacías de antes
    de que existiera ninguna cohorte.
    """
    if klines_df is None or klines_df.empty or not cohorts:
        return None

    # Se recorre el histórico COMPLETO (hasta KLINES_HISTORY_LIMIT velas) y recién al
    # final se recorta al tramo donde hay algo que mostrar. Si se recortara
    # antes, las cohortes abiertas previo a la ventana no aportarían nada y el
    # borde izquierdo del mapa aparecería vacío, como si no hubiera pools
    # preexistentes.
    kf = klines_df.reset_index(drop=True)
    n = len(kf)
    lows = kf["low"].to_numpy()
    highs = kf["high"].to_numpy()
    times = kf["timestamp"].tolist()
    idx_of_time = {ts: i for i, ts in enumerate(times)}

    # Filas del heatmap: buckets de precio centrados en el precio actual
    heatmap_range = price_range * HEATMAP_RANGE_RATIO
    span = current_price * heatmap_range
    step = max(price_bucket, round(2 * span / HEATMAP_ROWS / 50) * 50)
    lo = current_price - span
    prices = [round(lo + step * (r + 0.5), 2) for r in range(HEATMAP_ROWS)]

    def row_of(price: float) -> Optional[int]:
        r = int((price - lo) // step)
        return r if 0 <= r < HEATMAP_ROWS else None

    # Una grilla por combinación de apalancamiento y lado, para que el
    # frontend pueda filtrar por cualquiera de los dos. Sumar los lados acá
    # ahorraría espacio pero haría imposible ver "sólo los pools de longs",
    # que es media lectura del mapa.
    z_by_lev = {
        f"x{L}": {
            side: [[0.0] * n for _ in range(HEATMAP_ROWS)]
            for side in ("long", "short")
        }
        for L in LEVERAGE_LEVELS
    }

    # Columna más vieja que de verdad aporta volumen a alguna celda. Arranca
    # en `n` (fuera de rango): si ninguna cohorte aporta nada, el min()
    # de abajo la deja así y el fallback más adelante evita un rango vacío.
    earliest_i = n

    for c in cohorts:
        row = row_of(c["liq_price"])
        if row is None:
            continue
        opened_ts = pd.Timestamp(parse_iso(c["opened_at"]))
        i = idx_of_time.get(opened_ts)
        if i is None:
            continue  # cohorte anterior a KLINES_HISTORY_LIMIT — no hay vela para ubicarla

        is_long = c["side"] == "long"
        liq = c["liq_price"]
        opened_at = parse_iso(c["opened_at"])
        grid = z_by_lev[f"x{c['leverage']}"][c["side"]][row]

        # Recorre hacia adelante con mínimo/máximo corrido hasta que el
        # precio cruce el nivel; desde ahí la cohorte ya no aporta nada.
        run_low, run_high = np.inf, -np.inf
        contributed = False
        for j in range(i, n):
            run_low = min(run_low, lows[j])
            run_high = max(run_high, highs[j])
            if (is_long and run_low <= liq) or (not is_long and run_high >= liq):
                break
            grid[j] += c["volume"] * decay_weight(opened_at, times[j].to_pydatetime())
            contributed = True
        if contributed:
            earliest_i = min(earliest_i, i)

    # Recorta al tramo donde hay pools de verdad, nunca a una cantidad fija de
    # columnas: un pool viejo sin liquidar tiene que seguir viéndose sin
    # importar cuántos días pasaron desde que se abrió. Si por algún motivo no
    # contribuyó ninguna cohorte (caso borde, ya cubierto arriba por el early
    # return si `cohorts` viene vacío), se cae a una ventana mínima reciente
    # en vez de devolver un heatmap vacío de `n` columnas.
    start = earliest_i if earliest_i < n else max(0, n - HEATMAP_MIN_CANDLES)
    k = kf.iloc[start:]
    z_by_lev = {
        lev: {
            side: [[round(v, 2) for v in row[start:]] for row in grid]
            for side, grid in sides.items()
        }
        for lev, sides in z_by_lev.items()
    }

    return {
        "times": [iso_z(t.to_pydatetime()) for t in times[start:]],
        "prices": prices,
        "bucket": step,
        "z_by_leverage": z_by_lev,
        "ohlc": [
            {
                "t": iso_z(r["timestamp"].to_pydatetime()),
                "o": round(float(r["open"]), 2),
                "h": round(float(r["high"]), 2),
                "l": round(float(r["low"]), 2),
                "c": round(float(r["close"]), 2),
            }
            for _, r in k.iterrows()
        ],
    }

# ============================================================================
# LIQUIDACIONES EJECUTADAS (leídas del daemon liq_listener.py)
# ============================================================================

LISTENER_STATUS_PATH = DATA_DIR / "liq_listener_status.json"


def leer_estado_listener() -> Optional[Dict]:
    """Lee el estado que deja liq_listener.py. Si el archivo no está, el
    daemon no corrió nunca con esta versión y se devuelve None."""
    try:
        if LISTENER_STATUS_PATH.exists():
            return json.loads(LISTENER_STATUS_PATH.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.debug(f"estado del listener ilegible: {e}")
    return None


def get_recent_liquidations(minutes: int = 15, symbol: str = None) -> List[Dict]:
    """
    Lee liq_events.jsonl (escrito continuamente por liq_listener.py, que sí
    mantiene la conexión WebSocket forceOrder abierta) y retorna las
    liquidaciones ejecutadas en los últimos N minutos.
    """
    if not EVENTS_PATH.exists():
        return []

    cutoff = utc_now() - timedelta(minutes=minutes)
    recent = []
    try:
        with open(EVENTS_PATH) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                    if parse_iso(event["timestamp"]) < cutoff:
                        continue
                    # Cada archivo publica SOLO las liquidaciones de su
                    # símbolo: el feed de OKX trae todas las del mapa, y sin
                    # filtrar aparecían NEAR y ARB dentro del JSON de BTC.
                    # Los eventos viejos sin `symbol` se asumen del principal,
                    # que es de donde venían cuando no existía el campo.
                    if symbol and event.get("symbol", SYMBOL) != symbol:
                        continue
                    recent.append(event)
                except Exception:
                    continue
    except Exception as e:
        logger.warning(f"No se pudo leer liq_events.jsonl: {e}")
        return []

    return recent

# ============================================================================
# PERSISTENCIA
# ============================================================================

def load_json(path: Path) -> Optional[Dict]:
    if path.exists():
        try:
            with open(path) as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"No se pudo cargar {path.name}: {e}")
    return None


def save_json(path: Path, data: Dict, indent: Optional[int] = None):
    """Escritura atómica: primero a .tmp, después rename. Evita que el
    frontend lea un JSON a medio escribir."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        with open(tmp, "w") as f:
            json.dump(data, f, indent=indent)
        os.replace(tmp, path)
    except Exception as e:
        logger.error(f"Error guardando {path.name}: {e}")


class EstadoIlegible(Exception):
    """liq_state.json existe pero no se puede leer, y no hay respaldo bueno."""


def _estado_vacio() -> Dict:
    return {
        "cohorts": [], "retired": [], "last_kline_ts": None,
        "pending_evaluations": [], "scorecard": [],
    }


def _leer_estado_estricto(path: Path) -> Dict:
    """Lee el JSON del estado; si existe y no se puede leer, levanta (no devuelve None)."""
    with open(path) as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: se esperaba un objeto, hay {type(data).__name__}")
    return data


def load_state() -> Dict:
    """
    Estado acumulado entre corridas.

    Ausente -> estado vacío (primera corrida). ILEGIBLE -> NO es lo mismo: antes se trataba igual
    y el ciclo siguiente guardaba un estado vacío encima, borrando el scorecard entero (semanas de
    evaluaciones). Ahora se guarda una copia del archivo roto (`.ilegible-<ts>`), se intenta el
    respaldo (`.bak`, la última versión que se leyó bien) y, si tampoco sirve, se levanta
    EstadoIlegible para que el ciclo aborte sin pisar nada.
    """
    bak = STATE_PATH.with_suffix(STATE_PATH.suffix + ".bak")
    if not STATE_PATH.exists():
        return _estado_vacio()
    try:
        state = _leer_estado_estricto(STATE_PATH)
    except Exception as e:
        copia = STATE_PATH.with_name(f"{STATE_PATH.name}.ilegible-{utc_now().strftime('%Y%m%dT%H%M%SZ')}")
        try:
            shutil.copy2(STATE_PATH, copia)
        except OSError as e2:
            logger.error(f"No se pudo copiar el estado ilegible a {copia.name}: {e2}")
        logger.error(f"{STATE_PATH.name} ilegible ({e}); copia en {copia.name}")
        try:
            state = _leer_estado_estricto(bak)
        except Exception as e3:
            raise EstadoIlegible(f"{STATE_PATH.name} ilegible y sin respaldo usable ({e3})") from e
        logger.error(f"Estado restaurado de {bak.name}: se pierde, como mucho, la última corrida")
    else:
        # Lo que se acaba de leer bien es el respaldo de la próxima vez.
        try:
            shutil.copy2(STATE_PATH, bak)
        except OSError as e:
            logger.warning(f"No se pudo actualizar {bak.name}: {e}")

    if "cohorts" not in state:
        return _estado_vacio()
    state.setdefault("retired", [])
    state.setdefault("last_kline_ts", None)
    state.setdefault("pending_evaluations", [])
    state.setdefault("scorecard", [])
    return state

# ============================================================================
# MAIN COLLECTOR LOOP
# ============================================================================

def _servir_cache_stale() -> None:
    """Publica el último mapa bueno marcado stale (conserva su fecha original). Sin caché no publica nada."""
    cached = load_json(CACHE_PATH)
    if cached:
        cached["stale"] = True
        save_json(OUTPUT_PATH, cached, indent=2)


def collect_and_compute():
    """Ciclo principal: fetch, actualiza estado acumulado, calcula pools."""
    logger.info("=" * 60)
    logger.info("Iniciando ciclo de recolección")
    now = utc_now()

    # 1. Precio actual. Si esto falla, no hay nada que calcular: servimos cache.
    current_price = fetch_current_price()
    if not current_price:
        logger.error("No se pudo obtener precio actual. Sirviendo cache...")
        _servir_cache_stale()
        return

    logger.info(f"Precio actual: ${current_price:,.2f}")

    # 2. Datos históricos
    oi_df = fetch_open_interest_history()
    klines_df = fetch_klines()
    # Sin OI o sin velas no hay mapa nuevo que valga: antes el ciclo seguía con lo que había en el
    # estado y publicaba el resultado con fecha de ahora y stale=false, o sea un mapa viejo (o vacío)
    # presentado como fresco. Se sirve el caché marcado stale, igual que cuando falla el precio, y
    # no se toca el estado.
    faltan = [n for n, df in (("OI", oi_df), ("klines", klines_df)) if df is None]
    if faltan:
        logger.error(f"Binance no devolvió {' ni '.join(faltan)}. Sirviendo cache como stale; no se publica un mapa parcial.")
        _servir_cache_stale()
        return
    funding_rate = fetch_funding_rate()

    # 2b. Sesgo long/short: serie real de posicionamiento primero, funding
    #     como fallback si el endpoint de posiciones falla. Cada cohorte se
    #     reparte con el valor de SU vela; el escalar de abajo es sólo el
    #     valor actual, para mostrar en el dashboard y como fallback.
    if LONG_SHARE_MODE == "neutral":
        # Sin serie: build_new_cohorts cae a 50/50 para TODAS las velas, que
        # es justamente lo que se quiere en este modo.
        ls_df = None
        long_share = 0.5
        long_share_source = "neutral"
    else:
        ls_df = fetch_long_short_history()
        if ls_df is not None and not ls_df.empty:
            long_share = float(ls_df["long_share"].iloc[-1])
            long_share_source = "position_ratio"
        else:
            long_share = long_share_from_funding(funding_rate)
            long_share_source = "funding_fallback"
    logger.info(
        f"Long share {long_share:.2%} (fuente: {long_share_source}) / "
        f"short share {1-long_share:.2%}"
    )

    # 2c. Bucket y rango adaptativos por volatilidad (ATR de 4h)
    atr = compute_atr(klines_df)
    price_bucket, price_range = adaptive_bucket_and_range(atr, current_price)
    atr_desc = f"{atr:,.1f} USDT" if atr else "no disponible (fallback)"
    logger.info(f"ATR(14,4h) = {atr_desc} -> bucket ${price_bucket}, rango ±{price_range:.1%}")

    # 3. Estado acumulado entre corridas. Si está ilegible y no hay respaldo, el ciclo se aborta: seguir
    #    con un estado vacío lo reescribiría al final y borraría el scorecard.
    try:
        state = load_state()
    except EstadoIlegible as e:
        logger.error(f"{e}. Se aborta el ciclo sin tocar el estado; sirviendo cache como stale.")
        _servir_cache_stale()
        return

    # 4. Actualiza los extremos de precio de las cohortes YA existentes con las
    #    velas nuevas. Va antes de incorporar las nuevas, que se inicializan
    #    ellas mismas con su rango correcto desde su apertura.
    update_extremes(state, klines_df)

    # 5. Cohortes nuevas desde el OI. Dedup por dos vías: las que ya están en
    #    estado (una corrida cada 15 min vuelve a ver las mismas velas de 4h)
    #    y las ya liquidadas, que no deben resucitar.
    seen = {cohort_key(c) for c in state["cohorts"]} | set(state.get("retired", []))
    new_cohorts = build_new_cohorts(oi_df, klines_df, long_share, ls_df)
    added = [c for c in new_cohorts if cohort_key(c) not in seen]
    added_keys = {cohort_key(c) for c in added}
    state["cohorts"].extend(added)
    logger.info(f"Cohortes: {len(added)} nuevas, {len(state['cohorts'])} en total")

    # 6. Limpia lo cruzado (ya liquidado) y lo evaporado por decay. El umbral
    #    de "nivel mayor" se calcula ANTES de podar, sobre las cohortes tal
    #    como estaban esta corrida — después de podar, las cruzadas ya no
    #    están en state["cohorts"] y no habría con qué compararlas.
    all_volumes = [c["volume"] for c in state["cohorts"]]
    major_threshold = float(np.quantile(all_volumes, MAJOR_PERCENTILE / 100)) if all_volumes else 0.0

    stats = prune_cohorts(state, now)
    logger.info(
        f"Limpieza: {stats['crossed']} cruzadas (ya liquidadas), "
        f"{stats['expired']} evaporadas por decay, {stats['kept']} activas"
    )

    if not state["cohorts"]:
        logger.warning("Estado vacío tras la limpieza. ¿Primera corrida sin datos de OI?")

    # 6b. Scorecard: las cruzadas mayores quedan en observación, y se
    #     resuelven las evaluaciones cuyo horizonte ya pasó. new_sweeps es
    #     además el disparador de Setup B para signal_tracker.py — se
    #     publica tal cual en el output.
    all_new_sweeps = register_pending_evaluations(
        state, stats["crossed_cohorts"], all_volumes, major_threshold, current_price, now,
        skip_keys=added_keys, regimen=regimen_btc(klines_df),
    )
    # Setup B sigue disparando SÓLO con niveles mayores — el ensanchamiento
    # es de la observación (scorecard), no de la estrategia.
    new_sweeps = [e for e in all_new_sweeps if e.get("is_major")]
    resolve_pending_evaluations(state, klines_df, now)
    scorecard = scorecard_summary(state, klines_df)
    if new_sweeps:
        logger.info(f"Scorecard: {len(new_sweeps)} barrido(s) mayor(es) nuevo(s) en observación")
    hit_rate_desc = f"{scorecard['hit_rate']:.0%}" if scorecard["hit_rate"] is not None else "sin datos"
    base_desc = f", base {scorecard['base_rate']:.0%}" if scorecard["base_rate"] is not None else ""
    logger.info(
        f"Scorecard: {scorecard['n']} resueltos (hit rate {hit_rate_desc}{base_desc}), "
        f"{scorecard['pending']} pendientes"
    )

    # 7. Pools finales con decay aplicado
    pools = aggregate_pools(state, current_price, now, price_bucket, price_range)

    # 7b. Score de imán: hacia dónde tira la liquidez cercana
    magnet = magnet_score(pools, current_price)

    # 7d. Zonas de concentración: dónde se amontonan niveles de distinto
    #     apalancamiento, sin el modelo de impacto del simulador de cascada.
    concentration_zones = {
        "up": detect_concentration_zones(pools, current_price, "up")[:3],
        "down": detect_concentration_zones(pools, current_price, "down")[:3],
    }
    for d, label in (("up", "shorts, hacia arriba"), ("down", "longs, hacia abajo")):
        top = concentration_zones[d][:1]
        if top and len(top[0]["leverages"]) >= 2:
            z = top[0]
            logger.info(
                f"Zona de concentración ({label}): ${z['price_low']:,.0f}-${z['price_high']:,.0f} "
                f"({z['distance_pct']:+.1f}%), {z['total_volume']:.0f} BTC en {len(z['leverages'])} apalancamientos"
            )

    # 8. Heatmap temporal, reconstruido del histórico completo
    heatmap = build_heatmap(new_cohorts, klines_df, current_price, price_bucket, price_range)

    # 9. Liquidaciones reales del WebSocket
    # Seis horas, no quince minutos.
    #
    # Con la ventana de 15 min el panel decía "Esperando liquidaciones…"
    # casi siempre: había 594 eventos de BTC capturados y la última era de
    # hacía 67 minutos, así que la lista salía vacía y parecía que el feed
    # estaba roto. Las liquidaciones de BTC en OKX llegan a rachas, no
    # continuas, y el panel muestra las últimas diez con su hora: una
    # ventana más larga las encuentra y la hora dice si son viejas.
    liquidations = get_recent_liquidations(minutes=360, symbol=SYMBOL)

    # 10. Output
    output = {
        "timestamp": iso_z(now),
        # Qué configuración produjo estos niveles (ver model_version.py).
        "model_version": MODEL_VERSION,
        "price": round(current_price, 2),
        "pools": pools,
        # Todos los niveles de este archivo salen de ΔOI MEDIDO: el collector
        # sólo usa el histórico de openInterestHist, que Binance da hasta 30
        # días atrás. El mapa denso (liq_heatmap.py) sí mezcla medido y
        # estimado por volumen, y marca la frontera con `oi_from_col`.
        #
        # El bot opera únicamente con niveles medidos, así que necesita poder
        # distinguirlos sin tener que saber de qué archivo vino cada uno.
        "measured_only": True,
        "heatmap": heatmap,
        "liquidations_executed": liquidations[-50:],
        # Estado del daemon que escucha liquidaciones. Sin esto, una lista
        # vacía se lee igual esté el stream mudo o el mercado tranquilo.
        "listener_status": leer_estado_listener(),
        # Barridos de nivel mayor detectados ESTA corrida — vacío la mayoría
        # de las veces. signal_tracker.py los usa como disparador de Setup B;
        # no es histórico acumulado, es sólo "qué pasó ahora".
        "new_major_sweeps": new_sweeps,
        "stale": False,
        "metadata": {
            "model_version": MODEL_VERSION,
            "model_params": MODEL_PARAMS,
            "leverage_levels": LEVERAGE_LEVELS,
            "safety_margin_bps": int(SAFETY_MARGIN * 10000),
            "decay_half_life_days": DECAY_HALF_LIFE_DAYS,
            "oi_percentile_threshold": OI_PERCENTILE,
            "funding_rate": round(funding_rate, 8),
            "long_share": round(long_share, 4),
            "long_share_source": long_share_source,
            "price_bucket": price_bucket,
            "price_range": round(price_range, 4),
            "atr_4h": round(atr, 2) if atr else None,
            "magnet": magnet,
            "concentration_zones": concentration_zones,
            "active_cohorts": len(state["cohorts"]),
            "cohorts_crossed_last_run": stats["crossed"],
            "scorecard": scorecard,
            # Veredicto con el marco común: mira el n EFECTIVO y el p-valor,
            # no sólo el hit rate (ver signal_scorecard.py).
            "veredicto": veredicto_senal(state, scorecard.get("base_rate_by_side") or {}),
        },
    }

    save_json(OUTPUT_PATH, output, indent=2)
    save_json(CACHE_PATH, output)
    save_json(STATE_PATH, state)
    logger.info(f"Output guardado en {OUTPUT_PATH}")

    total = sum(len(p) for p in pools.values())
    logger.info(f"[OK] Ciclo completado. {total} niveles en total")
    for lev in LEVERAGE_LEVELS:
        p = pools[f"x{lev}"]
        vol = sum(x["volume"] for x in p)
        logger.info(f"  x{lev}: {len(p):3d} niveles, {vol:>10,.1f} BTC")


if __name__ == "__main__":
    try:
        collect_and_compute()
    except Exception as e:
        logger.exception(f"Error fatal: {e}")
        exit(1)
