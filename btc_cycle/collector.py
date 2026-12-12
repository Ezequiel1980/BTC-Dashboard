#!/usr/bin/env python3
"""
btc_cycle/collector.py - Puerto a Python de "BTC Cycle Terminal"
(https://github.com/Ezequiel1980/BTC-Dashboard), auto-hospedado en la misma
VM que liquidation-pools en vez de en Vercel.

Por qué el puerto: el repo original usa una Serverless Function de Vercel
(api/data.js, Node) para esquivar CORS — varias fuentes no habilitan CORS
para el browser, así que había que pedirlas server-side. Acá el mismo rol lo
cumple este script corriendo por cron, igual que collector.py: escribe un
JSON estático que nginx sirve, sin necesidad de Node ni de una cuenta de
Vercel. Es el mismo patrón que ya usa el resto del proyecto.

Es un PUERTO FIEL, no una auditoría. Las aproximaciones y limitaciones que ya
documentaba el original (MVRV Z-Score aproximado desde 2016, DTWEXBGS como
proxy de DXY porque el ticker real de ICE no es público y gratis, el
market cap aproximado con supply fijo, Net Liquidity/ETF Flows/Coinbase
Premium sin fuente automatizable) se preservan tal cual estaban, con el mismo
comentario que las explica — no es que no se vieran, es que corregirlas no es
el trabajo de hoy.

Corre por cron cada 30 min (mismo intervalo que el cache de borde que tenía
en Vercel). Salida: BTC_CYCLE_DATA_DIR/data.json
"""

import json
import logging
import math
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import requests


import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# Las requests a Binance pasan por el cliente único: lee
# X-MBX-USED-WEIGHT-1M, frena al 70% del límite y respeta Retry-After. Acá
# el navegador, la VM y el desarrollo comparten IP, así que el límite es uno
# solo y cada proceso cuidándose por su cuenta no alcanza. Las URLs que no
# son de Binance pasan derecho.
from binance_cliente import get as _bget

DATA_DIR = Path(os.path.expanduser(os.environ.get("BTC_CYCLE_DATA_DIR", "~/btc-cycle-collector")))
OUTPUT_PATH = DATA_DIR / "data.json"
ONCHAIN_CACHE_PATH = DATA_DIR / "onchain_free_cache.json"
LOG_PATH = DATA_DIR / "collector.log"
# Igual que api/manual-onchain.json del repo original: valores cargados a
# mano cuando la fuente gratuita de MVRV/Z/NUPL/Realized Price se agota.
MANUAL_ONCHAIN_PATH = Path(__file__).parent / "manual_onchain.json"
ENV_PATH = DATA_DIR / ".env"        # FRED_API_KEY=... — nunca en git

DATA_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(LOG_PATH, encoding="utf-8"), logging.StreamHandler()],
)
logger = logging.getLogger(__name__)

# bitcoin-data.com da 10 pedidos/hora, 15/día por IP. El resto del dashboard
# se refresca cada 30 min; estas 4 métricas cambian poco día a día, así que
# cachearlas 24h (igual que el edge cache del original) alcanza de sobra.
ONCHAIN_FREE_CACHE_HOURS = 24


