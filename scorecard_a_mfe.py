#!/usr/bin/env python3
"""
Setup A contra el nulo, y la distribución MFE/MAE de los barridos.

DOS PREGUNTAS DISTINTAS, DOS NULOS DISTINTOS
--------------------------------------------
El Setup B predice una REVERSIÓN: el precio toca el nivel y se da vuelta. Su
nulo compara la tasa de reversión en el pool contra la de un nivel cualquiera
a la misma distancia.

El Setup A predice un ALCANCE: el precio deriva hacia la liquidez grande más
cercana. Su nulo tiene que comparar la tasa de alcance — ¿llega al pool más
seguido que a un nivel sintético a la misma distancia? Si llega igual, el imán
no existe y lo único que predice la señal es que el precio se mueve.

Es la distinción que hace que un nulo sirva: tiene que negar la tesis
específica, no una genérica.

EL MFE/MAE NO VALIDA NADA
-------------------------
La segunda mitad del script mide, para cada barrido, cuánto se movió el precio
a favor y en contra en 1, 4, 12 y 24 horas. Eso NO dice si el barrido predice
algo: dice cuánto espacio hay para poner un stop y un objetivo si predijera
algo.

Sirve para contestar "¿qué R:R sería alcanzable?" antes de elegir uno. Con el
Setup B ya medido en negativo con T1 a 3R, la pregunta útil es si algún
objetivo tendría expectativa positiva — y eso se contesta con la distribución
de excursiones, no con otra corrida del mismo backtest.
"""

from __future__ import annotations

import argparse
import bisect
import json
import logging
import os
import random
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("scorecard-a-mfe")

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ))

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))

# Reglas del Setup A, los valores del bot.
A_MIN_DIST = 0.012
A_MAX_DIST = 0.045
A_DESBALANCE_MIN = 0.35
MARGEN_OBJETIVO = 0.998

MIN_RR = 3.0
MIN_ATR_STOP = 1.0
VETO_DESDE, VETO_HASTA = 17, 21
HORIZONTE_VELAS = 96          # 24 h en velas de 15m

# Cada cuántas velas de 15m se evalúa el Setup A. Una por hora: es una señal
# de entrada límite con objetivo a 1,2-4,5%, así que evaluarla cada 15 minutos
# produciría cuatro copias de la misma señal y multiplicaría la muestra sin
# agregar información.
PASO_EVAL = 4

SEMILLA = int(os.environ.get("SCORECARD_SEMILLA", "20261016"))


# ════════════════════════════════════════════════════════════════════════════
# Setup A
# ════════════════════════════════════════════════════════════════════════════

def _indice_por_precio(pools: Sequence[Dict]) -> Tuple[List[float], List[Dict]]:
    """
    Pools ordenados por precio, para buscar por banda con bisect.

    Sin esto, evaluar el desbalance en cada vela obliga a recorrer los 31.000
    pools por vela: 83 millones de iteraciones por símbolo. Con el índice se
    recorren sólo los de la banda de ±5%, que son unos cientos.
    """
    orden = sorted(pools, key=lambda p: p["precio"])
    return [p["precio"] for p in orden], orden


def _pools_en_banda(precios: Sequence[float], orden: Sequence[Dict],
                    piso: float, techo: float, t: int) -> List[Dict]:
    """Los pools vivos en el momento `t` cuyo nivel cae en la banda."""
    i = bisect.bisect_left(precios, piso)
    j = bisect.bisect_right(precios, techo)
    out = []
    for p in orden[i:j]:
        if p["nace"] > t:
            continue
        # `pools_del_modelo` llama `cruce` al momento en que el precio
        # atravesó el nivel. En `eventos` ahí el pool muere; en `cohortes`
        # sigue existiendo con menos peso, pero para el imán del Setup A lo
        # que importa es si el nivel ya fue consumido — y eso es lo mismo en
        # los dos. Un nivel ya barrido no atrae: la liquidez que estaba ahí
        # se ejecutó.
        muere = p.get("muere", p.get("cruce"))
        if muere is not None and muere < t:
            continue
        out.append(p)
    return out


