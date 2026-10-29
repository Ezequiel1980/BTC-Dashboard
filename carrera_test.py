#!/usr/bin/env python3
"""
carrera_test.py — ¿Llegar al pool es operable, o sólo es llegar?

QUÉ AGREGA SOBRE iman_test.py
-----------------------------
`iman_test.py` mostró que a igual distancia los pools grandes se tocan más.
Eso no alcanza para operar: una operación no pregunta si el precio LLEGA,
pregunta si llega **antes que al stop**. Es una carrera entre dos niveles, y
una tasa de toque alta puede convivir perfectamente con perder plata si el
camino hasta el objetivo pasa siempre por el stop.

Acá se corre esa carrera sobre las velas de 5 minutos reales.

EL NULO, QUE ESTA VEZ SÍ ES CALCULABLE
--------------------------------------
Para un camino sin deriva, la probabilidad de tocar un objetivo a distancia
`d` antes que un stop a `d/RR` es aproximadamente **1/(1+RR)** — con R:R 3,
un 25%. Ese es el número contra el que hay que leer el acierto: si la carrera
gana 25% de las veces con R:R 3, el setup no aporta nada y la expectativa es
cero por construcción.

Lo que decide si hay edge es ganar MÁS que eso, y que la diferencia entre
pools grandes y chicos siga estando acá y no sólo en la tasa de toque.

EMPATES, A FAVOR DE LA CASA
---------------------------
Si en la misma vela de 5m el máximo toca el objetivo y el mínimo toca el
stop, no se sabe cuál pasó primero. Se cuenta como **perdida**. Mentir para
el otro lado es la forma más fácil de inventarse un edge que no existe.

    python3 carrera_test.py BTCUSDT ETHUSDT
"""

from __future__ import annotations

import json
import os
import sys
from bisect import bisect_left
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))

MIN_POR_VELA = 5
HORIZONTE_H = float(os.environ.get("CARRERA_HORIZONTE_H", "24"))

# Los R:R que se prueban. 3 es el que exige el bot hoy (reglas.MIN_RR).
RRS = [float(x) for x in os.environ.get("CARRERA_RRS", "2,3,5").split(",")]

# Fracción de la distancia al objetivo que se espera que el precio retroceda
# antes de entrar. 0 es entrar a mercado, persiguiendo.
RETROCESOS = [float(x) for x in
              os.environ.get("CARRERA_RETROCESOS", "0,0.25,0.5").split(",")]

# Sólo la banda donde iman_test encontró el efecto. Más cerca de 1,2% no hay
# recorrido que pague las comisiones; más lejos de 4,5% el precio tiene tiempo
# de hacer cualquier otra cosa. Es la banda operable del Setup A.
DIST_MIN, DIST_MAX = 1.2, 4.5

# Costo de ida y vuelta en múltiplos de R, medido el 2026-10-23: un stop
# perfecto cuesta -1,19R por comisiones. Se descuenta de la expectativa para
# no celebrar un edge que se lo come el exchange.
COSTO_R = float(os.environ.get("CARRERA_COSTO_R", "0.19"))

# Cuánto espera una entrada límite a que el precio vuelva a buscarla antes
# de darla por no tomada.
VENTANA_LLENADO_H = float(os.environ.get("CARRERA_VENTANA_LLENADO_H", "6"))


def _ts(s: str) -> int:
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
               .replace(tzinfo=timezone.utc).timestamp() * 1000)


def regimen_4h(symbol: str) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """
    El sesgo de 4h en cada momento: alcista, lateral o bajista.

    Misma definición que `collector.regimen_btc` — el cierre contra la media
    de 50 barras, con una banda de +-1% que es lo que cuenta como lateral.
    Se devuelve como (tiempos, codigo) con 1/0/-1 para poder buscar por
    bisección el régimen vigente cuando nació cada pool.
    """
    ruta = DATA_DIR / f"historia_velas_{symbol}_4h.json"
    if not ruta.exists():
        return None
    v = json.loads(ruta.read_text(encoding="utf-8"))
    t = np.array([int(k[0]) for k in v], dtype=np.int64)
    c = np.array([float(k[4]) for k in v], dtype=np.float64)
    if len(c) < 60:
        return None
    media = np.convolve(c, np.ones(50) / 50, mode="valid")
    t, c = t[49:], c[49:]
    dist = 100 * (c - media) / media
    cod = np.where(dist > 1, 1, np.where(dist < -1, -1, 0)).astype(np.int8)
    return t, cod


