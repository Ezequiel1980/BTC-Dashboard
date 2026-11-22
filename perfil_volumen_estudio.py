#!/usr/bin/env python3
"""
perfil_volumen_estudio.py — Fase 21: ¿el área de valor del día anterior (perfil de volumen) predice algo? Estudio de eventos.

Implementa el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 21), tal cual. Mismo método que las Fases 10 y 17:
D = media(log-ret. tras el evento alcista) - media(tras el bajista) a 12 velas de 1h, nulo por permutación dentro de (símbolo, trimestre).

    python3 perfil_volumen_estudio.py

Se corre UNA vez. Tres hipótesis con alfa = 0,05/3; con menos de 30 eventos de un lado, "sin potencia".
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List

import numpy as np

import perfil_volumen as P
import validacion
import wyckoff_estudio as E
import wyckoff_smc as W

HORIZONTE = 12
N_HIPOTESIS = 3
ALFA = 0.05 / N_HIPOTESIS
D_MIN = 0.0030
N_MIN = 30
N_PLACEBO = 20
SEMILLA = 20261122                 # la semilla del preregistro de la Fase 21
E.permutacion_estratificada.__defaults__ = (E.N_PERM, SEMILLA)    # el default se fija al definir la función (ver Fase 17)
E.SIMBOLOS = SIMBOLOS = ("BTCUSDT", "ETHUSDT")
FAMILIAS = {"R80": ("R80_UP", "R80_DN"), "RECHAZO": ("REJ_VAL", "REJ_VAH"), "ACEPTA": ("ACC_UP", "ACC_DN")}


def cargar(symbol: str) -> np.ndarray:
    return np.load(Path(__file__).parent / "investigacion" / "cache" / f"{symbol}_5m_full.npy")


def recolectar(datos: Dict[str, np.ndarray]):
    out: Dict[str, List[Dict]] = defaultdict(list)
    velas: Dict[str, Dict] = {}
    for sym, a5 in datos.items():
        evs, v1 = P.detectar(a5)
        velas[sym] = v1
        for e in evs:
            r = W.retorno_futuro(v1["c"], e["i"], HORIZONTE)
            if r is None:
                continue
            out[e["fam"]].append({**e, "sym": sym, "ret": r})
    return out, velas


def dias_por_trimestre(t1: np.ndarray) -> Dict[str, List[int]]:
    out: Dict[str, List[int]] = defaultdict(list)
    for d in np.unique((t1 // P.DIA).astype(np.int64)):
        out[E._trimestre(float(d * P.DIA))].append(int(d))
    return out


def tasa_toque_r80(eventos: List[Dict], datos: Dict[str, np.ndarray], velas: Dict[str, Dict], rng: np.random.Generator) -> Dict:
    """Informativo: ¿cuántos R80 tocan el borde opuesto en el día, contra placebos a la misma hora y la misma distancia?"""
    res = {}
    por_trim = {s: dias_por_trimestre(v["t"]) for s, v in velas.items()}
    for tipo in ("R80_UP", "R80_DN"):
        arriba = tipo == "R80_UP"
        reales, placebos = [], []
        for e in (x for x in eventos if x["tipo"] == tipo):
            a5, v1 = datos[e["sym"]], velas[e["sym"]]
            cierre = float(v1["c"][e["i"]])
            nivel = e["vah"] if arriba else e["val"]
            reales.append(P.toca_en_el_dia(a5, e["ts"], nivel, arriba))
            dias = [d for d in por_trim[e["sym"]][E._trimestre(e["ts"])] if d != e["dia"]]
            if not dias:
                continue
            for d in rng.choice(dias, size=min(N_PLACEBO, len(dias)), replace=False):
                ts = float(d * P.DIA + e["k"] * P.HORA + P.HORA)
                j = int(np.searchsorted(v1["t"], ts - P.HORA))
                if j >= len(v1["t"]) or v1["t"][j] != ts - P.HORA:
                    continue
                base = float(v1["c"][j])
                placebos.append(P.toca_en_el_dia(a5, ts, base * nivel / cierre, arriba))
        res[tipo] = {"n": len(reales), "toca": float(np.mean(reales)) if reales else float("nan"),
                     "n_placebo": len(placebos), "toca_placebo": float(np.mean(placebos)) if placebos else float("nan")}
    return res


def condiciones(c: Dict) -> Dict[str, bool]:
    return {
        "1_D>0_y_p<alfa": bool(c["D"] > 0 and c["p"] < ALFA),
        "2_D>=0.30%": bool(c["D"] >= D_MIN),
        "3_D>0_en_BTC_y_ETH": all(c["por_simbolo"][s] > 0 for s in SIMBOLOS),
        "4_D>0_en_ambas_mitades": all(x > 0 for x in c["mitades"]),
    }


def main() -> int:
    validacion.registrar_intento("vp/perfil-volumen", "Fase 21: R80, rechazo de VAH/VAL y aceptacion fuera del valor del dia anterior, 1H, BTC y ETH, horizonte 12 velas",
                                 n_configs=N_HIPOTESIS, fuente="perfil_volumen_estudio.py")
    datos = {s: cargar(s) for s in SIMBOLOS}
    evs, velas = recolectar(datos)
    reporte: Dict = {}
    print(f"===== 1h, horizonte {HORIZONTE} velas, alfa {ALFA:.4f} =====")
    for fam, (pos, neg) in FAMILIAS.items():
        c = E.contraste(evs[fam], pos, neg)
        print(f"{fam:8} {pos}={c['n1']:>4} {neg}={c['n0']:>4}  D={c['D'] * 100:+.3f}%  p={c['p']:.4f}  "
              f"por símbolo " + " ".join(f"{s[:3]} {x * 100:+.2f}%" for s, x in c["por_simbolo"].items())
              + f"  mitades {c['mitades'][0] * 100:+.2f}% / {c['mitades'][1] * 100:+.2f}%")
        if c["n1"] < N_MIN or c["n0"] < N_MIN:
            c["veredicto"] = "SIN POTENCIA"
        else:
            c["condiciones"] = condiciones(c)
            c["veredicto"] = "SE CUMPLE" if all(c["condiciones"].values()) else "no se cumple"
        print(f"   -> {c['veredicto']}  {c.get('condiciones', '')}")
        for tipo in (pos, neg):
            r = [e["ret"] for e in evs[fam] if e["tipo"] == tipo]
            if r:
                print(f"   {tipo}: n={len(r)} ret medio {np.mean(r) * 100:+.3f}%")
        reporte[fam] = c
    reporte["R80_toque_vs_placebo"] = tasa_toque_r80(evs["R80"], datos, velas, np.random.default_rng(SEMILLA))
    print("R80 toca el borde opuesto en el día (informativo):", reporte["R80_toque_vs_placebo"])
    destino = Path(__file__).parent / "investigacion" / "perfil_volumen_resultado.json"
    destino.write_text(json.dumps(reporte, indent=2, default=float))
    print(f"\nGuardado en {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
