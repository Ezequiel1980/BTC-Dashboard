"""
Liquidez del símbolo al momento de la señal.

Tres medidas, las tres sobre Bybit linear, que es donde se ejecuta:

    volumen 24h   ≥ 100M USD
    spread        ≤ 0,05%
    profundidad   a ±0,5% ≥ 5× el nocional del trade

POR QUÉ LAS TRES Y NO UNA
-------------------------
Miden cosas distintas que fallan por separado. El volumen 24h dice si el
símbolo tiene interés sostenido, pero es un promedio: un activo puede tener
200M de volumen diario y el libro vacío a las 4 de la mañana. El spread dice
cuánto cuesta entrar ahora mismo. La profundidad dice si la orden entra sin
mover el precio — y es la única de las tres que depende del tamaño de la
operación, que es justo lo que cambió cuando el sizing pasó a 5% del capital:
con 92.000 USD de capital el nocional es ~13.800, y eso ya no entra en
cualquier libro.

LA PROFUNDIDAD SE MIDE EN LA BANDA, Y TAMBIÉN POR LADO
------------------------------------------------------
El criterio es el pedido: suma de bids y asks dentro de ±0,5% del mid ≥ 5× el
nocional. Pero se reportan los dos lados por separado en el contexto de la
señal, porque el total puede esconder un libro torcido: 70.000 de bids y
2.000 de asks suman lo mismo que 36.000 y 36.000, y una venta contra 2.000 de
asks no es la misma operación.

No se rechaza por el desbalance —no es lo que se pidió— pero queda registrado
para poder medir después si importó.
"""

from __future__ import annotations

import logging
import os
from typing import Dict, List, Optional, Tuple

from . import bybit

logger = logging.getLogger(__name__)

VOLUMEN_MIN_USD = float(os.environ.get("BOT_VOLUMEN_24H_MIN_USD", "100000000"))
SPREAD_MAX = float(os.environ.get("BOT_SPREAD_MAX", "0.0005"))          # 0,05%
BANDA_PROFUNDIDAD = float(os.environ.get("BOT_BANDA_PROFUNDIDAD", "0.005"))  # ±0,5%
MULTIPLO_PROFUNDIDAD = float(os.environ.get("BOT_MULTIPLO_PROFUNDIDAD", "5"))


def ticker(symbol: str, testnet: bool = False) -> Optional[Dict]:
    """
    Volumen 24h y mejor bid/ask.

    `turnover24h` es el volumen en la moneda de cotización (USD para los
    pares USDT), que es lo que hace falta. `volume24h` está en la moneda base
    y compararlo contra 100M daría números sin sentido entre símbolos.
    """
    base = bybit._base_mercado(testnet)
    datos = bybit._get(f"{base}/v5/market/tickers",
                       {"category": "linear", "symbol": symbol})
    if not datos or datos.get("retCode") != 0:
        return None

    lista = (datos.get("result") or {}).get("list") or []
    if not lista:
        return None

    t = lista[0]
    try:
        bid = float(t.get("bid1Price") or 0)
        ask = float(t.get("ask1Price") or 0)
        return {
            "volumen_24h_usd": float(t.get("turnover24h") or 0),
            "bid": bid,
            "ask": ask,
            "mid": (bid + ask) / 2 if (bid and ask) else float(t.get("lastPrice") or 0),
            "spread": ((ask - bid) / ((bid + ask) / 2)) if (bid and ask) else None,
        }
    except (TypeError, ValueError):
        return None


