"""
Liquidez del símbolo al momento de la señal, medida sobre 15 minutos.

Tres medidas, las tres sobre Bybit linear, que es donde se ejecuta:

    volumen 24h        ≥ 20M USD        chequeo de cordura
    spread             ≤ 0,05%          mediana de 15 min
    profundidad ±0,5%  ≥ 5× el nocional mediana de 15 min, POR LADO

MEDIANA Y NO FOTO
-----------------
Los market makers retiran y reponen órdenes en segundos: la profundidad
instantánea de un símbolo líquido puede verse como la de uno ilíquido por
medio segundo. Decidir con esa lectura es tirar una moneda cargada.

La mediana de 15 muestras dice cuánta liquidez hay *habitualmente* a esta
hora, que es la pregunta correcta cuando la orden va a quedar colocada un
rato. Mediana y no promedio: una sola lectura con un bloque enorme —una orden
grande que apareció y se fue— levanta el promedio sin que nada haya cambiado.

Las muestras las junta `muestreador_libro.py` cada minuto por cron. Si no hay
muestras suficientes, **se rechaza la señal**: operar con una foto es
exactamente lo que este cambio vino a evitar, así que caer de vuelta a una
lectura instantánea anularía el arreglo.

POR LADO, NO EL TOTAL
---------------------
El requisito se exige a bids y asks por separado. 70.000 de bids y 2.000 de
asks suman lo mismo que 36.000 y 36.000, y una venta contra 2.000 de asks no
es la misma operación. El total esconde justo el caso que importa.

EL VOLUMEN QUEDÓ COMO CHEQUEO DE CORDURA
----------------------------------------
Era 100M y rechazaba la mitad de la whitelist —BNB, LTC, LINK, BCH, ADA,
AVAX— con libros que pasaban profundidad por 11 a 40 veces. El volumen 24h de
Bybit es un proxy del interés del mercado, no de si la orden entra: BNB mueve
miles de millones en Binance y 37M en el perp de Bybit. A 20M sirve para
descartar un símbolo moribundo sin vetar a los que tienen libro de sobra.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from typing import Dict, List, Optional

from . import bybit

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
MUESTRAS_PATH = DATA_DIR / "bot_libro_muestras.json"

VOLUMEN_MIN_USD = float(os.environ.get("BOT_VOLUMEN_24H_MIN_USD", "20000000"))
SPREAD_MAX = float(os.environ.get("BOT_SPREAD_MAX", "0.0005"))          # 0,05%
BANDA_PROFUNDIDAD = float(os.environ.get("BOT_BANDA_PROFUNDIDAD", "0.005"))
MULTIPLO_PROFUNDIDAD = float(os.environ.get("BOT_MULTIPLO_PROFUNDIDAD", "5"))

# Ventana de la mediana, y cuántas muestras hacen falta como mínimo. Con menos
# de 5 la mediana no filtra nada: una de tres muestras raras ya la domina.
VENTANA_MIN = int(os.environ.get("BOT_VENTANA_LIQUIDEZ_MIN", "15"))
MUESTRAS_MINIMAS = int(os.environ.get("BOT_MUESTRAS_MINIMAS", "5"))


def _muestras(symbol: str) -> List[Dict]:
    """Las muestras del símbolo dentro de la ventana."""
    try:
        if not MUESTRAS_PATH.exists():
            return []
        d = json.loads(MUESTRAS_PATH.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"muestras de libro ilegibles: {e}")
        return []

    corte = (datetime.now(timezone.utc) - timedelta(minutes=VENTANA_MIN)) \
        .strftime("%Y-%m-%dT%H:%M:%SZ")
    return [m for m in (d.get("muestras") or {}).get(symbol, [])
            if (m.get("t") or "") >= corte]


def medir(symbol: str, nocional_usd: Optional[float] = None) -> Dict:
    """
    Las tres medidas sobre la ventana, con el veredicto.

    Devuelve `ok: False` con el motivo cuando falla alguna, y también cuando
    no hay muestras: no poder medir la liquidez no es lo mismo que tenerla.
    """
    ms = _muestras(symbol)

    if len(ms) < MUESTRAS_MINIMAS:
        return {
            "ok": False,
            "motivo": (f"sólo {len(ms)} muestras de libro en los últimos "
                       f"{VENTANA_MIN} min (hacen falta {MUESTRAS_MINIMAS}): "
                       f"¿está corriendo muestreador_libro.py?"),
            "muestras": len(ms),
            "sin_medir": True,
        }

    bids = median(m["bids_usd"] for m in ms)
    asks = median(m["asks_usd"] for m in ms)
    spread = median(m["spread"] for m in ms)
    volumen = median(m["volumen_24h_usd"] for m in ms)

    # El lado más flaco es el que manda: una orden se ejecuta contra UN lado.
    peor_lado = min(bids, asks)
    requerido = (nocional_usd or 0) * MULTIPLO_PROFUNDIDAD

    fallas: List[str] = []
    if volumen < VOLUMEN_MIN_USD:
        fallas.append(f"volumen 24h {volumen / 1e6:.1f}M USD "
                      f"< {VOLUMEN_MIN_USD / 1e6:.0f}M")
    if spread > SPREAD_MAX:
        fallas.append(f"spread mediano {spread * 100:.4f}% "
                      f"> {SPREAD_MAX * 100:.2f}%")
    if requerido and peor_lado < requerido:
        lado = "bids" if bids < asks else "asks"
        fallas.append(f"profundidad mediana de {lado} "
                      f"{peor_lado / 1e3:.0f}k USD a ±{BANDA_PROFUNDIDAD * 100:.1f}% "
                      f"< {MULTIPLO_PROFUNDIDAD:.0f}× el nocional "
                      f"({requerido / 1e3:.0f}k)")

    return {
        "ok": not fallas,
        "motivo": " · ".join(fallas) if fallas else None,
        "muestras": len(ms),
        "ventana_min": VENTANA_MIN,
        "volumen_24h_usd": round(volumen, 2),
        "spread_pct": round(spread * 100, 5),
        # Las dos profundidades por separado, que es el dato que después se
        # cruza con el slippage real de la entrada.
        "profundidad_bids_usd": round(bids, 2),
        "profundidad_asks_usd": round(asks, 2),
        "profundidad_peor_lado_usd": round(peor_lado, 2),
        "profundidad_requerida_usd": round(requerido, 2),
        "sesgo_libro": round(max(bids, asks) / (bids + asks), 3)
        if (bids + asks) > 0 else None,
        "banda_pct": BANDA_PROFUNDIDAD * 100,
        "topes": {
            "volumen_min_usd": VOLUMEN_MIN_USD,
            "spread_max_pct": SPREAD_MAX * 100,
            "multiplo_profundidad": MULTIPLO_PROFUNDIDAD,
            "muestras_minimas": MUESTRAS_MINIMAS,
        },
    }


def instantanea(symbol: str) -> Optional[Dict]:
    """
    Una lectura del libro AHORA. No decide nada: se guarda con el trade.

    Sirve para cruzar después la profundidad del momento exacto de la entrada
    con el slippage que realmente hubo. La mediana decide si se opera; esta
    foto explica, más tarde, por qué una entrada concreta salió como salió.
    """
    base = bybit._base_mercado()
    datos = bybit._get(f"{base}/v5/market/orderbook",
                       {"category": "linear", "symbol": symbol, "limit": 500})
    if not datos or datos.get("retCode") != 0:
        return None

    res = datos.get("result") or {}
    bids, asks = res.get("b") or [], res.get("a") or []
    if not bids or not asks:
        return None

    try:
        mejor_bid, mejor_ask = float(bids[0][0]), float(asks[0][0])
    except (IndexError, TypeError, ValueError):
        return None

    mid = (mejor_bid + mejor_ask) / 2
    if mid <= 0:
        return None

    piso, techo = mid * (1 - BANDA_PROFUNDIDAD), mid * (1 + BANDA_PROFUNDIDAD)

    def sumar(niveles, dentro):
        total = 0.0
        for n in niveles:
            try:
                p, c = float(n[0]), float(n[1])
            except (IndexError, TypeError, ValueError):
                continue
            if not dentro(p):
                break
            total += p * c
        return total

    return {
        "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mid": mid,
        "bid": mejor_bid,
        "ask": mejor_ask,
        "spread_pct": round(100 * (mejor_ask - mejor_bid) / mid, 5),
        "bids_usd": round(sumar(bids, lambda p: p >= piso), 2),
        "asks_usd": round(sumar(asks, lambda p: p <= techo), 2),
    }


def validar(señal) -> Optional[str]:
    """
    Regla dura de liquidez. None si pasa, el motivo si no.

    El nocional sale del dimensionamiento que ya se hizo: la profundidad se
    exige contra el tamaño que se va a mandar de verdad.

    Además de validar, guarda la foto del libro en el momento de la señal.
    Eso es lo que permite, dentro de dos semanas, contestar si el slippage
    tuvo que ver con el libro o con otra cosa — sin ese dato la pregunta no
    se puede responder ni a posteriori.
    """
    tam = (señal.context or {}).get("tamaño") or {}
    nocional = tam.get("notional_usd")

    m = medir(señal.symbol, nocional)
    señal.context["liquidez"] = m

    foto = instantanea(señal.symbol)
    if foto:
        señal.context["libro_en_entrada"] = foto

    if not m["ok"]:
        return f"liquidez: {m['motivo']}"
    return None
