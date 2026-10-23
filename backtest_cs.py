#!/usr/bin/env python3
"""
Backtest de los setups C y S sobre las velas que ya están guardadas.

QUÉ MIDE Y QUÉ NO
-----------------
Recorre las velas en caché y, en cada punto, le pregunta al setup si habría
disparado usando SÓLO las velas anteriores a ese momento. Las que disparan se
resuelven con las velas siguientes: primero se pregunta si la entrada se
habría llenado y después qué tocó antes, el stop o el objetivo.

NO mide slippage, comisiones ni profundidad de libro. El R que sale de acá es
el R teórico del setup; el real es peor y lo dice la cuenta — medido el
23/10, un stop perfecto costó -1,19R por comisiones. Un backtest que diera
+0,2R de expectativa estaría dando cero.

EL EMPATE DENTRO DE UNA VELA SE CUENTA COMO STOP
------------------------------------------------
Si una vela tocó el stop y el objetivo, no hay forma de saber cuál pasó
primero sin datos de menor resolución. Se cuenta como stop: de los dos
errores posibles, el otro inventa ganancias que podrían no haber existido.
Misma regla que `execution/seguimiento.py`, y por el mismo motivo.

LA MUESTRA DE 5m ALCANZA PARA MUY POCO
---------------------------------------
El caché guarda 1000 velas por símbolo y timeframe. En 1h son 41 días y en
15m son 10, pero en 5m son 3 días y medio — dos o tres aperturas de Nueva
York. El Setup S no puede juntar ahí las ~50 operaciones que el portón de
LIVE exige, y este script lo dice en vez de presentar un número de n=3 como
si significara algo.

Uso:
    python3 backtest_cs.py                    todos los de la whitelist
    python3 backtest_cs.py --symbols BTCUSDT
    python3 backtest_cs.py --setup C
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))

from signals import estructura as est      # noqa: E402
from signals import setups_cs as cs        # noqa: E402
from signals import ventanas              # noqa: E402
from signals import universo               # noqa: E402

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))

# Cuántas velas se le dan al setup como historia antes de empezar a
# preguntarle. Sin esto, las primeras evaluaciones corren con 3 velas y el
# ATR no existe.
CALENTAMIENTO = 60

# CUÁNTAS VELAS VE EL SETUP EN CADA PASO.
#
# Sin esto el backtest es O(n²) y no termina: con 180 días de 5m son 51.840
# pasos, y en cada uno `est.pools()` recorría TODA la historia acumulada —
# unos 2.700 millones de operaciones. Se colgó la primera corrida.
#
# Acotarlo no es sólo velocidad: es lo FIEL. En vivo el bot pide un número
# limitado de velas al exchange, no toda la historia, así que el backtest
# con ventana infinita estaría midiendo un setup que ve cosas que el bot
# real no ve.
VENTANA = 200

# Lo que cuesta una operación en comisiones, en R. Medido en la cuenta el
# 23/10: un LINK que salió EXACTAMENTE en su stop, sin un centavo de
# slippage, dio -1,188R — la pérdida de precio fue -1,000R y el resto
# fueron comisiones. El backtest no las modela, así que se descuentan al
# final para poder comparar su resultado con el de la cuenta.
COMISION_R = float(os.environ.get("BOT_COMISION_R", "0.19"))

# Cuántas velas se le dan a cada señal para resolverse. En 1h son cuatro
# días; una señal que no resolvió en ese plazo se cuenta como vencida y NO
# entra al scorecard con 0R, porque no es una operación.
VELAS_PARA_RESOLVER = {"C": 96, "S": 36}

# Las mismas 4 h de validez de la entrada que usa el bot en vivo.
VELAS_VALIDEZ = {"C": 4, "S": 48}   # 4 velas de 1h; 48 de 5m


def cargar(symbol: str, tf: str) -> List[Dict]:
    """
    Las velas del símbolo: historia profunda si está, caché del mapa si no.

    `historia_velas.py` baja meses; el caché del mapa guarda 1000 velas y
    existe para otra cosa. Se prefiere la historia y se cae al caché para
    que el backtest siga corriendo en una máquina donde nunca se bajó, sólo
    que con mucha menos ventana — que es lo que el resumen informa.
    """
    for nombre in (f"historia_velas_{symbol}_{tf}.json",
                   f"velas_cache_{symbol}_{tf}.json"):
        ruta = DATA_DIR / nombre
        if not ruta.exists():
            continue
        try:
            return est.desde_klines(json.loads(ruta.read_text(encoding="utf-8")))
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{ruta.name}: {e}")
    return []


def _resolver(señal, futuras: Sequence[Dict], validez: int) -> Optional[Dict]:
    """
    Qué le pasó a la señal con las velas que vinieron después.

    Devuelve None si no se resolvió dentro de la ventana: ni llenó, ni cerró.
    Una entrada que no se llenó devuelve `r` None y no 0 — no es una
    operación perdida, es una operación que no existió.
    """
    entrada, stop = señal.entry, señal.stop
    objetivo = señal.targets[0]
    largo = señal.side == "long"
    llenada = False

    for i, v in enumerate(futuras):
        # El objetivo no cuenta en la vela que llenó la entrada: ver el
        # comentario equivalente en backtest_estrategias.py. El sesgo
        # intravela siempre cae a favor y acá valía 18 puntos de acierto.
        recien_llenada = False
        if not llenada:
            if v["low"] <= entrada <= v["high"]:
                llenada = True
                recien_llenada = True
            elif i >= validez:
                return {"estado": "vencida", "r": None}
            else:
                continue

        toca_stop = v["low"] <= stop <= v["high"]
        toca_obj = v["low"] <= objetivo <= v["high"] and not recien_llenada
        riesgo = abs(entrada - stop)
        if not riesgo:
            return None

        if toca_stop:            # el empate cuenta como stop, a propósito
            return {"estado": "stop", "r": -1.0, "empate": toca_obj}
        if toca_obj:
            ganancia = (objetivo - entrada) if largo else (entrada - objetivo)
            return {"estado": "objetivo", "r": round(ganancia / riesgo, 3)}
    return None


def _resolver_rescate(señal, futuras: Sequence[Dict], validez: int,
                      pool_rescate: Optional[float]) -> Optional[Dict]:
    """
    La variante "S-rescate": UN promedio en el siguiente pool, SÓLO VIRTUAL.

    El bot no promedia y esto no lo cambia. Se simula para poder contestar
    con datos una pregunta que si no se contesta con opiniones: ¿el promedio
    habría convertido los stops en ganancias, o habría convertido pérdidas
    de 1R en pérdidas de 2R?

    Reglas: si el precio va en contra y toca el pool, se agrega una unidad
    ahí. La posición pasa a ser 2 unidades con entrada promedio, y el stop
    de emergencia va más allá del pool. El R se mide contra el riesgo
    ORIGINAL de una unidad, para que el número sea comparable con el de la
    variante sin rescate — si se midiera contra el riesgo nuevo, una
    posición del doble de tamaño daría un R más chico por el mismo dinero.
    """
    if pool_rescate is None:
        return None
    entrada, stop = señal.entry, señal.stop
    objetivo = señal.targets[0]
    largo = señal.side == "long"
    riesgo = abs(entrada - stop)
    if not riesgo:
        return None

    # El stop de emergencia: el doble de la distancia original, más allá del
    # pool donde se promedió.
    emergencia = (pool_rescate - riesgo) if largo else (pool_rescate + riesgo)

    llenada = promediado = False
    entrada_media = entrada
    for i, v in enumerate(futuras):
        if not llenada:
            if v["low"] <= entrada <= v["high"]:
                llenada = True
            elif i >= validez:
                return {"estado": "vencida", "r": None}
            else:
                continue

        if not promediado:
            toca_pool = v["low"] <= pool_rescate <= v["high"]
            if toca_pool:
                promediado = True
                entrada_media = (entrada + pool_rescate) / 2
            elif v["low"] <= stop <= v["high"]:
                # Llegó al stop sin pasar por el pool: igual que sin rescate.
                return {"estado": "stop", "r": -1.0, "promedio": False}

        if promediado:
            if v["low"] <= emergencia <= v["high"]:
                # Dos unidades perdiendo desde la entrada promedio. El signo
                # va NEGATIVO: la primera versión devolvía la pérdida en
                # positivo y los stops de emergencia contaban como
                # ganancias, lo que daba 100% de acierto y +3,94R de
                # expectativa. Un 100% es siempre un bug, nunca un
                # hallazgo — sobre todo en la variante que promedia.
                perdida = ((entrada_media - emergencia) if largo
                           else (emergencia - entrada_media))
                return {"estado": "emergencia",
                        "r": round(-2 * perdida / riesgo, 3), "promedio": True}
            if v["low"] <= objetivo <= v["high"]:
                ganancia = ((objetivo - entrada_media) if largo
                            else (entrada_media - objetivo))
                return {"estado": "objetivo",
                        "r": round(2 * ganancia / riesgo, 3), "promedio": True}
        else:
            if v["low"] <= objetivo <= v["high"]:
                ganancia = (objetivo - entrada) if largo else (entrada - objetivo)
                return {"estado": "objetivo",
                        "r": round(ganancia / riesgo, 3), "promedio": False}
    return None


def correr_c(symbol: str) -> List[Dict]:
    """
    El Setup C sobre las velas de 1h, con las de 15m para la confirmación.

    EL RECORRIDO EMPIEZA DONDE EMPIEZAN LAS VELAS DE 15m, no donde empiezan
    las de 1h. El caché guarda 1000 de cada una: 41 días en 1h pero sólo 10
    en 15m. La primera versión recorría los 41 y durante los primeros 31 no
    tenía NINGUNA vela de 15m, así que la entrada por vela de rechazo —que
    es el camino normal cuando no hay 4 confluencias— no podía dispararse.
    Daba 2 señales en BTC y parecía que el setup casi no aparecía, cuando lo
    que pasaba es que se lo estaba evaluando sin los datos que necesita.
    """
    v1h, v15m = cargar(symbol, "1h"), cargar(symbol, "15m")
    if len(v1h) < CALENTAMIENTO + 10 or not v15m:
        return []

    desde_ms = v15m[0]["t"]
    inicio = max(CALENTAMIENTO,
                 next((i for i, v in enumerate(v1h) if v["t"] >= desde_ms),
                      len(v1h)))

    out = []
    j15 = 0
    for i in range(inicio, len(v1h) - 2):
        hasta = v1h[max(0, i + 1 - VENTANA):i + 1]
        corte = v1h[i]["t"]
        # Las de 15m que existían en ese momento. El índice avanza en vez de
        # filtrar la lista entera en cada paso, que también era O(n²).
        while j15 + 1 < len(v15m) and v15m[j15 + 1]["t"] <= corte:
            j15 += 1
        q15 = v15m[max(0, j15 - 39):j15 + 1]
        if len(q15) < 10:
            continue
        pools = est.pools(hasta)
        for s in cs.detectar_c(symbol, hasta, q15, pools_1h=pools):
            r = _resolver(s, v1h[i + 1:i + 1 + VELAS_PARA_RESOLVER["C"]],
                          VELAS_VALIDEZ["C"])
            if r:
                out.append({"setup": "C", "symbol": symbol, "side": s.side,
                            "t": hasta[-1]["t"], "rr_tp2": s.context.get("rr_tp2"),
                            **r})
    return out


def correr_s(symbol: str) -> List[Dict]:
    v5m, v1h, v4h = cargar(symbol, "5m"), cargar(symbol, "1h"), cargar(symbol, "4h")
    if len(v5m) < CALENTAMIENTO + 10 or len(v4h) < 25:
        return []

    out = []
    j1, j4 = 0, 0
    for i in range(CALENTAMIENTO, len(v5m) - 2):
        corte = v5m[i]["t"]
        ahora = datetime.fromtimestamp(corte / 1000, tz=timezone.utc)

        # LA VENTANA DE NY SE CHEQUEA PRIMERO, y es lo que hace que esto
        # termine: el setup sólo puede disparar ~105 minutos por día hábil,
        # o sea el 7% de las velas. Preguntarlo antes de armar pools y ATR
        # saltea el 93% del trabajo.
        if not ventanas.ventana_ny(ahora)["abierta"]:
            continue

        hasta = v5m[max(0, i + 1 - VENTANA):i + 1]
        while j1 + 1 < len(v1h) and v1h[j1 + 1]["t"] <= corte:
            j1 += 1
        while j4 + 1 < len(v4h) and v4h[j4 + 1]["t"] <= corte:
            j4 += 1
        q1h = v1h[max(0, j1 - 24):j1 + 1]
        q4h = v4h[max(0, j4 - 24):j4 + 1]
        if len(q4h) < 20:
            continue
        for s in cs.detectar_s(symbol, hasta, q1h, q4h, ahora=ahora):
            futuras = v5m[i + 1:i + 1 + VELAS_PARA_RESOLVER["S"]]
            r = _resolver(s, futuras, VELAS_VALIDEZ["S"])
            if r:
                out.append({"setup": "S", "symbol": symbol, "side": s.side,
                            "t": hasta[-1]["t"], "rr_tp2": s.context.get("rr_tp2"),
                            **r})

            # La misma señal, resuelta con la variante de rescate. Va como
            # un setup aparte ("S-rescate") para que el scorecard las
            # compare sobre LA MISMA muestra: es la única forma de que la
            # comparación no sea entre dos períodos distintos.
            pool = (s.context.get("pool") or {}).get("precio")
            rr = _resolver_rescate(s, futuras, VELAS_VALIDEZ["S"], pool)
            if rr:
                out.append({"setup": "S-rescate", "symbol": symbol,
                            "side": s.side, "t": hasta[-1]["t"], **rr})
    return out


def resumir(ops: List[Dict], etiqueta: str) -> Dict:
    """El resumen con la misma vara que el portón de LIVE: n, media e IC95."""
    import signal_scorecard as S

    operaciones = [o for o in ops if o.get("r") is not None]
    vencidas = len(ops) - len(operaciones)
    if not operaciones:
        return {"etiqueta": etiqueta, "n": 0, "vencidas": vencidas}

    rs = [o["r"] for o in operaciones]
    exp = S.expectativa_r(rs)
    aciertos = sum(1 for r in rs if r > 0)
    return {
        "etiqueta": etiqueta,
        "n": len(rs),
        "vencidas": vencidas,
        "aciertos": aciertos,
        "acierto_pct": round(100 * aciertos / len(rs), 1),
        "expectativa_r": exp.get("media"),
        "ic95": exp.get("ic95"),
        "suficiente_para_live": len(rs) >= 50,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=",".join(universo.WHITELIST))
    ap.add_argument("--setup", choices=("C", "S", "ambos"), default="ambos")
    a = ap.parse_args()
    symbols = [s.strip().upper() for s in a.symbols.split(",") if s.strip()]

    todas: List[Dict] = []
    print(f"\nBACKTEST C/S · {', '.join(symbols)}")
    print(f"velas de {DATA_DIR}\n")

    for sym in symbols:
        if a.setup in ("C", "ambos"):
            ops = correr_c(sym)
            todas += ops
            print(f"  {sym:10} C  {len(ops):4d} señales")
        if a.setup in ("S", "ambos"):
            ops = correr_s(sym)
            todas += ops
            print(f"  {sym:10} S  {len(ops):4d} señales")

    print()
    for st in ("C", "S", "S-rescate"):
        de_este = [o for o in todas if o["setup"] == st]
        if not de_este:
            continue
        r = resumir(de_este, f"Setup {st}")
        print(f"  Setup {st}: n={r['n']}  acierto {r.get('acierto_pct')}%  "
              f"exp {r.get('expectativa_r')}R  IC95 {r.get('ic95')}"
              f"  vencidas {r['vencidas']}")
        # EL NÚMERO QUE IMPORTA es el de abajo, no el de arriba. El backtest
        # no modela comisiones, y medido en la cuenta el 23/10 un stop
        # perfecto costó 0,19R sólo de comisiones. Una expectativa de +0,04R
        # teórica es plata perdida en la práctica.
        exp = r.get("expectativa_r")
        if exp is not None:
            neto = exp - COMISION_R
            print(f"     con comisiones (~{COMISION_R}R por operación): "
                  f"{neto:+.3f}R")
        if not r.get("suficiente_para_live"):
            print(f"     n={r['n']} < 50: NO alcanza para habilitar LIVE")

    # Cuánta ventana REAL cubrió cada setup.
    #
    # No es "cuántas velas hay de 1h": C se evalúa sólo donde TAMBIÉN hay
    # de 15m, que es la cuarta parte del plazo. Decir 41 días cuando se
    # midieron 10 haría parecer la muestra cuatro veces más grande.
    for st, tf in (("C", "15m"), ("S", "5m")):
        if a.setup not in (st, "ambos"):
            continue
        v = cargar(symbols[0], tf)
        if not v:
            continue
        dias = (v[-1]["t"] - v[0]["t"]) / 86_400_000
        extra = f" (~{dias * 5 / 7:.0f} aperturas de NY)" if st == "S" else ""
        n = len([o for o in todas
                 if o["setup"] == st and o.get("r") is not None])
        print("")
        print(f"  Setup {st}: ventana de {dias:.1f} días{extra}, "
              f"{n} operaciones resueltas.")
        # El aviso sólo cuando de verdad falta, no siempre: un aviso que
        # aparece igual con n=1 que con n=95 deja de leerse.
        if n < 50:
            print("     No alcanza para las 50 que pide el portón: hace "
                  "falta bajar más historia.")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
