#!/usr/bin/env python3
"""
turtle4h_replay.py — Fase 19: prueba de ACEPTACIÓN de la sombra Turtle 4h (no es una prueba de la hipótesis).

Corre `turtle4h.simular` (la misma función de la sombra viva) sobre el histórico y compara con la referencia de Ezequiel:
≈ +0,70 R neto medio, ≈ 31% de aciertos, BTC desde 2017. Se activa sólo si el R neto medio a costos x1 queda a ±0,05 R de +0,70.

    python3 turtle4h_replay.py

Series:
  BTC_SPOT_2017   spot de Binance 4h desde 2017-08-17 (la serie que decide: es la única con historia desde 2017). Funding real
                  de los perpetuos desde 2019-09; antes de eso, cero (no existía).
  BTC_PERP / ETH_PERP   los perpetuos 4h del caché de investigación (desde 2019-09 y 2019-11). Lectura secundaria.
  ETH_SPOT_2017   secundaria.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

import turtle4h as T
import validacion

CACHE = Path(__file__).parent / "investigacion" / "cache"
REFERENCIA_R = 0.70
TOLERANCIA_R = 0.05
REFERENCIA_ACIERTOS = 0.31
INICIO_SPOT_MS = 1502928000000        # 2017-08-17


def spot_4h(symbol: str) -> np.ndarray:
    ruta = CACHE / f"{symbol}_spot_4h.json"
    if ruta.exists():
        previo = json.loads(ruta.read_text())
    else:
        previo = []
    cur = int(previo[-1][0] * 1000 + T.VELA_S * 1000) if previo else INICIO_SPOT_MS
    ahora_ms = int(time.time() * 1000)
    filas = list(previo)
    while cur < ahora_ms:
        k = T._get(f"https://api.binance.com/api/v3/klines?symbol={symbol}&interval=4h&startTime={cur}&limit=1000")
        if not k:
            break
        filas += [[x[0] / 1000, float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5])] for x in k if x[6] < ahora_ms]
        cur = k[-1][0] + T.VELA_S * 1000
        if len(k) < 1000:
            break
        time.sleep(0.3)
    ruta.write_text(json.dumps(filas))
    return np.array(filas, dtype=float)


def funding(symbol: str) -> list:
    ruta = CACHE / f"{symbol}_funding.json"
    if ruta.exists():
        return [tuple(x) for x in json.loads(ruta.read_text())]
    ev = T.eventos_funding(symbol, 1567296000)       # 2019-09-01
    ruta.write_text(json.dumps(ev))
    return ev


def perp_4h(symbol: str) -> np.ndarray:
    v = np.array(json.loads((CACHE / f"{symbol}_4h.json").read_text()), dtype=float)
    return v[v[:, 0] + T.VELA_S <= time.time()]


def huecos(v: np.ndarray) -> int:
    d = np.diff(v[:, 0])
    return int(np.sum(np.round(d / T.VELA_S) - 1))


def racha_perdedora(r: np.ndarray) -> int:
    mejor = cur = 0
    for x in r:
        cur = cur + 1 if x < 0 else 0
        mejor = max(mejor, cur)
    return mejor


def evaluar(nombre: str, v: np.ndarray, fnd: list) -> dict:
    r = T.simular(v[:, 0], v[:, 1], v[:, 2], v[:, 3], v[:, 4], 0, fnd, nombre)
    tr = r["trades"]
    rn = np.array([x["r_neto"] for x in tr])
    out = {"serie": nombre, "desde": datetime.fromtimestamp(v[0, 0], timezone.utc).strftime("%Y-%m-%d"),
           "hasta": datetime.fromtimestamp(v[-1, 0], timezone.utc).strftime("%Y-%m-%d"), "velas": len(v), "huecos_4h": huecos(v),
           "operaciones": len(tr), "omitidas_por_gap": len(r["omitidas"]), "posicion_abierta_al_final": r["estado"]["pos"] is not None}
    if len(tr):
        rx2 = np.array([x["r_x2"] for x in tr])
        rb = np.array([x["r_bruto"] for x in tr])
        anios = (v[-1, 0] - v[0, 0]) / 86400 / 365.25
        out.update({
            "r_neto_medio": float(rn.mean()), "r_neto_se": float(rn.std(ddof=1) / np.sqrt(len(rn))) if len(rn) > 1 else None,
            "r_bruto_medio": float(rb.mean()), "r_x2_medio": float(rx2.mean()),
            "aciertos": float(np.mean(rn > 0)), "aciertos_bruto": float(np.mean(rb > 0)),
            "operaciones_por_anio": len(tr) / anios, "racha_perdedora_max": racha_perdedora(rn),
            "duracion_mediana_velas": float(np.median([x["duracion_velas"] for x in tr])),
            "por_motivo": {m: sum(1 for x in tr if x["motivo"] == m) for m in ("stop", "señal")},
            "por_lado": {k: float(np.mean([x["r_neto"] for x in tr if x["lado"] == k])) for k in ("LONG", "SHORT")
                         if any(x["lado"] == k for x in tr)},
            "funding_medio_pct": float(np.mean([x["funding_pct"] for x in tr])),
            "capital_final": r["estado"]["capital"], "capital_final_x2": r["estado"]["capital_x2"],
            "por_anio": {str(a): {"n": int(sum(1 for x in tr if datetime.fromtimestamp(x["t_entrada"], timezone.utc).year == a)),
                                  "r": float(np.mean([x["r_neto"] for x in tr if datetime.fromtimestamp(x["t_entrada"], timezone.utc).year == a]))}
                         for a in sorted({datetime.fromtimestamp(x["t_entrada"], timezone.utc).year for x in tr})},
        })
    return out


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    validacion.registrar_intento("tendencia/turtle4h", "Fase 19: replay de aceptación de la sombra Turtle 4h (hipótesis externa, sin parámetros que ajustar)",
                                 n_configs=1, fuente="turtle4h_replay.py")
    CACHE.mkdir(parents=True, exist_ok=True)
    series = {
        "BTC_SPOT_2017": (spot_4h("BTCUSDT"), funding("BTCUSDT")),
        "ETH_SPOT_2017": (spot_4h("ETHUSDT"), funding("ETHUSDT")),
        "BTC_PERP": (perp_4h("BTCUSDT"), funding("BTCUSDT")),
        "ETH_PERP": (perp_4h("ETHUSDT"), funding("ETHUSDT")),
    }
    res = {}
    for nombre, (v, f) in series.items():
        res[nombre] = evaluar(nombre, v, f)
        x = res[nombre]
        print(f"\n== {nombre}: {x['desde']} -> {x['hasta']} · {x['velas']} velas · huecos {x['huecos_4h']} · {x['operaciones']} operaciones", flush=True)
        if x["operaciones"]:
            print(f"   R neto medio {x['r_neto_medio']:+.3f} (±{x['r_neto_se']:.2f} EE) · bruto {x['r_bruto_medio']:+.3f} · x2 {x['r_x2_medio']:+.3f}"
                  f" · aciertos {x['aciertos'] * 100:.1f}% · racha perdedora máx {x['racha_perdedora_max']} · {x['operaciones_por_anio']:.1f} op/año")
            print("   por año: " + "  ".join(f"{a}: n={d['n']} R={d['r']:+.2f}" for a, d in x["por_anio"].items()))
    g = res["BTC_SPOT_2017"]
    dif = g["r_neto_medio"] - REFERENCIA_R
    ok_r = abs(dif) <= TOLERANCIA_R
    res["aceptacion"] = {"referencia_r": REFERENCIA_R, "tolerancia": TOLERANCIA_R, "r_replay": g["r_neto_medio"], "diferencia": dif,
                         "referencia_aciertos": REFERENCIA_ACIERTOS, "aciertos_replay": g["aciertos"],
                         "pasa": bool(ok_r), "veredicto": "ACTIVAR" if ok_r else "NO ACTIVAR: difiere de la referencia, avisar a Ezequiel"}
    print(f"\nACEPTACIÓN (BTC spot 2017): R {g['r_neto_medio']:+.3f} vs {REFERENCIA_R:+.2f} (dif {dif:+.3f}, tolerancia ±{TOLERANCIA_R})"
          f" · aciertos {g['aciertos'] * 100:.1f}% vs ≈{REFERENCIA_ACIERTOS * 100:.0f}% → {res['aceptacion']['veredicto']}")
    (Path(__file__).parent / "investigacion" / "turtle4h_replay_resultado.json").write_text(json.dumps(res, indent=2, default=float))
    return 0


if __name__ == "__main__":
    sys.exit(main())