def cargar_velas(symbol: str) -> Optional[Tuple[np.ndarray, np.ndarray,
                                                np.ndarray, np.ndarray]]:
    """Las velas de 5m como arrays: tiempos, cierres, máximos, mínimos."""
    ruta = DATA_DIR / f"historia_velas_{symbol}_5m.json"
    if not ruta.exists():
        print(f"{symbol}: falta {ruta.name}")
        return None
    v = json.loads(ruta.read_text(encoding="utf-8"))
    t = np.array([int(k[0]) for k in v], dtype=np.int64)
    c = np.array([float(k[4]) for k in v], dtype=np.float64)
    h = np.array([float(k[2]) for k in v], dtype=np.float64)
    l = np.array([float(k[3]) for k in v], dtype=np.float64)
    return t, c, h, l


def pools_de(symbol: str) -> Optional[Tuple[List[Dict], int]]:
    """
    Todos los pools nacidos en la ventana, vivos y barridos por igual.

    La carrera no distingue: se corre sobre el camino del precio desde que
    nació el pool, y el resultado sale de las velas, no de si el modelo lo
    marcó muerto. Usar el estado del modelo sería circular.
    """
    ruta = DATA_DIR / f"liq_pools_eventos_{symbol}.json"
    if not ruta.exists():
        print(f"{symbol}: falta {ruta.name}")
        return None
    d = json.loads(ruta.read_text(encoding="utf-8"))

    out = []
    for p in d.get("pools") or []:
        if p.get("nacido_en") and p.get("precio"):
            out.append({"t": p["nacido_en"], "precio": p["precio"],
                        "notional": p.get("notional_usd") or 0.0})
    for b in d.get("barridos") or []:
        velas = b.get("velas_vivo")
        if velas is None or not b.get("precio"):
            continue
        out.append({"t": _ts(b["t"]) - int(velas * MIN_POR_VELA * 60 * 1000),
                    "precio": b["precio"],
                    "notional": b.get("notional_usd") or 0.0})
    return out, _ts(d["generado_at"])


def atr_por_vela(h: np.ndarray, l: np.ndarray, c: np.ndarray,
                 periodo: int = 14) -> np.ndarray:
    """
    ATR de 14 velas en cada punto de la serie, para el piso del stop.

    Es el mismo criterio que aplica el bot en `volatilidad.stop_minimo`: un
    stop más cerca que 1 ATR no es un stop ajustado, es una garantía de que
    el ruido normal lo ejecuta. Sin este piso la carrera mide otra cosa —
    cuántas veces el ruido toca un nivel arbitrariamente cercano— y el
    resultado sale negativo por construcción.
    """
    prev = np.concatenate(([c[0]], c[:-1]))
    tr = np.maximum(h - l, np.maximum(np.abs(h - prev), np.abs(l - prev)))
    out = np.full(len(tr), np.nan)
    acum = np.cumsum(tr)
    out[periodo:] = (acum[periodo:] - acum[:-periodo]) / periodo
    return out


