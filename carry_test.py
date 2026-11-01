#!/usr/bin/env python3
"""
carry_test.py — ¿Cuánto rinde hoy el funding, fuera de la muestra del paper?

PREGUNTA
--------
He, Manela, Ross & von Wachter ("Fundamentals of Perpetual Futures", arXiv
2212.06888v7, leído completo el 2026-11-01) miden una estrategia de convergencia
perpetuo/spot con Sharpe alto, pero su propia descomposición muestra que se
está comprimiendo: en BTC la parte de convergencia de precio rindió 55,9% en
2022, 36,2% en 2023 y 3,3% en 2024, y lo que sobrevive es el funding (18,2% en
2024). Su muestra termina en marzo de 2024. Acá se mide el funding de BTC y ETH
en todo el histórico y se separa lo anterior y lo posterior a esa fecha.

QUÉ ES Y QUÉ NO
---------------
Es el carry más simple: largo spot, corto perpetuo, se cobra el funding. NO es
la estrategia de convergencia del paper (que cierra posiciones en ~5 horas, o
sea rotación alta). Acá no hay parámetros que buscar: es "estar siempre", sobre
dos símbolos, así que el registro de intentos suma 2.

QUÉ NO MIDE
-----------
- El resultado de precio de las dos patas: manteniendo la posición hasta el
  final, el basis de entrada y el de salida casi se cancelan, pero en el camino
  hay marcado a mercado y margen. No se estima.
- El costo de capital del colateral en spot: se muestra el funding bruto y lo
  que queda restando 0, 3 y 5 puntos por año, para que se lea contra la tasa
  que corresponda en vez de suponer una.
- Riesgo de contraparte, ADL, liquidación del lado corto: no es una serie.
- Bybit, que es donde opera el bot: el dato es de Binance.

    python3 carry_test.py
"""

from __future__ import annotations

import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import validacion as V  # noqa: E402

try:                               # en la VM todo pasa por el cliente de peso
    from binance_cliente import get as _get
except ImportError:                # en desarrollo, requests directo
    import requests

    def _get(url, params=None, timeout=30):
        return requests.get(url, params=params, timeout=timeout)

FAPI = "https://fapi.binance.com/fapi/v1/fundingRate"
SIMBOLOS = ("BTCUSDT", "ETHUSDT")
FAMILIA = "carry/funding"
FIN_MUESTRA_PAPER = datetime(2024, 4, 1, tzinfo=timezone.utc)
PAGOS_POR_ANIO = 3 * 365          # funding cada 8 horas


def funding_historico(symbol: str):
    """(tiempos_ms, tasas) de todo el histórico, paginando hacia adelante."""
    t, r = [], []
    ini = int(datetime(2019, 9, 1, tzinfo=timezone.utc).timestamp() * 1000)
    while True:
        resp = _get(FAPI, params={"symbol": symbol, "startTime": ini, "limit": 1000},
                    timeout=30)
        resp.raise_for_status()
        lote = resp.json()
        if not lote:
            break
        for f in lote:
            t.append(int(f["fundingTime"]))
            r.append(float(f["fundingRate"]))
        ini = int(lote[-1]["fundingTime"]) + 1
        if len(lote) < 1000:
            break
    return np.asarray(t), np.asarray(r)


def fecha(ms) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def max_dd(serie: np.ndarray) -> float:
    curva = np.cumsum(serie)
    pico = np.maximum.accumulate(np.concatenate(([0.0], curva)))[1:]
    return float((pico - curva).max())


def resumen_tramo(r: np.ndarray, nombre: str, ventanas_30d: int = 90):
    if len(r) == 0:
        return
    anual = r.mean() * PAGOS_POR_ANIO
    pct_neg = float((r < 0).mean())
    acum30 = np.convolve(r, np.ones(ventanas_30d), mode="valid") if len(r) >= ventanas_30d else np.array([r.sum()])
    peor30 = float(acum30.min())
    sd_anual = r.std(ddof=1) * math.sqrt(PAGOS_POR_ANIO)
    sharpe = anual / sd_anual if sd_anual > 0 else float("nan")
    print(f"    {nombre:34} {len(r):>6} pagos · funding anual {anual:+7.2%} · "
          f"pagos negativos {pct_neg:5.1%} · peor mes {peor30:+6.2%} · "
          f"drawdown {max_dd(r):5.2%} · Sharpe {sharpe:5.2f}")
    return anual


def main() -> int:
    V.registrar_intento(FAMILIA, "Carry a secas (largo spot, corto perpetuo) en BTC y ETH, "
                        "funding de Binance, sin parametros", n_configs=len(SIMBOLOS),
                        fuente="carry_test.py")
    print(f"intentos de '{FAMILIA}': {V.n_intentos(FAMILIA)}\n")

    for sym in SIMBOLOS:
        t, r = funding_historico(sym)
        corte = int(FIN_MUESTRA_PAPER.timestamp() * 1000)
        print("=" * 100)
        print(f"{sym}: {len(r)} pagos de funding, {fecha(t[0])} a {fecha(t[-1])}")
        print("=" * 100)

        # por año calendario
        años = np.array([datetime.fromtimestamp(x / 1000, tz=timezone.utc).year for x in t])
        print("  por año calendario")
        for a in sorted(set(años.tolist())):
            resumen_tramo(r[años == a], str(a) + (" (parcial)" if a == años[-1] else ""))

        print("\n  partido en la fecha donde termina la muestra del paper (2024-03-31)")
        a_ant = resumen_tramo(r[t < corte], "hasta 2024-03 (muestra del paper)")
        a_pos = resumen_tramo(r[t >= corte], "2024-04 en adelante (FUERA)")

        if a_pos is not None:
            print("\n  funding anual de la parte FUERA de muestra, menos el costo de capital")
            for k in (0, 3, 5):
                print(f"    menos {k}% de costo de capital: {a_pos - k/100:+.2%}")

        # el estrés que importa para un carry: ¿cuánto tiempo se paga por estar?
        fuera = r[t >= corte]
        if len(fuera) > 270:
            acum = np.cumsum(fuera)
            neg_run = 0
            peor = 0
            for x in fuera:
                neg_run = neg_run + 1 if x < 0 else 0
                peor = max(peor, neg_run)
            print(f"\n  racha más larga de pagos negativos seguidos (fuera de muestra): "
                  f"{peor} pagos = {peor/3:.1f} días")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
