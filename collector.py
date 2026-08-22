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
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests
import numpy as np
import pandas as pd

# ============================================================================
# CONFIGURACIÓN
# ============================================================================

BINANCE_API = "https://fapi.binance.com"
SYMBOL = "BTCUSDT"
LEVERAGE_LEVELS = [3, 5, 10, 25]
SAFETY_MARGIN = 0.005      # 50 bps: fees + maintenance margin aproximado
DECAY_HALF_LIFE_DAYS = 7   # Media vida del volumen acumulado
OI_PERCENTILE = 70         # Sólo períodos con apertura de OI en el top 30%
PERIOD = "4h"              # Timeframe de OI y klines
HISTORY_LIMIT = 180        # 180 velas de 4h = 30 días (máximo que da Binance)

# Reparto del OI nuevo entre niveles de apalancamiento.
# El retail se concentra en apalancamiento alto; x3 es minoritario.
LEVERAGE_WEIGHTS = {3: 0.15, 5: 0.25, 10: 0.35, 25: 0.25}

# Skew long/short derivado del funding rate. Sólo se usa como FALLBACK si
# falla el endpoint de posicionamiento real (ver fetch_long_short_ratio).
FUNDING_SCALE = 0.0005     # 5 bps de funding = skew máximo
MAX_SKEW = 0.25            # long_share ∈ [0.25, 0.75]

MIN_DECAY_WEIGHT = 0.01    # Debajo de esto la cohorte se descarta

# Heatmap precio × tiempo
HEATMAP_CANDLES = 30       # Últimas 30 velas de 4h (= 5 días)
HEATMAP_ROWS = 50          # Filas de precio

# --- Buckets adaptativos por volatilidad --------------------------------
# PRICE_BUCKET/PRICE_RANGE fijos no significan lo mismo con ATR de $400 que
# de $2.000: en calma sobre-agrupan, en pánico sub-agrupan. Se derivan del
# ATR de cada corrida; estos son sólo el fallback si no hay klines
# suficientes para calcularlo, y los multiplicadores/límites del cálculo.
ATR_PERIOD = 14
PRICE_BUCKET_FALLBACK = 250
PRICE_RANGE_FALLBACK = 0.40
BUCKET_ATR_MULT = 0.6      # bucket ≈ 60% del ATR de 4h
BUCKET_ROUND_TO = 25       # redondeo a múltiplos de $25, legible en el eje
BUCKET_MIN, BUCKET_MAX = 50, 2000
RANGE_ATR_MULT = 45        # range = 45 × (ATR/precio); ~40% en volatilidad típica
RANGE_MIN, RANGE_MAX = 0.15, 0.60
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
SCORECARD_MAX_LEN = 50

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

def fetch_with_retry(url: str, params: dict = None, max_retries: int = 3) -> Optional[dict]:
    """Fetch con backoff exponencial. Retorna None si falla."""
    for attempt in range(max_retries):
        try:
            resp = requests.get(url, params=params, timeout=10)
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.RequestException as e:
            wait = 2 ** attempt
            logger.warning(f"Request falló (intento {attempt+1}): {e}. Reintentando en {wait}s...")
            time.sleep(wait)
    logger.error(f"Falló después de {max_retries} intentos: {url}")
    return None

# ============================================================================
# FETCH DE DATOS BINANCE
# ============================================================================

def fetch_open_interest_history(limit: int = HISTORY_LIMIT) -> Optional[pd.DataFrame]:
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


def fetch_klines(limit: int = HISTORY_LIMIT) -> Optional[pd.DataFrame]:
    """Klines de 4h: necesarias para el precio de entrada y para saber
    si el precio ya cruzó (y por lo tanto liquidó) un nivel."""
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
    df[["open", "high", "low", "close", "volume"]] = \
        df[["open", "high", "low", "close", "volume"]].astype(float)
    # Precio típico: proxy del precio medio de entrada durante la vela
    df["hlc3"] = (df["high"] + df["low"] + df["close"]) / 3
    return df[["timestamp", "open", "high", "low", "close", "volume", "hlc3"]].sort_values("timestamp")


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


