#!/usr/bin/env python3
"""
wyckoff_estudio.py — Fase 10: ¿spring y upthrust predicen algo? Estudio de eventos.

Implementa el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 10), tal cual.

    python3 wyckoff_estudio.py

H1 (la única que decide), por timeframe: el retorno a 24 velas tras un SPRING es
mayor que tras un UPTHRUST. Estadístico D = media(ret. bruto tras Spring) -
media(ret. bruto tras Upthrust). Sin firmar a propósito: la deriva del mercado es
común a los dos y se cancela. Nulo: se barajan las etiquetas dentro de cada
(símbolo, trimestre).
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np

import wyckoff_smc as W

HORIZONTE = 24
ALFA = 0.025
D_MIN = 0.0030          # el doble del costo de ida y vuelta (0,15%)
N_PERM = 10000
SEMILLA = 20261112
SIMBOLOS = ("BTCUSDT", "ETHUSDT")
TIMEFRAMES = ("1h", "4h")


def permutacion_estratificada(ret: Sequence[float], etiqueta: Sequence[int],
                              estratos: Sequence, n_perm: int = N_PERM,
                              semilla: int = SEMILLA) -> Dict[str, float]:
    """
    D = media(ret | etiqueta=1) - media(ret | etiqueta=0). Nulo: se reparten las
    etiquetas al azar DENTRO de cada estrato (se conservan los conteos por
    estrato, así que la deriva de cada período queda igual). p unilateral.
    """
    ret = np.asarray(ret, dtype=float)
    et = np.asarray(etiqueta, dtype=int)
    if et.sum() == 0 or et.sum() == len(et):
        return {"D": float("nan"), "p": float("nan"), "n1": int(et.sum()), "n0": int(len(et) - et.sum())}
    D = ret[et == 1].mean() - ret[et == 0].mean()
    grupos: Dict = defaultdict(list)
    for i, s in enumerate(estratos):
        grupos[s].append(i)
    idxs = [np.array(v) for v in grupos.values()]
    rng = np.random.default_rng(semilla)
    mayores = 0
    n1 = int(et.sum())
    for _ in range(n_perm):
        nuevo = np.empty_like(et)
        for ix in idxs:
            nuevo[ix] = rng.permutation(et[ix])
        d = ret[nuevo == 1].mean() - ret[nuevo == 0].mean()
        if d >= D - 1e-15:
            mayores += 1
    return {"D": float(D), "p": (mayores + 1) / (n_perm + 1), "n1": n1, "n0": int(len(et) - n1)}


def _trimestre(ts: float) -> str:
    d = datetime.fromtimestamp(ts, timezone.utc)
    return f"{d.year}Q{(d.month - 1) // 3 + 1}"


def cargar(symbol: str, tf: str):
    import starter_somosbulls_test as st
    velas = st.bajar(symbol, tf, Path(__file__).parent / "investigacion" / "cache")
    a = np.array(velas, dtype=float)
    return a[:, 0], a[:, 2], a[:, 3], a[:, 4], a[:, 5]       # t, h, l, c, v


def recolectar(tf: str) -> Dict[str, List[Dict]]:
    """Eventos aceptados (espaciados por familia) con su retorno a HORIZONTE velas."""
    out: Dict[str, List[Dict]] = defaultdict(list)
    for sym in SIMBOLOS:
        t, h, l, c, v = cargar(sym, tf)
        familias = {
            "WYCKOFF": W.eventos_wyckoff(h, l, c),
            "BOS": [e for e in W.eventos_estructura(h, l, c) if e["tipo"].startswith("BOS")],
            "CHOCH": [e for e in W.eventos_estructura(h, l, c) if e["tipo"].startswith("CHOCH")],
        }
        for fam, evs in familias.items():
            for e in W.espaciar(evs):
                r = W.retorno_futuro(c, e["i"], HORIZONTE)
                if r is None:
                    continue
                out[fam].append({"sym": sym, "tipo": e["tipo"], "ret": r, "ts": float(t[e["i"]]),
                                 "vol_rel": float(v[e["i"]] / max(1e-12, v[max(0, e["i"] - W.VENTANA):e["i"]].mean()))})
    return out


def contraste(eventos: List[Dict], tipo_pos: str, tipo_neg: str) -> Dict:
    ev = [e for e in eventos if e["tipo"] in (tipo_pos, tipo_neg)]
    if not ev:
        return {"n1": 0, "n0": 0, "D": float("nan"), "p": float("nan")}
    r = permutacion_estratificada([e["ret"] for e in ev],
                                  [1 if e["tipo"] == tipo_pos else 0 for e in ev],
                                  [(e["sym"], _trimestre(e["ts"])) for e in ev])

    def d_de(sub):
        a = [e["ret"] for e in sub if e["tipo"] == tipo_pos]
        b = [e["ret"] for e in sub if e["tipo"] == tipo_neg]
        return float(np.mean(a) - np.mean(b)) if a and b else float("nan")

    mediana = sorted(e["ts"] for e in ev)[len(ev) // 2]
    r["por_simbolo"] = {s: d_de([e for e in ev if e["sym"] == s]) for s in SIMBOLOS}
    r["mitades"] = [d_de([e for e in ev if e["ts"] < mediana]), d_de([e for e in ev if e["ts"] >= mediana])]
    return r


def h1_cumple(c: Dict) -> Dict[str, bool]:
    return {
        "1_D>0_y_p<0.025": bool(c["D"] > 0 and c["p"] < ALFA),
        "2_D>=0.30%": bool(c["D"] >= D_MIN),
        "3_D>0_en_BTC_y_ETH": all(c["por_simbolo"][s] > 0 for s in SIMBOLOS),
        "4_D>0_en_ambas_mitades": all(x > 0 for x in c["mitades"]),
    }


def main() -> int:
    reporte: Dict = {}
    for tf in TIMEFRAMES:
        evs = recolectar(tf)
        reporte[tf] = {}
        print(f"\n===== {tf} (horizonte {HORIZONTE} velas) =====")
        for fam, (pos, neg) in {"WYCKOFF": ("SPRING", "UPTHRUST"), "BOS": ("BOS_UP", "BOS_DOWN"),
                                "CHOCH": ("CHOCH_UP", "CHOCH_DOWN")}.items():
            c = contraste(evs[fam], pos, neg)
            reporte[tf][fam] = c
            print(f"{fam:8} {pos}={c['n1']:>4} {neg}={c['n0']:>4}  D={c['D'] * 100:+.3f}%  p={c['p']:.4f}  "
                  f"por símbolo " + " ".join(f"{s[:3]} {x * 100:+.2f}%" for s, x in c["por_simbolo"].items())
                  + f"  mitades {c['mitades'][0] * 100:+.2f}% / {c['mitades'][1] * 100:+.2f}%")
        c = reporte[tf]["WYCKOFF"]
        cond = h1_cumple(c)
        c["condiciones"] = cond
        c["H1_cumple"] = all(cond.values())
        print(f"H1 en {tf}: {'SE CUMPLE' if c['H1_cumple'] else 'no se cumple'}  " + str(cond))
        sp = [e for e in evs["WYCKOFF"] if e["tipo"] == "SPRING"]
        up = [e for e in evs["WYCKOFF"] if e["tipo"] == "UPTHRUST"]
        for nombre, lista in (("Spring", sp), ("Upthrust", up)):
            if lista:
                bajo = [e["ret"] for e in lista if e["vol_rel"] < 1.0]
                alto = [e["ret"] for e in lista if e["vol_rel"] >= 1.0]
                print(f"   {nombre}: n={len(lista)} ret medio {np.mean([e['ret'] for e in lista]) * 100:+.3f}% "
                      f"| volumen bajo n={len(bajo)} {np.mean(bajo) * 100 if bajo else float('nan'):+.3f}% "
                      f"| alto n={len(alto)} {np.mean(alto) * 100 if alto else float('nan'):+.3f}%")
    destino = Path(__file__).parent / "investigacion" / "wyckoff_resultado.json"
    destino.write_text(json.dumps(reporte, indent=2, default=float))
    print(f"\nGuardado en {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
