#!/usr/bin/env python3
"""
gestion_salidas_k.py — Fase 20c (EXPLORATORIA): ¿a qué excursión a favor se puede mover el stop a break-even sin cortar a los ganadores?

Implementa el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 20c, commit anterior a esta corrida). NO toca el bot. Es un MAPA descriptivo sobre las mismas 199
señales de las Fases 20 y 20b, no una prueba: el mejor umbral en los mismos datos es optimista por construcción, y por eso la lectura (meseta + Bonferroni) está fijada de antemano.

    python3 gestion_salidas_k.py <bot_decisiones.jsonl> [<mas_archivos.jsonl|.gz> ...]
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

import gestion_salidas_test as G
import gestion_salidas_v4 as V

N_UMBRALES = len(V.KGRID)


def cuantil(xs: List[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else 0.0


def candidatos(tabla: Dict[float, Dict]) -> Dict[float, Dict]:
    """
    Un umbral es candidato si cumple las cinco condiciones de la Fase 20, sus vecinos de la grilla tienen diferencia positiva (meseta, no pico)
    y su p multiplicado por el número de umbrales (Bonferroni) sigue por debajo de 0,05.
    """
    ks = sorted(tabla)
    out = {}
    for i, k in enumerate(ks):
        ev = tabla[k]["evaluacion"]
        vecinos = [tabla[ks[j]]["evaluacion"]["dif_media"] for j in (i - 1, i + 1) if 0 <= j < len(ks)]
        out[k] = {"cinco_condiciones": ev["pasa"], "vecinos_positivos": all(d > 0 for d in vecinos),
                  "p_bonferroni": min(1.0, ev["p"] * N_UMBRALES), "bonferroni_ok": ev["p"] * N_UMBRALES < 0.05}
        out[k]["candidato"] = out[k]["cinco_condiciones"] and out[k]["vecinos_positivos"] and out[k]["bonferroni_ok"]
    return out


def main(argv: List[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    rutas = [Path(a).expanduser() for a in (argv[1:] or ["~/liq-collector/bot_decisiones.jsonl"])]
    filas = V.leer_decisiones(rutas)
    raiz = Path(__file__).parent
    corte = json.loads((raiz / "investigacion" / "gestion_salidas_v4_5m_resultado.json").read_text(encoding="utf-8"))["corte_epoch"]
    ahora = int(datetime.now(timezone.utc).timestamp())
    senales = [sg for sg in G.extraer_senales(filas, ["BTCUSDT", "ETHUSDT"]) if sg["ts"] <= corte]
    por_simbolo = defaultdict(list)
    for sg in senales:
        por_simbolo[sg["symbol"]].append(sg)

    reglas_k = {k: f"K{k:g}" for k in V.KGRID}
    b0: List[Dict] = []
    ks_res: Dict[float, List[Dict]] = {k: [] for k in V.KGRID}
    ks_x2: Dict[float, List[float]] = {k: [] for k in V.KGRID}
    dias: List[str] = []
    for sym, lista in sorted(por_simbolo.items()):
        ini = min(x["ts"] for x in lista)
        fin = min(ahora, max(x["ts"] for x in lista) + (G.HORIZONTE_H + G.VENTANA_ENTRADA_H + 1) * 3600)
        velas = G.bajar_velas(sym, ini - 600, fin, raiz / "investigacion" / "cache")
        for sg in lista:
            dias.append(datetime.fromtimestamp(sg["ts"], timezone.utc).strftime("%Y-%m-%d"))
            b0.append(V.simular(sg, velas, "B0"))
            for k, regla in reglas_k.items():
                ks_res[k].append(V.simular(sg, velas, regla))
                ks_x2[k].append(V.simular(sg, velas, regla, mult_costo=2.0)["r"])
    n = len(dias)
    r_b0 = [x["r"] for x in b0]

    # --- descriptivo: cuánto llegó a favor cada operación antes de salir ---
    stops = [x for x in b0 if x["llenado"] and x["motivo"] == "stop"]
    ganadores = [x for x in b0 if x["llenado"] and x["motivo"] == "objetivo"]
    desc = {
        "operadas": sum(1 for x in b0 if x["llenado"]), "stops": len(stops), "ganadores": len(ganadores),
        "mfe_de_los_stops_R": {q: cuantil([x["mfe_R"] for x in stops], q) for q in (0.25, 0.5, 0.75, 0.9)},
        "stops_que_alcanzaron_k": {str(k): sum(1 for x in stops if x["mfe_R"] >= k) for k in V.KGRID},
        "horas_hasta_stop_mediana": cuantil([x["horas"] for x in stops], 0.5),
        "horas_hasta_objetivo_mediana": cuantil([x["horas"] for x in ganadores], 0.5),
    }

    # --- la curva ---
    tabla: Dict[float, Dict] = {}
    for k in V.KGRID:
        rk = [x["r"] for x in ks_res[k]]
        ev = V.evaluar({"B0": r_b0, "V4": rk}, ks_x2[k], dias, "V4")
        salvados = [i for i in range(n) if b0[i]["llenado"] and b0[i]["motivo"] == "stop" and ks_res[k][i]["motivo"] == "break-even"]
        cortados = [i for i in range(n) if b0[i]["llenado"] and b0[i]["motivo"] == "objetivo" and ks_res[k][i]["motivo"] == "break-even"]
        otros = [i for i in range(n) if b0[i]["llenado"] and abs(ks_res[k][i]["r"] - b0[i]["r"]) > 1e-9 and i not in salvados and i not in cortados]
        tabla[k] = {"evaluacion": ev,
                    "armaron": sum(1 for x in ks_res[k] if x.get("armado")),
                    "salvados": len(salvados), "ganancia_por_salvado": sum(ks_res[k][i]["r"] - b0[i]["r"] for i in salvados) / len(salvados) if salvados else 0.0,
                    "cortados": len(cortados), "perdida_por_cortado": sum(ks_res[k][i]["r"] - b0[i]["r"] for i in cortados) / len(cortados) if cortados else 0.0,
                    "otros": len(otros), "otros_R": sum(ks_res[k][i]["r"] - b0[i]["r"] for i in otros),
                    "ganadores_cortados_pct": len(cortados) / len(ganadores) if ganadores else 0.0,
                    "stops_salvados_pct": len(salvados) / len(stops) if stops else 0.0}
    cand = candidatos(tabla)

    print(f"=== {n} señales BTC+ETH, {len(set(dias))} días ({min(dias)} a {max(dias)}) · B0 {sum(r_b0)/n:+.3f}R por señal ===")
    print(f"Operadas {desc['operadas']}: {desc['stops']} stops, {desc['ganadores']} ganadores. Horas hasta la salida (mediana): stops {desc['horas_hasta_stop_mediana']:.1f}, objetivos {desc['horas_hasta_objetivo_mediana']:.1f}")
    print("Cuánto llegó a favor, antes de salir, el STOP típico (en R): " + "  ".join(f"p{int(q*100)}={v:.2f}" for q, v in desc["mfe_de_los_stops_R"].items()))
    print()
    print(f"{'k':>5} {'R medio':>8} {'Δ vs B0':>8} {'p':>7} {'p×8':>6} {'mit1':>7} {'mit2':>7} {'x2':>7} | {'salv.':>5} {'cort.':>5} {'%gan.cort':>9} {'salv/cort':>9} | cond meseta cand")
    for k in V.KGRID:
        t, ev, c = tabla[k], tabla[k]["evaluacion"], cand[k]
        ratio = t["salvados"] / t["cortados"] if t["cortados"] else float("inf")
        print(f"{k:>5g} {ev['r_medio_V4']:>+8.3f} {ev['dif_media']:>+8.3f} {ev['p']:>7.4f} {c['p_bonferroni']:>6.3f} {ev['mitad_1']:>+7.3f} {ev['mitad_2']:>+7.3f} {ev['r_medio_V4_costo_x2']:>+7.3f} | "
              f"{t['salvados']:>5} {t['cortados']:>5} {t['ganadores_cortados_pct']:>8.0%} {ratio:>9.1f} | {sum(ev['condiciones'].values())}/5  {'sí' if c['vecinos_positivos'] else 'no':>4}  {'SÍ' if c['candidato'] else 'no'}")
    hay = [k for k in V.KGRID if cand[k]["candidato"]]
    print(f"\nCandidatos (cinco condiciones + meseta + Bonferroni): {hay if hay else 'NINGUNO'}")

    out = {"n_senales": n, "dias": len(set(dias)), "descriptivo": desc, "umbrales": {str(k): {**tabla[k], "lectura": cand[k]} for k in V.KGRID}, "candidatos": hay}
    (raiz / "investigacion" / "gestion_salidas_k_resultado.json").write_text(json.dumps(out, indent=2, default=float, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
