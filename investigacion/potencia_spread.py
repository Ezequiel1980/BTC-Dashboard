#!/usr/bin/env python3
"""
potencia_spread.py — ¿Cuántos días de datos NUEVOS hacen falta para confirmar el
filtro de tamaño del mapa?

La medida que sobrevivió al régimen es la DIFERENCIA entre los pools grandes y
los chicos dentro de la misma dirección y el mismo día (carrera_test, Fase 2).
Esa diferencia tiene muchas más observaciones por día que un bot (miles de
pools contra 2 operaciones por semana), así que se puede confirmar en meses y
no en años.

Pero las observaciones de un mismo día NO son independientes: comparten el
mismo tramo de precio. La unidad estadística honesta es el DÍA. Acá se arma la
serie diaria de la diferencia, se mide su media, su desvío y su
autocorrelación, y se calcula cuántos días harían falta para detectar efectos
de distinto tamaño.

Corre en la VM (usa carrera_test.py y los archivos de pools).

    python3 potencia_spread.py
"""

from __future__ import annotations

import math
import os
import sys
from collections import defaultdict
from statistics import NormalDist

import numpy as np

os.environ.setdefault("CARRERA_HORIZONTE_H", "72")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import carrera_test as C  # noqa: E402

N = NormalDist()
RR = 3.0


def r_de(o) -> float:
    return o["rr_real"] if o["r"] == 1 else (-1.0 if o["r"] == -1 else 0.0)


def serie_diaria(symbol: str):
    velas = C.cargar_velas(symbol)
    pools, _ = C.pools_de(symbol)
    obs = C.correr_carrera(pools, velas, RR, retroceso=0.0)

    por_dia = defaultdict(list)
    for o in obs:
        por_dia[o["dia"]].append(o)

    dias, spreads = [], []
    for d in sorted(por_dia):
        xs = por_dia[d]
        if len(xs) < 40:
            continue
        med = sorted(x["notional"] for x in xs)[len(xs) // 2]
        dif = []
        for largo in (True, False):
            g = [r_de(x) for x in xs if x["largo"] == largo and x["notional"] > med]
            c = [r_de(x) for x in xs if x["largo"] == largo and x["notional"] <= med]
            if len(g) >= 15 and len(c) >= 15:
                dif.append(np.mean(g) - np.mean(c))
        if dif:
            dias.append(d)
            spreads.append(float(np.mean(dif)))
    return np.asarray(spreads)


def dias_necesarios(media: float, sd: float, rho: float,
                    alfa: float = 0.05, potencia: float = 0.80) -> float:
    """
    Días para detectar `media` con potencia 0,8 al 5% bilateral.

    La autocorrelación infla el error estándar de la media por 1 + 2·rho
    (aprox. para rho >= 0); se aplica para no regalar potencia.
    """
    if media <= 0:
        return float("inf")
    z = N.inv_cdf(1 - alfa / 2) + N.inv_cdf(potencia)
    return (z * sd / media) ** 2 * (1 + 2 * max(rho, 0.0))


def main() -> int:
    print("Diferencia diaria de expectativa, grandes - chicos, R:R 3, horizonte 72 h\n")
    for sym in ("BTCUSDT", "ETHUSDT"):
        s = serie_diaria(sym)
        if len(s) < 8:
            print(f"{sym}: sólo {len(s)} días, no alcanza")
            continue
        rho = float(np.corrcoef(s[:-1], s[1:])[0, 1]) if len(s) > 3 else 0.0
        media, sd = float(s.mean()), float(s.std(ddof=1))
        t = media / (sd / math.sqrt(len(s)))
        print(f"{sym}: {len(s)} días · media {media:+.3f}R · desvío diario {sd:.3f}R · "
              f"autocorr {rho:+.2f} · t={t:.1f} · días positivos {int((s>0).sum())}/{len(s)}")
        print("   efecto a detectar  ->  días de datos NUEVOS necesarios (potencia 80%, 5%)")
        for efecto in (media, media / 2, 0.10):
            etq = ("el observado" if efecto == media else
                   "la mitad del observado" if efecto == media / 2 else "+0,10R fijo")
            d = dias_necesarios(efecto, sd, rho)
            print(f"      {efecto:+.3f}R ({etq:23}) -> "
                  f"{'infinito' if math.isinf(d) else f'{d:,.0f} días'}")
        print()
    print("Aviso: el efecto observado sale de los mismos 28 días en los que se "
          "lo eligió entre ~200\nvariantes. Está inflado por selección, y por "
          "eso se calcula también para la mitad de su valor.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
