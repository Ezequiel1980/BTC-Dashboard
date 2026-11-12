#!/usr/bin/env python3
"""
scalper_estudio.py — Fase 13b: ¿serviría un bot scalper? La aritmética por temporalidad.

Implementa el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 13b), tal cual.
NO busca una señal: mide el terreno donde cualquier scalper tendría que operar, con
entradas al azar (mitad largos, mitad cortos).

    python3 scalper_estudio.py --bajar     descarga 90 días de velas de 1 min
    python3 scalper_estudio.py             el estudio

Por temporalidad: el stop natural (1 ATR) y su costo en R, el acierto de entradas al
azar contra el 1/(1+k) del paseo aleatorio (que valida al simulador), el acierto sobre
el azar que haría falta y el resultado neto con dos estructuras de costo.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import numpy as np

import wyckoff_smc as W

SIMBOLOS = ("BTCUSDT", "ETHUSDT")
DIAS = 90
TEMPORALIDADES = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240}
KS = (0.5, 1.0, 1.5, 2.0, 3.0)
N_MUESTRAS = 6000
VELAS_HORIZONTE = 50
ATR_PERIODO = 14
SEMILLA = 20261112
# Comisiones en puntos básicos sobre el nocional. Por defecto las de Bybit que usa el bot
# (límite 2 pb, mercado 5,5 pb); se pueden cambiar sin tocar el código, p. ej. con las de
# otro exchange (SCALPER_MAKER_PB=1.6 SCALPER_TAKER_PB=5.0).
COSTO_ENTRADA_PB = float(os.environ.get("SCALPER_MAKER_PB", "2.0"))          # límite (maker)
COSTO_SALIDA_PB = float(os.environ.get("SCALPER_TAKER_PB", "5.5"))           # a mercado (taker)
COSTO_SALIDA_LIMITE_PB = COSTO_ENTRADA_PB    # escenario optimista: el objetivo también como límite


# --- Datos ------------------------------------------------------------------

def _cache() -> Path:
    return Path(__file__).parent / "investigacion" / "cache"


def bajar_1m(symbol: str, dias: int = DIAS) -> np.ndarray:
    ruta = _cache() / f"velas1m_{symbol}.json"
    if ruta.exists():
        return np.array(json.loads(ruta.read_text()), dtype=float)
    fin = int(time.time() // 60) * 60
    cur = (fin - dias * 86400) * 1000
    filas: List[List[float]] = []
    while cur < fin * 1000:
        u = f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=1m&startTime={cur}&limit=1500"
        time.sleep(0.5)
        k = json.load(urllib.request.urlopen(u, timeout=40))
        if not k:
            break
        filas += [[x[0] / 1000, float(x[1]), float(x[2]), float(x[3]), float(x[4])] for x in k]
        cur = k[-1][0] + 60_000
        if len(k) < 1500:
            break
    filas = [f for f in filas if f[0] < fin]
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(filas))
    return np.array(filas, dtype=float)


def agregar(v1m: np.ndarray, minutos: int) -> np.ndarray:
    """Velas de `minutos` minutos a partir de las de 1 min, sólo las completas. Columnas t,o,h,l,c."""
    if minutos == 1:
        return v1m.copy()
    paso = minutos * 60
    grupo = (v1m[:, 0] // paso).astype(np.int64)
    out = []
    inicio = 0
    n = len(v1m)
    while inicio < n:
        fin = inicio
        while fin < n and grupo[fin] == grupo[inicio]:
            fin += 1
        bloque = v1m[inicio:fin]
        if len(bloque) == minutos and bloque[-1, 0] - bloque[0, 0] == (minutos - 1) * 60:
            out.append([grupo[inicio] * paso, bloque[0, 1], bloque[:, 2].max(), bloque[:, 3].min(), bloque[-1, 4]])
        inicio = fin
    return np.array(out, dtype=float)


# --- Simulación -------------------------------------------------------------

def resolver(entrada: float, lado: int, atr: float, h: np.ndarray, l: np.ndarray, c: np.ndarray,
             ks: Sequence[float]) -> Dict[float, Dict]:
    """
    Stop a 1 ATR; un objetivo por cada k. `h`, `l`, `c` son el camino de 1 min desde
    la vela de entrada. Si una vela toca el stop y el objetivo a la vez cuenta como
    stop. Si no toca nada: sale a mercado al cierre del último minuto.
    """
    if lado == 1:
        stop = entrada - atr
        i_stop = np.flatnonzero(l <= stop)
    else:
        stop = entrada + atr
        i_stop = np.flatnonzero(h >= stop)
    s = int(i_stop[0]) if len(i_stop) else None
    out: Dict[float, Dict] = {}
    for k in ks:
        if lado == 1:
            i_obj = np.flatnonzero(h >= entrada + k * atr)
        else:
            i_obj = np.flatnonzero(l <= entrada - k * atr)
        t = int(i_obj[0]) if len(i_obj) else None
        if t is not None and (s is None or t < s):
            out[k] = {"resultado": "gana", "r": float(k)}
        elif s is not None:
            out[k] = {"resultado": "pierde", "r": -1.0}
        else:
            out[k] = {"resultado": "horizonte", "r": float(lado * (c[-1] - entrada) / atr)}
    return out


def costo_r(resultado: str, stop_pct: float, escenario: str) -> float:
    """Costo de la operación en R. 'bot': 7,5 pb siempre. 'limite': el que gana sólo paga 4 pb."""
    if escenario == "limite" and resultado == "gana":
        pb = COSTO_ENTRADA_PB + COSTO_SALIDA_LIMITE_PB
    else:
        pb = COSTO_ENTRADA_PB + COSTO_SALIDA_PB
    return pb * 1e-4 / stop_pct


def muestrear(v1m: np.ndarray, tf_min: int, n: int, semilla: int) -> List[Dict]:
    """Entradas al azar (mitad largos, mitad cortos) con el ATR de las velas CERRADAS de la temporalidad."""
    tf = agregar(v1m, tf_min)
    atr = W.atr(tf[:, 2], tf[:, 3], tf[:, 4], ATR_PERIODO)
    paso = tf_min * 60
    cierre_tf = tf[:, 0] + paso
    horizonte_1m = VELAS_HORIZONTE * tf_min
    rng = np.random.default_rng(semilla)
    desde = int(np.searchsorted(v1m[:, 0], cierre_tf[ATR_PERIODO]))     # el ATR ya está definido
    hasta = len(v1m) - horizonte_1m - 1
    if hasta <= desde:
        return []
    out: List[Dict] = []
    for k in range(n):
        i = int(rng.integers(desde, hasta))
        j = int(np.searchsorted(cierre_tf, v1m[i, 0], side="right")) - 1   # última vela de la temporalidad ya cerrada
        if j < ATR_PERIODO - 1 or not (atr[j] > 0):
            continue
        entrada = float(v1m[i, 1])
        lado = 1 if k % 2 == 0 else -1
        sl = slice(i, i + horizonte_1m)
        res = resolver(entrada, lado, float(atr[j]), v1m[sl, 2], v1m[sl, 3], v1m[sl, 4], KS)
        out.append({"stop_pct": float(atr[j]) / entrada, "lado": lado, "res": res})
    return out


def resumir(muestras: Sequence[Dict]) -> Dict:
    n = len(muestras)
    stop = np.array([m["stop_pct"] for m in muestras])
    out: Dict = {"n": n, "stop_pct_mediana": float(np.median(stop)),
                 "costo_r_mediano": float(np.median((COSTO_ENTRADA_PB + COSTO_SALIDA_PB) * 1e-4 / stop)),
                 "ks": {}}
    for k in KS:
        gan = sum(1 for m in muestras if m["res"][k]["resultado"] == "gana")
        per = sum(1 for m in muestras if m["res"][k]["resultado"] == "pierde")
        hor = n - gan - per
        costo_bot = np.array([costo_r(m["res"][k]["resultado"], m["stop_pct"], "bot") for m in muestras])
        costo_lim = np.array([costo_r(m["res"][k]["resultado"], m["stop_pct"], "limite") for m in muestras])
        bruto = np.array([m["res"][k]["r"] for m in muestras])
        out["ks"][k] = {
            "acierto_resueltas": gan / (gan + per) if gan + per else float("nan"),
            "azar": 1.0 / (1.0 + k),
            "sin_resolver": hor / n,
            "edge_necesario_pp": float(np.mean(costo_bot) / (1.0 + k) * 100),
            "r_bruto": float(bruto.mean()),
            "r_neto_bot": float((bruto - costo_bot).mean()),
            "r_neto_limite": float((bruto - costo_lim).mean()),
        }
    return out


# --- Corrida ----------------------------------------------------------------

SIMBOLOS_MATRIZ = ("BTCUSDT", "ETHUSDT", "ZECUSDT", "SOLUSDT", "HYPEUSDT")
# (nombre, entrada, salida a mercado, salida como límite), en pb: las tasas de las operaciones de
# Ezequiel (límite 0,016%, mercado 0,05%).
ESTRUCTURAS = (
    ("entrada límite + salida a mercado (6,6 pb)", 1.6, 5.0, 1.6),
    ("entrada a mercado + salida a mercado (10 pb)", 5.0, 5.0, 1.6),
)


def matriz(simbolos: Sequence[str]) -> Dict:
    """Todas las combinaciones: monedas x temporalidades x estructuras de comisión."""
    global COSTO_ENTRADA_PB, COSTO_SALIDA_PB, COSTO_SALIDA_LIMITE_PB
    datos = {sym: bajar_1m(sym) for sym in simbolos}
    muestras = {(sym, nom): muestrear(v, tf, N_MUESTRAS, SEMILLA + tf)
                for sym, v in datos.items() for nom, tf in TEMPORALIDADES.items()}
    reporte: Dict = {}
    for nombre, entrada, salida, salida_lim in ESTRUCTURAS:
        COSTO_ENTRADA_PB, COSTO_SALIDA_PB, COSTO_SALIDA_LIMITE_PB = entrada, salida, salida_lim
        reporte[nombre] = {}
        print(f"\n########## {nombre} ##########")
        print(f"{'':5} {'moneda':8} {'stop 1 ATR':>10} {'costo':>7} {'edge k=1':>9} {'edge k=3':>9} "
              f"{'azar k=1':>9} {'R neto k=1':>11} {'R neto k=3':>11}")
        for tf in TEMPORALIDADES:
            for sym in simbolos:
                r = resumir(muestras[(sym, tf)])
                reporte[nombre][f"{sym}_{tf}"] = r
                k1, k3 = r["ks"][1.0], r["ks"][3.0]
                ac = f"{k1['acierto_resueltas']:>8.1%}" if tf != "1m" else "      n/d"
                print(f"{tf:5} {sym[:-4]:8} {r['stop_pct_mediana'] * 100:>9.3f}% {r['costo_r_mediano']:>6.2f}R "
                      f"{k1['edge_necesario_pp']:>8.1f}p {k3['edge_necesario_pp']:>8.1f}p "
                      f"{ac} {k1['r_neto_bot']:>+11.3f} {k3['r_neto_bot']:>+11.3f}")
            print()
    return reporte


def _simbolos(argv: List[str]) -> Sequence[str]:
    """`--simbolos A,B,C` cambia la lista; sin él, BTC y ETH como en el preregistro."""
    if "--simbolos" in argv:
        return tuple(x.strip().upper() for x in argv[argv.index("--simbolos") + 1].split(",") if x.strip())
    return SIMBOLOS


def main(argv: List[str]) -> int:
    if "--matriz" in argv:
        rep_ = matriz(SIMBOLOS_MATRIZ)
        destino = Path(__file__).parent / "investigacion" / "scalper_matriz.json"
        destino.write_text(json.dumps(rep_, indent=2, default=float))
        print(f"Guardado en {destino}")
        return 0
    simbolos = _simbolos(argv)
    if "--bajar" in argv:
        for s in simbolos:
            v = bajar_1m(s)
            print(f"{s}: {len(v)} velas de 1 min")
        return 0
    datos = {s: bajar_1m(s) for s in simbolos}
    reporte: Dict = {}
    print(f"velas de 1 min: " + ", ".join(f"{s} {len(v)}" for s, v in datos.items()))
    print(f"comisiones: entrada límite {COSTO_ENTRADA_PB:g} pb + salida a mercado {COSTO_SALIDA_PB:g} pb "
          f"= {COSTO_ENTRADA_PB + COSTO_SALIDA_PB:g} pb por operación")
    for nombre, tf_min in TEMPORALIDADES.items():
        muestras: List[Dict] = []
        for s, v in datos.items():
            muestras += muestrear(v, tf_min, N_MUESTRAS, SEMILLA + tf_min)
        r = resumir(muestras)
        reporte[nombre] = r
        print(f"\n=== {nombre}: {r['n']} entradas · stop 1 ATR = {r['stop_pct_mediana'] * 100:.3f}% del precio "
              f"· costo = {r['costo_r_mediano']:.2f}R por operación ===")
        resoluble = tf_min > 1
        print(f"{'k':>4} {'acierto':>8} {'azar':>6} {'sin resolver':>12} {'edge necesario':>14} "
              f"{'R neto (bot)':>12} {'R neto (límite)':>15}")
        for k, x in r["ks"].items():
            ac = f"{x['acierto_resueltas']:>7.1%}" if resoluble else "     n/d"
            print(f"{k:>4g} {ac} {x['azar']:>6.1%} {x['sin_resolver']:>12.1%} {x['edge_necesario_pp']:>13.1f}p "
                  f"{x['r_neto_bot']:>+12.3f} {x['r_neto_limite']:>+15.3f}")
        if not resoluble:
            print("   (1 min: el stop es del tamaño de la propia vela; el acierto no se puede resolver, sólo la aritmética)")
    sufijo = "" if tuple(simbolos) == SIMBOLOS else "_" + "_".join(x[:-4].lower() for x in simbolos)
    destino = Path(__file__).parent / "investigacion" / f"scalper_resultado{sufijo}.json"
    destino.write_text(json.dumps(reporte, indent=2, default=float))
    print(f"\nGuardado en {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
