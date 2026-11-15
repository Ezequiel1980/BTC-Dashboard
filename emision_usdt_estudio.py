#!/usr/bin/env python3
"""
emision_usdt_estudio.py — Fase 15: ¿la emisión neta de USDT anticipa los retornos de BTC?

Implementa el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 15) sobre el conjunto congelado
investigacion/usdt_snapshot.json (se niega a correr si su huella no coincide). Usa la estadística de la Fase 14
(Spearman + nulo por desplazamiento circular + residuo); lo que cambia es la señal, el signo de la hipótesis (POSITIVO), el
umbral (0,05 / 6, contando las tres pruebas de la Fase 14) y las muestras (la fuente sólo es confiable desde 2021).

    python3 emision_usdt_estudio.py

LA RESERVA (2025-01-05 en adelante) SE ABRE POR CÓDIGO, sólo si hay un sobreviviente en el desarrollo.
"""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

import rescates_estudio as R

DIR = Path(__file__).resolve().parent / "investigacion"
SNAPSHOT = DIR / "usdt_snapshot.json"
HUELLA = DIR / "usdt_snapshot.sha256"
RESULTADO = DIR / "usdt_resultado.json"

VENTANA = 52
ALFA = 0.05 / 6                         # las 3 pruebas de la Fase 14 cuentan
ALFA_RESERVA = 0.05
INICIO_DESARROLLO = date(2022, 1, 2)
FIN_DESARROLLO = date(2024, 12, 29)
INICIO_RESERVA = date(2025, 1, 5)
PRUEBAS = ("A", "B", "C")


def cargar_snapshot(ruta: Path = SNAPSHOT, huella: Path = HUELLA) -> Dict:
    return R.cargar_snapshot(ruta, huella)


def construir_semanas(snap: Dict) -> List[Dict]:
    """
    Una fila por domingo: emisión neta de la semana (circulante del domingo / circulante del domingo anterior − 1), cierre de
    BTC y, con historia, z (sólo las 52 semanas previas) y los retornos r, R1 y R4. Nada del futuro entra en la señal.
    """
    fechas = [date.fromisoformat(f) for f in snap["fechas"]]
    idx = {f: i for i, f in enumerate(fechas)}
    circ, btc = snap["usdt_circulante"], snap["btc_cierre"]
    semanas: List[Dict] = []
    for d in fechas:
        previo = d - timedelta(days=7)
        if d.weekday() != 6 or previo not in idx or not circ[idx[previo]] or btc[idx[d]] is None:
            continue
        semanas.append({"domingo": d, "tasa": circ[idx[d]] / circ[idx[previo]] - 1.0, "cierre": float(btc[idx[d]])})
    tasas = np.array([s["tasa"] for s in semanas])
    cierres = np.array([s["cierre"] for s in semanas])
    n = len(semanas)
    for i, s in enumerate(semanas):
        s["z"] = None
        if i >= VENTANA:
            previas = tasas[i - VENTANA:i]
            sd = previas.std(ddof=1)
            s["z"] = float((tasas[i] - previas.mean()) / sd) if sd > 0 else None
        s["r"] = float(np.log(cierres[i] / cierres[i - 1])) if i >= 1 else None
        s["R1"] = float(np.log(cierres[i + 1] / cierres[i])) if i + 1 < n else None
        s["R4"] = float(np.log(cierres[i + 4] / cierres[i])) if i + 4 < n else None
    return semanas


def sobrevivientes(res: Dict[str, Optional[Dict]]) -> List[str]:
    """Hipótesis POSITIVA: sobrevive con rho > 0 y p del lado positivo <= alfa."""
    return [k for k in PRUEBAS if res.get(k) and res[k]["rho"] > 0 and res[k]["p_positivo"] <= ALFA]


def estudiar(semanas: List[Dict]) -> Dict:
    dev = R.muestra(semanas, INICIO_DESARROLLO, FIN_DESARROLLO)
    res_dev = R.pruebas(dev)
    surv = sobrevivientes(res_dev)
    out = {"desarrollo": {"semanas": len(dev), "pruebas": res_dev, "sobrevivientes": surv, "descriptivo": R.descriptivo(dev)},
           "reserva": None}
    if surv:                                                       # SE ABRE POR CÓDIGO: sólo con un sobreviviente
        res_res = R.pruebas(R.muestra(semanas, INICIO_RESERVA))
        out["reserva"] = {"abierta": True, "pruebas": {k: res_res[k] for k in surv},
                          "se_sostienen": [k for k in surv if res_res[k] and res_res[k]["rho"] > 0 and res_res[k]["p_positivo"] <= ALFA_RESERVA]}
    return out


def main() -> int:
    snap = cargar_snapshot()
    semanas = construir_semanas(snap)
    out = estudiar(semanas)
    out["ejecutado_sobre"] = {"huella": R.huella_de(snap)[:16], "semanas_totales": len(semanas)}
    RESULTADO.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    d = out["desarrollo"]
    print(f"DESARROLLO · {d['semanas']} semanas · umbral p(positivo) <= {ALFA:.4f} con rho positivo")
    nombres = {"A": "A  z vs R1 (semana siguiente)", "B": "B  residuo de z vs R1 (control por precio)", "C": "C  z vs R4 (4 semanas)"}
    for k in PRUEBAS:
        r = d["pruebas"][k]
        print(f"  {nombres[k]:46} " + (f"rho {r['rho']:+.3f}  p(+) {r['p_positivo']:.4f}  (p opuesto {r['p']:.4f})  n {r['n']}" if r else "sin muestra"))
    print("  sobrevivientes:", d["sobrevivientes"] or "ninguno")
    if d["descriptivo"]:
        print("  [descriptivo, no decide] rho contemporáneo", d["descriptivo"]["rho_contemporaneo"],
              "| retorno medio de la semana siguiente por quintil de z (%):", d["descriptivo"]["retorno_medio_semana_siguiente_por_quintil_pct"])
    print("RESERVA abierta:" if out["reserva"] else "RESERVA: NO se abre (no hay sobrevivientes en el desarrollo).",
          json.dumps(out["reserva"], ensure_ascii=False) if out["reserva"] else "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
