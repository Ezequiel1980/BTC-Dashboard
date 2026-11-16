#!/usr/bin/env python3
"""
smc_gatillos_estudio.py — Fase 17: ¿barrido de EQH/EQL, order block y clímax de volumen predicen algo? Estudio de eventos.

Implementa el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 17), tal cual. Mismo método que Fase 10 (wyckoff_estudio.py): D = media(ret. bruto tras el evento alcista) - media(ret. bruto tras el bajista) a 24 velas,
sin firmar, con nulo por permutación de etiquetas dentro de (símbolo, trimestre).

    python3 smc_gatillos_estudio.py

Se corre UNA vez. Las seis hipótesis deciden con alfa = 0,05/6; con menos de 30 eventos de un lado, "sin potencia".
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List

import numpy as np

import smc_gatillos as G
import validacion
import wyckoff_estudio as E
import wyckoff_smc as W

HORIZONTE = 24
N_HIPOTESIS = 6
ALFA = 0.05 / N_HIPOTESIS
D_MIN = 0.0030
N_MIN = 30
SEMILLA = 20261116                 # la semilla del preregistro de la Fase 17
# `permutacion_estratificada` toma la semilla como argumento por defecto (se fija al definir la función): hay que cambiar el default, no E.SEMILLA.
E.permutacion_estratificada.__defaults__ = (E.N_PERM, SEMILLA)
SIMBOLOS = ("BTCUSDT", "ETHUSDT")
TIMEFRAMES = ("1h", "4h")
FAMILIAS = {"BARRIDO": ("SWEEP_LOW", "SWEEP_HIGH"), "OB": ("OB_BULL", "OB_BEAR"), "CLIMAX": ("SC", "BC")}


def cargar(symbol: str, tf: str):
    import starter_somosbulls_test as st
    velas = st.bajar(symbol, tf, Path(__file__).parent / "investigacion" / "cache")
    a = np.array(velas, dtype=float)
    return a[:, 0], a[:, 1], a[:, 2], a[:, 3], a[:, 4], a[:, 5]     # t, o, h, l, c, v


def recolectar(tf: str) -> Dict[str, List[Dict]]:
    out: Dict[str, List[Dict]] = defaultdict(list)
    for sym in SIMBOLOS:
        t, o, h, l, c, v = cargar(sym, tf)
        familias = {
            "BARRIDO": G.eventos_barrido(h, l, c),
            "OB": G.eventos_order_block(o, h, l, c),
            "CLIMAX": G.eventos_climax(o, h, l, c, v),
        }
        for fam, evs in familias.items():
            for e in W.espaciar(evs):
                r = W.retorno_futuro(c, e["i"], HORIZONTE)
                if r is None:
                    continue
                out[fam].append({"sym": sym, "tipo": e["tipo"], "ret": r, "ts": float(t[e["i"]]),
                                 "vol_rel": float(v[e["i"]] / max(1e-12, v[max(0, e["i"] - 40):e["i"]].mean()))})
    return out


def condiciones(c: Dict) -> Dict[str, bool]:
    return {
        "1_D>0_y_p<alfa": bool(c["D"] > 0 and c["p"] < ALFA),
        "2_D>=0.30%": bool(c["D"] >= D_MIN),
        "3_D>0_en_BTC_y_ETH": all(c["por_simbolo"][s] > 0 for s in SIMBOLOS),
        "4_D>0_en_ambas_mitades": all(x > 0 for x in c["mitades"]),
    }


def main() -> int:
    validacion.registrar_intento("smc/gatillos", "Fase 17: barrido EQH/EQL, order block y climax de volumen, 1H y 4H, BTC y ETH, horizonte 24 velas",
                                 n_configs=N_HIPOTESIS, fuente="smc_gatillos_estudio.py")
    reporte: Dict = {}
    for tf in TIMEFRAMES:
        evs = recolectar(tf)
        reporte[tf] = {}
        print(f"\n===== {tf} (horizonte {HORIZONTE} velas, alfa {ALFA:.4f}) =====")
        for fam, (pos, neg) in FAMILIAS.items():
            c = E.contraste(evs[fam], pos, neg)
            reporte[tf][fam] = c
            print(f"{fam:8} {pos}={c['n1']:>4} {neg}={c['n0']:>4}  D={c['D'] * 100:+.3f}%  p={c['p']:.4f}  "
                  f"por símbolo " + " ".join(f"{s[:3]} {x * 100:+.2f}%" for s, x in c["por_simbolo"].items())
                  + f"  mitades {c['mitades'][0] * 100:+.2f}% / {c['mitades'][1] * 100:+.2f}%")
            if c["n1"] < N_MIN or c["n0"] < N_MIN:
                c["veredicto"] = "SIN POTENCIA"
            else:
                c["condiciones"] = condiciones(c)
                c["veredicto"] = "SE CUMPLE" if all(c["condiciones"].values()) else "no se cumple"
            print(f"   -> {c['veredicto']}  {c.get('condiciones', '')}")
            for nombre, tipo in (("alcista", pos), ("bajista", neg)):
                lista = [e for e in evs[fam] if e["tipo"] == tipo]
                if lista:
                    print(f"   {tipo}: n={len(lista)} ret medio {np.mean([e['ret'] for e in lista]) * 100:+.3f}%  vol_rel medio {np.mean([e['vol_rel'] for e in lista]):.2f}")
    destino = Path(__file__).parent / "investigacion" / "smc_gatillos_resultado.json"
    destino.write_text(json.dumps(reporte, indent=2, default=float))
    print(f"\nGuardado en {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
