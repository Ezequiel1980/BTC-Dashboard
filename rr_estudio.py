#!/usr/bin/env python3
"""
rr_estudio.py — Fase 13: ¿qué R:R conviene? Aciertos, ganancia y consistencia.

Implementa el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 13), tal cual.
Reutiliza el simulador de la Fase 8 (`gestion_salidas_test.simular`), así que la
entrada, el stop, los costos y la resolución de velas son exactamente los mismos.

    python3 rr_estudio.py ~/liq-collector/bot_decisiones.jsonl

Familia A: el objetivo es el pool y se mueve la PUERTA de R:R (K).
Familia B: el objetivo se fija en k veces el riesgo, sobre todas las señales.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

import gestion_salidas_test as G

GATES = (1.0, 1.5, 2.0, 2.5, 3.0)
OBJETIVOS = (1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0)
REFERENCIA = ("A", 3.0)
DIF_MIN = 0.10
P_MAX = 0.005


def configuraciones() -> List[Tuple[str, float]]:
    return [("A", k) for k in GATES] + [("B", k) for k in OBJETIVOS]


def nombre(c: Tuple[str, float]) -> str:
    return f"{c[0]}{c[1]:g}"


def con_objetivo_fijo(senal: Dict, k: float) -> Dict:
    """La misma señal con el objetivo a k veces el riesgo REAL (tras el piso de stop)."""
    s = 1 if senal["side"] == "long" else -1
    e = senal["entry"]
    d = max(abs(e - senal["stop"]) / e, G.PISO_STOP)
    return dict(senal, target=e + s * k * e * d)


def simular_config(c: Tuple[str, float], senal: Dict, velas) -> Dict:
    fam, k = c
    if fam == "A":
        return G.simular(senal, velas, "B0", rr_min=k)
    return G.simular(con_objetivo_fijo(senal, k), velas, "B0", rr_min=0.0)


def racha_perdedora(r: Sequence[float]) -> int:
    """Mayor cantidad de pérdidas seguidas (en el orden dado)."""
    mejor = actual = 0
    for x in r:
        actual = actual + 1 if x < 0 else 0
        mejor = max(mejor, actual)
    return mejor


def drawdown_en_r(r: Sequence[float]) -> float:
    """Mayor caída de la curva acumulada de R, en R."""
    acum = np.cumsum(np.asarray(r, dtype=float))
    if not len(acum):
        return 0.0
    pico = np.maximum.accumulate(np.concatenate(([0.0], acum)))[1:]
    return float((pico - acum).max())


def azar_de(c: Tuple[str, float], operadas: Sequence[Dict]) -> float:
    """Acierto que daría un paseo aleatorio sin ventaja: 1/(1+k) (k = R:R efectivo de cada operación)."""
    if not operadas:
        return float("nan")
    if c[0] == "B":
        return 1.0 / (1.0 + c[1])
    return float(np.mean([1.0 / (1.0 + o["rr"]) for o in operadas]))


def resumir(c: Tuple[str, float], senales: Sequence[Dict], resultados: Sequence[Dict]) -> Dict:
    orden = sorted(range(len(senales)), key=lambda i: senales[i]["ts"])
    llenadas = [i for i in orden if resultados[i]["llenado"]]
    r = [resultados[i]["r"] for i in llenadas]
    ops = [{"rr": abs(senales[i]["target"] - senales[i]["entry"]) / max(1e-12, abs(senales[i]["entry"] - senales[i]["stop"]))}
           for i in llenadas]
    if c[0] == "A":
        for o, i in zip(ops, llenadas):
            d = max(abs(senales[i]["entry"] - senales[i]["stop"]) / senales[i]["entry"], G.PISO_STOP)
            o["rr"] = abs(senales[i]["target"] - senales[i]["entry"]) / (senales[i]["entry"] * d)
    gan = sum(1 for x in r if x > 0)
    azar = azar_de(c, ops)
    return {"id": nombre(c), "operaciones": len(r),
            "acierto": gan / len(r) if r else float("nan"), "azar": azar,
            "sobre_el_azar": (gan / len(r) - azar) if r else float("nan"),
            "r_por_operacion": float(np.mean(r)) if r else float("nan"),
            "r_por_senal": float(sum(r) / len(senales)) if senales else 0.0,
            "r_total": float(sum(r)), "racha_perdedora": racha_perdedora(r),
            "dd_en_r": drawdown_en_r(r)}


def comparar(res_alt: Sequence[float], res_ref: Sequence[float], dias: Sequence[str]) -> Dict:
    """Diferencia por señal contra la referencia: media, p por días y signo en las dos mitades."""
    n = len(dias)
    dif = np.asarray(res_alt) - np.asarray(res_ref)
    por_dia: Dict[str, float] = defaultdict(float)
    for d, x in zip(dias, dif):
        por_dia[d] += x
    c = G.contraste_dias(por_dia, n, n_perm=10000, semilla=G.__dict__.get("SEMILLA", 20261112))
    mediana = sorted(set(dias))[len(set(dias)) // 2]
    ma = [x for x, d in zip(dif, dias) if d < mediana]
    mb = [x for x, d in zip(dif, dias) if d >= mediana]
    return {"dif": c["media"], "p": c["p"], "mitad_1": float(np.mean(ma)) if ma else 0.0,
            "mitad_2": float(np.mean(mb)) if mb else 0.0}


def cumple(comp: Dict, r_medio_por_senal: float) -> Dict[str, bool]:
    cond = {"1_dif>=+0.10R": comp["dif"] >= DIF_MIN, "2_p<0.005": comp["p"] < P_MAX,
            "3_r_medio>0": r_medio_por_senal > 0, "4_ambas_mitades": comp["mitad_1"] > 0 and comp["mitad_2"] > 0}
    return cond


def correr(senales: List[Dict], velas_por_simbolo: Dict[str, list]) -> Dict:
    cfgs = configuraciones()
    res: Dict[str, List[Dict]] = {}
    for c in cfgs:
        res[nombre(c)] = [simular_config(c, s, velas_por_simbolo[s["symbol"]]) for s in senales]
    dias = [datetime.fromtimestamp(s["ts"], timezone.utc).strftime("%Y-%m-%d") for s in senales]
    por_cfg = {nombre(c): resumir(c, senales, res[nombre(c)]) for c in cfgs}
    ref = [x["r"] for x in res[nombre(REFERENCIA)]]
    for c in cfgs:
        n = nombre(c)
        if c == REFERENCIA:
            continue
        alt = [x["r"] for x in res[n]]
        comp = comparar(alt, ref, dias)
        cond = cumple(comp, por_cfg[n]["r_por_senal"])
        por_cfg[n].update({"comparacion": comp, "condiciones": cond, "recomendada": all(cond.values())})
    return {"configs": por_cfg, "n_senales": len(senales), "dias": len(set(dias))}


def imprimir(titulo: str, out: Dict) -> None:
    print(f"\n=== {titulo}: {out['n_senales']} señales en {out['dias']} días ===")
    print(f"{'cfg':5} {'ops':>4} {'acierto':>8} {'azar':>6} {'sobre azar':>10} {'R/oper':>7} {'R total':>8} "
          f"{'racha':>5} {'DD(R)':>6} {'Δ vs A3':>8} {'p':>7}  decide")
    for n, x in out["configs"].items():
        cmp_ = x.get("comparacion")
        extra = (f"{cmp_['dif']:>+8.3f} {cmp_['p']:>7.4f}  {'SI' if x['recomendada'] else 'no'}" if cmp_ else "   (referencia)")
        print(f"{n:5} {x['operaciones']:>4} {x['acierto']:>7.0%} {x['azar']:>6.0%} {x['sobre_el_azar'] * 100:>+9.1f}p "
              f"{x['r_por_operacion']:>+7.3f} {x['r_total']:>+8.1f} {x['racha_perdedora']:>5} {x['dd_en_r']:>6.1f} {extra}")


def main(argv: List[str]) -> int:
    ruta = Path(argv[1] if len(argv) > 1 else "~/liq-collector/bot_decisiones.jsonl").expanduser()
    filas = [json.loads(l) for l in ruta.read_text().splitlines() if l.strip()]
    cache = Path(__file__).parent / "investigacion" / "cache"
    ahora = int(datetime.now(timezone.utc).timestamp())
    reporte: Dict = {}
    for titulo, simbolos in (("PRINCIPAL (BTC+ETH)", ["BTCUSDT", "ETHUSDT"]), ("ROBUSTEZ (resto)", None)):
        if simbolos is None:
            simbolos = sorted({f["symbol"] for f in filas} - {"BTCUSDT", "ETHUSDT"})
        senales = G.extraer_senales(filas, simbolos, rr_min=1.0)
        if not senales:
            continue
        por_simbolo = defaultdict(list)
        for s in senales:
            por_simbolo[s["symbol"]].append(s)
        velas = {}
        for sym, lista in por_simbolo.items():
            ini = min(x["ts"] for x in lista)
            fin = min(ahora, max(x["ts"] for x in lista) + (G.HORIZONTE_H + G.VENTANA_ENTRADA_H + 1) * 3600)
            velas[sym] = G.bajar_velas(sym, ini - 600, fin, cache)
        out = correr(senales, velas)
        reporte[titulo] = out
        imprimir(titulo, out)
    destino = Path(__file__).parent / "investigacion" / "rr_resultado.json"
    destino.write_text(json.dumps(reporte, indent=2, default=float))
    print(f"\nGuardado en {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
