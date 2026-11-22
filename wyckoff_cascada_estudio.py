#!/usr/bin/env python3
"""
wyckoff_cascada_estudio.py — Fase 23: ¿la cascada semanal → diaria → 1h → 15m → 1m de Wyckoff gana en BTC, neto de costos y contra el azar?

Implementa el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 23), tal cual.

    python3 wyckoff_cascada_estudio.py              # desarrollo (entradas antes de 2025-01-01), UNA vez
    python3 wyckoff_cascada_estudio.py --reserva    # reserva (desde 2025-01-01): sólo si el desarrollo pasó, UNA vez
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, List

import numpy as np

import validacion
import wyckoff_cascada as C

CORTE = 1735689600.0                 # 2025-01-01 00:00 UTC
SEMILLA = 20261124
N_PLACEBO = 50
N_REMUESTREO = 10_000
R_MIN = 0.10
N_MIN = 30
N_MIN_RESERVA = 15
RAIZ = Path(__file__).parent
DESTINO = RAIZ / "investigacion" / "wyckoff_cascada_resultado.json"
VARIANTES = {"sin_contexto": {"contexto": False}, "sin_volumen_ni_delta": {"volumen": False},
             "entrada_15m": {"entrada_1m": False}, "objetivo_2R": {"objetivo": "2R"}}


def cargar() -> np.ndarray:
    return np.load(RAIZ / "investigacion" / "cache" / "BTCUSDT_1m_taker.npy")


def correr(a1: np.ndarray, cfg: Dict = None):
    """Largos sobre a1 y cortos sobre el espejo. Cada operación sabe sobre qué serie se simuló (para el placebo)."""
    out, embudos = [], {}
    for lado, serie in (("largo", a1), ("corto", C.espejo(a1))):
        ops, emb = C.operaciones(serie, cfg)
        embudos[lado] = emb
        out += [{**o, "lado": lado} for o in ops]
    return sorted(out, key=lambda o: o["t_ent"]), embudos


def con_placebo(a1: np.ndarray, ops: List[Dict], rng: np.random.Generator) -> np.ndarray:
    esp = C.espejo(a1)
    return np.array([C.placebo(a1 if o["lado"] == "largo" else esp, o, N_PLACEBO, rng) for o in ops])


def p_placebo(r: np.ndarray, plac: np.ndarray, rng: np.random.Generator) -> float:
    """Proporción de remuestreos (un placebo por operación) cuya media ≥ la media real."""
    idx = rng.integers(0, plac.shape[1], size=(N_REMUESTREO, len(r)))
    medias = plac[np.arange(len(r)), idx].mean(axis=1)
    return float((np.sum(medias >= r.mean()) + 1) / (N_REMUESTREO + 1))


def resumen(ops: List[Dict]) -> Dict:
    if not ops:
        return {"n": 0}
    r = np.array([o["r_neto"] for o in ops])
    return {"n": len(r), "r_medio": float(r.mean()), "r_total": float(r.sum()), "acierto": float((r > 0).mean()),
            "largos": sum(o["lado"] == "largo" for o in ops), "cortos": sum(o["lado"] == "corto" for o in ops),
            "stop_pct_mediana": float(np.median([o["stop_pct"] for o in ops])),
            "con_piso": float(np.mean([o["con_piso"] for o in ops])),
            "salidas": {m: sum(o["motivo"] == m for o in ops) for m in ("stop", "objetivo", "tiempo", "sin_datos")}}


def decidir(ops: List[Dict], plac: np.ndarray, rng: np.random.Generator) -> Dict:
    r = np.array([o["r_neto"] for o in ops])
    if len(r) < N_MIN:
        return {"veredicto": "SIN POTENCIA", "n": len(r)}
    mitad = len(r) // 2
    est = validacion.estres([o["r_bruto"] for o in ops], costo=float(np.mean([o["costo"] for o in ops])), semilla=SEMILLA)
    # el costo varía por operación: el x2 exacto es r_neto − costo de cada una
    x2 = float(np.mean([o["r_neto"] - o["costo"] for o in ops]))
    p = p_placebo(r, plac, rng)
    cond = {"1_R_medio>=0.10": bool(r.mean() >= R_MIN), "2_placebo_p<0.05": bool(p < 0.05),
            "3_dos_mitades>0": bool(r[:mitad].mean() > 0 and r[mitad:].mean() > 0), "4_costos_x2>0": bool(x2 > 0)}
    return {"veredicto": "SE CUMPLE" if all(cond.values()) else "no se cumple", "condiciones": cond, "p_placebo": p,
            "placebo_media": float(plac.mean()), "mitades": [float(r[:mitad].mean()), float(r[mitad:].mean())],
            "r_medio_costos_x2": x2, "estres": est}


def desarrollo() -> int:
    validacion.registrar_intento("wyckoff/cascada", "Fase 23: cascada semanal-diaria-1h-15m-1m en BTC, objetivo altura del rango, desarrollo antes de 2025 (principal + 4 variantes informativas)",
                                 n_configs=5, fuente="wyckoff_cascada_estudio.py")
    a1 = cargar()
    rng = np.random.default_rng(SEMILLA)
    ops, emb = correr(a1)
    dev = [o for o in ops if o["t_ent"] < CORTE]
    plac = con_placebo(a1, dev, rng) if dev else np.empty((0, N_PLACEBO))
    dec = decidir(dev, plac, rng) if dev else {"veredicto": "SIN POTENCIA", "n": 0}
    print("embudo (todo el período, para contar):", json.dumps(emb))
    print("DESARROLLO:", json.dumps(resumen(dev)))
    print("DECISIÓN:", json.dumps({k: v for k, v in dec.items() if k != "estres"}))
    info = {}
    for nombre, cfg in VARIANTES.items():
        o2, e2 = correr(a1, cfg)
        d2 = [o for o in o2 if o["t_ent"] < CORTE]
        info[nombre] = {"resumen": resumen(d2), "embudo": e2}
        print(f"info {nombre}:", json.dumps(info[nombre]["resumen"]))
    DESTINO.write_text(json.dumps({"desarrollo": {"resumen": resumen(dev), "decision": dec, "embudo": emb,
                                                  "operaciones": dev},
                                   "informativo": info, "reserva": None}, indent=2, default=float))
    print(f"Guardado en {DESTINO}")
    return 0


def reserva() -> int:
    previo = json.loads(DESTINO.read_text())
    if previo["desarrollo"]["decision"].get("veredicto") != "SE CUMPLE":
        print("El desarrollo no pasó: la reserva queda cerrada (preregistro de la Fase 23).")
        return 1
    if previo.get("reserva") is not None:
        print("La reserva ya se abrió una vez.")
        return 1
    a1 = cargar()
    rng = np.random.default_rng(SEMILLA + 1)
    ops, _ = correr(a1)
    res = [o for o in ops if o["t_ent"] >= CORTE]
    plac = con_placebo(a1, res, rng) if res else np.empty((0, N_PLACEBO))
    r = np.array([o["r_neto"] for o in res])
    conf = bool(len(r) >= N_MIN_RESERVA and r.mean() > 0 and r.mean() > plac.mean())
    previo["reserva"] = {"resumen": resumen(res), "placebo_media": float(plac.mean()) if len(res) else None, "confirma": conf,
                         "operaciones": res}
    DESTINO.write_text(json.dumps(previo, indent=2, default=float))
    print("RESERVA:", json.dumps(previo["reserva"]["resumen"]), "confirma:", conf)
    return 0


if __name__ == "__main__":
    sys.exit(reserva() if "--reserva" in sys.argv else desarrollo())
