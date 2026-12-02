#!/usr/bin/env python3
"""
niveles_toque_estudio.py — Fase 27: ¿qué niveles del perfil de volumen "sirven"? Toque y respeto contra precios al azar.

Implementa el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 27), tal cual. Es un estudio de eventos descriptivo (no hay entradas ni costos).
Los 11 niveles son los del indicador "Mapa de calor de liquidación" de TakeProfit: PDH, PDL, POC/VAH/VAL del día anterior, de hoy (en desarrollo) y de la semana (en desarrollo).

    python3 niveles_toque_estudio.py            # se corre UNA vez; escribe investigacion/fase27_niveles_resultado.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

import perfil_volumen as P

NIVELES = ("PDH", "PDL", "POCa", "VAHa", "VALa", "POC", "VAH", "VAL", "POCW", "VAHW", "VALW")
SIMBOLOS = ("BTCUSDT", "ETHUSDT")
HORA = 3_600
DIA = 86_400
SEMANA = 604_800
LUNES_0 = 345_600                    # el epoch (jueves) + 4 días = lunes 00:00 UTC
REF_CASILLERO = 3.0                  # P.perfil usa 0,05 % de la referencia: referencia = 3 x precio => casillero 0,15 % (el del indicador)
HORA_MIN_HOY = 5                     # el perfil de hoy se usa desde la vela de la hora 5 UTC (6 horas = 72 velas de 5m)
HORAS_MIN_SEMANA = 24                # el de la semana, desde el martes 00:00 UTC
Z_MIN, Z_MAX = 0.3, 3.0
VENTANA = 24
N_PLACEBO = 20                       # 2 mitades de 10 (la mitad A y la B sirven de control placebo contra placebo)
B_BOOT = 10_000
SEMILLA = 20261202
N_MIN = 300
ALFA = 0.05 / 22
DELTA_MIN = 0.03
CORTE_MITADES = float(np.datetime64("2023-04-01T00:00:00").astype("datetime64[s]").astype(np.int64))      # fecha del preregistro


# ---------------------------------------------------------------------------------------------------------------------- niveles

def _va(a5: np.ndarray, ini: int, fin: int, ref: float) -> Optional[Dict[str, float]]:
    return P.perfil(a5[ini:fin, 2], a5[ini:fin, 3], a5[ini:fin, 5], REF_CASILLERO * ref)


def calcular_niveles(a5: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, Dict[str, np.ndarray]]:
    """Por cada vela de 1h cerrada: t (apertura), h, l, c y los 11 niveles que existían en ese cierre (nan = no disponible).
    Sólo usa velas de 5 min con t < cierre de la vela de 1h. Entrada: matriz (t, o, h, l, c, v) de 5m."""
    t5 = a5[:, 0]
    t1, _o1, h1, l1, c1 = P.velas_1h(a5)
    n = len(t1)
    niv = {k: np.full(n, np.nan) for k in NIVELES}
    s_idx = np.searchsorted(t5, t1)                                  # índice 5m de la apertura de cada vela de 1h
    cache_dia: Dict[int, Optional[Tuple[float, float, Dict[str, float]]]] = {}
    for i in range(n):
        T = float(t1[i])
        fin = int(s_idx[i]) + 12                                     # fin exclusivo: sólo velas de 5m cerradas al cierre de esta vela de 1h
        dia0 = T - (T % DIA)
        hod = int((T % DIA) // HORA)
        ds = int(np.searchsorted(t5, dia0))
        k = int(dia0)
        if k not in cache_dia:
            pds = int(np.searchsorted(t5, dia0 - DIA))
            if ds - pds == 288 and pds >= 0 and ds < len(t5) + 1:
                va = _va(a5, pds, ds, float(a5[ds - 1, 4]))
                cache_dia[k] = (float(a5[pds:ds, 2].max()), float(a5[pds:ds, 3].min()), va) if va else None
            else:
                cache_dia[k] = None
        prev = cache_dia[k]
        if prev is not None:
            niv["PDH"][i], niv["PDL"][i] = prev[0], prev[1]
            niv["POCa"][i], niv["VAHa"][i], niv["VALa"][i] = prev[2]["vpoc"], prev[2]["vah"], prev[2]["val"]
        if hod >= HORA_MIN_HOY and fin - ds == 12 * (hod + 1):
            va = _va(a5, ds, fin, float(c1[i]))
            if va:
                niv["POC"][i], niv["VAH"][i], niv["VAL"][i] = va["vpoc"], va["vah"], va["val"]
        sem0 = float(np.floor((T - LUNES_0) / SEMANA)) * SEMANA + LUNES_0
        horas = int((T - sem0) // HORA)
        if horas >= HORAS_MIN_SEMANA:
            ws = int(np.searchsorted(t5, sem0))
            if fin - ws == 12 * (horas + 1):
                va = _va(a5, ws, fin, float(c1[i]))
                if va:
                    niv["POCW"][i], niv["VAHW"][i], niv["VALW"][i] = va["vpoc"], va["vah"], va["val"]
    return t1, h1, l1, c1, niv


def atr_1h(h: np.ndarray, l: np.ndarray, c: np.ndarray, n: int = 24) -> np.ndarray:
    """Media del rango verdadero de las últimas n velas, incluida la actual (nan antes de tener n)."""
    pc = np.concatenate(([c[0]], c[:-1]))
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    out = np.full(len(h), np.nan)
    cs = np.cumsum(tr)
    out[n - 1:] = (cs[n - 1:] - np.concatenate(([0.0], cs[:-n]))) / n
    return out


# ---------------------------------------------------------------------------------------------------------------------- resultado

def resultado(h1: np.ndarray, l1: np.ndarray, i: np.ndarray, precio: np.ndarray, atr: np.ndarray, cierre: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Toque, respeta y rompe para eventos (vela de decisión i, precio del nivel, ATR, cierre). Ver el preregistro de la Fase 27.
    Exige i + 2*VENTANA < len(h1). Devuelve tres arrays booleanos (respeta y rompe sólo valen donde toca)."""
    w = 2 * VENTANA
    J = i[:, None] + 1 + np.arange(w)[None, :]
    wh, wl = h1[J], l1[J]
    s = np.where(precio > cierre, 1.0, -1.0)[:, None]
    hx = np.where(s > 0, wh, -wl)                                    # todo se mira como "nivel arriba del precio"
    lx = np.where(s > 0, wl, -wh)
    px = (s[:, 0] * precio)[:, None]
    a = atr[:, None]
    tm = hx[:, :VENTANA] >= px
    toca = tm.any(1)
    j = np.argmax(tm, 1)[:, None]
    pos = np.arange(w)[None, :]
    en_ventana = (pos >= j) & (pos <= j + VENTANA)
    brk = (hx >= px + a) & en_ventana
    rev = (lx <= px - a) & (pos >= j + 1) & (pos <= j + VENTANA)
    big = 10_000
    fb = np.where(brk.any(1), np.argmax(brk, 1), big)
    fr = np.where(rev.any(1), np.argmax(rev, 1), big)
    return toca, toca & (fr < fb), toca & (fb < fr)