def correr_carrera(pools: List[Dict], velas, rr: float,
                   piso_atr: bool = True, retroceso: float = 0.0,
                   reg=None) -> List[Dict]:
    """
    Para cada pool: ¿llegó al nivel antes que al stop?

    El stop se pone a `distancia_al_objetivo / rr`, que es la definición
    operativa del R:R — fijarlo así en vez de a un % fijo hace que todas las
    observaciones sean comparables entre distancias distintas.

    Con `piso_atr`, el stop nunca queda más cerca que 1 ATR, igual que en el
    bot. Eso EMPEORA el R:R realmente obtenido, así que la expectativa se
    calcula con el R:R efectivo de cada observación y no con el nominal.
    """
    t, c, h, l = velas
    atr = atr_por_vela(h, l, c)
    horizonte = int(HORIZONTE_H * 60 / MIN_POR_VELA)
    n = len(t)
    out = []

    for p in pools:
        i = int(np.searchsorted(t, p["t"]))
        if i >= n - 1 or i + horizonte >= n:
            continue           # sin velas suficientes por delante: censurado
        entrada = c[i]
        if entrada <= 0:
            continue

        dist = (p["precio"] - entrada) / entrada
        if not (DIST_MIN / 100 <= abs(dist) <= DIST_MAX / 100):
            continue

        objetivo = p["precio"]
        largo_dir = dist > 0

        if retroceso > 0:
            # Entrada LÍMITE en retroceso, como el Setup A: en vez de
            # perseguir el movimiento se espera que el precio vuelva una
            # fracción de la distancia. Mejora el R:R, pero una parte de las
            # señales nunca se llena — y esas también cuentan, como "no
            # tomada", porque un setup que sólo se llena en los casos malos
            # no es mejor, es otro sesgo.
            limite = entrada * (1 - retroceso * abs(dist)) if largo_dir \
                else entrada * (1 + retroceso * abs(dist))
            ventana = int(VENTANA_LLENADO_H * 60 / MIN_POR_VELA)
            hs_f = h[i + 1:i + 1 + ventana]
            ls_f = l[i + 1:i + 1 + ventana]
            llena = np.flatnonzero(ls_f <= limite) if largo_dir \
                else np.flatnonzero(hs_f >= limite)
            if not llena.size:
                out.append({"r": 0, "notional": p["notional"],
                            "dia": p["t"] // 86_400_000,
                            "dist": abs(dist) * 100, "rr_real": rr,
                            "sin_llenar": True})
                continue
            i += int(llena[0]) + 1
            if i + horizonte >= n:
                continue
            entrada = limite
            dist = (objetivo - entrada) / entrada
            if abs(dist) < 1e-9:
                continue
        riesgo = abs(dist) / rr * entrada
        if piso_atr:
            a = atr[i]
            if not np.isfinite(a):
                continue
            riesgo = max(riesgo, a)
        # El R:R que de verdad queda después de respetar el piso.
        rr_real = abs(objetivo - entrada) / riesgo
        largo = dist > 0
        stop = entrada - riesgo if largo else entrada + riesgo

        hs = h[i + 1:i + 1 + horizonte]
        ls = l[i + 1:i + 1 + horizonte]

        if largo:
            gana = np.flatnonzero(hs >= objetivo)
            pierde = np.flatnonzero(ls <= stop)
        else:
            gana = np.flatnonzero(ls <= objetivo)
            pierde = np.flatnonzero(hs >= stop)

        ig = gana[0] if gana.size else n
        ip = pierde[0] if pierde.size else n
        if ig == n and ip == n:
            resultado = 0      # ni una cosa ni la otra dentro del horizonte
        elif ip <= ig:
            resultado = -1     # el empate cuenta como perdida: ip <= ig
        else:
            resultado = 1

        codigo = None
        if reg is not None:
            rt, rc = reg
            j = int(np.searchsorted(rt, p["t"])) - 1
            if 0 <= j < len(rc):
                codigo = int(rc[j])
        out.append({"r": resultado, "notional": p["notional"],
                    "dia": p["t"] // 86_400_000, "largo": bool(largo),
                    "regimen": codigo,
                    "dist": abs(dist) * 100, "rr_real": rr_real})

    return out


