#!/usr/bin/env python3
"""
Muestrea el libro de Bybit cada minuto, para que la liquidez sea una mediana
y no una foto.

POR QUÉ UNA MEDIANA
-------------------
Una sola lectura del libro es el peor momento posible para decidir: los
market makers retiran y reponen órdenes en segundos, así que la profundidad
instantánea de un símbolo líquido puede verse como la de uno ilíquido por
medio segundo. Rechazar o aceptar una operación con ese número es tirar una
moneda cargada.

La mediana de 15 muestras dice cuánta liquidez hay *habitualmente* en ese
momento del día, que es la pregunta que importa cuando la orden va a quedar
colocada un rato. Y la mediana en vez del promedio porque una sola lectura
con un bloque enorme —una orden grande que apareció y se fue— levanta el
promedio sin que la liquidez real haya cambiado.

POR LADO, NO EL TOTAL
---------------------
Se guarda la profundidad de bids y asks por separado, y el requisito se exige
a cada lado. 70.000 de bids y 2.000 de asks suman lo mismo que 36.000 y
36.000, y una venta contra 2.000 de asks no es la misma operación. El total
esconde exactamente el caso que importa.

POR QUÉ UN PROCESO APARTE
-------------------------
El bot corre cada 15 minutos. Si muestreara el libro en su propio ciclo
tendría una muestra por ciclo, que es otra vez una foto. Esto corre cada
minuto por cron y deja las muestras en disco; el bot lee las últimas 15.

El archivo se poda en cada corrida: 12 símbolos × 20 minutos son 240
muestras, unos 60 KB. No crece.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

import requests

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("muestreador")

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
MUESTRAS_PATH = DATA_DIR / "bot_libro_muestras.json"

BYBIT_REST = "https://api.bybit.com"

BANDA = float(os.environ.get("BOT_BANDA_PROFUNDIDAD", "0.005"))

# Cuánto se conserva. La ventana de la mediana son 15 minutos; se guardan 20
# para que una corrida del bot que llegue tarde no se quede sin muestras.
MINUTOS_RETENCION = int(os.environ.get("BOT_MUESTRAS_RETENCION_MIN", "20"))

# Cuatro hilos: 12 símbolos en serie a ~0,3 s son 4 segundos, aceptable, pero
# con 4 hilos baja a uno y deja margen si la whitelist crece.
HILOS = 4


def _simbolos() -> List[str]:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from signals.universo import WHITELIST
    return list(WHITELIST)


def _tickers() -> Dict[str, Dict]:
    """
    Todos los tickers de linear en UNA llamada.

    Sin el parámetro `symbol`, Bybit devuelve los ~500 pares. Pedirlos de a
    uno serían 12 llamadas para datos que vienen juntos.
    """
    try:
        r = requests.get(f"{BYBIT_REST}/v5/market/tickers",
                         params={"category": "linear"}, timeout=20)
        r.raise_for_status()
        d = r.json()
        if d.get("retCode") != 0:
            return {}
        return {t["symbol"]: t for t in (d.get("result") or {}).get("list") or []}
    except Exception as e:  # noqa: BLE001
        logger.warning(f"tickers: {e}")
        return {}


def _libro(symbol: str) -> Optional[Dict]:
    try:
        r = requests.get(f"{BYBIT_REST}/v5/market/orderbook",
                         params={"category": "linear", "symbol": symbol,
                                 "limit": 500},
                         timeout=20)
        r.raise_for_status()
        d = r.json()
        if d.get("retCode") != 0:
            return None
        res = d.get("result") or {}
        bids, asks = res.get("b") or [], res.get("a") or []
        if not bids or not asks:
            return None

        mejor_bid, mejor_ask = float(bids[0][0]), float(asks[0][0])
        mid = (mejor_bid + mejor_ask) / 2
        if mid <= 0:
            return None

        piso, techo = mid * (1 - BANDA), mid * (1 + BANDA)

        def sumar(niveles, dentro):
            total = 0.0
            for nivel in niveles:
                try:
                    precio, cantidad = float(nivel[0]), float(nivel[1])
                except (IndexError, TypeError, ValueError):
                    continue
                if not dentro(precio):
                    break
                total += precio * cantidad
            return total

        return {
            "mid": mid,
            "bids_usd": round(sumar(bids, lambda p: p >= piso), 2),
            "asks_usd": round(sumar(asks, lambda p: p <= techo), 2),
            "spread": (mejor_ask - mejor_bid) / mid,
        }
    except Exception as e:  # noqa: BLE001
        logger.debug(f"libro {symbol}: {e}")
        return None


def _leer() -> Dict:
    try:
        if MUESTRAS_PATH.exists():
            return json.loads(MUESTRAS_PATH.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"muestras ilegibles ({e}), se empieza de cero")
    return {"muestras": {}}


def _guardar(d: Dict) -> None:
    d["actualizado_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    tmp = MUESTRAS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, MUESTRAS_PATH)
    try:
        os.chmod(MUESTRAS_PATH, 0o644)
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    t0 = time.time()
    simbolos = _simbolos()
    tk = _tickers()
    ahora = datetime.now(timezone.utc)
    sello = ahora.strftime("%Y-%m-%dT%H:%M:%SZ")

    with ThreadPoolExecutor(max_workers=HILOS) as pool:
        libros = dict(zip(simbolos, pool.map(_libro, simbolos)))

    d = _leer()
    muestras = d.setdefault("muestras", {})
    corte = ahora - timedelta(minutes=MINUTOS_RETENCION)
    nuevas = 0

    for s in simbolos:
        lb = libros.get(s)
        t = tk.get(s) or {}
        if not lb:
            continue

        try:
            volumen = float(t.get("turnover24h") or 0)
        except (TypeError, ValueError):
            volumen = 0.0

        lista = muestras.setdefault(s, [])
        lista.append({
            "t": sello,
            "bids_usd": lb["bids_usd"],
            "asks_usd": lb["asks_usd"],
            "spread": round(lb["spread"], 8),
            "volumen_24h_usd": round(volumen, 2),
        })
        nuevas += 1

        # Poda por tiempo, no por cantidad: si el cron se saltea unas
        # corridas, lo que importa es que las muestras sean recientes, no
        # cuántas hay.
        muestras[s] = [
            m for m in lista
            if (m.get("t") or "") >= corte.strftime("%Y-%m-%dT%H:%M:%SZ")
        ]

    _guardar(d)
    logger.info(f"{nuevas}/{len(simbolos)} símbolos muestreados en "
                f"{time.time() - t0:.1f}s · "
                f"{sum(len(v) for v in muestras.values())} muestras vivas")
    return 0


if __name__ == "__main__":
    sys.exit(main())