def fetch_long_short_ratio() -> Optional[float]:
    """
    Fracción de posiciones long entre traders "top" (por tamaño de posición,
    no por cantidad de cuentas) — dato REAL de Binance, no inferido.

    Reemplaza a long_share_from_funding() como fuente principal: el funding
    rate es una señal indirecta y ruidosa del desbalance del mercado; esto es
    el desbalance mismo, medido. Se usa la posición (no la cuenta) porque nos
    interesa cuánto VOLUMEN está de cada lado, que es lo que alimenta a los
    pools — un trader con 50 BTC pesa lo que pesa, no lo mismo que uno con 0.01.
    """
    url = f"{BINANCE_API}/futures/data/topLongShortPositionRatio"
    params = {"symbol": SYMBOL, "period": PERIOD, "limit": 1}

    data = fetch_with_retry(url, params)
    if not data:
        logger.warning("No se pudo obtener ratio long/short real. Fallback a funding.")
        return None

    try:
        return float(data[-1]["longAccount"])
    except (KeyError, ValueError, IndexError) as e:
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

    bucket = round(atr * BUCKET_ATR_MULT / BUCKET_ROUND_TO) * BUCKET_ROUND_TO
    bucket = int(np.clip(bucket, BUCKET_MIN, BUCKET_MAX))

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

    5. `long_share` ya viene resuelto por el llamador: dato real de
       posicionamiento (fetch_long_short_ratio) o, si ese endpoint falla,
       el fallback por funding rate. Acá sólo se reparte.

    6. Reparto por apalancamiento según LEVERAGE_WEIGHTS.

    Resultado: una cohorte por (vela, apalancamiento, lado), con su volumen
    en BTC y su precio de liquidación proyectado.
    """
    if oi_df is None or klines_df is None or len(oi_df) < 3:
        return []

    df = pd.merge(oi_df, klines_df, on="timestamp", how="inner").sort_values("timestamp")
    if len(df) < 3:
        logger.warning("Merge OI+klines dejó muy pocas filas")
        return []

    # 2. Apertura neta de posiciones por período
    df["oi_delta"] = df["open_interest"].diff()
    opened = df[df["oi_delta"] > 0].copy()
    if opened.empty:
        logger.warning("No hay períodos con apertura neta de OI")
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

        for leverage, weight in LEVERAGE_WEIGHTS.items():
            # 6. El OI nuevo de esta vela se reparte entre apalancamientos
            #    y entre lados.
            for is_long, side_share in ((True, long_share), (False, 1 - long_share)):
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
    """
    if klines_df is None or klines_df.empty:
        return

    last_seen = state.get("last_kline_ts")
    if last_seen:
        cutoff = parse_iso(last_seen)
        fresh = klines_df[klines_df["timestamp"] > cutoff]
    else:
        fresh = klines_df

    if fresh.empty:
        return

    new_low = float(fresh["low"].min())
    new_high = float(fresh["high"].max())

    for c in state["cohorts"]:
        c["low_since"] = min(c["low_since"], new_low)
        c["high_since"] = max(c["high_since"], new_high)

    state["last_kline_ts"] = iso_z(klines_df["timestamp"].max().to_pydatetime())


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
    major_threshold: float,
    current_price: float,
    now: datetime,
) -> List[Dict]:
    """
    De las cohortes recién cruzadas, las "mayores" (P80+ de volumen) entran
    en observación: se van a evaluar SCORECARD_HORIZON_HOURS después, mirando
    si el precio efectivamente revirtió. reference_price es el precio actual
    en el momento de la detección — una aproximación razonable a "dónde
    estaba el precio cuando esto se confirmó", dado que el collector corre
    cada 15 min y no puede saber la vela exacta de cruce como sí hace el
    backtest.

    Devuelve la lista de entradas agregadas (no sólo el conteo): es la misma
    lista que se publica en el output como "new_major_sweeps" — el disparador
    de Setup B para signal_tracker.py. sweep_extreme es el low_since/high_since
    de la cohorte en el momento del cruce: aproxima "hasta dónde llegó el
    barrido", que el stop de Setup B necesita.
    """
    pending = state.setdefault("pending_evaluations", [])
    added = []
    for c in crossed_cohorts:
        if c["volume"] < major_threshold:
            continue
        entry = {
            "detected_at": iso_z(now),
            "resolves_at": iso_z(now + timedelta(hours=SCORECARD_HORIZON_HOURS)),
            "side": c["side"],
            "leverage": c["leverage"],
            "volume": round(c["volume"], 4),
            "reference_price": round(current_price, 2),
            "liq_price": c["liq_price"],
            "sweep_extreme": c["low_since"] if c["side"] == "long" else c["high_since"],
        }
        pending.append(entry)
        added.append(entry)
    return added


