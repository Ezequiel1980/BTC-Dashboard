"""
Capa de Bybit: precios, velas, instrumentos y basis contra Binance.

POR QUÉ ESTE MÓDULO EXISTE
--------------------------
Los niveles de liquidación salen del mapa, que se calcula con interés abierto
y velas de **Binance**. Pero el bot va a operar en **Bybit**. Si una señal se
calcula con precios de un exchange y se ejecuta en otro, la entrada, el stop y
el objetivo quedan corridos por la diferencia entre los dos — y con stops de
0,5% a 1%, una diferencia de 0,1% ya se come un quinto del riesgo.

Entonces:

1. El GATILLO se confirma con velas de Bybit, no de Binance. El barrido y el
   cierre de vuelta tienen que haber pasado en el libro donde se va a operar.
2. Los precios se convierten de Binance a Bybit aplicando el basis en vivo.
3. Todo se redondea al `tickSize` del instrumento: un precio que el exchange
   no acepta no es un precio.
4. Si el basis supera el máximo, la señal se descarta. Una diferencia grande
   entre los dos mercados significa que el nivel calculado en uno no
   corresponde a un nivel real en el otro.
"""

from __future__ import annotations

import logging
import math
import os
import time
from typing import Dict, List, Optional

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

logger = logging.getLogger(__name__)

BYBIT_REST = "https://api.bybit.com"
BYBIT_TESTNET_REST = "https://api-testnet.bybit.com"
BYBIT_DEMO_REST = "https://api-demo.bybit.com"
BINANCE_REST = "https://fapi.binance.com"

# ── Los tres entornos de Bybit ────────────────────────────────────────────
#
#   mainnet   plata real
#   demo      api-demo.bybit.com — fondos ficticios sobre el LIBRO REAL de
#             mainnet. Los precios son los verdaderos.
#   testnet   api-testnet.bybit.com — libro propio y ficticio, que cotiza
#             1-2% distinto del mercado (medido: BTCUSDT -1,385%).
#
# La diferencia entre demo y testnet es la que decide si el bot se puede
# probar en serio: en testnet toda señal se rechaza por basis, porque el
# precio de referencia no es el del mercado. En demo el basis es el real.
BYBIT_ENV = os.environ.get("BYBIT_ENV", "demo").lower()

_REST_POR_ENV = {
    "mainnet": BYBIT_REST,
    "demo": BYBIT_DEMO_REST,
    "testnet": BYBIT_TESTNET_REST,
}

# Basis máximo tolerado, como fracción. Por encima de esto la señal se
# descarta: 0,1% sobre un stop de 0,8% es más del 12% del riesgo, y el nivel
# calculado en Binance deja de representar un nivel real en Bybit.
BASIS_MAXIMO = 0.001

# ── Datos de mercado vs. ejecución ────────────────────────────────────────
#
# EL TESTNET DE BYBIT TIENE SU PROPIO LIBRO, QUE NO SIGUE AL MERCADO REAL.
# Medido el 2026-10-15:
#
#     símbolo    Binance      Bybit mainnet   basis     Bybit testnet   basis
#     BTCUSDT    82.152,40    82.154,00      +0,002%    81.014,70     -1,385%
#     ETHUSDT     2.438,92     2.438,82      -0,004%     2.388,82     -2,055%
#
# El basis real entre los dos exchanges es de milésimas de punto porcentual.
# Contra testnet da más de 1%, que es cien veces el máximo tolerado: con
# testnet como fuente de precios, TODA señal se rechaza por basis y el motor
# no se puede probar.
#
# Por eso los PRECIOS Y LAS VELAS salen siempre de mainnet, y sólo las ÓRDENES
# van a testnet. Es lo correcto además por otro motivo: una señal calculada
# sobre un libro ficticio no se parece a la que se va a operar en vivo, y el
# scorecard mediría otra cosa.
MERCADO_SIEMPRE_MAINNET = os.environ.get("BOT_MERCADO_MAINNET", "1") not in ("0", "false", "no")


