#!/usr/bin/env python3
"""
bajar_5m_historia.py — velas de 5 minutos de BTC y ETH (perpetuos de Binance) desde 2019-09, para la Fase 18.

Va a investigacion/cache/ (ignorado por git), NO toca el caché del mapa. Incremental: si el archivo existe, sólo pide lo que falta.
Ritmo suave (1 pedido por segundo, ~10 de peso cada uno): la IP la comparten el navegador, la VM y el desarrollo, y un 418 nos dejaría a todos sin datos.
"""

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

CACHE = Path(__file__).parent / "investigacion" / "cache"
PASO = 300_000
ARRANQUE = 1567296000000          # 2019-09-01


def ruta(symbol: str) -> Path:
    return CACHE / f"{symbol}_5m_full.npy"


def bajar(symbol: str, pausa: float = 1.0) -> np.ndarray:
    CACHE.mkdir(parents=True, exist_ok=True)
    p = ruta(symbol)
    previo = np.load(p) if p.exists() else np.empty((0, 6))
    cur = int(previo[-1, 0] * 1000 + PASO) if len(previo) else ARRANQUE
    ahora_ms = int(time.time() * 1000)
    trozos = [previo]
    pedidos = 0
    fallos = 0
    while cur < ahora_ms - PASO:
        u = f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=5m&startTime={cur}&limit=1500"
        try:
            k = json.load(urllib.request.urlopen(u, timeout=30))
        except urllib.error.HTTPError as e:
            if e.code in (418, 429):
                espera = int(e.headers.get("Retry-After", "60"))
                print(f"{symbol}: {e.code}, espero {espera}s", flush=True)
                time.sleep(espera + 5)
                continue
            raise
        except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
            fallos += 1
            print(f"{symbol}: error de red ({e}), reintento {fallos}", flush=True)
            if fallos > 8:
                raise
            time.sleep(10 * fallos)
            continue
        fallos = 0
        if not k:
            break
        # sólo velas CERRADAS
        a = np.array([[x[0] / 1000, float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5])]
                      for x in k if x[6] < ahora_ms], dtype=float)
        if len(a):
            trozos.append(a)
        cur = k[-1][0] + PASO
        pedidos += 1
        if pedidos % 50 == 0:
            np.save(p, np.vstack(trozos))          # punto de control: si se corta, retoma desde acá
            print(f"{symbol}: {pedidos} pedidos, hasta {time.strftime('%Y-%m-%d', time.gmtime(cur / 1000))}", flush=True)
        if len(k) < 1500:
            break
        time.sleep(pausa)
    out = np.vstack(trozos)
    np.save(p, out)
    print(f"{symbol}: {len(out)} velas de 5m, {time.strftime('%Y-%m-%d', time.gmtime(out[0, 0]))} -> {time.strftime('%Y-%m-%d %H:%M', time.gmtime(out[-1, 0]))}", flush=True)
    return out


if __name__ == "__main__":
    for s in (sys.argv[1:] or ["BTCUSDT", "ETHUSDT"]):
        bajar(s)
