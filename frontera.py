#!/usr/bin/env python3
"""
¿Existe una configuración con 60% de acierto Y rentable? La frontera lo dice.

EL WINRATE SOLO NO ES UN OBJETIVO
---------------------------------
Un 60% de acierto se consigue en cinco minutos: se pone el objetivo muy
cerca y listo. `barrido_pool` ya acierta 67% y necesitaría 98,9% para
empatar, porque gana 0,36R y pierde 1R. Pedir winrate sin pedir payoff es
pedir que el backtest mienta de otra manera.

LA CUENTA
---------
Con acierto p, objetivo a k·R y comisión c:

    neto = p·k − (1−p)·1 − c

Para que dé positivo con p = 0,60:   k > (0,40 + c) / 0,60
Con c ≈ 0,10 (lo que cuesta en 1h):  k > 0,83R

O sea que el objetivo NO es "60% de acierto". Es **60% de acierto con los
ganadores promediando más de 0,83R**, que es otra cosa y mucho más difícil.

LA VARA CONTRA LA QUE SE MIDE
-----------------------------
En un paseo aleatorio, la probabilidad de tocar +k·R antes que −1R es
aproximadamente 1/(1+k). Para k = 0,8 eso da 55,6%. Así que llegar a 60%
en k = 0,8 no es "acertar mucho": es superar al azar por 4,4 puntos. Esa
—y no el 60% pelado— es la ventaja que hay que encontrar.

La frontera recorre k para cada estrategia y dice, para cada punto, el
acierto real contra el acierto que daría el azar. Donde la diferencia es
positiva Y sostiene fuera de muestra, hay algo.

Uso:
    python3 frontera.py --tf 1h
    python3 frontera.py --tf 15m --symbols BTCUSDT
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))

import signal_scorecard as S                                    # noqa: E402
from backtest_estrategias import (CORTE_DENTRO, FEE_MAKER,      # noqa: E402
                                  FEE_TAKER, VELAS_RESOLVER,
                                  VELAS_VALIDEZ, VENTANA, cargar)
from estrategias import CATALOGO                                # noqa: E402
from signals import ventanas                                    # noqa: E402

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)

# Los múltiplos de R que se prueban como objetivo. Arrancan abajo de 1
# porque es ahí donde vive el acierto alto, que es lo que se pidió.
MULTIPLOS = [0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0]

ACIERTO_OBJETIVO = float(os.environ.get("FRONTERA_ACIERTO", "60.0"))


def azar(k: float) -> float:
    """El acierto que daría un paseo aleatorio con objetivo a k·R, en %."""
    return 100.0 / (1.0 + k)


def comision_r(señal: Dict, salida: str) -> float:
    dist = abs(señal["entry"] - señal["stop"]) / señal["entry"]
    if dist <= 0:
        return 0.0
    fee_in = FEE_MAKER if señal.get("tipo") == "limit" else FEE_TAKER
    fee_out = FEE_MAKER if salida == "objetivo" else FEE_TAKER
    return (fee_in + fee_out) / dist


def resolver_k(señal: Dict, futuras: Sequence[Dict], k: float,
               estricto: bool = False) -> Optional[Dict]:
    """
    Resuelve la señal con el objetivo puesto a k·R en vez del suyo.

    El stop NO se toca: es lo que define R, y moverlo cambiaría la unidad
    con la que se mide todo lo demás.

    `estricto` ataca el sesgo intravela. Una entrada LÍMITE se llena cuando
    el precio retrocede hasta ella; si esa MISMA vela también toca el
    objetivo, contarla como ganada asume un orden —primero la entrada,
    después el objetivo— que los datos de vela no permiten saber. Con
    objetivos chicos (0,5R) eso pasa seguido y siempre a favor.

    En estricto, el objetivo sólo cuenta a partir de la vela SIGUIENTE a la
    del llenado. Si una ventaja sobrevive a eso, es de la estrategia; si
    desaparece, era de la ambigüedad.
    """
    entrada, stop = señal["entry"], señal["stop"]
    largo = señal["side"] == "long"
    riesgo = abs(entrada - stop)
    if riesgo <= 0:
        return None
    objetivo = entrada + k * riesgo if largo else entrada - k * riesgo

    llenada = señal.get("tipo") == "market"
    recien_llenada = False
    for i, v in enumerate(futuras):
        recien_llenada = False
        if not llenada:
            if v["low"] <= entrada <= v["high"]:
                llenada = True
                recien_llenada = True
            elif i >= VELAS_VALIDEZ:
                return None
            else:
                continue
        toca_stop = v["low"] <= stop <= v["high"]
        toca_obj = v["low"] <= objetivo <= v["high"]
        if toca_stop:      # el empate cuenta como stop, igual que siempre
            return {"r": -1.0, "neto": -1.0 - comision_r(señal, "stop")}
        if toca_obj and not (estricto and recien_llenada):
            return {"r": k, "neto": k - comision_r(señal, "objetivo")}
    return None


def señales_de(nombre: str, fn, velas: Sequence[Dict], symbol: str,
               solo_ny: bool, rng) -> List[Dict]:
    """Las señales de la estrategia, con las velas futuras que le tocan."""
    out: List[Dict] = []
    ultimo = -10**9
    for i in range(VENTANA, len(velas) - VELAS_RESOLVER):
        if i < ultimo:
            continue
        ahora = datetime.fromtimestamp(velas[i]["t"] / 1000, tz=timezone.utc)
        if solo_ny and not ventanas.ventana_ny(ahora)["abierta"]:
            continue
        ventana = velas[i + 1 - VENTANA:i + 1]
        try:
            señal = fn(ventana, rng=rng) if nombre == "aleatoria" else fn(ventana)
        except TypeError:
            señal = fn(ventana)
        if not señal:
            continue
        out.append({"señal": señal, "t": velas[i]["t"], "symbol": symbol,
                    "futuras": velas[i + 1:i + 1 + VELAS_RESOLVER]})
        ultimo = i + VELAS_VALIDEZ
    return out


def medir(candidatas: List[Dict], k: float, estricto: bool = False) -> Dict:
    netos, aciertos = [], 0
    for c in candidatas:
        r = resolver_k(c["señal"], c["futuras"], k, estricto)
        if not r:
            continue
        netos.append(r["neto"])
        if r["r"] > 0:
            aciertos += 1
    if not netos:
        return {"n": 0}
    exp = S.expectativa_r(netos)
    return {"n": len(netos),
            "acierto": round(100 * aciertos / len(netos), 1),
            "exp": exp.get("media"),
            "ic95": exp.get("ic95"),
            "ventaja": round(100 * aciertos / len(netos) - azar(k), 1)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="BTCUSDT,ETHUSDT")
    ap.add_argument("--tf", default="1h")
    ap.add_argument("--semilla", type=int, default=7)
    # Estricto POR DEFECTO. Ver `resolver_k`: la versión permisiva daba
    # 87% de acierto en spike_iniciacion y 68,6% con esta. La diferencia
    # era toda ambigüedad intravela, así que lo permisivo queda detrás de
    # una bandera y hay que pedirlo a propósito.
    ap.add_argument("--permisivo", action="store_true",
                    help="cuenta el objetivo aunque caiga en la vela que llenó "
                         "la entrada (sesgo intravela, sólo para comparar)")
    a = ap.parse_args()

    symbols = [s.strip().upper() for s in a.symbols.split(",") if s.strip()]
    rng = random.Random(a.semilla)
    datos = {s: cargar(s, a.tf) for s in symbols}
    datos = {s: v for s, v in datos.items() if len(v) > VENTANA + VELAS_RESOLVER}
    if not datos:
        print("sin velas: correr historia_velas.py primero")
        return 1

    n_velas = min(len(v) for v in datos.values())
    dias = min((v[-1]["t"] - v[0]["t"]) / 86_400_000 for v in datos.values())
    t_corte = min(v[int(n_velas * CORTE_DENTRO)]["t"] for v in datos.values())

    print(f"\nFRONTERA ACIERTO/PAGO · {', '.join(symbols)} · {a.tf} · "
          f"{dias:.0f} días")
    print(f"objetivo: acierto >= {ACIERTO_OBJETIVO}% Y expectativa neta > 0")
    print("la columna 'vs azar' es lo único que no se consigue moviendo el "
          "objetivo\n")

    hallazgos = []
    for nombre, fn in CATALOGO.items():
        todas: List[Dict] = []
        for sym, velas in datos.items():
            todas += señales_de(nombre, fn, velas, sym,
                                nombre == "apertura_rango", rng)
        dentro = [c for c in todas if c["t"] < t_corte]
        if len(dentro) < 30:
            continue

        print(f"{nombre}  ({len(dentro)} señales dentro de muestra)")
        print(f"   {'k·R':>5} {'acierto':>8} {'azar':>7} {'vs azar':>8} "
              f"{'neta':>8}   IC95")
        for k in MULTIPLOS:
            m = medir(dentro, k, not a.permisivo)
            if not m.get("n"):
                continue
            ic = m.get("ic95")
            ic_txt = f"[{ic[0]:+.2f}, {ic[1]:+.2f}]" if ic else "—"
            marca = ""
            if m["acierto"] >= ACIERTO_OBJETIVO and (m["exp"] or 0) > 0:
                marca = "  <<< cumple las dos"
                hallazgos.append((nombre, k, m))
            print(f"   {k:>5.2f} {m['acierto']:>7.1f}% {azar(k):>6.1f}% "
                  f"{m['ventaja']:>+7.1f} {m['exp']:>+8.3f}R   {ic_txt}{marca}")
        print()

    # Validación fuera de muestra, UNA sola vez y sólo de lo que pasó dentro.
    print("─" * 78)
    if not hallazgos:
        print(f"\nNinguna configuración llega a {ACIERTO_OBJETIVO}% de acierto "
              f"con expectativa positiva,\nni siquiera DENTRO de muestra —que "
              f"es donde todo se ve mejor.\n")
        return 0

    print(f"\nVALIDACIÓN FUERA DE MUESTRA de las {len(hallazgos)} que pasaron "
          f"dentro:\n")
    for nombre, k, m_dentro in hallazgos:
        fn = CATALOGO[nombre]
        todas: List[Dict] = []
        for sym, velas in datos.items():
            todas += señales_de(nombre, fn, velas, sym,
                                nombre == "apertura_rango", rng)
        fuera = [c for c in todas if c["t"] >= t_corte]
        m = medir(fuera, k, not a.permisivo)
        if not m.get("n"):
            print(f"  {nombre} k={k}: sin señales fuera de muestra")
            continue
        ic = m.get("ic95")
        ok = m["acierto"] >= ACIERTO_OBJETIVO and (m["exp"] or 0) > 0
        print(f"  {nombre} k={k}:  dentro {m_dentro['acierto']}% / "
              f"{m_dentro['exp']:+.3f}R   →   fuera {m['acierto']}% / "
              f"{m['exp']:+.3f}R  (n={m['n']})")
        print(f"      {'SOSTIENE' if ok else 'NO sostiene'}"
              f"{'' if not ic else f'  IC95 [{ic[0]:+.2f}, {ic[1]:+.2f}]'}")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