def _base_mercado(testnet: bool = False) -> str:
    """
    URL para DATOS. Siempre mainnet.

    Demo trading comparte el libro de mainnet, así que para datos daría lo
    mismo; se pide a mainnet igual para que el comportamiento no dependa del
    entorno y para no gastar el rate limit de la cuenta demo en velas.
    """
    if MERCADO_SIEMPRE_MAINNET:
        return BYBIT_REST
    return _REST_POR_ENV.get(BYBIT_ENV, BYBIT_REST)


def base_ejecucion() -> str:
    """URL para ÓRDENES. Acá sí manda el entorno: es donde se pone la plata."""
    return _REST_POR_ENV.get(BYBIT_ENV, BYBIT_DEMO_REST)


# Cache de instrumentos: tickSize y qtyStep no cambian de un minuto a otro, y
# pedirlos en cada señal sería gastar rate limit en un dato estático.
_INSTRUMENTOS: Dict[str, Dict] = {}
_INSTRUMENTOS_TS = 0.0
_INSTRUMENTOS_TTL = 3600


def _get(url: str, params: dict, timeout: float = 15) -> Optional[dict]:
    try:
        r = _bget(url, params=params, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"{url.rsplit('/', 1)[-1]}: {e}")
        return None


# ── Instrumentos ───────────────────────────────────────────────────────────

def instrumentos(testnet: bool = False) -> Dict[str, Dict]:
    """
    tickSize, qtyStep y mínimos por símbolo, cacheados una hora.

    Son los valores a los que hay que redondear TODO precio y TODA cantidad
    antes de mandar una orden. Redondear a mano con un número inventado es la
    forma más fácil de que el exchange rechace la orden justo cuando importa.
    """
    global _INSTRUMENTOS, _INSTRUMENTOS_TS

    from . import exchange
    if exchange.es_bitunix():
        # Se opera en Bitunix: el redondeo de precio y cantidad tiene que ser el de SU libro, no el de Bybit.
        from . import bitunix_como_bybit
        return bitunix_como_bybit.instrumentos()

    if _INSTRUMENTOS and (time.time() - _INSTRUMENTOS_TS) < _INSTRUMENTOS_TTL:
        return _INSTRUMENTOS

    base = _base_mercado(testnet)
    datos = _get(f"{base}/v5/market/instruments-info",
                 {"category": "linear", "limit": 1000})
    if not datos or datos.get("retCode") != 0:
        return _INSTRUMENTOS  # se conserva el cache viejo antes que quedar sin nada

    nuevos = {}
    for it in (datos.get("result") or {}).get("list") or []:
        try:
            nuevos[it["symbol"]] = {
                "tick_size": float(it["priceFilter"]["tickSize"]),
                "qty_step": float(it["lotSizeFilter"]["qtyStep"]),
                "min_qty": float(it["lotSizeFilter"]["minOrderQty"]),
                "max_leverage": float(it["leverageFilter"]["maxLeverage"]),
                "estado": it.get("status"),
            }
        except (KeyError, TypeError, ValueError):
            continue

    if nuevos:
        _INSTRUMENTOS = nuevos
        _INSTRUMENTOS_TS = time.time()
        logger.info(f"Bybit: {len(nuevos)} instrumentos cacheados")

    return _INSTRUMENTOS


def redondear_precio(precio: float, symbol: str, testnet: bool = False) -> Optional[float]:
    """Al tickSize del instrumento. None si el símbolo no existe en Bybit."""
    info = instrumentos(testnet).get(symbol)
    if not info or not info["tick_size"]:
        return None
    tick = info["tick_size"]
    redondeado = round(precio / tick) * tick
    # El redondeo binario deja colas (0,30000000000000004): se corta según los
    # decimales que tenga el propio tick.
    decimales = max(0, -int(math.floor(math.log10(tick)))) if tick < 1 else 0
    return round(redondeado, decimales)


