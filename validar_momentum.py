#!/usr/bin/env python3
"""
validar_momentum.py — La batería de validacion.py aplicada al momentum semanal.

Es la primera aplicación real de la Fase 4 y sirve de ejemplo de cómo se usa con
cualquier setup: una función que arma la matriz de retornos por período (una
columna por configuración), el registro del barrido, y las puertas.

Configuración: apostar en el sentido de la rentabilidad de las últimas k semanas
(k = 1 a 8), sobre BTC y ETH, ~480 semanas desde 2017-08.

    python3 validar_momentum.py

QUÉ SE APRENDIÓ AL ESCRIBIRLO (2026-10-31)
------------------------------------------
Corrida con sólo DSR y PBO, el resultado era "DSR pasa" (0,97 y 0,97). Con el
test de permutación y partiendo la muestra, el cuadro cambia:

  - Muestra completa: p de permutación ~0,02 para BTC y ETH.
  - Fuera de la muestra del paper original (2019+, 408 semanas): p = 0,051 en
    BTC y 0,077 en ETH, y el Sharpe queda POR DEBAJO de comprar y mantener.

Todo el "significativo" venía de 2017-2018. Por eso la batería mira los tramos
por separado y no sólo el total.
"""

from __future__ import annotations

import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import validacion as V  # noqa: E402

SIMBOLOS = ("BTCUSDT", "ETHUSDT")
LOOKBACKS = tuple(range(1, 9))
FAMILIA = "momentum/semanal"
ARRANQUE = max(LOOKBACKS)     # semanas sin señal completa al principio

# Costo de cambiar de posición, como fracción del capital: 11 pb, el taker de
# Bybit en las dos puntas. Se descuenta cada vez que la señal cambia de signo.
COSTO_CAMBIO = 0.0011

# Primera semana de 2019 (índice de semana desde 2017-08-17). Todo lo anterior
# es la muestra en la que se publicó el efecto; lo posterior es fuera de ella.
SEMANA_2019 = 72


def cierres_diarios(sym: str) -> np.ndarray:
    out, ini = [], int(datetime(2017, 8, 17, tzinfo=timezone.utc).timestamp() * 1000)
    while True:
        r = requests.get("https://api.binance.com/api/v3/klines",
                         params={"symbol": sym, "interval": "1d",
                                 "startTime": ini, "limit": 1000}, timeout=30)
        r.raise_for_status()
        b = r.json()
        if not b:
            break
        out += [float(k[4]) for k in b]
        ini = int(b[-1][0]) + 86_400_000
        if len(b) < 1000:
            break
    return np.asarray(out)


def matriz(ret: np.ndarray) -> np.ndarray:
    """
    Retorno semanal de cada configuración, vectorizado.

    La señal de la semana i usa sólo retornos hasta i-1: no hay mirada al
    futuro. Es la función que se le pasa a `permutacion_max_sharpe`, así que
    cada barajada rehace TODA la estrategia, incluida la elección del lookback.
    """
    t = len(ret)
    cs = np.concatenate([[0.0], np.cumsum(np.log1p(ret))])
    cols = []
    for k in LOOKBACKS:
        pasado = cs[ARRANQUE:t] - cs[ARRANQUE - k:t - k]
        señal = np.where(pasado > 0, 1.0, -1.0)
        r = señal * ret[ARRANQUE:t]
        cambia = np.abs(np.diff(señal, prepend=señal[0])) > 0
        cols.append(r - cambia * COSTO_CAMBIO)
    return np.column_stack(cols)


def sharpes(m: np.ndarray) -> np.ndarray:
    return m.mean(axis=0) / m.std(axis=0, ddof=1)