# ---------------------------------------------------------------------------------------------------------------------- eventos y placebos

def trimestre(t: np.ndarray) -> np.ndarray:
    d = t.astype("datetime64[s]")
    return (d.astype("datetime64[Y]").astype(int) + 1970) * 4 + (d.astype("datetime64[M]").astype(int) % 12) // 3


def evaluar_nivel(h1, l1, c1, t1, atr, precio_nivel: np.ndarray, rng: np.random.Generator) -> Optional[Dict[str, np.ndarray]]:
    """Eventos reales (candidatos del nivel) + sus placebos. Devuelve arrays por evento."""
    n = len(h1)
    z = (precio_nivel - c1) / atr
    ok = np.isfinite(z) & (np.abs(z) >= Z_MIN) & (np.abs(z) <= Z_MAX)
    ok[: 24] = False
    ok[n - 2 * VENTANA - 1:] = False
    idx = np.flatnonzero(ok)
    if len(idx) == 0:
        return None
    zi = z[idx]
    q = trimestre(t1[idx])
    toca, resp, rom = resultado(h1, l1, idx, precio_nivel[idx], atr[idx], c1[idx])
    pt = np.zeros((len(idx), 2)); pr = np.zeros((len(idx), 2)); pb = np.zeros((len(idx), 2))
    pool: Dict[int, np.ndarray] = {int(k): zi[q == k] for k in np.unique(q)}
    mitad = N_PLACEBO // 2
    for m in range(N_PLACEBO):
        zp = np.empty(len(idx))
        for k, pz in pool.items():
            msk = q == k
            zp[msk] = pz[rng.integers(0, len(pz), msk.sum())]
        precio = c1[idx] + zp * atr[idx]
        for a0 in range(0, len(idx), 200_000):
            sl = slice(a0, a0 + 200_000)
            tt, rr, bb = resultado(h1, l1, idx[sl], precio[sl], atr[idx][sl], c1[idx][sl])
            g = 0 if m < mitad else 1
            pt[sl, g] += tt; pr[sl, g] += rr; pb[sl, g] += bb
    return {"i": idx, "t": t1[idx], "z": zi, "toca": toca, "resp": resp, "rom": rom, "pt": pt, "pr": pr, "pb": pb}