def redondear_cantidad(cantidad: float, symbol: str, testnet: bool = False) -> Optional[float]:
    """Al qtyStep, hacia abajo: redondear hacia arriba puede pasarse del
    riesgo calculado, y el tamaño es lo último que se quiere que crezca solo."""
    info = instrumentos(testnet).get(symbol)
    if not info or not info["qty_step"]:
        return None
    paso = info["qty_step"]
    cantidad = math.floor(cantidad / paso) * paso
    decimales = max(0, -int(math.floor(math.log10(paso)))) if paso < 1 else 0
    cantidad = round(cantidad, decimales)
    return cantidad if cantidad >= info["min_qty"] else None


# ── Precios y basis ────────────────────────────────────────────────────────

def precio_bybit(symbol: str, testnet: bool = False) -> Optional[float]:
    base = _base_mercado(testnet)
    datos = _get(f"{base}/v5/market/tickers", {"category": "linear", "symbol": symbol})
    if not datos or datos.get("retCode") != 0:
        return None
    lista = (datos.get("result") or {}).get("list") or []
    if not lista:
        return None
    try:
        return float(lista[0]["lastPrice"])
    except (KeyError, TypeError, ValueError):
        return None


def precio_binance(symbol: str) -> Optional[float]:
    datos = _get(f"{BINANCE_REST}/fapi/v1/ticker/price", {"symbol": symbol})
    try:
        return float(datos["price"]) if datos else None
    except (KeyError, TypeError, ValueError):
        return None


def calcular_basis(symbol: str, testnet: bool = False) -> Optional[Dict]:
    """
    Diferencia entre los dos mercados, ahora.

    `basis` positivo = Bybit cotiza por encima de Binance. El factor es lo que
    hay que multiplicar a un precio de Binance para llevarlo a Bybit.
    """
    pb = precio_bybit(symbol, testnet)
    pn = precio_binance(symbol)
    if not pb or not pn:
        return None

    basis = (pb - pn) / pn
    return {
        "precio_bybit": pb,
        "precio_binance": pn,
        "basis": round(basis, 6),
        "basis_pct": round(basis * 100, 4),
        "factor": pb / pn,
        "aceptable": abs(basis) <= BASIS_MAXIMO,
    }


def convertir(precio_binance_: float, basis: Dict, symbol: str,
              testnet: bool = False) -> Optional[float]:
    """Un precio de Binance llevado a Bybit y redondeado al tick."""
    return redondear_precio(precio_binance_ * basis["factor"], symbol, testnet)


# ── Velas ──────────────────────────────────────────────────────────────────

def velas(symbol: str, intervalo: str = "15", limite: int = 20,
          testnet: bool = False) -> List[Dict]:
    """
    Velas de Bybit, de la más vieja a la más nueva.

    El gatillo se confirma acá y no en Binance: el barrido y el cierre de
    vuelta tienen que haber pasado en el libro donde se va a operar. Un nivel
    puede barrerse en un exchange y no en el otro, y operar sobre el barrido
    del exchange equivocado es operar sobre algo que no pasó.

    `intervalo` en minutos como string, que es como lo pide Bybit ("5", "15").
    """
    base = _base_mercado(testnet)
    datos = _get(f"{base}/v5/market/kline", {
        "category": "linear", "symbol": symbol,
        "interval": intervalo, "limit": limite,
    })
    if not datos or datos.get("retCode") != 0:
        return []

    out = []
    # Bybit devuelve [inicio, open, high, low, close, volumen, turnover] de la
    # más NUEVA a la más vieja: se invierte para que el orden sea el natural.
    for v in reversed((datos.get("result") or {}).get("list") or []):
        try:
            out.append({
                "inicio_ms": int(v[0]),
                "open": float(v[1]),
                "high": float(v[2]),
                "low": float(v[3]),
                "close": float(v[4]),
                "volumen": float(v[5]),
            })
        except (IndexError, TypeError, ValueError):
            continue
    return out


def existe(symbol: str, testnet: bool = False) -> bool:
    """Si el símbolo se puede operar en Bybit linear. No todos los del mapa
    están: el mapa sale de Binance."""
    info = instrumentos(testnet).get(symbol)
    return bool(info and info.get("estado") == "Trading")