def profundidad(symbol: str, banda: float = BANDA_PROFUNDIDAD,
                testnet: bool = False) -> Optional[Dict]:
    """
    Nocional en USD dentro de ±`banda` del mid, por lado y total.

    Se pide el libro más profundo que da el endpoint (500 niveles en linear).
    Con menos niveles, un símbolo con el libro muy granular puede quedar
    cortado dentro de la banda y parecer menos líquido de lo que es.
    """
    base = bybit._base_mercado(testnet)
    datos = bybit._get(f"{base}/v5/market/orderbook",
                       {"category": "linear", "symbol": symbol, "limit": 500})
    if not datos or datos.get("retCode") != 0:
        return None

    res = datos.get("result") or {}
    bids: List = res.get("b") or []
    asks: List = res.get("a") or []
    if not bids or not asks:
        return None

    try:
        mejor_bid = float(bids[0][0])
        mejor_ask = float(asks[0][0])
    except (IndexError, TypeError, ValueError):
        return None

    mid = (mejor_bid + mejor_ask) / 2
    if mid <= 0:
        return None

    piso, techo = mid * (1 - banda), mid * (1 + banda)

    def sumar(niveles, dentro) -> Tuple[float, int]:
        total, n = 0.0, 0
        for nivel in niveles:
            try:
                precio, cantidad = float(nivel[0]), float(nivel[1])
            except (IndexError, TypeError, ValueError):
                continue
            if not dentro(precio):
                # El libro viene ordenado desde el mid: el primer nivel fuera
                # de la banda significa que los siguientes también lo están.
                break
            total += precio * cantidad
            n += 1
        return total, n

    bid_usd, n_bid = sumar(bids, lambda p: p >= piso)
    ask_usd, n_ask = sumar(asks, lambda p: p <= techo)

    return {
        "mid": mid,
        "banda_pct": banda * 100,
        "bids_usd": round(bid_usd, 2),
        "asks_usd": round(ask_usd, 2),
        "total_usd": round(bid_usd + ask_usd, 2),
        "niveles": {"bids": n_bid, "asks": n_ask},
        # Cuán torcido está el libro. 0,5 es simétrico; 0,9 significa que el
        # 90% de la liquidez está de un lado.
        "sesgo_libro": round(max(bid_usd, ask_usd) / (bid_usd + ask_usd), 3)
        if (bid_usd + ask_usd) > 0 else None,
    }


def medir(symbol: str, nocional_usd: Optional[float] = None,
          testnet: bool = False) -> Dict:
    """Las tres medidas juntas, con el veredicto."""
    t = ticker(symbol, testnet)
    if not t:
        return {"ok": False, "motivo": f"no se pudo leer el ticker de {symbol}"}

    p = profundidad(symbol, testnet=testnet)
    if not p:
        return {"ok": False, "motivo": f"no se pudo leer el libro de {symbol}"}

    requerido = (nocional_usd or 0) * MULTIPLO_PROFUNDIDAD

    fallas: List[str] = []
    if t["volumen_24h_usd"] < VOLUMEN_MIN_USD:
        fallas.append(f"volumen 24h {t['volumen_24h_usd'] / 1e6:.1f}M USD "
                      f"< {VOLUMEN_MIN_USD / 1e6:.0f}M")
    if t["spread"] is None:
        fallas.append("sin spread calculable")
    elif t["spread"] > SPREAD_MAX:
        fallas.append(f"spread {t['spread'] * 100:.4f}% > {SPREAD_MAX * 100:.2f}%")
    if requerido and p["total_usd"] < requerido:
        fallas.append(f"profundidad a ±{p['banda_pct']:.1f}% de "
                      f"{p['total_usd'] / 1e3:.0f}k USD < {MULTIPLO_PROFUNDIDAD:.0f}× "
                      f"el nocional ({requerido / 1e3:.0f}k)")

    return {
        "ok": not fallas,
        "motivo": " · ".join(fallas) if fallas else None,
        "volumen_24h_usd": round(t["volumen_24h_usd"], 2),
        "spread_pct": round(t["spread"] * 100, 5) if t["spread"] is not None else None,
        "profundidad_usd": p["total_usd"],
        "profundidad_bids_usd": p["bids_usd"],
        "profundidad_asks_usd": p["asks_usd"],
        "profundidad_requerida_usd": round(requerido, 2),
        "sesgo_libro": p["sesgo_libro"],
        "banda_pct": p["banda_pct"],
        "topes": {
            "volumen_min_usd": VOLUMEN_MIN_USD,
            "spread_max_pct": SPREAD_MAX * 100,
            "multiplo_profundidad": MULTIPLO_PROFUNDIDAD,
        },
    }


def validar(señal) -> Optional[str]:
    """
    Regla dura de liquidez. None si pasa, el motivo si no.

    El nocional sale del dimensionamiento que ya se hizo, no de una cuenta
    nueva: la profundidad se exige contra el tamaño que se va a mandar de
    verdad.
    """
    tam = (señal.context or {}).get("tamaño") or {}
    nocional = tam.get("notional_usd")

    m = medir(señal.symbol, nocional)
    señal.context["liquidez"] = m

    if not m["ok"]:
        return f"liquidez: {m['motivo']}"
    return None