def resolve_pending_evaluations(state: Dict, klines_df: Optional[pd.DataFrame], now: datetime) -> None:
    """
    Resuelve evaluaciones cuyo horizonte ya pasó: ¿el precio se movió
    >= SCORECARD_REVERSAL_TARGET en la dirección esperada desde que se
    detectó el barrido? Actualiza el scorecard rodante (últimas
    SCORECARD_MAX_LEN evaluaciones resueltas).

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

        ref = p["reference_price"]
        if p["side"] == "short":  # reversión esperada: precio BAJA
            extreme = float(window["low"].min())
            ret = (ref - extreme) / ref
        else:  # long: reversión esperada: precio SUBE
            extreme = float(window["high"].max())
            ret = (extreme - ref) / ref

        scorecard.append({
            "resolved_at": iso_z(now),
            "side": p["side"],
            "leverage": p["leverage"],
            "hit": bool(ret >= SCORECARD_REVERSAL_TARGET),
            "ret": round(float(ret), 5),
        })

    state["pending_evaluations"] = still_pending
    state["scorecard"] = scorecard[-SCORECARD_MAX_LEN:]


def scorecard_summary(state: Dict) -> Dict:
    """Resumen para publicar en metadata: n resuelto, hit_rate, y cuántas
    evaluaciones siguen esperando su horizonte."""
    sc = state.get("scorecard", [])
    n = len(sc)
    pending_n = len(state.get("pending_evaluations", []))
    if n == 0:
        return {"n": 0, "hit_rate": None, "pending": pending_n}
    hits = sum(1 for s in sc if s["hit"])
    return {"n": n, "hit_rate": round(hits / n, 4), "pending": pending_n}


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


def simulate_cascade(
    pools: Dict[str, List[Dict]],
    current_price: float,
    direction: str,
    sigma_daily: Optional[float],
    adv_btc: Optional[float],
) -> Optional[Dict]:
    """
    "Si se barre el pool más cercano en esta dirección, ¿el impacto de ese
    volumen alcanza al siguiente? ¿Y al que sigue?" — la profundidad de
    cascada: cuántos niveles caerían como fichas de dominó.

    El primer nivel se asume barrido (es el disparador dado, no algo que el
    modelo tenga que "alcanzar"). Desde ahí, cada nivel adicional que entra
    en la cadena suma su volumen al acumulado, y el impacto de precio se
    recalcula con TODO el volumen acumulado — así el modelo captura que una
    cadena larga empuja más fuerte que la suma de sus partes por separado.

    impacto_fraccional = CASCADE_IMPACT_K * sigma_daily * sqrt(vol_acum/ADV)

    direction: 'up' (pools de shorts, arriba del precio) o 'down' (pools de
    longs, abajo).
    """
    if sigma_daily is None or adv_btc is None or adv_btc <= 0:
        return None

    candidates = [
        lvl for levels in pools.values() for lvl in levels
        if (lvl["price"] > current_price) == (direction == "up")
    ]
    candidates.sort(key=lambda lvl: abs(lvl["price"] - current_price))

    if not candidates:
        return {"depth": 0, "swept": [], "cumulative_volume": 0.0, "reach_pct": 0.0}

    cumulative_volume = 0.0
    swept = []
    reach = 0.0  # distancia alcanzada por el impacto, en fracción de precio

    for i, lvl in enumerate(candidates[:CASCADE_MAX_DEPTH]):
        dist_to_level = abs(lvl["price"] - current_price) / current_price
        if i > 0 and reach < dist_to_level:
            break  # el impacto acumulado no llega a este nivel: la cadena para acá

        cumulative_volume += lvl["volume"]
        swept.append({"price": lvl["price"], "volume": round(lvl["volume"], 4), "side": lvl["side"]})
        reach = CASCADE_IMPACT_K * sigma_daily * (cumulative_volume / adv_btc) ** 0.5

    return {
        "depth": len(swept),
        "swept": swept,
        "cumulative_volume": round(cumulative_volume, 2),
        "reach_pct": round(reach, 4),
    }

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
    Reconstruye cómo se veía el mapa de pools en cada una de las últimas
    HEATMAP_CANDLES velas: eje X = tiempo, eje Y = precio, color = volumen
    de liquidación acumulado y todavía vivo en ese momento.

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
    """
    if klines_df is None or klines_df.empty or not cohorts:
        return None

    # Se recorre el histórico COMPLETO y recién al final se recortan las
    # últimas HEATMAP_CANDLES columnas. Si se recortara antes, las cohortes
    # abiertas previo a la ventana no aportarían nada y el borde izquierdo
    # del mapa aparecería vacío, como si no hubiera pools preexistentes.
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

    for c in cohorts:
        row = row_of(c["liq_price"])
        if row is None:
            continue
        opened_ts = pd.Timestamp(parse_iso(c["opened_at"]))
        i = idx_of_time.get(opened_ts)
        if i is None:
            continue  # cohorte anterior a la ventana del heatmap

        is_long = c["side"] == "long"
        liq = c["liq_price"]
        opened_at = parse_iso(c["opened_at"])
        grid = z_by_lev[f"x{c['leverage']}"][c["side"]][row]

        # Recorre hacia adelante con mínimo/máximo corrido hasta que el
        # precio cruce el nivel; desde ahí la cohorte ya no aporta nada.
        run_low, run_high = np.inf, -np.inf
        for j in range(i, n):
            run_low = min(run_low, lows[j])
            run_high = max(run_high, highs[j])
            if (is_long and run_low <= liq) or (not is_long and run_high >= liq):
                break
            grid[j] += c["volume"] * decay_weight(opened_at, times[j].to_pydatetime())

    # Recorta a la ventana visible
    start = max(0, n - HEATMAP_CANDLES)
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