# ---------------------------------------------------------------------------------------------------------------------- estadística

def tasas(ev: Dict[str, np.ndarray], msk: np.ndarray, placebo: Tuple[int, ...] = (0, 1)) -> Dict[str, float]:
    """Tasas reales y de placebo sobre los eventos de `msk`. `placebo` elige las mitades de placebos que se usan."""
    n = int(msk.sum())
    if n == 0:
        return {"n": 0, "toque": np.nan, "toque_p": np.nan, "resp": np.nan, "resp_p": np.nan, "n_res": 0}
    mitad_n = N_PLACEBO // 2
    pt = ev["pt"][msk][:, list(placebo)].sum()
    pr = ev["pr"][msk][:, list(placebo)].sum()
    pb = ev["pb"][msk][:, list(placebo)].sum()
    r, b = int(ev["resp"][msk].sum()), int(ev["rom"][msk].sum())
    return {"n": n, "toque": float(ev["toca"][msk].mean()), "toque_p": float(pt / (n * mitad_n * len(placebo))),
            "resp": (r / (r + b)) if r + b else np.nan, "resp_p": float(pr / (pr + pb)) if pr + pb else np.nan, "n_res": r + b}


def bootstrap_delta(cluster: np.ndarray, ev: Dict[str, np.ndarray], rng: np.random.Generator, B: int = B_BOOT) -> Dict[str, float]:
    """Δ de toque y de respeto, con bootstrap por cluster (símbolo, día): p unilateral de Δ > 0 y el IC 95 %."""
    cl = np.unique(cluster, return_inverse=True)[1]
    c = cl.max() + 1
    cols = [np.ones(len(cl)), ev["toca"], ev["resp"], ev["rom"], ev["pt"].sum(1), ev["pr"].sum(1), ev["pb"].sum(1)]
    S = np.stack([np.bincount(cl, weights=x.astype(float), minlength=c) for x in cols], 1)          # (clusters, 7)
    dt, dr = [], []
    for a0 in range(0, B, 500):
        k = min(500, B - a0)
        idx = rng.integers(0, c, (k, c))
        s = S[idx].sum(1)                                                                            # (k, 7)
        dt.append(s[:, 1] / s[:, 0] - s[:, 4] / (s[:, 0] * N_PLACEBO))
        with np.errstate(invalid="ignore", divide="ignore"):
            dr.append(s[:, 2] / (s[:, 2] + s[:, 3]) - s[:, 5] / (s[:, 5] + s[:, 6]))
    out = {}
    for nombre, v in (("toque", np.concatenate(dt)), ("resp", np.concatenate(dr))):
        v = v[np.isfinite(v)]
        out[f"p_{nombre}"] = float((np.sum(v <= 0) + 1) / (len(v) + 1))
        out[f"ic_{nombre}"] = [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))]
    return out


def veredicto(delta: float, p: float, d_btc: float, d_eth: float, d_h1: float, d_h2: float, n: int) -> str:
    if n < N_MIN:
        return "sin potencia"
    if p < ALFA and delta >= DELTA_MIN and d_btc > 0 and d_eth > 0 and d_h1 > 0 and d_h2 > 0:
        return "SIRVE"
    if p > 1 - ALFA and delta <= -DELTA_MIN:
        return "EVITA"
    return "no"


# ---------------------------------------------------------------------------------------------------------------------- corrida

def cargar(symbol: str) -> np.ndarray:
    return np.load(Path(__file__).parent / "investigacion" / "cache" / f"{symbol}_5m_full.npy")