def resumir(res: List[Dict], rr: float) -> Dict:
    """Acierto y expectativa, con y sin el corte por notional."""
    def metricas(xs: List[Dict]) -> Dict:
        n = len(xs)
        if not n:
            return {}
        g = sum(1 for x in xs if x["r"] == 1)
        p = sum(1 for x in xs if x["r"] == -1)
        sin = n - g - p
        no_llenadas = sum(1 for x in xs if x.get("sin_llenar"))
        resueltos = g + p
        acierto = g / resueltos if resueltos else 0.0
        # El R:R efectivo promedio de los que ganaron: con el piso de ATR, el
        # nominal no es lo que se cobra.
        ganadores = [x["rr_real"] for x in xs if x["r"] == 1]
        rr_efectivo = sum(ganadores) / len(ganadores) if ganadores else rr
        # Expectativa sobre los resueltos: el que no se resolvió no ganó ni
        # perdio su R, se cierra por tiempo cerca de cero.
        exp = acierto * rr_efectivo - (1 - acierto) * 1.0
        # El nulo geométrico también se corre con el R:R efectivo.
        nulo = 1 / (1 + rr_efectivo)
        return {"n": n, "resueltos": resueltos, "ganados": g,
                "acierto": round(acierto, 4),
                "rr_efectivo": round(rr_efectivo, 2),
                "nulo": round(nulo, 4),
                "sin_resolver_pct": round(100 * sin / n, 1),
                "sin_llenar_pct": round(100 * no_llenadas / n, 1),
                "expectativa_r": round(exp, 3),
                "expectativa_neta_r": round(exp - COSTO_R, 3)}

    por_dia: Dict[int, List[float]] = {}
    for x in res:
        por_dia.setdefault(x["dia"], []).append(x["notional"])
    med = {d: sorted(v)[len(v) // 2] for d, v in por_dia.items()}
    rel = [{**x, "rel": x["notional"] / med[x["dia"]]}
           for x in res if med.get(x["dia"])]
    rel.sort(key=lambda x: x["rel"])
    mitad = len(rel) // 2

    grandes = rel[mitad:]
    chicos = rel[:mitad]
    return {"rr": rr, "nulo": round(1 / (1 + rr), 4),
            "todos": metricas(res),
            "chicos": metricas(chicos),
            "grandes": metricas(grandes),
            # Los grandes partidos por direccion: en un mercado que cae, ir
            # hacia un pool de abajo y hacia uno de arriba no son la misma
            # apuesta, y promediarlas puede tapar que una de las dos sirva.
            "grandes/largo": metricas([x for x in grandes if x.get("largo")]),
            "chicos/largo": metricas([x for x in chicos if x.get("largo")]),
            "grandes/corto": metricas([x for x in grandes
                                       if x.get("largo") is False]),
            "chicos/corto": metricas([x for x in chicos
                                      if x.get("largo") is False])}


def correr(symbol: str) -> None:
    velas = cargar_velas(symbol)
    datos = pools_de(symbol)
    if velas is None or datos is None:
        return
    pools, _ = datos

    print(f"\n{'=' * 76}")
    print(f"{symbol} — la carrera: ¿llega al pool antes que al stop?")
    print(f"banda {DIST_MIN}–{DIST_MAX}% · horizonte {HORIZONTE_H:g}h · "
          f"empates contados como perdida · costo {COSTO_R}R")
    print(f"{'=' * 76}")

    for rr in RRS:
      for retro in RETROCESOS:
        res = correr_carrera(pools, velas, rr, retroceso=retro)
        if not res:
            continue
        r = resumir(res, rr)
        t = r["todos"]
        entrada_txt = ("a mercado" if retro == 0
                       else f"retroceso {retro:.0%}")
        print(f"\n  R:R {rr:g} · entrada {entrada_txt} "
              f"(efectivo {t['rr_efectivo']:g})")
        print(f"    {'':13} {'n':>7} {'acierto':>9} {'nulo':>7} {'vs nulo':>9} "
              f"{'exp':>8} {'exp neta':>9}")
        for etiqueta in ("todos", "chicos", "grandes",
                         "grandes/largo", "chicos/largo",
                         "grandes/corto", "chicos/corto"):
            m = r[etiqueta]
            if not m:
                continue
            print(f"    {etiqueta:13} {m['resueltos']:>7} "
                  f"{m['acierto']:>9.1%} {m['nulo']:>7.1%} "
                  f"{m['acierto'] - m['nulo']:>+9.1%} "
                  f"{m['expectativa_r']:>+8.2f} {m['expectativa_neta_r']:>+9.2f}")
        extra = f" · no llenadas {t['sin_llenar_pct']}%" if retro > 0 else ""
        print(f"    sin resolver en {HORIZONTE_H:g}h: "
              f"{t['sin_resolver_pct']}%{extra}")


def main() -> int:
    for s in (sys.argv[1:] or ["BTCUSDT"]):
        correr(s.upper())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