def main() -> int:
    n_previo = V.n_intentos(FAMILIA)
    # Se registra ANTES de calcular el DSR: lo que se está por mirar cuenta, y
    # `unico` evita que volver a correr esto lo cuente de nuevo.
    V.registrar_intento(
        FAMILIA, f"Momentum semanal, lookbacks 1-8, {len(SIMBOLOS)} simbolos "
        f"(Liu & Tsyvinski 2021, fuera de su muestra)",
        n_configs=len(LOOKBACKS) * len(SIMBOLOS), fuente="validar_momentum.py")
    n_trials = V.n_intentos(FAMILIA)
    print(f"intentos de la familia '{FAMILIA}': {n_trials} (antes: {n_previo})")

    anual = math.sqrt(52)
    series = {}
    todos_sr = []
    for sym in SIMBOLOS:
        c = cierres_diarios(sym)
        sem = c[::7]
        ret = sem[1:] / sem[:-1] - 1
        series[sym] = ret
        todos_sr += list(sharpes(matriz(ret)))

    for sym, ret in series.items():
        print("\n" + "=" * 78)
        print(f"{sym}: {len(ret)} semanas")
        print("=" * 78)

        m = matriz(ret)
        srs = sharpes(m)
        mejor = int(np.argmax(srs))
        k = LOOKBACKS[mejor]
        bh = ret[ARRANQUE:].mean() / ret[ARRANQUE:].std(ddof=1)

        print("  Sharpe anual por lookback: " +
              "  ".join(f"k{kk}={s*anual:+.2f}" for kk, s in zip(LOOKBACKS, srs)))
        print(f"  mejor: k={k} con {srs[mejor]*anual:+.2f}   ·   comprar y mantener: {bh*anual:+.2f}")

        # ── DSR ────────────────────────────────────────────────────────────
        d = V.dsr(m[:, mejor], n_trials=n_trials, sharpes_trials=todos_sr)
        print(f"\n  [DSR] descontado por {n_trials} intentos: {d['dsr']:.3f} "
              f"(se pide >= 0,95) · Sharpe esperable por azar {d['sr0_por_azar']*anual:+.2f}")

        # ── Permutación: muestra completa, y por tramos ────────────────────
        print("\n  [PERMUTACIÓN] semanas barajadas: misma deriva, sin predictibilidad")
        print(f"    {'tramo':34} {'semanas':>7} {'mejor':>6} {'B&H':>6} {'azar p95':>9} {'p-valor':>8}")
        tramos = (("muestra completa", ret),
                  ("2017-2018 (donde se publicó)", ret[:SEMANA_2019]),
                  ("2019 en adelante (FUERA)", ret[SEMANA_2019:]))
        p_fuera = None
        for nombre, r in tramos:
            perm = V.permutacion_max_sharpe(r, matriz, n_perm=1000, semilla=0)
            bh_t = r[ARRANQUE:].mean() / r[ARRANQUE:].std(ddof=1)
            if nombre.startswith("2019"):
                p_fuera = perm["p_valor"]
            print(f"    {nombre:34} {len(r):>7} {perm['sr_obs']*anual:>+6.2f} "
                  f"{bh_t*anual:>+6.2f} {perm['nulo_p95']*anual:>+9.2f} "
                  f"{perm['p_valor']:>8.3f}")

        # ── PBO contra su referencia de ruido ──────────────────────────────
        p = V.pbo_con_nulo(m, s=16, n_nulo=30)
        print(f"\n  [PBO] {p['pbo']:.3f}  (ruido puro: p5 {p['nulo_p05']:.2f} / "
              f"mediana {p['nulo_p50']:.2f} / p95 {p['nulo_p95']:.2f}) · "
              f"prob. de perder afuera {p['prob_perdida_oos']:.2f}")

        # ── Stress, en log-crecimiento para no sumar porcentajes ───────────
        cambios = float((np.abs(np.diff(np.where(
            (np.cumsum(np.log1p(ret))[ARRANQUE:len(ret)]
             - np.cumsum(np.log1p(ret))[ARRANQUE - k:len(ret) - k]) > 0, 1, -1),
            prepend=1)) > 0).mean())
        costo_medio = cambios * COSTO_CAMBIO
        logr = np.log1p(np.clip(m[:, mejor] + costo_medio, -0.99, None))
        e = V.estres(logr, costo=np.log1p(costo_medio), bloque=4,
                     limite_perdida=0.20, n_boot=1500)
        print(f"\n  [STRESS] k={k}, la señal cambia {cambios:.0%} de las semanas "
              f"(en log-crecimiento semanal)")
        c = e["costos"]
        print(f"    costos x1 {c['x1']['media']:+.3%}   x2 {c['x2']['media']:+.3%}   "
              f"x3 {c['x3']['media']:+.3%}")
        s = e["sin_los_mejores"]
        print(f"    sin las mejores semanas   1%: {s['1%']['media']:+.3%}   "
              f"5%: {s['5%']['media']:+.3%}   10%: {s['10%']['media']:+.3%}")
        r = e["remuestreo"]
        print(f"    prob. de tocar -20% acumulado: {r['prob_toca_limite']:.0%}")

        print(f"\n  >> {V.veredicto(p, d['dsr'], p_fuera)}   "
              f"[la permutación es la de 2019+]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