def correr(datos: Dict[str, np.ndarray], semilla: int = SEMILLA, b: int = B_BOOT) -> Dict:
    rng = np.random.default_rng(semilla)
    por_nivel: Dict[str, Dict] = {k: {"ev": [], "cl": [], "sym": []} for k in NIVELES}
    for sym, a5 in datos.items():
        t1, h1, l1, c1, niv = calcular_niveles(a5)
        atr = atr_1h(h1, l1, c1)
        print(f"{sym}: {len(t1)} velas de 1h, niveles calculados", flush=True)
        for k in NIVELES:
            ev = evaluar_nivel(h1, l1, c1, t1, atr, niv[k], rng)
            if ev is None:
                continue
            por_nivel[k]["ev"].append(ev)
            por_nivel[k]["cl"].append((np.floor(ev["t"] / DIA).astype(np.int64)) * 10 + SIMBOLOS.index(sym))
            por_nivel[k]["sym"].append(np.full(len(ev["i"]), SIMBOLOS.index(sym)))
    res = {}
    for k in NIVELES:
        d = por_nivel[k]
        if not d["ev"]:
            res[k] = {"n": 0, "veredicto": "sin potencia"}
            continue
        ev = {x: np.concatenate([e[x] for e in d["ev"]]) for x in d["ev"][0]}
        cl, sym = np.concatenate(d["cl"]), np.concatenate(d["sym"])
        todos = np.ones(len(cl), bool)
        cerca = np.abs(ev["z"]) <= 1.0
        sub = {"todos": todos, "BTC": sym == 0, "ETH": sym == 1, "h1": ev["t"] < CORTE_MITADES, "h2": ev["t"] >= CORTE_MITADES}
        tr = {nm: tasas(ev, m) for nm, m in sub.items()}
        ctrl = {"toque": tasas(ev, todos, (0,))["toque_p"] - tasas(ev, todos, (1,))["toque_p"],
                "resp": tasas(ev, todos, (0,))["resp_p"] - tasas(ev, todos, (1,))["resp_p"]}
        boot = bootstrap_delta(cl, ev, rng, b)
        deltas = {nm: {"toque": t["toque"] - t["toque_p"], "resp": t["resp"] - t["resp_p"]} for nm, t in tr.items()}
        item = {"n": tr["todos"]["n"], "n_res": tr["todos"]["n_res"], "tasas": tr, "delta": deltas, "boot": boot, "control_placebo": ctrl,
                "toque_cruda_hasta_1atr": float(ev["toca"][cerca].mean()) if cerca.any() else None, "n_hasta_1atr": int(cerca.sum())}
        for med in ("toque", "resp"):
            item[f"veredicto_{med}"] = veredicto(deltas["todos"][med], boot[f"p_{med}"], deltas["BTC"][med], deltas["ETH"][med],
                                                  deltas["h1"][med], deltas["h2"][med], tr["todos"]["n"] if med == "toque" else tr["todos"]["n_res"])
        res[k] = item
    return res


def imprimir(res: Dict) -> None:
    print("\nnivel   eventos  toque real/placebo   Δtoque    p       veredicto   | respeto real/placebo   Δresp     p       veredicto   | toque ≤1ATR")
    for k in NIVELES:
        r = res[k]
        if not r.get("tasas"):
            print(f"{k:6}  sin eventos")
            continue
        t = r["tasas"]["todos"]
        d = r["delta"]["todos"]
        print(f"{k:6} {r['n']:8d}   {t['toque']*100:5.1f}% / {t['toque_p']*100:5.1f}%   {d['toque']*100:+6.2f}pp  {r['boot']['p_toque']:.4f}  {r['veredicto_toque']:11}"
              f"| {t['resp']*100:5.1f}% / {t['resp_p']*100:5.1f}%   {d['resp']*100:+6.2f}pp  {r['boot']['p_resp']:.4f}  {r['veredicto_resp']:11}| "
              f"{(r['toque_cruda_hasta_1atr'] or 0)*100:5.1f}% (n={r['n_hasta_1atr']})")


def main() -> int:
    datos = {s: cargar(s) for s in SIMBOLOS}
    res = correr(datos)
    imprimir(res)
    (Path(__file__).parent / "investigacion" / "fase27_niveles_resultado.json").write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