def get_recent_liquidations(minutes: int = 15) -> List[Dict]:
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
                    if parse_iso(event["timestamp"]) >= cutoff:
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


def load_state() -> Dict:
    state = load_json(STATE_PATH)
    if not state or "cohorts" not in state:
        return {
            "cohorts": [], "retired": [], "last_kline_ts": None,
            "pending_evaluations": [], "scorecard": [],
        }
    state.setdefault("retired", [])
    state.setdefault("last_kline_ts", None)
    state.setdefault("pending_evaluations", [])
    state.setdefault("scorecard", [])
    return state

# ============================================================================
# MAIN COLLECTOR LOOP
# ============================================================================

def collect_and_compute():
    """Ciclo principal: fetch, actualiza estado acumulado, calcula pools."""
    logger.info("=" * 60)
    logger.info("Iniciando ciclo de recolección")
    now = utc_now()

    # 1. Precio actual. Si esto falla, no hay nada que calcular: servimos cache.
    current_price = fetch_current_price()
    if not current_price:
        logger.error("No se pudo obtener precio actual. Sirviendo cache...")
        cached = load_json(CACHE_PATH)
        if cached:
            cached["stale"] = True
            save_json(OUTPUT_PATH, cached, indent=2)
        return

    logger.info(f"Precio actual: ${current_price:,.2f}")

    # 2. Datos históricos
    oi_df = fetch_open_interest_history()
    klines_df = fetch_klines()
    funding_rate = fetch_funding_rate()

    # 2b. Sesgo long/short: dato real de posicionamiento primero, funding
    #     como fallback si el endpoint de posiciones falla.
    real_long_share = fetch_long_short_ratio()
    if real_long_share is not None:
        long_share = real_long_share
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

    # 3. Estado acumulado entre corridas
    state = load_state()

    # 4. Actualiza los extremos de precio de las cohortes YA existentes con las
    #    velas nuevas. Va antes de incorporar las nuevas, que se inicializan
    #    ellas mismas con su rango correcto desde su apertura.
    update_extremes(state, klines_df)

    # 5. Cohortes nuevas desde el OI. Dedup por dos vías: las que ya están en
    #    estado (una corrida cada 15 min vuelve a ver las mismas velas de 4h)
    #    y las ya liquidadas, que no deben resucitar.
    seen = {cohort_key(c) for c in state["cohorts"]} | set(state.get("retired", []))
    new_cohorts = build_new_cohorts(oi_df, klines_df, long_share)
    added = [c for c in new_cohorts if cohort_key(c) not in seen]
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
    new_sweeps = register_pending_evaluations(
        state, stats["crossed_cohorts"], major_threshold, current_price, now
    )
    resolve_pending_evaluations(state, klines_df, now)
    scorecard = scorecard_summary(state)
    if new_sweeps:
        logger.info(f"Scorecard: {len(new_sweeps)} barrido(s) mayor(es) nuevo(s) en observación")
    hit_rate_desc = f"{scorecard['hit_rate']:.0%}" if scorecard["hit_rate"] is not None else "sin datos"
    logger.info(
        f"Scorecard: {scorecard['n']} resueltos (hit rate {hit_rate_desc}), "
        f"{scorecard['pending']} pendientes"
    )

    # 7. Pools finales con decay aplicado
    pools = aggregate_pools(state, current_price, now, price_bucket, price_range)

    # 7b. Score de imán: hacia dónde tira la liquidez cercana
    magnet = magnet_score(pools, current_price)

    # 7c. Simulador de cascadas: si se barre el pool más cercano, ¿el
    #     impacto de precio alcanza al siguiente? ¿Y al que sigue?
    sigma_daily, adv_btc = compute_sigma_daily_and_adv(klines_df)
    cascade = {
        "up": simulate_cascade(pools, current_price, "up", sigma_daily, adv_btc),
        "down": simulate_cascade(pools, current_price, "down", sigma_daily, adv_btc),
    }
    if sigma_daily is not None:
        for d in ("up", "down"):
            if cascade[d]:
                logger.info(
                    f"Cascada {d}: profundidad {cascade[d]['depth']} niveles, "
                    f"alcance {cascade[d]['reach_pct']:.2%}"
                )

    # 8. Heatmap temporal, reconstruido del histórico completo
    heatmap = build_heatmap(new_cohorts, klines_df, current_price, price_bucket, price_range)

    # 9. Liquidaciones reales del WebSocket
    liquidations = get_recent_liquidations(minutes=15)

    # 10. Output
    output = {
        "timestamp": iso_z(now),
        "price": round(current_price, 2),
        "pools": pools,
        "heatmap": heatmap,
        "liquidations_executed": liquidations[-50:],
        # Barridos de nivel mayor detectados ESTA corrida — vacío la mayoría
        # de las veces. signal_tracker.py los usa como disparador de Setup B;
        # no es histórico acumulado, es sólo "qué pasó ahora".
        "new_major_sweeps": new_sweeps,
        "stale": False,
        "metadata": {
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
            "cascade": cascade,
            "active_cohorts": len(state["cohorts"]),
            "cohorts_crossed_last_run": stats["crossed"],
            "scorecard": scorecard,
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
