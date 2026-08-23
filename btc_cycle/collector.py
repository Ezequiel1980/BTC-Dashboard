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
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import requests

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
    resp = requests.get(url, params=params, headers=h, timeout=timeout)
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

def get_binance() -> dict:
    kd = get_json("https://api.binance.com/api/v3/klines",
                   {"symbol": "BTCUSDT", "interval": "1d", "limit": 1000})
    closes = np.array([float(k[4]) for k in kd])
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

    return {
        "price": price, "chg24h": chg24h, "mayer": mayer, "sma200": s200,
        "wmaDist": wma_dist, "wma200": w200, "rsi": rsi,
        "spark": {"cs": cs.tolist(), "smas": smas},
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
    end = utc_now().strftime("%Y-%m-%d")
    start = (utc_now() - timedelta(days=5)).strftime("%Y-%m-%d")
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


def collect() -> None:
    logger.info("=" * 60)
    logger.info("Iniciando ciclo de recolección (BTC Cycle Terminal)")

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
            })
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

        if out["sources"]["onchain"] == "ok" and out["onchain"].get("paywalled"):
            out["sources"]["onchain"] = "parcial: MVRV/Z-Score/NUPL/Realized Price sin datos (fuente gratuita agotada)"
        elif out["sources"]["onchain"] == "ok" and out["onchain"].get("manualDate"):
            out["sources"]["onchain"] = f"parcial: MVRV/Z-Score/NUPL/Realized Price son manuales ({out['onchain']['manualDate']})"

    safe(out, "derivs", get_deribit)
    safe(out, "fng", get_fear_greed)
    safe(out, "macro", lambda: get_fred(os.environ.get("FRED_API_KEY")))

    save_json_atomic(OUTPUT_PATH, out)
    logger.info(f"Output guardado en {OUTPUT_PATH}. Fuentes: {out['sources']}")


if __name__ == "__main__":
    try:
        collect()
    except Exception as e:
        logger.exception(f"Error fatal: {e}")
        raise SystemExit(1)
