#!/usr/bin/env python3
"""
wyckoff_cascada.py — Fase 23: cascada de temporalidades de Wyckoff en BTC (semanal → diaria → 1h → 15m → 1m), tal cual el
preregistro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 23).

Entrada: velas de 1 minuto (t[s], o, h, l, c, v, taker_buy), ordenadas. Los cortos se obtienen corriendo lo mismo sobre el
espejo (`espejo`): precios invertidos y taker = v − taker (delta con signo cambiado). Todo con velas CERRADAS.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import numpy as np

import wyckoff_fases as F
import wyckoff_smc as W

MIN, M15, HORA, DIA = 60, 900, 3600, 86400
SEMANA, LUNES = 7 * DIA, 4 * DIA            # 1970-01-05 fue lunes
COSTO = 0.00075
PISO_STOP = 0.00375
SALIDA_SEG = 48 * HORA
CFG_BASE = {"contexto": True, "volumen": True, "entrada_1m": True, "objetivo": "altura"}


def espejo(a1: np.ndarray) -> np.ndarray:
    b = a1.copy()
    b[:, 1], b[:, 2], b[:, 3], b[:, 4] = -a1[:, 1], -a1[:, 3], -a1[:, 2], -a1[:, 4]
    b[:, 6] = a1[:, 5] - a1[:, 6]
    return b


def agregar(a1: np.ndarray, seg: int, offset: int = 0) -> Dict[str, np.ndarray]:
    """Velas de `seg` segundos desde 1m; sólo cubos completos. t = apertura del cubo."""
    b = ((a1[:, 0] - offset) // seg).astype(np.int64)
    u, idx, cnt = np.unique(b, return_index=True, return_counts=True)
    fin = np.append(idx[1:], len(a1))
    s = {"t": u * seg + offset, "o": a1[idx, 1], "h": np.maximum.reduceat(a1[:, 2], idx),
         "l": np.minimum.reduceat(a1[:, 3], idx), "c": a1[fin - 1, 4],
         "v": np.add.reduceat(a1[:, 5], idx), "tk": np.add.reduceat(a1[:, 6], idx)}
    ok = cnt == seg // MIN
    return {k: x[ok] for k, x in s.items()}


def contexto(h: np.ndarray, l: np.ndarray, c: np.ndarray, n: int = 2) -> Tuple[np.ndarray, np.ndarray]:
    """Tras cerrar la vela k: estado (+1 alcista, −1 bajista, 0 rango) por los dos últimos pivotes confirmados, y si k fue un spring."""
    K = len(c)
    est = np.zeros(K, int)
    spr = np.zeros(K, bool)
    ph: List[float] = []
    pl: List[float] = []
    for k in range(K):
        j = k - n
        if j >= n:
            if h[j] >= h[j - n:j + n + 1].max():
                ph.append(h[j])
            if l[j] <= l[j - n:j + n + 1].min():
                pl.append(l[j])
        if pl and l[k] < pl[-1] and c[k] > pl[-1]:
            spr[k] = True
        if len(ph) >= 2 and len(pl) >= 2:
            if ph[-1] > ph[-2] and pl[-1] > pl[-2]:
                est[k] = 1
            elif ph[-1] < ph[-2] and pl[-1] < pl[-2]:
                est[k] = -1
    return est, spr


def permitido(sd: Dict, sw: Dict, tiempos: np.ndarray) -> np.ndarray:
    """¿Se permiten largos en cada instante (con velas diarias y semanales ya cerradas)?"""
    ed, sp = contexto(sd["h"], sd["l"], sd["c"])
    ew, _ = contexto(sw["h"], sw["l"], sw["c"])
    sp10 = np.convolve(sp.astype(float), np.ones(10))[:len(sp)] > 0          # spring en las últimas 10 velas diarias
    kd = np.searchsorted(sd["t"] + DIA, tiempos, side="right") - 1
    kw = np.searchsorted(sw["t"] + SEMANA, tiempos, side="right") - 1
    ok = (kd >= 0) & (kw >= 0)
    kd, kw = np.maximum(kd, 0), np.maximum(kw, 0)
    diario = (ed[kd] == 1) | ((ed[kd] == 0) & sp10[kd])
    return ok & (ew[kw] != -1) & diario


def simular(a1: np.ndarray, i0: int, entrada: float, stop: float, objetivo: float) -> Tuple[float, float, str]:
    """Desde la vela de 1m i0 (la primera posterior a la entrada): stop u objetivo; si tocan los dos en la misma vela, stop. Si no, cierre a 48 h."""
    fin = min(len(a1), i0 + SALIDA_SEG // MIN)
    if i0 >= fin:
        return entrada, float(a1[-1, 0]), "sin_datos"
    lo, hi = a1[i0:fin, 3], a1[i0:fin, 2]
    s = np.flatnonzero(lo <= stop)
    o = np.flatnonzero(hi >= objetivo)
    ks = s[0] if len(s) else None
    ko = o[0] if len(o) else None
    if ks is not None and (ko is None or ks <= ko):
        return stop, float(a1[i0 + ks, 0] + MIN), "stop"
    if ko is not None:
        return objetivo, float(a1[i0 + ko, 0] + MIN), "objetivo"
    return float(a1[fin - 1, 4]), float(a1[fin - 1, 0] + MIN), "tiempo"


def r_de(entrada: float, stop: float, salida: float) -> Tuple[float, float]:
    """(R bruto, costo en R)."""
    riesgo = entrada - stop
    return (salida - entrada) / riesgo, COSTO * abs(entrada) / riesgo


def operaciones(a1: np.ndarray, cfg: Optional[Dict] = None) -> Tuple[List[Dict], Dict[str, int]]:
    """Largos de la cascada sobre `a1` (para cortos, pasar `espejo(a1)`). Una operación a la vez."""
    cfg = {**CFG_BASE, **(cfg or {})}
    s15, s1h = agregar(a1, M15), agregar(a1, HORA)
    sd, sw = agregar(a1, DIA), agregar(a1, SEMANA, LUNES)
    t1 = a1[:, 0]
    h1, l1, c1, v1 = s1h["h"], s1h["l"], s1h["c"], s1h["v"]
    vr1, atr1, dr1 = F.volumen_relativo(v1), W.atr(h1, l1, c1), F.delta_relativo(v1, s1h["tk"])
    vr15, dr15 = F.volumen_relativo(s15["v"]), F.delta_relativo(s15["v"], s15["tk"])
    cierre1h = s1h["t"] + HORA
    perm = permitido(sd, sw, cierre1h) if cfg["contexto"] else np.ones(len(c1), bool)
    emb = {"SOS": 0, "LPS_pivote": 0, "LPS": 0, "gatillo": 0, "opera": 0}
    ops: List[Dict] = []
    libre = -np.inf
    n15 = len(s15["t"])
    for i in range(48, len(c1)):
        T = cierre1h[i]
        if T < libre or not np.isfinite(atr1[i - 1]):
            continue
        techo = h1[i - 48:i].max()
        if not (c1[i] > techo and h1[i] - l1[i] >= atr1[i - 1] and perm[i]):
            continue
        if cfg["volumen"] and not vr1[i] >= 1.5:
            continue
        piso = l1[i - 48:i].min()
        H = techo - piso
        emb["SOS"] += 1
        f0 = int(np.searchsorted(s15["t"], T))
        j = None
        for jj in range(f0, min(f0 + 48, n15 - 3)):
            if jj >= 3 and s15["l"][jj] <= s15["l"][jj - 3:jj + 4].min():
                j = jj
                break
        if j is None:
            libre = T + 48 * M15
            continue
        emb["LPS_pivote"] += 1
        conf_cierre = float(s15["t"][j + 3] + M15)
        libre = conf_cierre
        lps_lo, lps_hi = float(s15["l"][j]), float(s15["h"][j])
        ok = lps_lo >= techo - H / 2
        if cfg["volumen"]:
            retro = slice(f0, j + 1)
            ok = ok and np.nanmean(vr15[retro]) <= 1.0 and float(np.sum(dr15[retro] * s15["v"][retro])) > -(dr1[i] * v1[i])
        if not ok:
            continue
        emb["LPS"] += 1
        if cfg["entrada_1m"]:
            m0 = int(np.searchsorted(t1, conf_cierre))
            m1 = min(len(a1), m0 + 240)
            cc = a1[m0:m1, 4]
            arriba, abajo = np.flatnonzero(cc > lps_hi), np.flatnonzero(cc < lps_lo)
            if not len(arriba) or (len(abajo) and abajo[0] < arriba[0]):
                libre = float(t1[m1 - 1] + MIN) if m1 > m0 else conf_cierre
                continue
            k = m0 + int(arriba[0])
            entrada, t_ent = float(a1[k, 4]), float(t1[k] + MIN)
        else:
            entrada, t_ent = float(s15["c"][j + 3]), conf_cierre
        emb["gatillo"] += 1
        stop, con_piso = lps_lo, False
        if entrada - stop < PISO_STOP * abs(entrada):
            stop, con_piso = entrada - PISO_STOP * abs(entrada), True
        riesgo = entrada - stop
        objetivo = techo + H if cfg["objetivo"] == "altura" else entrada + 2 * riesgo
        if objetivo - entrada < riesgo:
            libre = t_ent
            continue
        i0 = int(np.searchsorted(t1, t_ent))
        salida, t_sal, motivo = simular(a1, i0, entrada, stop, objetivo)
        rb, costo = r_de(entrada, stop, salida)
        emb["opera"] += 1
        ops.append({"t_sos": float(T), "t_ent": t_ent, "t_sal": t_sal, "entrada": entrada, "stop": stop, "objetivo": objetivo,
                    "salida": salida, "motivo": motivo, "r_bruto": rb, "costo": costo, "r_neto": rb - costo,
                    "stop_pct": riesgo / abs(entrada), "obj_pct": (objetivo - entrada) / abs(entrada), "con_piso": con_piso})
        libre = t_sal
    return ops, emb


def placebo(a1: np.ndarray, op: Dict, n: int, rng: np.random.Generator) -> np.ndarray:
    """R neto de `n` entradas en minutos al azar del mismo día UTC, mismo stop y objetivo en %, misma salida."""
    dia = op["t_ent"] // DIA * DIA
    a, b = np.searchsorted(a1[:, 0], dia), np.searchsorted(a1[:, 0], dia + DIA)
    out = []
    for k in rng.integers(a, b, size=n):
        e = float(a1[k, 4])
        st, ob = e - op["stop_pct"] * abs(e), e + op["obj_pct"] * abs(e)
        sal, _, _ = simular(a1, k + 1, e, st, ob)
        rb, c = r_de(e, st, sal)
        out.append(rb - c)
    return np.array(out)