def load_env_file(path: Path) -> None:
    """Parser mínimo de KEY=VALUE, sin agregar python-dotenv como dependencia
    nueva sólo para esto. No pisa variables que ya estén en el entorno."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


load_env_file(ENV_PATH)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def get_json(url: str, params: dict = None, headers: dict = None, timeout: int = 15) -> dict:
    h = {"User-Agent": "btc-cycle-terminal/1.0"}
    if headers:
        h.update(headers)
    resp = _bget(url, params=params, headers=h, timeout=timeout)
    resp.raise_for_status()
    return resp.json()


def sma(arr: np.ndarray, n: int, i: Optional[int] = None) -> Optional[float]:
    if i is None:
        i = len(arr) - 1
    if i + 1 < n:
        return None
    return float(np.mean(arr[i - n + 1:i + 1]))


# ============================================================================
# BINANCE: precio, medias, RSI semanal, serie para el sparkline
# ============================================================================

FONDO_BANDA = 0.05          # precio a más de ±5% de la SMA200
FONDO_CONFIRMAR = 4         # cierres semanales seguidos que confirman un cambio
FONDO_PENDIENTE_SEM = 4     # la pendiente de la SMA200 se mide contra 4 semanas antes


def tendencia_de_fondo(fechas: list, closes: list) -> dict:
    """
    La tendencia de fondo que usa el régimen de ciclo. Se calcula desde el historial, así que da lo mismo en
    cualquier navegador (antes vivía en localStorage y cada dispositivo podía mostrar otra fase).

    Reglas (fijadas 2026-11-14, no optimizadas contra resultados):
      * se mira sólo el cierre semanal (domingo UTC);
      * alcista = precio > SMA200·1,05 Y la SMA200 subiendo (vs 4 semanas antes);
        bajista = precio < SMA200·0,95 Y la SMA200 bajando; lo demás no cambia nada;
      * un cambio necesita 4 cierres semanales seguidos del otro lado.

    Por qué: la regla anterior (precio diario vs SMA200 ±5%) llamaba "Alcista · alta liquidez" a cualquier rebote de
    6% sobre una SMA200 que venía cayendo (20/08/2026 a 73k) y volvía a "Bearish" con la caída siguiente (13/11).
    22 cambios desde 2019; ésta, 7. El costo: confirma tarde (4 semanas o más después del giro).
    """
    n = len(closes)
    lag = 7 * FONDO_PENDIENTE_SEM
    estado, desde, precio_desde = None, None, None
    racha, lado_racha = 0, None
    contra = 0                    # cierres semanales seguidos con el PRECIO del otro lado de la banda (con o sin pendiente)
    cambios = []
    for i in range(200 + lag, n):
        if fechas[i].weekday() != 6:
            continue
        sma_hoy = sum(closes[i - 200:i]) / 200
        sma_ant = sum(closes[i - 200 - lag:i - lag]) / 200
        m, sube = closes[i] / sma_hoy, sma_hoy > sma_ant
        lado = "up" if (m > 1 + FONDO_BANDA and sube) else "down" if (m < 1 - FONDO_BANDA and not sube) else None
        precio_contra = (estado == "up" and m < 1 - FONDO_BANDA) or (estado == "down" and m > 1 + FONDO_BANDA)
        contra = contra + 1 if precio_contra else 0
        if lado is not None and lado != estado:
            racha = racha + 1 if lado == lado_racha else 1
            lado_racha = lado
            if estado is None or racha >= FONDO_CONFIRMAR:
                if estado is not None:
                    cambios.append({"fecha": fechas[i].isoformat(), "a": lado, "precio": round(closes[i])})
                estado, desde, precio_desde, racha, lado_racha, contra = lado, fechas[i].isoformat(), round(closes[i]), 0, None, 0
        elif lado == estado:
            racha, lado_racha = 0, None
    sma_hoy = sum(closes[-200:]) / 200
    sma_ant = sum(closes[-200 - lag:-lag]) / 200
    return {
        "estado": estado, "desde": desde, "precio_desde": precio_desde,
        # En revisión: el precio cerró del otro lado de la banda. `confirmados` cuenta los que además tienen la pendiente
        # de la SMA200 a favor del cambio; recién con 4 confirmados cambia el estado.
        "revision": ({"hacia": "down" if estado == "up" else "up", "cierres_precio": contra, "confirmados": racha,
                      "necesarios": FONDO_CONFIRMAR} if (contra or racha) else None),
        "hoy": {"mayer": round(closes[-1] / sma_hoy, 3), "sma_sube": sma_hoy > sma_ant},
        "cambios": cambios[-6:],
        "reglas": f"cierre semanal, precio ±{FONDO_BANDA:.0%} de la SMA200 con su pendiente a favor, {FONDO_CONFIRMAR} cierres seguidos",
    }


ESTRUCTURA_K = 2  # semanas a cada lado para confirmar un pivote


def estructura_de_precio(fechas: list, altos: list, bajos: list, cierres: list) -> dict | None:
    """
    Estructura de precio semanal, como línea APARTE de la tendencia de fondo (no alimenta el régimen R1-R4).

    Reglas (fijadas 2026-12-12 antes de probarlas; probadas en 4 mercados bajistas, no es mejor que la de fondo):
      * pivote = semana cuyo máximo (mínimo) es el mayor (menor) de las 2 semanas a cada lado, confirmado 2 semanas después;
      * pasa a BAJISTA cuando el cierre semanal rompe por debajo el último pivote-mínimo;
        pasa a ALCISTA cuando el cierre semanal rompe por encima el último pivote-máximo;
      * sin estado hasta la primera ruptura.
    Cierra tarde (mide cuando la estructura ya se rompió) y cambia de lado más que la tendencia de fondo.
    """
    n = len(cierres)
    if n < 3 * ESTRUCTURA_K + 2:
        return None
    k = ESTRUCTURA_K
    estado, desde, precio_desde, roto = None, None, None, None
    maxs, mins = [], []
    for i in range(n):
        j = i - k
        if j >= k:
            if altos[j] == max(altos[j - k:j + k + 1]):
                maxs.append((fechas[j], altos[j]))
            if bajos[j] == min(bajos[j - k:j + k + 1]):
                mins.append((fechas[j], bajos[j]))
        if mins and maxs:
            if estado != "down" and cierres[i] < mins[-1][1]:
                estado, desde, precio_desde, roto = "down", fechas[i], cierres[i], mins[-1]
            elif estado != "up" and cierres[i] > maxs[-1][1]:
                estado, desde, precio_desde, roto = "up", fechas[i], cierres[i], maxs[-1]
    if estado is None:
        return None
    return {
        "estado": estado, "desde": desde.isoformat(), "precio_desde": round(precio_desde),
        "nivel_roto": {"fecha": roto[0].isoformat(), "precio": round(roto[1])},
        "ultimo_maximo": {"fecha": maxs[-1][0].isoformat(), "precio": round(maxs[-1][1])},
        "ultimo_minimo": {"fecha": mins[-1][0].isoformat(), "precio": round(mins[-1][1])},
        "reglas": f"cierre semanal que rompe el último pivote ({k} semanas a cada lado)",
    }


def get_binance() -> dict:
    kd = get_json("https://api.binance.com/api/v3/klines",
                   {"symbol": "BTCUSDT", "interval": "1d", "limit": 1000})
    closes = np.array([float(k[4]) for k in kd])
    fechas_d = [datetime.fromtimestamp(k[0] / 1000, timezone.utc).date() for k in kd]
    price = float(closes[-1])
    prev_close = float(kd[-2][4])
    chg24h = (price / prev_close - 1) * 100
    s200 = sma(closes, 200)
    mayer = price / s200

    kw = get_json("https://api.binance.com/api/v3/klines",
                   {"symbol": "BTCUSDT", "interval": "1w", "limit": 520})
    wc = np.array([float(k[4]) for k in kw])
    w200 = sma(wc, min(200, len(wc)))
    wma_dist = (price / w200 - 1) * 100

    # Estructura de precio: sólo velas semanales CERRADAS (la de la semana en curso no cuenta).
    # Es dato de contexto: si falla, se pierde sólo esta línea.
    estructura_semanal = None
    try:
        ahora_ms = datetime.now(timezone.utc).timestamp() * 1000
        cerradas = [k for k in kw if float(k[6]) < ahora_ms]
        estructura_semanal = estructura_de_precio(
            [(datetime.fromtimestamp(k[0] / 1000, timezone.utc) + timedelta(days=6)).date() for k in cerradas],  # el domingo
            [float(k[2]) for k in cerradas], [float(k[3]) for k in cerradas], [float(k[4]) for k in cerradas])
    except Exception as e:
        logger.warning(f"Estructura de precio no disponible: {e}")

    # RSI(14): mismo esquema de suavizado que el original (Wilder aproximado,
    # semilla con la media simple de las primeras 14 diferencias). Puerto
    # literal, no una implementación de RSI "de libro" distinta.
    ag = al = 0.0
    for i in range(1, 15):
        d = wc[i] - wc[i - 1]
        if d > 0:
            ag += d
        else:
            al -= d
    ag /= 14
    al /= 14
    for i in range(15, len(wc)):
        d = wc[i] - wc[i - 1]
        ag = (ag * 13 + max(d, 0)) / 14
        al = (al * 13 + max(-d, 0)) / 14
    rsi = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)

    # Serie de 365 días para el sparkline (precio vs SMA200), y porque
    # compute_puell la reutiliza para el múltiplo de emisión minera.
    win = 365
    cs = closes[-win:]
    smas = [sma(closes, 200, i) for i in range(len(closes) - win, len(closes))]

    # Volumen 24h en USDT del par spot BTCUSDT de Binance. En su propio
    # try/except y no en el `safe()` de afuera a propósito: si este endpoint
    # falla, se pierde SÓLO el volumen — no el precio, Mayer, SMA200 ni RSI,
    # que es lo que pasaría si tirara la excepción hacia arriba y matara todo
    # el bloque `market`. Es un dato de contexto, no una de las capas duras.
    vol24h_usd = None
    try:
        t = get_json("https://api.binance.com/api/v3/ticker/24hr", {"symbol": "BTCUSDT"})
        vol24h_usd = float(t["quoteVolume"])
    except Exception as e:
        logger.warning(f"Volumen 24h no disponible: {e}")

    return {
        "price": price, "chg24h": chg24h, "mayer": mayer, "sma200": s200,
        "wmaDist": wma_dist, "wma200": w200, "rsi": rsi,
        "vol24hUsd": vol24h_usd,
        "fondo": tendencia_de_fondo(fechas_d, closes.tolist()),
        "estructura": estructura_semanal,
        "spark": {"cs": cs.tolist(), "smas": smas},
    }


def get_dominance() -> dict:
    """
    Dominancia de BTC sobre la capitalización total del mercado cripto.

    Único dato del proyecto que sale de CoinGecko — no lo publica ninguna de
    las fuentes que ya usamos (Binance es sólo BTC, CoinMetrics es on-chain de
    BTC). Va en su propio `safe()`: si CoinGecko falla o rate-limitea, el
    resto del ciclo se publica igual y el header muestra "—" en ese campo.
    """
    j = get_json("https://api.coingecko.com/api/v3/global")
    data = j["data"]
    return {
        "btcPct": float(data["market_cap_percentage"]["btc"]),
        "totalMcapUsd": float(data["total_market_cap"]["usd"]),
    }


# ============================================================================
# FUTUROS: funding, open interest
# ============================================================================

def get_futures(price: float) -> dict:
    pi = get_json("https://fapi.binance.com/fapi/v1/premiumIndex", {"symbol": "BTCUSDT"})
    oi = get_json("https://fapi.binance.com/fapi/v1/openInterest", {"symbol": "BTCUSDT"})
    funding_pct = float(pi["lastFundingRate"]) * 100
    oi_btc = float(oi["openInterest"])
    oi_usd = oi_btc * price
    # Mismo approx del original: supply fija en vez de calculada, puerto
    # literal. Sesga oi_pct_of_mc levemente a la baja con el correr de los años.
    mc_approx = price * 19.92e6
    oi_pct_of_mc = (oi_usd / mc_approx) * 100
    return {"fundingPct": funding_pct, "oiBtc": oi_btc, "oiUsd": oi_usd, "oiPctOfMc": oi_pct_of_mc}


# ============================================================================
# CALENDARIO DE HALVINGS Y PUELL MULTIPLE
# ============================================================================

HALVINGS = [
    (datetime(2009, 1, 3, tzinfo=timezone.utc), 50),
    (datetime(2012, 11, 28, tzinfo=timezone.utc), 25),
    (datetime(2016, 7, 9, tzinfo=timezone.utc), 12.5),
    (datetime(2020, 5, 11, tzinfo=timezone.utc), 6.25),
    (datetime(2024, 4, 20, tzinfo=timezone.utc), 3.125),
    (datetime(2028, 4, 1, tzinfo=timezone.utc), 1.5625),
]


def reward_at(date: datetime) -> float:
    r = 50.0
    for h_date, h_reward in HALVINGS:
        if date >= h_date:
            r = h_reward
    return r


def compute_puell(spark: dict) -> float:
    """Puell Multiple original (David Puell): emisión diaria vs su media de
    365 días. La emisión (bloques/día × recompensa) es pública y
    determinística — no requiere Coin Metrics, sólo el precio de Binance."""
    cs = spark["cs"]
    n = len(cs)
    today = utc_now()
    issuance = []
    for idx, price in enumerate(cs):
        days_ago = n - 1 - idx
        d = today - timedelta(days=days_ago)
        issuance.append(144 * reward_at(d) * price)  # ~144 bloques/día promedio
    avg365 = float(np.mean(issuance))
    return issuance[-1] / avg365


# ============================================================================
# COIN METRICS: hash ribbon
# ============================================================================

def get_coinmetrics() -> dict:
    """CapRealUSD quedó pago en Coin Metrics — igual que el original, sólo se
    pide lo gratis (market cap, hashrate, supply) y el hash ribbon sale de ahí."""
    free = "CapMrktCurUSD,HashRate,SplyCur"
    j = get_json(
        "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics",
        {"assets": "btc", "metrics": free, "frequency": "1d",
         "start_time": "2016-01-01", "page_size": 10000},
    )
    d = j.get("data") or []
    if not d:
        raise RuntimeError("Coin Metrics: sin datos")

    hr = np.array([float(r["HashRate"]) for r in d])
    i = len(d) - 1

    h30, h60 = sma(hr, 30), sma(hr, 60)
    h30p, h60p = sma(hr, 30, i - 7), sma(hr, 60, i - 7)
    above = h30 > h60
    cross_up = above and h30p <= h60p
    hash_state = "cross" if cross_up else ("up" if above else "cap")

    return {
        "hashState": hash_state, "hashrate": float(hr[i]),
        "mvrv": None, "z": None, "nupl": None, "realizedPrice": None,
        "puell": None, "paywalled": [],
    }


# ============================================================================
# MVRV / Z-SCORE / NUPL / REALIZED PRICE (bitcoin-data.com, con cache 24h)
# ============================================================================

def fetch_onchain_free() -> Optional[dict]:
    """MVRV, Z-Score, NUPL y Realized Price desde bitcoin-data.com (gratis
    pero limitado). Sin el intermediario del original (un segundo endpoint
    Vercel sólo para tener su propio edge cache): acá el cache es un archivo
    local, ver `onchain_free()`."""
    # Desde ~2026-11 el plan gratis sólo da datos con 7 días de demora ("Real-time data (last 7 days) requires an
    # active subscription"). Con una ventana de 5 días no llegaba NADA y se servía el cache viejo sin avisar
    # (quedó congelado del 01/11 al 14/11). Se pide una ventana de 21 días y se informa la fecha real del dato.
    end = utc_now().strftime("%Y-%m-%d")
    start = (utc_now() - timedelta(days=21)).strftime("%Y-%m-%d")
    base = "https://api.bitcoin-data.com/v1"

    def last(rows: list, field: str) -> Optional[float]:
        if not rows:
            return None
        v = rows[-1].get(field)
        return float(v) if isinstance(v, (int, float)) else None

    mvrv = get_json(f"{base}/mvrv", {"startday": start, "endday": end})
    z = get_json(f"{base}/mvrv-zscore", {"startday": start, "endday": end})
    nupl = get_json(f"{base}/nupl", {"startday": start, "endday": end})
    rp = get_json(f"{base}/realized-price", {"startday": start, "endday": end})

    return {
        "mvrv": last(mvrv, "mvrv"),
        "z": last(z, "mvrvZscore"),
        "nupl": last(nupl, "nupl"),
        "realizedPrice": last(rp, "realizedPrice"),
        "dataDate": (nupl[-1].get("d") if nupl else None),
        "updatedAt": utc_now().isoformat(),
    }


def onchain_free() -> dict:
    """Cache de 24h en disco. Si el refresh falla (rate limit u otro error),
    sirve el último valor cacheado en vez de romper — mismo espíritu que el
    stale-while-revalidate del edge de Vercel en el original."""
    cache = None
    if ONCHAIN_CACHE_PATH.exists():
        try:
            cache = json.loads(ONCHAIN_CACHE_PATH.read_text(encoding="utf-8"))
        except Exception:
            cache = None

    fresh_enough = (
        cache is not None
        and utc_now() - datetime.fromisoformat(cache["updatedAt"]) < timedelta(hours=ONCHAIN_FREE_CACHE_HOURS)
    )
    if fresh_enough:
        return cache

    try:
        fresh = fetch_onchain_free()
        if fresh["mvrv"] is None:
            raise RuntimeError("bitcoin-data.com: sin datos")
        tmp = ONCHAIN_CACHE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(fresh), encoding="utf-8")
        os.replace(tmp, ONCHAIN_CACHE_PATH)
        return fresh
    except Exception as e:
        if cache is not None:
            logger.warning(f"onchain-free falló ({e}), sirviendo cache de {cache['updatedAt']}")
            return cache
        raise


# ============================================================================
# DERIBIT: DVOL, Put/Call
# ============================================================================

def get_deribit() -> dict:
    now_ms = int(time.time() * 1000)
    vol = get_json(
        "https://www.deribit.com/api/v2/public/get_volatility_index_data",
        {"currency": "BTC", "resolution": 3600, "start_timestamp": now_ms - 172_800_000, "end_timestamp": now_ms},
    )
    rows = (vol.get("result") or {}).get("data") or []
    dvol = rows[-1][4] if rows else None

    book = get_json(
        "https://www.deribit.com/api/v2/public/get_book_summary_by_currency",
        {"currency": "BTC", "kind": "option"},
    )
    p = c = 0.0
    for o in book.get("result") or []:
        name = o.get("instrument_name", "")
        if name.endswith("-P"):
            p += o.get("open_interest", 0)
        elif name.endswith("-C"):
            c += o.get("open_interest", 0)
    put_call = (p / c) if c else None
    return {"dvol": dvol, "putCall": put_call}


# ============================================================================
# DERIBIT: GAMMA EXPOSURE (GEX)
# ============================================================================
#
# No hay ninguna fuente gratuita que publique GEX de BTC directamente (a
# diferencia de SPX, donde CBOE + años de backtesting de SqueezeMetrics
# dejaron una convención más o menos aceptada). Lo que hay es la cadena de
# opciones cruda de Deribit — de ahí lo calculamos nosotros con Black-Scholes,
# igual que hacen la mayoría de las calculadoras públicas de GEX para SPX.
#
# Dos cosas para tener muy presentes al leer el resultado:
#
# 1. El gamma es aproximado (Black-Scholes con r=0, usando el mark_iv que
#    publica Deribit por instrumento), no el gamma "real" que calcularía un
#    pricer institucional con la superficie de vol completa. Para el objetivo
#    de ver dónde se concentra la exposición por strike alcanza.
#
# 2. La convención de signo (calls = gamma positivo del dealer, puts =
#    negativo) es la que popularizó SqueezeMetrics para SPX asumiendo que los
#    market makers son la contraparte natural del flujo minorista. En BTC esa
#    composición de flujo NO está validada — buena parte del open interest en
#    Deribit es institucional (basis trades, estructurados), no minorista
#    comprando calls. Se usa la misma convención por ser la más citada, pero
#    a diferencia del resto de las señales de este archivo, ACÁ no hay ningún
#    test histórico detrás — es la categoría de "sin calibrar" más honesta
#    que tiene el proyecto. Tratar como mapa de posicionamiento, no como
#    señal con edge medido.

_DERIBIT_MONTHS = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}


def parse_deribit_option_name(name: str):
    """
    'BTC-27SEP26-90000-C' -> (vencimiento UTC, strike, 'C'|'P').

    Deribit liquida las opciones a las 08:00 UTC del día de vencimiento (dato
    de su documentación, no inventado). None si el nombre no tiene esta forma
    (contratos combo u otros instrumentos que puede traer el mismo endpoint).
    """
    parts = name.split("-")
    if len(parts) != 4:
        return None
    _, date_str, strike_str, opt_type = parts
    if opt_type not in ("C", "P") or len(date_str) not in (6, 7):
        return None
    try:
        day = int(date_str[:2])
        month = _DERIBIT_MONTHS[date_str[2:-2].upper()]
        year = 2000 + int(date_str[-2:])
        strike = float(strike_str)
    except (KeyError, ValueError):
        return None
    expiry = datetime(year, month, day, 8, 0, 0, tzinfo=timezone.utc)
    return expiry, strike, opt_type


def bs_gamma(spot: float, strike: float, years_to_expiry: float, iv: float) -> float:
    """Gamma de Black-Scholes, tasa libre de riesgo ~0 (misma simplificación
    que usan la mayoría de las calculadoras públicas de GEX — a estos plazos
    y con el nivel de IV de cripto, la tasa no mueve la aguja)."""
    d1 = (
        math.log(spot / strike) + 0.5 * iv * iv * years_to_expiry
    ) / (iv * math.sqrt(years_to_expiry))
    return math.exp(-0.5 * d1 * d1) / (math.sqrt(2 * math.pi) * spot * iv * math.sqrt(years_to_expiry))


def gex_total_en(spot: float, opciones: list) -> float:
    """GEX neto de TODA la cadena si el subyacente estuviera en `spot` (calls +, puts −)."""
    tot = 0.0
    for strike, es_call, years, iv, oi in opciones:
        g = bs_gamma(spot, strike, years, iv) * spot * spot * 0.01 * oi
        tot += g if es_call else -g
    return tot


def buscar_flip(spot: float, opciones: list, rango: float = 0.35, paso: float = 0.005) -> Optional[float]:
    """
    Gamma flip: el precio del subyacente en el que el GEX neto de la cadena cambia de signo.

    Se recalcula el gamma de TODAS las opciones en una grilla de precios hipotéticos (spot ± `rango`) y se busca
    el cruce por cero; si hay varios, el más cercano al spot. Es el método estándar (SpotGamma y similares).

    El método anterior acumulaba el GEX por strike calculado en el spot ACTUAL y buscaba dónde cambiaba de signo esa
    suma. Cuando el neto total es negativo (más gamma de puts, lo normal en una caída) la suma no cruza nunca y el
    flip quedaba vacío durante semanas. Medido el 2026-11-14: viejo = None; éste ≈ $71.800 con spot $65.400.
    """
    if not opciones:
        return None
    n = int(rango / paso)
    grilla = [spot * (1 + paso * i) for i in range(-n, n + 1)]
    valores = [gex_total_en(x, opciones) for x in grilla]
    cruces = []
    for (x0, v0), (x1, v1) in zip(zip(grilla, valores), zip(grilla[1:], valores[1:])):
        if v0 == 0:
            cruces.append(x0)
        elif (v0 < 0) != (v1 < 0):
            cruces.append(x0 + (x1 - x0) * (-v0 / (v1 - v0)))
    return min(cruces, key=lambda x: abs(x - spot)) if cruces else None


def get_gex(spot_price: Optional[float]) -> dict:
    if not spot_price:
        raise RuntimeError("Sin precio spot para calcular gamma")

    book = get_json(
        "https://www.deribit.com/api/v2/public/get_book_summary_by_currency",
        {"currency": "BTC", "kind": "option"},
    )
    now = utc_now()
    by_strike: dict = {}
    call_gex = put_gex = 0.0
    used = 0
    opciones = []

    for o in book.get("result") or []:
        oi = o.get("open_interest") or 0.0
        iv_pct = o.get("mark_iv")
        if not oi or not iv_pct:
            continue
        parsed = parse_deribit_option_name(o.get("instrument_name", ""))
        if parsed is None:
            continue
        expiry, strike, opt_type = parsed
        years = (expiry - now).total_seconds() / (365 * 86400)
        iv = iv_pct / 100.0
        if years <= 0 or iv <= 0:
            continue

        opciones.append((strike, opt_type == "C", years, iv, oi))
        gamma = bs_gamma(spot_price, strike, years, iv)
        # $ de gamma por 1% de movimiento del subyacente, convención estándar
        # (S² * 0.01) para poder sumar strikes y vencimientos distintos.
        dollar_gamma = gamma * spot_price * spot_price * 0.01 * oi

        bucket = by_strike.setdefault(strike, {"call_gex": 0.0, "put_gex": 0.0})
        if opt_type == "C":
            bucket["call_gex"] += dollar_gamma
            call_gex += dollar_gamma
        else:
            bucket["put_gex"] += dollar_gamma
            put_gex += dollar_gamma
        used += 1

    profile = sorted(
        (
            {"strike": k, "call_gex": v["call_gex"], "put_gex": v["put_gex"],
             "net_gex": v["call_gex"] - v["put_gex"]}
            for k, v in by_strike.items()
        ),
        key=lambda r: r["strike"],
    )

    flip_price = buscar_flip(spot_price, opciones)

    return {
        "net_gex_usd": call_gex - put_gex,
        "call_gex_usd": call_gex,
        "put_gex_usd": put_gex,
        "flip_price": round(flip_price, 2) if flip_price is not None else None,
        "flip_metodo": "gex_total_vs_spot",
        "spot_used": spot_price,
        "n_instruments": used,
        "profile": [
            {"strike": r["strike"], "call_gex": round(r["call_gex"], 2),
             "put_gex": round(r["put_gex"], 2), "net_gex": round(r["net_gex"], 2)}
            for r in profile
        ],
    }


# ============================================================================
# FEAR & GREED, FRED (macro)
# ============================================================================

def get_fear_greed() -> dict:
    j = get_json("https://api.alternative.me/fng/?limit=1", {})
    row = j["data"][0]
    return {"value": int(row["value"]), "label": row["value_classification"]}


def get_fred(key: Optional[str]) -> dict:
    if not key:
        raise RuntimeError("Falta FRED_API_KEY")

    def one(series: str) -> Optional[float]:
        j = get_json(
            "https://api.stlouisfed.org/fred/series/observations",
            {"series_id": series, "sort_order": "desc", "limit": 1, "file_type": "json", "api_key": key},
        )
        obs = (j.get("observations") or [None])[0]
        if not obs or obs["value"] == ".":
            return None
        return float(obs["value"])

    # DTWEXBGS = índice ponderado de comercio del USD (Fed) — proxy oficial
    # del DXY, no es el ticker de ICE. Mismo aviso que el original.
    return {"us10y": one("DGS10"), "ffr": one("DFF"), "dxyProxy": one("DTWEXBGS")}


# ============================================================================
# ORQUESTACIÓN
# ============================================================================

def safe(out: dict, key: str, fn) -> None:
    try:
        out[key] = fn()
        out["sources"][key] = "ok"
    except Exception as e:
        out["sources"][key] = f"error: {e}"
        logger.warning(f"Fuente '{key}' falló: {e}")


def save_json_atomic(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def load_prev_output() -> dict:
    try:
        return json.loads(OUTPUT_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def collect() -> None:
    logger.info("=" * 60)
    logger.info("Iniciando ciclo de recolección (BTC Cycle Terminal)")

    prev = load_prev_output()
    out = {"updatedAt": utc_now().isoformat(), "sources": {}}

    safe(out, "market", get_binance)
    safe(out, "futures", lambda: get_futures((out.get("market") or {}).get("price")))
    safe(out, "onchain", get_coinmetrics)

    if out.get("onchain") and out.get("market", {}).get("spark"):
        try:
            out["onchain"]["puell"] = compute_puell(out["market"]["spark"])
        except Exception as e:
            logger.warning(f"Puell Multiple falló: {e}")

    if out.get("onchain"):
        try:
            free = onchain_free()
            out["onchain"].update({
                "mvrv": free["mvrv"], "z": free["z"], "nupl": free["nupl"],
                "realizedPrice": free["realizedPrice"], "freeSource": "bitcoin-data.com",
                "dataDate": free.get("dataDate"), "fetchedAt": free.get("updatedAt"),
            })
            # Un cache de hace más de 2 días se avisa: antes se servía el del 01/11 durante dos semanas como si fuera de hoy.
            try:
                viejo = utc_now() - datetime.fromisoformat(free["updatedAt"]) > timedelta(hours=48)
            except Exception:
                viejo = False
            if viejo:
                out["onchain"]["stale"] = True
        except Exception as e:
            manual = {}
            if MANUAL_ONCHAIN_PATH.exists():
                manual = json.loads(MANUAL_ONCHAIN_PATH.read_text(encoding="utf-8"))
            has_manual = any(manual.get(k) is not None for k in ("mvrv", "z", "nupl", "realizedPrice"))
            if has_manual:
                out["onchain"].update({
                    "mvrv": manual.get("mvrv"), "z": manual.get("z"),
                    "nupl": manual.get("nupl"), "realizedPrice": manual.get("realizedPrice"),
                    "manualDate": manual.get("updatedAt"), "manualSource": manual.get("source"),
                })
                logger.info(f"On-chain gratis falló ({e}), usando valores manuales de {manual.get('updatedAt')}")
            else:
                out["onchain"]["paywalled"] = ["mvrv", "z", "nupl", "realizedPrice"]
                logger.warning(f"On-chain gratis falló ({e}) y no hay fallback manual")

        if out["sources"]["onchain"] == "ok" and out["onchain"].get("stale"):
            out["sources"]["onchain"] = f"stale: MVRV/Z-Score/NUPL/Realized Price del {out['onchain'].get('fetchedAt', '?')[:10]} (la fuente gratuita no respondió)"
        elif out["sources"]["onchain"] == "ok" and out["onchain"].get("paywalled"):
            out["sources"]["onchain"] = "parcial: MVRV/Z-Score/NUPL/Realized Price sin datos (fuente gratuita agotada)"
        elif out["sources"]["onchain"] == "ok" and out["onchain"].get("manualDate"):
            out["sources"]["onchain"] = f"parcial: MVRV/Z-Score/NUPL/Realized Price son manuales ({out['onchain']['manualDate']})"

    safe(out, "derivs", get_deribit)
    safe(out, "gex", lambda: get_gex((out.get("market") or {}).get("price")))
    safe(out, "dominance", get_dominance)
    safe(out, "fng", get_fear_greed)
    safe(out, "macro", lambda: get_fred(os.environ.get("FRED_API_KEY")))

    # FRED devuelve 502 Bad Gateway de forma intermitente (visto dos veces en
    # una tarde). Sin fallback, esa corrida entera pierde us10y/ffr/dxyProxy
    # y la tarjeta Macro se muestra vacía por 30 min — ruidoso para un dato
    # que en la práctica cambia una vez por día, no cada media hora. Se sirve
    # el último valor bueno en vez de nada, con la fuente marcada como stale.
    if out["sources"].get("macro") != "ok" and prev.get("macro"):
        out["macro"] = prev["macro"]
        out["sources"]["macro"] = f"stale (dato de {prev.get('updatedAt', '?')}): {out['sources']['macro']}"
        logger.info("Macro: FRED falló, sirviendo último valor bueno")

    save_json_atomic(OUTPUT_PATH, out)
    logger.info(f"Output guardado en {OUTPUT_PATH}. Fuentes: {out['sources']}")


if __name__ == "__main__":
    try:
        collect()
    except Exception as e:
        logger.exception(f"Error fatal: {e}")
        raise SystemExit(1)
