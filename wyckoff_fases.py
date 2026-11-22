#!/usr/bin/env python3
"""
wyckoff_fases.py — Fase 22: máquina de fases de Wyckoff (SC → AR → ST → Spring → SOS → LPS) con volumen y delta,
tal cual el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 22). La distribución es el espejo exacto.

Todo con velas cerradas: un pivote se conoce 3 velas después y el evento se fecha en la vela que lo confirma.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import numpy as np

import wyckoff_smc as W

N_PIV = 3
VENTANA_VR = 40
PASOS = ("SC", "AR", "ST", "SPRING", "SOS", "LPS")


def volumen_relativo(v: np.ndarray) -> np.ndarray:
    """vr[i] = v[i] / media(v[i-40..i-1]); NaN al principio."""
    v = np.asarray(v, float)
    cs = np.concatenate([[0.0], np.cumsum(v)])
    out = np.full(len(v), np.nan)
    i = np.arange(VENTANA_VR, len(v))
    media = (cs[i] - cs[i - VENTANA_VR]) / VENTANA_VR
    out[VENTANA_VR:] = np.where(media > 0, v[VENTANA_VR:] / np.where(media > 0, media, 1), np.nan)
    return out


def delta_relativo(v: np.ndarray, taker: np.ndarray) -> np.ndarray:
    v = np.asarray(v, float)
    return np.where(v > 0, (2 * np.asarray(taker, float) - v) / np.where(v > 0, v, 1), 0.0)


def _pivote_alto(h: np.ndarray, j: int) -> bool:
    return j - N_PIV >= 0 and j + N_PIV < len(h) and h[j] >= h[j - N_PIV:j + N_PIV + 1].max()


def _pivote_bajo(l: np.ndarray, j: int) -> bool:
    return j - N_PIV >= 0 and j + N_PIV < len(l) and l[j] <= l[j - N_PIV:j + N_PIV + 1].min()


def acumulaciones(o, h, l, c, v, dr, usar_volumen: bool = True) -> Tuple[List[Dict], Dict[str, int]]:
    """Recorre la serie con UNA estructura activa. Devuelve los eventos LPS y el embudo (cuántas llegaron a cada paso)."""
    o, h, l, c, v, dr = (np.asarray(x, float) for x in (o, h, l, c, v, dr))
    a = W.atr(h, l, c)
    vr = volumen_relativo(v)
    n = len(c)
    embudo = {p: 0 for p in PASOS}
    eventos: List[Dict] = []
    est: Optional[Dict] = None

    def vol_ok(cond: bool) -> bool:
        return cond if usar_volumen else True

    for i in range(VENTANA_VR, n):
        if est is None:
            if (np.isfinite(a[i - 1]) and c[i] < o[i] and l[i] <= l[i - 39:i + 1].min() and c[i] < c[i - 40]
                    and h[i] - l[i] >= 1.5 * a[i - 1] and vol_ok(vr[i] >= 2.0)):
                est = {"paso": "AR", "sc": i, "lsc": l[i], "atr": a[i - 1]}
                embudo["SC"] += 1
            continue
        paso, sc, lsc, A = est["paso"], est["sc"], est["lsc"], est["atr"]
        j = i - N_PIV                                                    # pivote que se confirma en esta vela
        if paso == "AR":
            if c[i] < lsc - 0.5 * A:
                est = None
            elif sc < j <= sc + 20 and _pivote_alto(h[:i + 1], j) and h[j] - lsc >= 2 * A:
                est.update(paso="ST", ar=j, R=h[j], H=h[j] - lsc)
                embudo["AR"] += 1
            elif j >= sc + 20:
                est = None
        elif paso == "ST":
            if c[i] > est["R"] or c[i] < lsc - A:
                est = None
            elif (est["ar"] < j <= est["ar"] + 40 and _pivote_bajo(l[:i + 1], j)
                  and lsc - 0.5 * A <= l[j] <= lsc + est["H"] / 3 and vol_ok(v[j] <= 0.7 * v[sc])):
                est.update(paso="SPRING", st=j, S=min(lsc, l[j]))
                embudo["ST"] += 1
            elif j >= est["ar"] + 40:
                est = None
        elif paso == "SPRING":
            S = est["S"]
            if c[i] > est["R"] or c[i] < S - A or i - sc > 120:
                est = None
            elif (i >= sc + 10 and l[i] <= S - 0.1 * a[i - 1] and c[i] > S and vol_ok(vr[i] <= 1.0)):
                est.update(paso="SOS", spring=i)
                embudo["SPRING"] += 1
        elif paso == "SOS":
            sp = est["spring"]
            if c[i] < l[sp] or i > sp + 30:
                est = None
            elif c[i] > est["R"]:
                if vol_ok(vr[i] >= 1.5) and h[i] - l[i] >= a[i - 1]:
                    est.update(paso="LPS", sos=i)
                    embudo["SOS"] += 1
                else:
                    est = None
        elif paso == "LPS":
            sos = est["sos"]
            if sos < j <= sos + 20 and _pivote_bajo(l[:i + 1], j):
                if l[j] >= est["S"] + est["H"] / 2 and vol_ok(np.nanmean(vr[sos + 1:j + 1]) <= 1.0):
                    embudo["LPS"] += 1
                    retro = float(np.sum(dr[sos + 1:j + 1] * v[sos + 1:j + 1]))
                    delta_ok = bool(dr[sos] > 0 and retro > -(dr[sos] * v[sos]))
                    eventos.append({"i": i, "sc": sc, "ar": est["ar"], "st": est["st"], "spring": est["spring"], "sos": sos,
                                    "lps": j, "delta_ok": delta_ok})
                est = None
            elif j >= sos + 20:
                est = None
    return eventos, embudo


def estructuras(o, h, l, c, v, taker, usar_volumen: bool = True) -> Tuple[List[Dict], Dict]:
    """Acumulación (LPS) y distribución (LPSY, espejo: precios invertidos, delta con signo cambiado)."""
    o, h, l, c = (np.asarray(x, float) for x in (o, h, l, c))
    dr = delta_relativo(v, taker)
    acu, emb_a = acumulaciones(o, h, l, c, v, dr, usar_volumen)
    dis, emb_d = acumulaciones(-o, -l, -h, -c, v, -dr, usar_volumen)
    evs = [{**e, "tipo": "LPS"} for e in acu] + [{**e, "tipo": "LPSY"} for e in dis]
    return sorted(evs, key=lambda e: e["i"]), {"acumulacion": emb_a, "distribucion": emb_d}
