#!/usr/bin/env python3
"""
smc_modelo2022_estudio.py — Fase 18, Fase A: ¿el esquema "Modelo 2022 + pool" tiene ventaja contra entradas al azar con la misma salida?

Implementa el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 18), tal cual. Se corre UNA vez, con las velas de 5m de bajar_5m_historia.py.

    python3 smc_modelo2022_estudio.py

Estadístico: R neto medio de las órdenes llenadas y resueltas. Control: por cada orden real, una espejo en un momento al azar de 5m del mismo (símbolo, trimestre), misma dirección y las MISMAS distancias relativas de entrada, stop y objetivo
(% del cierre al colocar la orden), misma vigencia y misma regla de llenado. 1.000 repeticiones, semilla 20261116, p unilateral.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

import numpy as np

import smc_modelo2022 as M
import validacion

SIMBOLOS = ("BTCUSDT", "ETHUSDT")
N_PERM = 1000
SEMILLA = 20261116
ALFA = 0.05
R_MIN = 0.10
N_MIN = 100
VARIANTES = {
    "PRINCIPAL": dict(usa_pool=True, usa_sesgo=True),
    "SIN_POOL": dict(usa_pool=False, usa_sesgo=True),
    "SIN_SESGO": dict(usa_pool=True, usa_sesgo=False),
}


def cargar(symbol: str) -> np.ndarray:
    return np.load(Path(__file__).parent / "investigacion" / "cache" / f"{symbol}_5m_full.npy")


def trimestre(ts: float) -> str:
    d = datetime.fromtimestamp(ts, timezone.utc)
    return f"{d.year}Q{(d.month - 1) // 3 + 1}"


def indices_por_trimestre(t5: np.ndarray, margen: int = 600) -> Dict[str, np.ndarray]:
    """Velas de 5m candidatas a momento al azar, por trimestre (con margen para el calentamiento y la vigencia de la orden)."""
    q = np.array([trimestre(x) for x in t5[::1]], dtype=object) if len(t5) < 50000 else None
    if q is None:
        # vectorizado: año y trimestre desde la fecha UTC
        dias = (t5 // 86400).astype("datetime64[D]")
        anio = dias.astype("datetime64[Y]").astype(int) + 1970
        mes = dias.astype("datetime64[M]").astype(int) % 12 + 1
        q = np.array([f"{a}Q{(m - 1) // 3 + 1}" for a, m in zip(anio, mes)], dtype=object)
    out: Dict[str, List[int]] = {}
    for i in range(margen, len(t5) - margen):
        out.setdefault(q[i], []).append(i)
    return {k: np.array(v) for k, v in out.items()}


def control_medio(ordenes: List[Dict], datos: Dict[str, Dict], estratos: Dict[str, Dict[str, np.ndarray]],
                  rng: np.random.Generator) -> tuple:
    """Una repetición: una orden espejo por orden real. Devuelve (R neto medio, tasa de aciertos, n resueltas)."""
    rs, wins = [], 0
    for o in ordenes:
        d = datos[o["sym"]]
        pool = estratos[o["sym"]][o["trim"]]
        u2 = int(pool[rng.integers(len(pool))])
        c0 = d["c5"][u2]
        k = c0 / o["c_u"]
        ent, stp, obj = o["entrada"] * k, o["stop"] * k, o["objetivo"] * k
        res, _, _ = M.simular(d["h5"], d["l5"], u2, o["dir"], ent, stp, obj)
        r = M.r_neto(res, o["rr"], ent, stp)
        if r is not None:
            rs.append(r)
            wins += res == "win"
    return (float(np.mean(rs)) if rs else float("nan"), wins / len(rs) if rs else float("nan"), len(rs))


def evaluar(ordenes: List[Dict], datos, estratos, nombre: str) -> Dict:
    res = [o for o in ordenes if o["r_neto"] is not None]
    out: Dict = {"variante": nombre, "ordenes": len(ordenes), "resueltas": len(res),
                 "por_resultado": {k: sum(1 for o in ordenes if o["res"] == k) for k in ("win", "loss", "nofill", "cancel", "abierta", "nodata")}}
    if not res:
        out["veredicto"] = "SIN POTENCIA"
        return out
    r = np.array([o["r_neto"] for o in res])
    out["r_neto_medio"] = float(r.mean())
    out["aciertos"] = float(np.mean([o["res"] == "win" for o in res]))
    out["rr_medio"] = float(np.mean([o["rr"] for o in res]))
    out["por_simbolo"] = {s: (float(np.mean([o["r_neto"] for o in res if o["sym"] == s]))
                              if any(o["sym"] == s for o in res) else float("nan")) for s in SIMBOLOS}
    mediana = sorted(o["tu"] for o in res)[len(res) // 2]
    ant = [o["r_neto"] for o in res if o["tu"] < mediana]
    pos = [o["r_neto"] for o in res if o["tu"] >= mediana]
    out["mitades"] = [float(np.mean(ant)) if ant else float("nan"), float(np.mean(pos)) if pos else float("nan")]
    rng = np.random.default_rng(SEMILLA)
    medias, tasas = [], []
    for _ in range(N_PERM):
        m, w, _n = control_medio(ordenes, datos, estratos, rng)
        medias.append(m)
        tasas.append(w)
    medias = np.array(medias)
    out["control_r_medio"] = float(np.nanmean(medias))
    out["control_aciertos"] = float(np.nanmean(tasas))
    out["p"] = float((np.sum(medias >= out["r_neto_medio"]) + 1) / (N_PERM + 1))
    if len(res) < N_MIN:
        out["veredicto"] = "SIN POTENCIA"
    else:
        cond = {
            "1_R>0_y_p<0.05": bool(out["r_neto_medio"] > 0 and out["p"] < ALFA),
            "2_R>=0.10": bool(out["r_neto_medio"] >= R_MIN),
            "3_R>0_en_BTC_y_ETH": all(out["por_simbolo"][s] > 0 for s in SIMBOLOS),
            "4_R>0_en_ambas_mitades": all(x > 0 for x in out["mitades"]),
        }
        out["condiciones"] = cond
        out["veredicto"] = "SE CUMPLE" if all(cond.values()) else "no se cumple"
    return out


def main() -> int:
    validacion.registrar_intento("smc/modelo2022", "Fase 18 fase A: Modelo 2022 + pool aproximado, 7 anios BTC y ETH, principal + 2 secundarios",
                                 n_configs=3, fuente="smc_modelo2022_estudio.py")
    datos, estratos = {}, {}
    for s in SIMBOLOS:
        datos[s] = M.preparar(cargar(s))
        estratos[s] = indices_por_trimestre(datos[s]["t5"])
        print(f"{s}: {len(datos[s]['t5'])} velas de 5m, {len(datos[s]['ev15'])} CHoCH de 15m", flush=True)
    reporte: Dict = {}
    todas: Dict[str, List[Dict]] = {}
    for nombre, kw in VARIANTES.items():
        ordenes: List[Dict] = []
        for s in SIMBOLOS:
            for o in M.generar(datos[s], **kw):
                o["sym"], o["trim"] = s, trimestre(o["tu"])
                ordenes.append(o)
        todas[nombre] = ordenes
        r = evaluar(ordenes, datos, estratos, nombre)
        reporte[nombre] = r
        print(f"\n===== {nombre} =====")
        print(f"órdenes {r['ordenes']}  resueltas {r['resueltas']}  {r['por_resultado']}")
        if "r_neto_medio" in r:
            print(f"R neto medio {r['r_neto_medio']:+.3f}  aciertos {r['aciertos'] * 100:.1f}% (control {r['control_aciertos'] * 100:.1f}%)  "
                  f"R control {r['control_r_medio']:+.3f}  p={r['p']:.4f}  RR medio {r['rr_medio']:.2f}")
            print("por símbolo " + " ".join(f"{k[:3]} {v:+.3f}" for k, v in r["por_simbolo"].items())
                  + f"  mitades {r['mitades'][0]:+.3f} / {r['mitades'][1]:+.3f}")
        print(f"-> {r['veredicto']}  {r.get('condiciones', '')}", flush=True)
    base = Path(__file__).parent / "investigacion"
    (base / "modelo2022_resultado.json").write_text(json.dumps(reporte, indent=2, default=float))
    (base / "modelo2022_operaciones.json").write_text(json.dumps(todas["PRINCIPAL"], default=float))
    print(f"\nGuardado en {base}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
