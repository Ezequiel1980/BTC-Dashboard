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
from signals import universo               # noqa: E402

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))

# Cuántas velas se le dan al setup como historia antes de empezar a
# preguntarle. Sin esto, las primeras evaluaciones corren con 3 velas y el
# ATR no existe.
CALENTAMIENTO = 60

# Cuántas velas se le dan a cada señal para resolverse. En 1h son cuatro
# días; una señal que no resolvió en ese plazo se cuenta como vencida y NO
# entra al scorecard con 0R, porque no es una operación.
VELAS_PARA_RESOLVER = {"C": 96, "S": 36}

# Las mismas 4 h de validez de la entrada que usa el bot en vivo.
VELAS_VALIDEZ = {"C": 4, "S": 48}   # 4 velas de 1h; 48 de 5m


def cargar(symbol: str, tf: str) -> List[Dict]:
    ruta = DATA_DIR / f"velas_cache_{symbol}_{tf}.json"
    if not ruta.exists():
        return []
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
        if not llenada:
            if v["low"] <= entrada <= v["high"]:
                llenada = True
            elif i >= validez:
                return {"estado": "vencida", "r": None}
            else:
                continue

        toca_stop = v["low"] <= stop <= v["high"]
        toca_obj = v["low"] <= objetivo <= v["high"]
        riesgo = abs(entrada - stop)
        if not riesgo:
            return None

        if toca_stop:            # el empate cuenta como stop, a propósito
            return {"estado": "stop", "r": -1.0, "empate": toca_obj}
        if toca_obj:
            ganancia = (objetivo - entrada) if largo else (entrada - objetivo)
            return {"estado": "objetivo", "r": round(ganancia / riesgo, 3)}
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
    for i in range(inicio, len(v1h) - 2):
        hasta = v1h[:i + 1]
        # Las de 15m que existían en ese momento.
        corte = hasta[-1]["t"]
        q15 = [v for v in v15m if v["t"] <= corte][-40:]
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
    for i in range(CALENTAMIENTO, len(v5m) - 2):
        hasta = v5m[:i + 1]
        corte = hasta[-1]["t"]
        ahora = datetime.fromtimestamp(corte / 1000, tz=timezone.utc)
        q1h = [v for v in v1h if v["t"] <= corte][-25:]
        q4h = [v for v in v4h if v["t"] <= corte][-25:]
        if len(q4h) < 20:
            continue
        for s in cs.detectar_s(symbol, hasta, q1h, q4h, ahora=ahora):
            r = _resolver(s, v5m[i + 1:i + 1 + VELAS_PARA_RESOLVER["S"]],
                          VELAS_VALIDEZ["S"])
            if r:
                out.append({"setup": "S", "symbol": symbol, "side": s.side,
                            "t": hasta[-1]["t"], "rr_tp2": s.context.get("rr_tp2"),
                            **r})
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
    for st in ("C", "S"):
        de_este = [o for o in todas if o["setup"] == st]
        if not de_este:
            continue
        r = resumir(de_este, f"Setup {st}")
        print(f"  Setup {st}: n={r['n']}  acierto {r.get('acierto_pct')}%  "
              f"exp {r.get('expectativa_r')}R  IC95 {r.get('ic95')}"
              f"  vencidas {r['vencidas']}")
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
        print("")
        print(f"  Setup {st}: la ventana real la limita el caché de {tf}, "
              f"que cubre {dias:.1f} días{extra}.")
        print("     Para las 50 operaciones que pide el portón hace falta "
              "bajar más historia.")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
