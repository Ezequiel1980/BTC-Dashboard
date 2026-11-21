#!/usr/bin/env python3
"""
niveles_del_dia.py — Los niveles que importan hoy, por símbolo.

Pensado para consumirse a las 08:00 ART antes de operar, y para alimentar las
alertas de proximidad. Contesta cuatro cosas y nada más:

    1. ¿Dónde está el máximo y el mínimo de la sesión anterior? (PDH/PDL)
    2. ¿Cuál es el pool de liquidez más cercano arriba y abajo, por nivel?
    3. ¿Qué está haciendo BTC? (porque una alt no se opera contra BTC en contra)
    4. ¿Qué tan viejo es todo esto?

POR QUÉ SALE DEL MAPA DENSO Y NO DE LOS POOLS DEL COLLECTOR
-----------------------------------------------------------
Los pools de collector.py existen sólo para BTCUSDT y en x3-x25. El mapa denso
cubre los 22 símbolos en x10-x100, que son los apalancamientos cuyos niveles
caen a 1-2% del precio — la distancia a la que se opera en scalping.

Los niveles que devuelve son los que siguen VIVOS: un segmento que llega hasta
la última columna no fue tocado por el precio. Los ya barridos no se informan;
esa liquidez se ejecutó.

Salida: niveles_del_dia_<SYMBOL>.json en LIQ_DATA_DIR, más un índice.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

import requests


# Las requests a Binance pasan por el cliente único: lee
# X-MBX-USED-WEIGHT-1M, frena al 70% del límite y respeta Retry-After. Acá
# el navegador, la VM y el desarrollo comparten IP, así que el límite es uno
# solo y cada proceso cuidándose por su cuenta no alcanza. Las URLs que no
# son de Binance pasan derecho.
from binance_cliente import get as _bget

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore

BINANCE_API = "https://fapi.binance.com"

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
LOG_PATH = DATA_DIR / "niveles_del_dia.log"

# La zona horaria define qué es "la sesión anterior". Con America/Argentina,
# la vela diaria que importa es la que cierra a las 21:00 ART (00:00 UTC).
TZ = os.environ.get("LIQ_TZ", "America/Argentina/Buenos_Aires")

# Timeframe del que se leen los niveles. 1h es el que usa el plan para marcar
# zonas; 15m sería demasiado ruidoso para un brief de la mañana.
TIMEFRAME = os.environ.get("LIQ_NIVELES_TF", "1h")

# Cuántos niveles informar de cada lado.
TOP_N = int(os.environ.get("LIQ_NIVELES_TOP", "4"))

# Apalancamientos relevantes para scalping.
NIVELES = ("x10", "x25", "x50", "x100")

DATA_DIR.mkdir(parents=True, exist_ok=True)

_handlers = [logging.FileHandler(LOG_PATH, encoding="utf-8")]
if sys.stderr.isatty():
    _handlers.append(logging.StreamHandler())
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=_handlers,
)
logger = logging.getLogger(__name__)


def ahora_local() -> datetime:
    if ZoneInfo:
        try:
            return datetime.now(tz=ZoneInfo(TZ))
        except Exception:  # noqa: BLE001
            pass
    return datetime.now(timezone.utc)


def iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ============================================================================
# PDH / PDL
# ============================================================================

def sesion_anterior(symbol: str) -> Optional[Dict]:
    """
    Máximo y mínimo de la sesión anterior, en velas diarias de Binance (que
    cierran a las 00:00 UTC = 21:00 ART).

    Se pide la penúltima vela cerrada y no la última: la última puede estar en
    formación, y un PDH que todavía se puede mover no es un PDH.
    """
    try:
        r = _bget(f"{BINANCE_API}/fapi/v1/klines",
                         params={"symbol": symbol, "interval": "1d", "limit": 3},
                         timeout=20)
        r.raise_for_status()
        velas = r.json()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"{symbol}: no se pudo leer la sesión anterior: {e}")
        return None

    if len(velas) < 2:
        return None

    v = velas[-2]  # la última cerrada
    return {
        "desde": iso_z(datetime.fromtimestamp(v[0] / 1000, tz=timezone.utc)),
        "pdh": float(v[2]),
        "pdl": float(v[3]),
        "cierre": float(v[4]),
    }


# ============================================================================
# Pools vivos
# ============================================================================

def pools_vivos(symbol: str, precio: float) -> Dict[str, List[Dict]]:
    """
    Niveles sin barrer, arriba y abajo del precio, leídos del mapa denso.

    Un segmento cuyo `c1` llega a la última columna nunca fue tocado por el
    precio. Los demás ya se ejecutaron y no se informan.
    """
    ruta = DATA_DIR / f"liq_heatmap_{symbol}.json"
    if not ruta.exists():
        logger.warning(f"{symbol}: falta {ruta.name} (¿corrió liq_heatmap.py?)")
        return {"arriba": [], "abajo": []}

    try:
        data = json.loads(ruta.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"{symbol}: {ruta.name} ilegible: {e}")
        return {"arriba": [], "abajo": []}

    tf = (data.get("timeframes") or {}).get(TIMEFRAME)
    if not tf:
        return {"arriba": [], "abajo": []}

    n_cols = len(tf["times"])
    precios = tf["prices"]

    # Dónde empieza el interés abierto MEDIDO. Lo anterior está estimado desde
    # el volumen de cada vela, que es una suposición: el volumen incluye
    # cierres, y una vela puede tener volumen enorme sin que cambie el OI.
    #
    # El bot opera sólo con niveles medidos, así que cada nivel viaja con el
    # flag en vez de que el consumidor tenga que deducirlo.
    desde_medido = tf.get("oi_from_col") or 0

    # Acumula por (fila, nivel, lado, medido): un nivel con aportes de las dos
    # zonas se parte en dos entradas, porque son datos de distinta calidad y
    # sumarlos haría pasar por medido a algo que en parte no lo es.
    acc: Dict[tuple, float] = {}
    for lev, por_lado in (tf.get("segments") or {}).items():
        if lev not in NIVELES:
            continue
        for lado, segs in por_lado.items():
            for r, c0, c1, v in segs:
                if c1 < n_cols:
                    continue  # ya barrido
                if not 0 <= r < len(precios):
                    continue
                # El segmento es medido si NACIÓ en la zona con OI real: su
                # volumen salió de un ΔOI, no de una estimación.
                medido = c0 >= desde_medido
                clave = (r, lev, lado, medido)
                acc[clave] = acc.get(clave, 0.0) + v

    arriba, abajo = [], []
    for (r, lev, lado, medido), vol in acc.items():
        p = precios[r]
        item = {
            "precio": round(p, 8),
            "nivel": lev,
            "lado": lado,
            "volumen_btc": round(vol, 3),
            "distancia_pct": round(100 * (p - precio) / precio, 3),
            # True = salió de ΔOI real. El bot sólo usa estos.
            "medido": medido,
        }
        (arriba if p > precio else abajo).append(item)

    # Más cercanos primero: para operar, un nivel a 0,3% importa más que uno
    # a 5% aunque el segundo tenga más volumen.
    # Más cercanos primero y, a igual distancia, los medidos antes que los
    # estimados: si hay que recortar a TOP_N, que sobrevivan los que el bot
    # puede usar.
    arriba.sort(key=lambda x: (x["distancia_pct"], not x["medido"]))
    abajo.sort(key=lambda x: (-x["distancia_pct"], not x["medido"]))

    return {"arriba": arriba[:TOP_N], "abajo": abajo[:TOP_N]}


# ============================================================================
# Contexto de BTC
# ============================================================================

def contexto_btc() -> Optional[Dict]:
    """
    Sesgo de BTC en 4h y dónde está parado.

    El plan dice revisar BTC antes de cualquier gatillo en alts, así que el
    brief lo trae resuelto en vez de obligar a abrir otra pantalla. El sesgo
    es deliberadamente simple —precio contra la media de 50 velas de 4h— para
    que sea reproducible y no una opinión.
    """
    try:
        r = _bget(f"{BINANCE_API}/fapi/v1/klines",
                         params={"symbol": "BTCUSDT", "interval": "4h", "limit": 50},
                         timeout=20)
        r.raise_for_status()
        velas = r.json()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"contexto de BTC: {e}")
        return None

    cierres = [float(v[4]) for v in velas]
    if not cierres:
        return None

    precio = cierres[-1]
    media = sum(cierres) / len(cierres)
    dist = 100 * (precio - media) / media

    if dist > 1:
        sesgo = "alcista"
    elif dist < -1:
        sesgo = "bajista"
    else:
        sesgo = "lateral"

    return {
        "precio": round(precio, 2),
        "media_50_4h": round(media, 2),
        "distancia_pct": round(dist, 2),
        "sesgo_4h": sesgo,
    }


# ============================================================================
# Armado
# ============================================================================

def precio_actual(symbol: str) -> Optional[float]:
    try:
        r = _bget(f"{BINANCE_API}/fapi/v1/ticker/price",
                         params={"symbol": symbol}, timeout=15)
        r.raise_for_status()
        return float(r.json()["price"])
    except Exception as e:  # noqa: BLE001
        logger.warning(f"{symbol}: sin precio: {e}")
        return None


def construir(symbol: str, btc: Optional[Dict]) -> Optional[Dict]:
    precio = precio_actual(symbol)
    if precio is None:
        return None

    pools = pools_vivos(symbol, precio)
    sesion = sesion_anterior(symbol)

    salida = {
        "symbol": symbol,
        # Las liquidaciones ejecutadas de ESTE símbolo, no las de todos.
        "liquidaciones_recientes": liquidaciones_de(symbol),
        "generado_at": iso_z(datetime.now(timezone.utc)),
        "generado_local": ahora_local().strftime("%Y-%m-%d %H:%M:%S %Z"),
        "timeframe_niveles": TIMEFRAME,
        "precio": precio,
        "sesion_anterior": sesion,
        "pools": pools,
        "btc": btc,
    }

    if sesion:
        salida["vs_sesion_anterior"] = {
            "sobre_pdh": precio > sesion["pdh"],
            "bajo_pdl": precio < sesion["pdl"],
            "dist_pdh_pct": round(100 * (sesion["pdh"] - precio) / precio, 3),
            "dist_pdl_pct": round(100 * (sesion["pdl"] - precio) / precio, 3),
        }

    return salida


def liquidaciones_de(symbol: str, minutos: int = 60, tope: int = 20) -> List[Dict]:
    """
    Liquidaciones ejecutadas del símbolo en la última hora.

    El feed de OKX trae todos los instrumentos del mapa en un solo archivo;
    acá se filtra para que el JSON de cada símbolo muestre sólo lo suyo. Los
    eventos sin `symbol` son previos a que el campo existiera y se descartan
    en vez de asignarlos a alguien.
    """
    ruta = DATA_DIR / "liq_events.jsonl"
    if not ruta.exists():
        return []

    corte = datetime.now(timezone.utc) - timedelta(minutes=minutos)
    out = []
    try:
        for linea in ruta.read_text(encoding="utf-8").splitlines():
            linea = linea.strip()
            if not linea:
                continue
            try:
                ev = json.loads(linea)
            except ValueError:
                continue
            if ev.get("symbol") != symbol:
                continue
            try:
                cuando = datetime.strptime(ev["timestamp"], "%Y-%m-%dT%H:%M:%SZ").replace(
                    tzinfo=timezone.utc
                )
            except (KeyError, ValueError):
                continue
            if cuando >= corte:
                out.append(ev)
    except Exception as e:  # noqa: BLE001
        logger.debug(f"liq_events ilegible: {e}")
        return []

    return out[-tope:]


def guardar(path: Path, data: Dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def exportar_csv(symbol: str, data: Dict) -> str:
    """
    Los niveles en CSV, para cruzarlos con el indicador propio en TradingView.

    Una línea por nivel y columnas planas: cualquier cosa que lea CSV lo
    importa, y el Pine de `input.text_area` acepta pegarlo tal cual.

    Se incluyen PDH y PDL además de los pools: son los otros dos niveles que
    el plan mira, y tenerlos en el mismo archivo evita cruzar dos fuentes.
    """
    filas = ["precio,tipo,nivel,lado,volumen_btc,distancia_pct,medido"]

    sesion = data.get("sesion_anterior") or {}
    precio = data["precio"]
    for clave, etiqueta in (("pdh", "PDH"), ("pdl", "PDL")):
        v = sesion.get(clave)
        if v:
            filas.append(f"{v},{etiqueta},,,,{round(100 * (v - precio) / precio, 3)},si")

    for lado, items in (data.get("pools") or {}).items():
        for p in items:
            filas.append(
                f"{p['precio']},POOL,{p['nivel']},{p['lado']},"
                f"{p['volumen_btc']},{p['distancia_pct']},"
                f"{'si' if p.get('medido') else 'no'}"
            )

    return chr(10).join(filas) + chr(10)


def simbolos() -> List[str]:
    """Los del mapa denso: así la lista nunca se desincroniza del selector."""
    indice = DATA_DIR / "liq_heatmap_index.json"
    if indice.exists():
        try:
            d = json.loads(indice.read_text(encoding="utf-8"))
            return [s["symbol"] for s in d.get("symbols", [])]
        except Exception:  # noqa: BLE001
            pass
    return ["BTCUSDT"]


def main() -> int:
    t0 = time.time()
    btc = contexto_btc()
    syms = simbolos()

    hechos = []
    for s in syms:
        try:
            d = construir(s, btc)
        except Exception as e:  # noqa: BLE001
            logger.error(f"{s}: {e!r}")
            continue
        if d:
            guardar(DATA_DIR / f"niveles_del_dia_{s}.json", d)
            # Mismo contenido en CSV, para importar en TradingView.
            (DATA_DIR / f"niveles_del_dia_{s}.csv").write_text(
                exportar_csv(s, d), encoding="utf-8"
            )
            hechos.append(s)

    guardar(DATA_DIR / "niveles_del_dia_index.json", {
        "generado_at": iso_z(datetime.now(timezone.utc)),
        "timeframe": TIMEFRAME,
        "symbols": hechos,
        "btc": btc,
    })

    logger.info(f"niveles del día: {len(hechos)}/{len(syms)} símbolos en {time.time()-t0:.1f}s")
    return 0 if hechos else 1


if __name__ == "__main__":
    sys.exit(main())
