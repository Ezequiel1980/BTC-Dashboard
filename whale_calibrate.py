#!/usr/bin/env python3
"""
whale_calibrate.py - Verifica que el book local no se desincronice, y mide
la distribución real de tamaños de orden para elegir el umbral de "ballena".

Uso: python3 whale_calibrate.py [segundos]
"""
import logging
import sys
import time

import numpy as np
import requests

from whale_book import BookTracker

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")


def integrity_check(tracker, market):
    """Compara el book local contra un snapshot REST fresco pedido AHORA.
    No van a coincidir 100% (el book se sigue moviendo mientras llega la
    respuesta HTTP), pero los niveles de tamaño GRANDE y no efímero sí
    deberían verse en ambos si el book local está sano."""
    url = "https://api.binance.com/api/v3/depth" if market == "spot" else "https://fapi.binance.com/fapi/v1/depth"
    fresh = requests.get(url, params={"symbol": "BTCUSDT", "limit": 1000}, timeout=10).json()
    fresh_bids = {round(float(p), 2) for p, q in fresh["bids"] if float(p) * float(q) > 2_000_000}
    fresh_asks = {round(float(p), 2) for p, q in fresh["asks"] if float(p) * float(q) > 2_000_000}

    local_bids = {round(p, 2) for p, q in tracker.book.bids.items() if p * q > 2_000_000}
    local_asks = {round(p, 2) for p, q in tracker.book.asks.items() if p * q > 2_000_000}

    overlap_bid = len(fresh_bids & local_bids)
    overlap_ask = len(fresh_asks & local_asks)
    print(f"  [{market}] niveles >$2M ahora: fresh bid={len(fresh_bids)} ask={len(fresh_asks)} | "
          f"local bid={len(local_bids)} ask={len(local_asks)} | "
          f"overlap bid={overlap_bid} ask={overlap_ask}")


def size_distribution(tracker, market):
    sizes = [p * q for p, q in tracker.book.bids.items()] + [p * q for p, q in tracker.book.asks.items()]
    sizes = np.array(sizes)
    print(f"\n  [{market}] distribución de tamaño de nivel individual (USD), n={len(sizes)}:")
    for pct in (50, 90, 95, 99, 99.5, 99.9):
        print(f"    p{pct}: ${np.percentile(sizes, pct):,.0f}")
    for th in (500_000, 1_000_000, 2_000_000, 5_000_000, 10_000_000):
        n = int((sizes >= th).sum())
        print(f"    niveles >= ${th:,}: {n}")


def main():
    seconds = int(sys.argv[1]) if len(sys.argv) > 1 else 90
    trackers = {
        "spot": BookTracker("spot", "BTCUSDT"),
        "futures": BookTracker("futures", "BTCUSDT"),
    }
    for t in trackers.values():
        t.start()

    print(f"Corriendo {seconds}s para sincronizar y observar estabilidad...\n")
    elapsed = 0
    step = 15
    while elapsed < seconds:
        time.sleep(step)
        elapsed += step
        for name, t in trackers.items():
            print(f"t={elapsed}s [{name}] synced={t.book.synced} resyncs={t.resyncs} "
                  f"eventos_aplicados={t.events_applied} niveles_bid={len(t.book.bids)} "
                  f"niveles_ask={len(t.book.asks)}")

    print("\n=== Chequeo de integridad (contra snapshot fresco) ===")
    for name, t in trackers.items():
        if t.book.synced:
            integrity_check(t, name)
        else:
            print(f"  [{name}] nunca sincronizó — revisar")

    print("\n=== Distribución de tamaños (para elegir el umbral de ballena) ===")
    for name, t in trackers.items():
        if t.book.synced:
            size_distribution(t, name)

    print(f"\nResyncs totales: spot={trackers['spot'].resyncs} futures={trackers['futures'].resyncs}")
    print("(0 resyncs en una corrida de este largo es lo esperable; 1-2 no es alarmante")
    print(" si el propio código se recuperó solo — para eso existe el resync automático)")


if __name__ == "__main__":
    main()
