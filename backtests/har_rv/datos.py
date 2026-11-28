#!/usr/bin/env python3
"""Baja velas de 1m (Binance USDT-M perpetuo) para el estudio HAR-RV.
Reusa el cargador del repo (bajar_1m_vision: _get, _parsear_csv, _api).
Meses completos de data.binance.vision + el mes en curso por /fapi (sólo velas cerradas).
Salida: backtests/har_rv/cache/<SIMBOLO>_1m.npy  (t[s], o, h, l, c, v, taker_buy)"""
import io
import sys
import time
import urllib.error
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
import bajar_1m_vision as B  # noqa: E402

CACHE = Path(__file__).resolve().parent / "cache"
SIMBOLOS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT"]
MESES_ATRAS = 7


def _meses(n):
    h = datetime.now(timezone.utc)
    y, m = h.year, h.month
    out = []
    for _ in range(n):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        out.append(f"{y:04d}-{m:02d}")
    return out[::-1]


def bajar(sym):
    p = CACHE / f"{sym}_1m.npy"
    trozos = []
    for mes in _meses(MESES_ATRAS):
        pm = CACHE / f"{sym}-{mes}.npy"
        if not pm.exists():
            z = zipfile.ZipFile(io.BytesIO(B._get(B.BASE.format(s=sym, m=mes))))
            np.save(pm, B._parsear_csv(z.read(z.namelist()[0]).decode()))
            time.sleep(0.3)
        trozos.append(np.load(pm))
    ini_mes = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    trozos.append(B._api(sym, int(ini_mes.timestamp() * 1000), 2**62))
    a = np.vstack(trozos)
    a = a[np.unique(a[:, 0], return_index=True)[1]]
    np.save(p, a)
    d = np.diff(a[:, 0])
    print(f"{sym}: {len(a)} velas, {time.strftime('%Y-%m-%d', time.gmtime(a[0,0]))} -> "
          f"{time.strftime('%Y-%m-%d %H:%M', time.gmtime(a[-1,0]))}, huecos {(d != 60).sum()}", flush=True)


if __name__ == "__main__":
    CACHE.mkdir(parents=True, exist_ok=True)
    for s in (sys.argv[1:] or SIMBOLOS):
        bajar(s)
