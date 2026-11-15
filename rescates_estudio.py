#!/usr/bin/env python3
"""
rescates_estudio.py — Fase 14: ¿los rescates de USDC anticipan caídas de BTC?

Implementa el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 14), tal cual, sobre el conjunto de datos congelado en
investigacion/rescates_snapshot.json (se niega a correr si su huella no coincide).

    python3 rescates_estudio.py            el estudio: desarrollo, y la reserva SÓLO si algo sobrevive

LA RESERVA (2024-01-07 en adelante) SE ABRE POR CÓDIGO
------------------------------------------------------
Sólo se calcula para las pruebas que sobreviven en el desarrollo (p <= 0,05 / 3 con correlación negativa). Si ninguna
sobrevive, no se mira.

Todo es con información disponible al cierre del domingo: la tasa de la semana usa el circulante del domingo ANTERIOR, y z usa
sólo las 52 semanas previas. Los retornos futuros (R1, R4) son el resultado a explicar, nunca un insumo de la señal.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

DIR = Path(__file__).resolve().parent / "investigacion"
SNAPSHOT = DIR / "rescates_snapshot.json"
HUELLA = DIR / "rescates_snapshot.sha256"
RESULTADO = DIR / "rescates_resultado.json"

VENTANA = 52
DESPLAZAMIENTO_MIN = 8
N_PRUEBAS = 3
ALFA = 0.05 / N_PRUEBAS
ALFA_RESERVA = 0.05
INICIO_DESARROLLO = date(2020, 1, 5)
FIN_DESARROLLO = date(2023, 12, 31)
INICIO_RESERVA = date(2024, 1, 7)
PRUEBAS = ("A", "B", "C")


# --- Datos congelados ----------------------------------------------------------------

def huella_de(snap: Dict) -> str:
    """Huella del contenido (independiente de los finales de línea del archivo)."""
    return hashlib.sha256(json.dumps(snap, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def cargar_snapshot(ruta: Path = SNAPSHOT, huella: Path = HUELLA) -> Dict:
    snap = json.loads(ruta.read_text(encoding="utf-8"))
    esperada = huella.read_text().strip()
    if huella_de(snap) != esperada:
        raise SystemExit(f"El conjunto de datos no coincide con la huella preregistrada ({esperada[:12]}…): no se corre.")
    return snap


# --- Señal y retornos (puras) ----------------------------------------------------------

def construir_semanas(snap: Dict) -> List[Dict]:
    """
    Una fila por domingo con semana completa: tasa de rescates, cierre de BTC y, cuando hay historia, z, r (misma semana) y los
    retornos futuros R1 y R4. z sólo usa las 52 semanas anteriores.
    """
    fechas = [date.fromisoformat(f) for f in snap["fechas"]]
    idx = {f: i for i, f in enumerate(fechas)}
    redeem, circ, btc = snap["usdc_redeem"], snap["usdc_circulante"], snap["btc_cierre"]
    semanas: List[Dict] = []
    for d in fechas:
        if d.weekday() != 6 or (d - timedelta(days=7)) not in idx:
            continue
        previo = idx[d - timedelta(days=7)]
        if circ[previo] is None or btc[idx[d]] is None:
            continue
        dias = [idx.get(d - timedelta(days=k)) for k in range(7)]
        semanas.append({"domingo": d, "tasa": sum(redeem[i] for i in dias) / circ[previo], "cierre": float(btc[idx[d]])})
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


# --- Estadística -------------------------------------------------------------------

def rangos(x: np.ndarray) -> np.ndarray:
    """Rangos con empates promediados."""
    orden = np.argsort(x, kind="stable")
    r = np.empty(len(x))
    r[orden] = np.arange(len(x), dtype=float)
    for v in np.unique(x):
        m = x == v
        if m.sum() > 1:
            r[m] = r[m].mean()
    return r


def spearman(a: np.ndarray, b: np.ndarray) -> float:
    ra, rb = rangos(a), rangos(b)
    if ra.std() == 0 or rb.std() == 0:
        return 0.0
    return float(np.corrcoef(ra, rb)[0, 1])


def p_circular(senal: np.ndarray, ret: np.ndarray, minimo: int = DESPLAZAMIENTO_MIN) -> Dict:
    """p unilateral (hipótesis: rho negativo) por desplazamientos circulares de la señal: conserva su autocorrelación."""
    n = len(senal)
    obs = spearman(senal, ret)
    rhos = np.array([spearman(np.roll(senal, k), ret) for k in range(minimo, n - minimo + 1)])
    return {"rho": round(obs, 4), "p": round(float((1 + np.sum(rhos <= obs)) / (1 + len(rhos))), 4),
            "p_positivo": round(float((1 + np.sum(rhos >= obs)) / (1 + len(rhos))), 4), "n": n, "desplazamientos": int(len(rhos))}


def residuo(z: np.ndarray, r: np.ndarray) -> np.ndarray:
    """Lo que no se explica de z por el retorno de la misma semana (MCO simple, ajustado en la muestra)."""
    b = np.cov(z, r, ddof=1)[0, 1] / np.var(r, ddof=1)
    return z - (z.mean() + b * (r - r.mean()))


def pruebas(semanas: List[Dict]) -> Dict[str, Optional[Dict]]:
    """Las tres pruebas del preregistro sobre una muestra de semanas."""
    out: Dict[str, Optional[Dict]] = {}
    fa = [s for s in semanas if s["z"] is not None and s["r"] is not None and s["R1"] is not None]
    fc = [s for s in semanas if s["z"] is not None and s["R4"] is not None]
    if len(fa) >= 2 * DESPLAZAMIENTO_MIN + 8:
        z, r, r1 = (np.array([s[k] for s in fa]) for k in ("z", "r", "R1"))
        out["A"] = p_circular(z, r1)
        out["B"] = p_circular(residuo(z, r), r1)
    else:
        out["A"] = out["B"] = None
    if len(fc) >= 2 * DESPLAZAMIENTO_MIN + 8:
        out["C"] = p_circular(np.array([s["z"] for s in fc]), np.array([s["R4"] for s in fc]))
    else:
        out["C"] = None
    return out


def sobrevivientes(res: Dict[str, Optional[Dict]]) -> List[str]:
    return [k for k in PRUEBAS if res.get(k) and res[k]["rho"] < 0 and res[k]["p"] <= ALFA]


def descriptivo(semanas: List[Dict]) -> Dict:
    """Sin valor de decisión: correlación contemporánea y retorno medio de la semana siguiente por quintil de z."""
    f = [s for s in semanas if s["z"] is not None and s["r"] is not None and s["R1"] is not None]
    if len(f) < 25:
        return {}
    z, r, r1 = (np.array([s[k] for s in f]) for k in ("z", "r", "R1"))
    cortes = np.quantile(z, [0.2, 0.4, 0.6, 0.8])
    q = np.searchsorted(cortes, z)
    return {"rho_contemporaneo": round(spearman(z, r), 3),
            "retorno_medio_semana_siguiente_por_quintil_pct": [round(100 * float(np.expm1(r1[q == k].mean())), 2) for k in range(5)],
            "semanas_por_quintil": [int((q == k).sum()) for k in range(5)]}


def muestra(semanas: List[Dict], desde: date, hasta: Optional[date] = None) -> List[Dict]:
    return [s for s in semanas if s["domingo"] >= desde and (hasta is None or s["domingo"] <= hasta)]


def estudiar(semanas: List[Dict]) -> Dict:
    dev = muestra(semanas, INICIO_DESARROLLO, FIN_DESARROLLO)
    res_dev = pruebas(dev)
    surv = sobrevivientes(res_dev)
    out = {"desarrollo": {"semanas": len(dev), "pruebas": res_dev, "sobrevivientes": surv, "descriptivo": descriptivo(dev)},
           "reserva": None}
    if surv:                                                       # SE ABRE POR CÓDIGO: sólo con un sobreviviente
        res_res = pruebas(muestra(semanas, INICIO_RESERVA))
        out["reserva"] = {"abierta": True, "pruebas": {k: res_res[k] for k in surv},
                          "se_sostienen": [k for k in surv if res_res[k] and res_res[k]["rho"] < 0 and res_res[k]["p"] <= ALFA_RESERVA]}
    return out


def main() -> int:
    snap = cargar_snapshot()
    semanas = construir_semanas(snap)
    out = estudiar(semanas)
    out["ejecutado_sobre"] = {"huella": huella_de(snap)[:16], "semanas_totales": len(semanas)}
    RESULTADO.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    d = out["desarrollo"]
    print(f"DESARROLLO · {d['semanas']} semanas · umbral p <= {ALFA:.4f} con rho negativo")
    nombres = {"A": "A  z vs R1 (semana siguiente)", "B": "B  residuo de z vs R1 (control por precio)", "C": "C  z vs R4 (4 semanas)"}
    for k in PRUEBAS:
        r = d["pruebas"][k]
        print(f"  {nombres[k]:46} " + (f"rho {r['rho']:+.3f}  p {r['p']:.4f}  (p opuesto {r['p_positivo']:.4f})  n {r['n']}" if r else "sin muestra"))
    print("  sobrevivientes:", d["sobrevivientes"] or "ninguno")
    if d["descriptivo"]:
        print("  [descriptivo, no decide] rho contemporáneo", d["descriptivo"]["rho_contemporaneo"],
              "| retorno medio de la semana siguiente por quintil de z (%):", d["descriptivo"]["retorno_medio_semana_siguiente_por_quintil_pct"])
    if out["reserva"]:
        print("RESERVA abierta:", json.dumps(out["reserva"], ensure_ascii=False))
    else:
        print("RESERVA: NO se abre (no hay sobrevivientes en el desarrollo).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