def señales_setup_a(series: Dict, pools: Sequence[Dict],
                    sintetico: bool = False) -> List[Dict]:
    """
    Las señales de Setup A que habría habido, resueltas contra el futuro.

    Las reglas aplicadas: desbalance ≥ 0,35 entre los lados, objetivo entre
    1,2% y 4,5%, entrada límite a mitad de camino del nivel opuesto, stop más
    allá de ese nivel, stop mínimo de 1 ATR15m, R:R ≥ 3 y horario.

    `sintetico` reemplaza el nivel objetivo por uno a la misma distancia pero
    remuestreada — el nulo. El desbalance y la entrada se calculan igual, así
    que lo único que cambia es si el objetivo viene del modelo de pools o de
    la distribución de distancias.
    """
    v15 = series["v15"]
    if len(v15) < 60:
        return []

    from scorecard_modelos import _atr_series, _ema, _sesgo_con_histeresis, \
        _fuerte_con_histeresis, _hora_ar

    cierres = [float(v[4]) for v in v15]
    altos = [float(v[2]) for v in v15]
    bajos = [float(v[3]) for v in v15]
    inicios = [int(v[0]) for v in v15]

    atr15 = _atr_series(v15)
    medias = _ema(cierres, 50)

    def agregado(factor: int):
        c = cierres[::factor]
        v = [[0, 0, max(altos[i:i + factor]), min(bajos[i:i + factor]),
              cierres[min(i + factor - 1, len(cierres) - 1)]]
             for i in range(0, len(v15), factor)]
        a = _atr_series(v)
        m = _ema(c, 50)
        return _sesgo_con_histeresis(c, a, m), _fuerte_con_histeresis(m, a)

    sesgo1h, _ = agregado(4)
    sesgo4h, fuerte4h = agregado(16)

    precios_idx, orden = _indice_por_precio(pools)

    # Distribución de distancias para el nulo, por lado.
    rng = random.Random(f"{SEMILLA}|A|{series['symbol']}")
    dist_por_lado: Dict[str, List[float]] = defaultdict(list)
    for p in pools:
        dist_por_lado[p["lado"]].append(p["precio"])

    out: List[Dict] = []

    for i in range(60, len(v15) - 1, PASO_EVAL):
        t = inicios[i]
        precio = cierres[i]
        a = atr15[i]
        if not a or precio <= 0:
            continue

        banda = _pools_en_banda(precios_idx, orden,
                                precio * 0.95, precio * 1.05, t)
        if not banda:
            continue

        arriba = [p for p in banda if p["precio"] > precio]
        abajo = [p for p in banda if p["precio"] < precio]
        vol_ar = sum(p["notional"] for p in arriba)
        vol_ab = sum(p["notional"] for p in abajo)
        total = vol_ar + vol_ab
        if total <= 0:
            continue

        desbalance = (vol_ar - vol_ab) / total
        if abs(desbalance) < A_DESBALANCE_MIN:
            continue

        direccion = "long" if desbalance > 0 else "short"
        candidatos = sorted(
            arriba if direccion == "long" else abajo,
            key=lambda p: abs(p["precio"] - precio))

        objetivo_pool = None
        for p in candidatos:
            d = abs(p["precio"] - precio) / precio
            if A_MIN_DIST <= d <= A_MAX_DIST:
                objetivo_pool = p
                break
        if not objetivo_pool:
            continue

        # El nulo: misma distancia, remuestreada de la distribución del lado.
        if sintetico:
            muestras = dist_por_lado.get(objetivo_pool["lado"]) or []
            if not muestras:
                continue
            ref = rng.choice(muestras)
            d = abs(ref - precio) / precio
            if not (A_MIN_DIST <= d <= A_MAX_DIST):
                # Se remuestrea hasta caer en la banda operable, con tope para
                # no quedar en un lazo si la distribución no la cubre.
                ok = False
                for _ in range(30):
                    ref = rng.choice(muestras)
                    d = abs(ref - precio) / precio
                    if A_MIN_DIST <= d <= A_MAX_DIST:
                        ok = True
                        break
                if not ok:
                    continue
            objetivo_precio = precio * (1 + d) if direccion == "long" \
                else precio * (1 - d)
        else:
            objetivo_precio = objetivo_pool["precio"]

        opuestos = sorted(abajo if direccion == "long" else arriba,
                          key=lambda p: abs(p["precio"] - precio))
        if not opuestos:
            continue
        referencia = opuestos[0]["precio"]

        entrada = (precio + referencia) / 2
        stop = referencia * (MARGEN_OBJETIVO if direccion == "long"
                             else 2 - MARGEN_OBJETIVO)

        # Stop mínimo de 1 ATR desde la entrada.
        if direccion == "long":
            stop = min(stop, entrada - MIN_ATR_STOP * a)
        else:
            stop = max(stop, entrada + MIN_ATR_STOP * a)

        riesgo = abs(entrada - stop)
        if riesgo <= 0:
            continue

        objetivo = objetivo_precio * (MARGEN_OBJETIVO if direccion == "long"
                                      else 2 - MARGEN_OBJETIVO)
        premio = abs(objetivo - entrada)
        rr = premio / riesgo
        if rr < MIN_RR:
            continue

        if _hora_ar(t) in range(VETO_DESDE, VETO_HASTA):
            continue

        # V3: 1h a favor y 4h no en tendencia fuerte en contra.
        s1 = sesgo1h[min(i // 4, len(sesgo1h) - 1)]
        s4 = sesgo4h[min(i // 16, len(sesgo4h) - 1)]
        f4 = fuerte4h[min(i // 16, len(fuerte4h) - 1)]
        a_favor = (s1 == "alcista" and direccion == "long") or \
                  (s1 == "bajista" and direccion == "short")
        en_contra4 = (s4 == "bajista" and direccion == "long") or \
                     (s4 == "alcista" and direccion == "short")
        if not a_favor or (f4 and en_contra4):
            continue

        # Resolución: primero hay que LLENAR la entrada límite, y después ver
        # qué toca antes. Una entrada que nunca se llena no es una operación.
        lleno = None
        for j in range(i + 1, min(i + 17, len(v15))):   # 4 h para llenarse
            if direccion == "long" and bajos[j] <= entrada:
                lleno = j
                break
            if direccion == "short" and altos[j] >= entrada:
                lleno = j
                break
        if lleno is None:
            continue

        resultado = None
        alcanzo = False
        for j in range(lleno, min(lleno + HORIZONTE_VELAS + 1, len(v15))):
            if direccion == "long":
                if bajos[j] <= stop:
                    resultado = -1.0
                    break
                if altos[j] >= objetivo:
                    resultado = rr
                    alcanzo = True
                    break
            else:
                if altos[j] >= stop:
                    resultado = -1.0
                    break
                if bajos[j] <= objetivo:
                    resultado = rr
                    alcanzo = True
                    break

        if resultado is None:
            j = min(lleno + HORIZONTE_VELAS, len(v15) - 1)
            salida = cierres[j]
            bruto = (salida - entrada) if direccion == "long" else (entrada - salida)
            resultado = bruto / riesgo

        out.append({
            "fecha": datetime.fromtimestamp(t / 1000, tz=timezone.utc)
                     .strftime("%Y-%m-%dT%H:%M:%SZ"),
            "direccion": direccion,
            "acierto": resultado > 0,
            "alcanzo_objetivo": alcanzo,
            "r": round(resultado, 3),
            "rr_planeado": round(rr, 2),
            "desbalance": round(desbalance, 3),
        })

    return out


def _metricas(eventos: Sequence[Dict], nulos: Sequence[Dict]) -> Dict:
    from signal_scorecard import expectativa_r, n_efectivo, test_binomial

    n = len(eventos)
    if not n:
        return {"n": 0, "n_independiente": 0}

    aciertos = sum(1 for e in eventos if e["acierto"])
    alcances = sum(1 for e in eventos if e.get("alcanzo_objetivo"))
    rs = [e["r"] for e in eventos]
    exp = expectativa_r(rs)

    base = None
    base_alc = None
    if nulos:
        base = sum(1 for e in nulos if e["acierto"]) / len(nulos)
        base_alc = sum(1 for e in nulos if e.get("alcanzo_objetivo")) / len(nulos)

    acum = pico = dd = 0.0
    for r in rs:
        acum += r
        pico = max(pico, acum)
        dd = min(dd, acum - pico)

    return {
        "n": n,
        "n_independiente": n_efectivo(eventos),
        "acierto_pct": round(100 * aciertos / n, 2),
        "alcance_pct": round(100 * alcances / n, 2),
        "n_nulo": len(nulos),
        "acierto_nulo_pct": round(100 * base, 2) if base is not None else None,
        "alcance_nulo_pct": round(100 * base_alc, 2) if base_alc is not None else None,
        "dif_acierto_pp": round(100 * aciertos / n - 100 * base, 2)
        if base is not None else None,
        "dif_alcance_pp": round(100 * alcances / n - 100 * base_alc, 2)
        if base_alc is not None else None,
        "expectativa_r": exp.get("media"),
        "ic95": exp.get("ic95"),
        "p_acierto": round(test_binomial(aciertos, n, base), 5)
        if (base is not None and 0 < base < 1) else None,
        "p_alcance": round(test_binomial(alcances, n, base_alc), 5)
        if (base_alc is not None and 0 < base_alc < 1) else None,
        "drawdown_r": round(abs(dd), 2),
        "r_total": round(sum(rs), 2),
    }


# ════════════════════════════════════════════════════════════════════════════
# MFE / MAE
# ════════════════════════════════════════════════════════════════════════════

def mfe_mae(series: Dict, cruzados: Sequence[Dict],
            percentil_min: float, ref: Sequence[float]) -> Dict:
    """
    Excursión máxima a favor y en contra después de cada barrido.

    A favor = en la dirección que el Setup B esperaría (reversión). En contra
    = la dirección del barrido continuando.

    Se mide en múltiplos de ATR15m y en porcentaje, a 1, 4, 12 y 24 horas. El
    ATR normaliza entre símbolos: 1,5% es mucho en BTC y poco en ZEC, y
    mezclarlos en porcentaje daría una distribución sin sentido.
    """
    from scorecard_modelos import _atr_series

    v15 = series["v15"]
    altos = [float(v[2]) for v in v15]
    bajos = [float(v[3]) for v in v15]
    inicios = [int(v[0]) for v in v15]
    idx = {t: i for i, t in enumerate(inicios)}
    atr15 = _atr_series(v15)

    orden_ref = sorted(ref)
    n_ref = len(orden_ref)

    def pct_de(v: float) -> float:
        if not n_ref:
            return 0.0
        return 100.0 * bisect.bisect_left(orden_ref, v) / n_ref

    horizontes = {"1h": 4, "4h": 16, "12h": 48, "24h": 96}
    datos: Dict[str, Dict[str, List[float]]] = {
        h: {"mfe_atr": [], "mae_atr": [], "mfe_pct": [], "mae_pct": []}
        for h in horizontes
    }
    n = 0

    for p in cruzados:
        if not p.get("revirtio"):
            continue
        if pct_de(p["notional_efectivo"]) < percentil_min:
            continue

        i = idx.get(p.get("t15"))
        if i is None:
            continue
        a = atr15[i]
        if not a:
            continue

        # La entrada de referencia: el extremo de la vela que barrió, que es
        # donde el Setup B pone su entrada stop.
        if p["lado"] == "long":
            entrada = altos[i]
            favor = 1
        else:
            entrada = bajos[i]
            favor = -1

        n += 1
        for nombre, velas in horizontes.items():
            fin = min(i + velas, len(v15) - 1)
            if fin <= i:
                continue
            tramo_alto = max(altos[i + 1:fin + 1], default=entrada)
            tramo_bajo = min(bajos[i + 1:fin + 1], default=entrada)

            if favor > 0:
                mfe = tramo_alto - entrada
                mae = entrada - tramo_bajo
            else:
                mfe = entrada - tramo_bajo
                mae = tramo_alto - entrada

            datos[nombre]["mfe_atr"].append(max(mfe, 0) / a)
            datos[nombre]["mae_atr"].append(max(mae, 0) / a)
            datos[nombre]["mfe_pct"].append(100 * max(mfe, 0) / entrada)
            datos[nombre]["mae_pct"].append(100 * max(mae, 0) / entrada)

    def resumir(vals: List[float]) -> Dict:
        if not vals:
            return {}
        o = sorted(vals)
        return {
            "mediana": round(st.median(o), 3),
            "p25": round(o[len(o) // 4], 3),
            "p75": round(o[3 * len(o) // 4], 3),
            "p90": round(o[min(int(len(o) * 0.90), len(o) - 1)], 3),
        }

    return {
        "n": n,
        "horizontes": {
            h: {k: resumir(v) for k, v in d.items()}
            for h, d in datos.items()
        },
    }


def combinaciones_rentables(series: Dict, cruzados: Sequence[Dict],
                            percentil_min: float,
                            ref: Sequence[float]) -> List[Dict]:
    """
    Qué combinación stop/objetivo habría tenido expectativa positiva.

    Se barren stops de 1 a 3 ATR y objetivos de 0,5 a 4 R, y se resuelve cada
    barrido contra el futuro con esa combinación. No es una optimización para
    usar: con 24 combinaciones probadas sobre la misma muestra, la mejor va a
    verse bien por azar. Es un mapa de qué región del espacio es viable, y la
    pregunta que contesta es si existe ALGUNA.

    Si ninguna combinación da expectativa positiva, el problema no es la
    calibración del objetivo: es la señal.
    """
    from scorecard_modelos import _atr_series

    v15 = series["v15"]
    altos = [float(v[2]) for v in v15]
    bajos = [float(v[3]) for v in v15]
    cierres = [float(v[4]) for v in v15]
    inicios = [int(v[0]) for v in v15]
    idx = {t: i for i, t in enumerate(inicios)}
    atr15 = _atr_series(v15)

    orden_ref = sorted(ref)
    n_ref = len(orden_ref)

    def pct_de(v: float) -> float:
        return (100.0 * bisect.bisect_left(orden_ref, v) / n_ref) if n_ref else 0.0

    base = []
    for p in cruzados:
        if not p.get("revirtio"):
            continue
        if pct_de(p["notional_efectivo"]) < percentil_min:
            continue
        i = idx.get(p.get("t15"))
        if i is None or not atr15[i]:
            continue
        base.append((i, p["lado"], atr15[i]))

    if not base:
        return []

    out = []
    for stop_atr in (1.0, 1.5, 2.0, 3.0):
        for rr in (0.5, 1.0, 1.5, 2.0, 3.0, 4.0):
            rs = []
            for i, lado, a in base:
                if lado == "long":
                    entrada = altos[i]
                    stop = entrada - stop_atr * a
                    objetivo = entrada + rr * stop_atr * a
                else:
                    entrada = bajos[i]
                    stop = entrada + stop_atr * a
                    objetivo = entrada - rr * stop_atr * a

                r = None
                for j in range(i + 1, min(i + HORIZONTE_VELAS + 1, len(v15))):
                    if lado == "long":
                        if bajos[j] <= stop:
                            r = -1.0
                            break
                        if altos[j] >= objetivo:
                            r = rr
                            break
                    else:
                        if altos[j] >= stop:
                            r = -1.0
                            break
                        if bajos[j] <= objetivo:
                            r = rr
                            break
                if r is None:
                    j = min(i + HORIZONTE_VELAS, len(v15) - 1)
                    bruto = (cierres[j] - entrada) if lado == "long" \
                        else (entrada - cierres[j])
                    r = bruto / (stop_atr * a)
                rs.append(r)

            if not rs:
                continue
            media = sum(rs) / len(rs)
            ganados = sum(1 for r in rs if r > 0)
            out.append({
                "stop_atr": stop_atr, "rr": rr, "n": len(rs),
                "acierto_pct": round(100 * ganados / len(rs), 1),
                "equilibrio_pct": round(100 / (1 + rr), 1),
                "expectativa_r": round(media, 4),
            })
    return out


# ════════════════════════════════════════════════════════════════════════════

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=None)
    ap.add_argument("--dias", type=int, default=28)
    ap.add_argument("--percentil", type=float, default=80.0)
    args = ap.parse_args()

    from scorecard_modelos import (cargar_series, pools_del_modelo,
                                   medir_reversion)

    if args.symbols:
        simbolos = [s.strip().upper() for s in args.symbols.split(",")]
    else:
        from signals.universo import WHITELIST
        simbolos = list(WHITELIST)

    filas = []
    for s in simbolos:
        logger.info(f"procesando {s}...")
        series = cargar_series(s, args.dias)
        if not series:
            continue

        fila: Dict = {"symbol": s, "modelos": {}}
        corte_7d = int((datetime.now(timezone.utc) - timedelta(days=7))
                       .timestamp() * 1000)

        for modelo in ("cohortes", "eventos"):
            pools = pools_del_modelo(series, modelo)
            if not pools:
                continue

            reales = señales_setup_a(series, pools, sintetico=False)
            nulos = señales_setup_a(series, pools, sintetico=True)

            ref = [p["notional_efectivo"] for p in pools
                   if p["nace"] >= corte_7d] or \
                  [p["notional_efectivo"] for p in pools]
            cruz = medir_reversion(pools, series)

            fila["modelos"][modelo] = {
                "setup_a": _metricas(reales, nulos),
                "mfe_mae": mfe_mae(series, cruz, args.percentil, ref),
                "combinaciones": combinaciones_rentables(
                    series, cruz, args.percentil, ref),
            }

        filas.append(fila)

    salida = {
        "generado_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dias": args.dias, "percentil": args.percentil, "semilla": SEMILLA,
        "simbolos": filas,
    }
    ruta = DATA_DIR / "scorecard_a_mfe.json"
    ruta.write_text(json.dumps(salida, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    logger.info(f"{len(filas)} símbolos -> {ruta}")

    _imprimir(filas)
    return 0


def _imprimir(filas) -> None:
    print()
    print("SETUP A contra el NULO · reglas duras completas")
    print()
    print(f"{'simbolo':<10} {'modelo':<9} {'n':>5} {'n_ind':>6} "
          f"{'alcance':>8} {'nulo':>7} {'dif':>6} "
          f"{'acierto':>8} {'nulo':>7} {'dif':>6} "
          f"{'exp R':>8} {'IC95':>17} {'p':>8} {'DD':>7}")
    for f in filas:
        for modelo, b in f["modelos"].items():
            m = b["setup_a"]
            if not m.get("n"):
                print(f"{f['symbol']:<10} {modelo:<9} {0:>5}")
                continue
            ic = m.get("ic95")
            ic_s = f"[{ic[0]:+.2f},{ic[1]:+.2f}]" if ic else "-"
            p_txt = f"{m['p_acierto']:.4f}" if m.get("p_acierto") is not None else "-"
            print(f"{f['symbol']:<10} {modelo:<9} {m['n']:>5} "
                  f"{m['n_independiente']:>6} "
                  f"{m['alcance_pct']:>7.1f}% {(m.get('alcance_nulo_pct') or 0):>6.1f}% "
                  f"{(m.get('dif_alcance_pp') or 0):>+6.1f} "
                  f"{m['acierto_pct']:>7.1f}% {(m.get('acierto_nulo_pct') or 0):>6.1f}% "
                  f"{(m.get('dif_acierto_pp') or 0):>+6.1f} "
                  f"{(m.get('expectativa_r') or 0):>+8.3f} {ic_s:>17} "
                  f"{p_txt:>8} {m['drawdown_r']:>7.1f}")

    print()
    print("MFE / MAE DE LOS BARRIDOS p80 · en múltiplos de ATR15m (mediana)")
    print()
    print(f"{'simbolo':<10} {'n':>5}" + "".join(
        f"{h:>18}" for h in ("1h", "4h", "12h", "24h")))
    print(f"{'':<10} {'':>5}" + "".join(
        f"{'MFE / MAE':>18}" for _ in range(4)))
    for f in filas:
        b = (f["modelos"].get("eventos") or {}).get("mfe_mae") or {}
        if not b.get("n"):
            continue
        linea = f"{f['symbol']:<10} {b['n']:>5}"
        for h in ("1h", "4h", "12h", "24h"):
            d = b["horizontes"].get(h) or {}
            mfe = (d.get("mfe_atr") or {}).get("mediana")
            mae = (d.get("mae_atr") or {}).get("mediana")
            linea += f"{f'{mfe:.2f} / {mae:.2f}' if mfe is not None else '-':>18}"
        print(linea)

    print()
    print("COMBINACIONES STOP/OBJETIVO · expectativa en R, agregado de los símbolos")
    print()
    agreg: Dict[Tuple[float, float], List[float]] = defaultdict(list)
    aciertos: Dict[Tuple[float, float], List[float]] = defaultdict(list)
    for f in filas:
        for c in (f["modelos"].get("eventos") or {}).get("combinaciones") or []:
            agreg[(c["stop_atr"], c["rr"])].append(c["expectativa_r"])
            aciertos[(c["stop_atr"], c["rr"])].append(c["acierto_pct"])
    if agreg:
        rrs = sorted({k[1] for k in agreg})
        print(f"{'stop':>6}" + "".join(f"{f'R:R {r}':>14}" for r in rrs))
        for stop in sorted({k[0] for k in agreg}):
            linea = f"{stop:>5.1f}A"
            for rr in rrs:
                vals = agreg.get((stop, rr))
                if not vals:
                    linea += f"{'-':>14}"
                    continue
                m = st.median(vals)
                ac = st.median(aciertos[(stop, rr)])
                linea += f"{f'{m:+.3f}({ac:.0f}%)':>14}"
            print(linea)
        print()
        print("   entre paréntesis el acierto mediano. El equilibrio para "
              "R:R n está en 100/(1+n)%:")
        print("   " + " · ".join(f"R:R {r} -> {100/(1+r):.0f}%" for r in rrs))


if __name__ == "__main__":
    sys.exit(main())
