#!/usr/bin/env python3
"""
bajar_1m_vision.py — velas de 1 minuto de BTCUSDT perpetuo (Binance) desde 2019-09, con volumen comprador agresivo (taker buy), para la Fase 23.

Meses completos desde data.binance.vision (archivos mensuales oficiales); el mes en curso, desde /fapi/v1/klines (sólo velas cerradas).
Sale a investigacion/cache/BTCUSDT_1m_taker.npy (ignorado por git): columnas t[s], o, h, l, c, v, taker_buy.
"""

import io
import json
import sys
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

CACHE = Path(__file__).parent / "investigacion" / "cache"
MESES = CACHE / "vision_1m"
BASE = "https://data.binance.vision/data/futures/um/monthly/klines/{s}/1m/{s}-1m-{m}.zip"


def _get(url: str) -> bytes:
    for intento in range(8):
        try:
            return urllib.request.urlopen(url, timeout=60).read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            time.sleep(5 * (intento + 1))
        except OSError:
            time.sleep(5 * (intento + 1))
    raise RuntimeError(f"no pude bajar {url}")


def _parsear_csv(texto: str) -> np.ndarray:
    filas = []
    for linea in texto.splitlines():
        p = linea.split(",")
        if not p or not p[0].strip().isdigit():
            continue                                    # encabezado
        t = int(p[0])
        t = t / 1e6 if t > 1e14 else t / 1e3            # micro o milisegundos
        filas.append([t, float(p[1]), float(p[2]), float(p[3]), float(p[4]), float(p[5]), float(p[9])])
    return np.array(filas, float)


def meses(desde=(2019, 9)):
    hoy = datetime.now(timezone.utc)
    y, m = desde
    while (y, m) < (hoy.year, hoy.month):
        yield f"{y:04d}-{m:02d}"
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def _api(symbol: str, cur: int, fin: int) -> np.ndarray:
    """Velas de 1m cerradas en [cur, fin) desde /fapi/v1/klines, a ritmo suave (IP compartida)."""
    ahora = int(time.time() * 1000)
    trozos = [np.empty((0, 7))]
    while cur < min(fin, ahora - 60_000):
        u = f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=1m&startTime={cur}&limit=1500"
        k = json.loads(_get(u))
        if not k:
            break
        trozos.append(np.array([[x[0] / 1000, float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5]), float(x[9])]
                                for x in k if x[6] < ahora and x[0] < fin], float).reshape(-1, 7))
        cur = k[-1][0] + 60_000
        if len(k) < 1500:
            break
        time.sleep(1.0)
    return np.vstack(trozos)


def _ms(mes: str) -> int:
    y, m = map(int, mes.split("-"))
    return int(datetime(y, m, 1, tzinfo=timezone.utc).timestamp() * 1000)


def bajar(symbol: str = "BTCUSDT") -> np.ndarray:
    MESES.mkdir(parents=True, exist_ok=True)
    trozos = []
    for mes in meses():
        p = MESES / f"{symbol}-1m-{mes}.npy"
        if not p.exists():
            try:
                z = zipfile.ZipFile(io.BytesIO(_get(BASE.format(s=symbol, m=mes))))
                a = _parsear_csv(z.read(z.namelist()[0]).decode())
                origen = "vision"
            except urllib.error.HTTPError:               # mes que Vision no tiene: por la API
                y, m = map(int, mes.split("-"))
                sig = f"{y + (m == 12):04d}-{(m % 12) + 1:02d}"
                a = _api(symbol, _ms(mes), _ms(sig))
                origen = "api"
            np.save(p, a)
            print(f"{mes}: {len(a)} velas ({origen})", flush=True)
            time.sleep(0.3)
        trozos.append(np.load(p))
    a = np.vstack(trozos)
    trozos.append(_api(symbol, int(a[-1, 0] * 1000) + 60_000, 2**62))     # el mes en curso
    a = np.vstack(trozos)
    a = a[np.unique(a[:, 0], return_index=True)[1]]
    np.save(CACHE / f"{symbol}_1m_taker.npy", a)
    d = np.diff(a[:, 0])
    print(f"{symbol}: {len(a)} velas de 1m, {time.strftime('%Y-%m-%d', time.gmtime(a[0, 0]))} -> "
          f"{time.strftime('%Y-%m-%d %H:%M', time.gmtime(a[-1, 0]))}; huecos {(d != 60).sum()}, mayor {d.max() / 60:.0f} min", flush=True)
    return a


if __name__ == "__main__":
    bajar(*(sys.argv[1:2] or ["BTCUSDT"]))
