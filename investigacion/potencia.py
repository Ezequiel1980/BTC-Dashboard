#!/usr/bin/env python3
"""
potencia.py — ¿Cuánto tarda en poder validarse un bot, si su edge fuera real?

Antes de diseñar un bot hay que saber cuánta muestra hace falta para poder
decir algo de él. Con operaciones de R:R 3 la distribución de resultados es muy
asimétrica (gana poco seguido, a +3R; pierde seguido, a -1R), y eso exige mucha
más muestra que un Sharpe parecido en una serie simétrica.

Se simula el resultado por operación con la distribución binaria real (gana
+RR, pierde -1R, y el costo descontado en cada una), se miden la asimetría y la
curtosis REALES de esa distribución, y se pasa por `validacion.min_trl`.

    python3 investigacion/potencia.py
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import validacion as V  # noqa: E402

COSTO_R = 0.19            # medido en el bot el 2026-10-23
RR = 3.0
TRADES_POR_SEMANA = (1, 2, 3, 5)
EXPECTATIVAS_NETAS = (0.05, 0.10, 0.20, 0.30)


def serie_binaria(expectativa_neta: float, rr: float = RR, n: int = 400_000):
    """
    Resultados por operación con la expectativa neta pedida.

    gana (+rr - costo) con prob p, pierde (-1 - costo) con prob 1-p, y p se
    despeja para que la media sea `expectativa_neta`.
    """
    p = (expectativa_neta + 1 + COSTO_R) / (rr + 1)
    g = np.random.default_rng(0)
    gana = g.random(n) < p
    return np.where(gana, rr - COSTO_R, -1 - COSTO_R), p


def main() -> int:
    print(f"Operaciones de R:R {RR:g}, costo {COSTO_R}R por operación.")
    print("Muestra mínima para distinguir la expectativa de CERO al 95%:\n")
    print(f"{'exp. neta':>10} {'acierto':>8} {'operaciones':>12} | "
          + " ".join(f"{k}/sem".rjust(9) for k in TRADES_POR_SEMANA))
    print("-" * 70)
    for e in EXPECTATIVAS_NETAS:
        r, p = serie_binaria(e)
        n = V.min_trl(r, sr_ref=0.0, alfa=0.05)
        semanas = " ".join(f"{n / k:>6.0f} sem".rjust(9) for k in TRADES_POR_SEMANA)
        print(f"{e:>+10.2f} {p:>8.1%} {n:>12.0f} | {semanas}")

    print("\nY si además se probaron N variantes antes de quedarse con ésta, el "
          "umbral sube.")
    print("Años de historia para que un Sharpe anual de 1,0 no se pueda "
          "esperar por azar (MinBTL):")
    for n_trials in (1, 10, 50, 200, 250):
        print(f"   {n_trials:>4} intentos -> {V.min_btl_anios(n_trials, 1.0):>5.1f} años")
    print("\nLa familia 'mapa/carrera' del registro lleva ~200 intentos.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
