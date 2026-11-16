"""
smc_modelo2022.py — Fase 18: el gatillo "Modelo 2022 + pool", con la regla de siete pasos del preregistro (docs/INVESTIGACION_ESTRATEGIAS.md).

Todo se decide con velas CERRADAS: una vela de timeframe mayor sólo es visible desde su cierre. Las lecturas que el texto del preregistro deja abiertas se fijan acá, ANTES de correr el estudio:
 - ATR(15m) = ATR(14) incluida la vela del CHoCH (se conoce al cierre); ATR(1H) = el de la última vela de 1H cerrada.
 - Una orden límite se llena cuando el precio la toca. Se cancela si ANTES de la vela de llenado el precio toca el objetivo. En la propia vela de llenado sólo puede resolver el stop (no se sabe el orden dentro de la vela: no se acredita un objetivo en esa vela).
 - Después del llenado, si una misma vela toca stop y objetivo, gana el stop.
 - Los pools que se usan como objetivo salen de los mismos pivotes de 1H (los vivos al cerrar la vela de confirmación).
 - "Una operación a la vez" por símbolo: mientras una orden está pendiente o la posición abierta, se ignoran las señales; una posición abierta al final de los datos queda abierta para siempre.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from wyckoff_smc import atr

N_PIVOTE = 3
ATR_PERIODO = 14
VIGENCIA_POOL = 300          # velas de 1H
ZONA_POOL_ATR = 0.5
IMBALANCE_MIN_ATR = 0.1
VENTANA_CONFIRMACION = 12    # velas de 5m
VIGENCIA_ORDEN = 48          # velas de 5m
BUFFER_STOP_ATR = 0.1
RR_MIN = 3.0
COSTO = 0.0015               # ida y vuelta


# --- agregación ------------------------------------------------------------

def agregar(a5: np.ndarray, minutos: int) -> Dict[str, np.ndarray]:
    """Arma velas de `minutos` desde las de 5m [t(s), o, h, l, c, v], alineadas a UTC. Sólo grupos completos."""
    per = minutos * 60
    t = a5[:, 0]
    g = np.floor_divide(t, per).astype(np.int64)
    cambios = np.flatnonzero(np.diff(g)) + 1
    ini = np.concatenate([[0], cambios])
    fin = np.concatenate([cambios, [len(g)]])
    esperado = minutos // 5
    ok = (fin - ini) == esperado
    ini = ini[ok]
    idx = ini[:, None] + np.arange(esperado)[None, :]
    return {
        "t": t[ini], "tc": t[ini] + per,
        "o": a5[ini, 1], "h": a5[idx, 2].max(1), "l": a5[idx, 3].min(1), "c": a5[idx[:, -1], 4], "v": a5[idx, 5].sum(1),
    }


# --- estructura ------------------------------------------------------------

def _pivotes(x: np.ndarray, n: int, alto: bool) -> np.ndarray:
    flag = np.zeros(len(x), dtype=bool)
    if len(x) < 2 * n + 1:
        return flag
    w = sliding_window_view(x, 2 * n + 1)
    centro = w[:, n]
    ext = w.max(1) if alto else w.min(1)
    unico = (w == centro[:, None]).sum(1) == 1
    flag[n:len(x) - n] = (centro == ext) & unico
    return flag


def estructura(h: np.ndarray, l: np.ndarray, c: np.ndarray, n: int = N_PIVOTE) -> List[Dict]:
    """
    BOS / CHoCH por cierre más allá del último pivote conocido (igual que wyckoff_smc.eventos_estructura) y, además, el índice
    del pivote que se rompió ("piv"): sirve para ubicar el extremo que originó el CHoCH.
    """
    ph, pl = _pivotes(h, n, True), _pivotes(l, n, False)
    sh = sl = None
    ish = isl = None
    tendencia: Optional[str] = None
    out: List[Dict] = []
    for t in range(len(c)):
        p = t - n
        if p >= n:
            if ph[p]:
                sh, ish = float(h[p]), p
            if pl[p]:
                sl, isl = float(l[p]), p
        if sh is not None and c[t] > sh:
            if tendencia is not None:
                out.append({"i": t, "tipo": "BOS_UP" if tendencia == "up" else "CHOCH_UP", "piv": ish})
            tendencia, sh = "up", None
        elif sl is not None and c[t] < sl:
            if tendencia is not None:
                out.append({"i": t, "tipo": "BOS_DOWN" if tendencia == "down" else "CHOCH_DOWN", "piv": isl})
            tendencia, sl = "down", None
    return out


# --- pools de 1H -----------------------------------------------------------

def pools_1h(b1: Dict[str, np.ndarray], alto: bool, n: int = N_PIVOTE) -> Dict[str, np.ndarray]:
    """
    Pivotes de 1H (altos si `alto`) con su momento de confirmación y de barrido. Un pivote se confirma al cerrar la vela p+n y se
    barre cuando una vela de 1H posterior lo perfora; sólo importa mientras tiene <= VIGENCIA_POOL velas.
    """
    x = b1["h"] if alto else b1["l"]
    flag = _pivotes(x, n, alto)
    p = np.flatnonzero(flag)
    p = p[p + n < len(x)]
    nivel = x[p]
    conf = b1["tc"][p + n]
    barrido = np.full(len(p), np.inf)
    for k, (pi, lv) in enumerate(zip(p, nivel)):
        seg = x[pi + n + 1:pi + VIGENCIA_POOL + 1]
        hit = (seg > lv) if alto else (seg < lv)
        if hit.any():
            barrido[k] = b1["tc"][pi + n + 1 + int(np.argmax(hit))]
    return {"p": p, "nivel": nivel, "conf": conf, "barrido": barrido}


def pools_vivos(P: Dict[str, np.ndarray], ib: int, tc: float) -> np.ndarray:
    """Niveles de los pools vigentes al cierre `tc`; `ib` = índice de la última vela de 1H cerrada."""
    lo = np.searchsorted(P["p"], ib - VIGENCIA_POOL, "left")
    hi = np.searchsorted(P["p"], ib + 1, "left")
    m = (P["conf"][lo:hi] <= tc) & (P["barrido"][lo:hi] > tc)
    return P["nivel"][lo:hi][m]


# --- simulación de la orden ------------------------------------------------

def simular(h5: np.ndarray, l5: np.ndarray, u: int, d: int, entrada: float, stop: float, objetivo: float,
            bloque: int = 4096) -> Tuple[str, Optional[int], Optional[int]]:
    """
    Orden límite colocada al cierre de la vela `u` (rige desde u+1). Devuelve (resultado, vela de llenado, vela de salida) con
    resultado en win / loss / nofill / cancel / abierta / nodata.
    """
    n = len(h5)
    a, b = u + 1, min(n, u + 1 + VIGENCIA_ORDEN)
    if a >= n:
        return "nodata", None, None
    lleno = (l5[a:b] <= entrada) if d > 0 else (h5[a:b] >= entrada)
    toca_obj = (h5[a:b] >= objetivo) if d > 0 else (l5[a:b] <= objetivo)
    kf = int(np.argmax(lleno)) if lleno.any() else None
    kc = int(np.argmax(toca_obj)) if toca_obj.any() else None
    if kf is None:
        if kc is not None:
            return "cancel", None, None
        return ("nofill", None, None) if (b - a) >= VIGENCIA_ORDEN else ("nodata", None, None)
    if kc is not None and kc < kf:
        return "cancel", None, None
    f = a + kf
    if (d > 0 and l5[f] <= stop) or (d < 0 and h5[f] >= stop):
        return "loss", f, f
    s = f + 1
    while s < n:
        e = min(n, s + bloque)
        if d > 0:
            hs, ht = l5[s:e] <= stop, h5[s:e] >= objetivo
        else:
            hs, ht = h5[s:e] >= stop, l5[s:e] <= objetivo
        i_s = int(np.argmax(hs)) if hs.any() else None
        i_t = int(np.argmax(ht)) if ht.any() else None
        if i_s is not None and (i_t is None or i_s <= i_t):
            return "loss", f, s + i_s
        if i_t is not None:
            return "win", f, s + i_t
        s = e
    return "abierta", f, None


def r_neto(res: str, rr: float, entrada: float, stop: float) -> Optional[float]:
    if res not in ("win", "loss"):
        return None
    bruto = rr if res == "win" else -1.0
    return bruto - COSTO * entrada / abs(entrada - stop)


# --- preparación y generación de órdenes -----------------------------------

def preparar(a5: np.ndarray) -> Dict:
    """Todo lo que no depende de la variante: velas agregadas, estructura, ATR, pools, sesgo, confirmaciones de 5m."""
    d: Dict = {"a5": a5, "t5": a5[:, 0], "h5": a5[:, 2], "l5": a5[:, 3], "c5": a5[:, 4]}
    b15, b1, b4 = agregar(a5, 15), agregar(a5, 60), agregar(a5, 240)
    d.update(b15=b15, b1=b1, b4=b4)
    d["a15"] = atr(b15["h"], b15["l"], b15["c"])
    d["a1"] = atr(b1["h"], b1["l"], b1["c"])
    d["ev15"] = [e for e in estructura(b15["h"], b15["l"], b15["c"]) if e["tipo"].startswith("CHOCH")]
    ev4 = estructura(b4["h"], b4["l"], b4["c"])
    sesgo = np.zeros(len(b4["h"]))
    for e in ev4:
        sesgo[e["i"]] = 1.0 if e["tipo"].endswith("UP") else -1.0
    ult = np.maximum.accumulate(np.where(sesgo != 0, np.arange(len(sesgo)), -1))
    d["sesgo4"] = np.where(ult >= 0, sesgo[np.maximum(ult, 0)], 0.0)
    ev5 = estructura(d["h5"], d["l5"], d["c5"])
    n5 = len(a5)
    up5, dn5 = np.zeros(n5, dtype=bool), np.zeros(n5, dtype=bool)
    for e in ev5:
        (up5 if e["tipo"].endswith("UP") else dn5)[e["i"]] = True
    fvg_up = np.zeros(n5, dtype=bool)
    fvg_dn = np.zeros(n5, dtype=bool)
    fvg_up[2:] = d["l5"][2:] > d["h5"][:-2]
    fvg_dn[2:] = d["h5"][2:] < d["l5"][:-2]
    d["conf5"] = {1: up5 | fvg_up, -1: dn5 | fvg_dn}
    d["pool_bajo"] = pools_1h(b1, alto=False)
    d["pool_alto"] = pools_1h(b1, alto=True)
    return d


def generar(d: Dict, usa_pool: bool = True, usa_sesgo: bool = True, una_a_la_vez: bool = True,
            rr_min: float = RR_MIN) -> List[Dict]:
    b15, b1, b4, a15, a1 = d["b15"], d["b1"], d["b4"], d["a15"], d["a1"]
    t5, h5, l5, c5 = d["t5"], d["h5"], d["l5"], d["c5"]
    ordenes: List[Dict] = []
    libre_hasta = -np.inf
    for e in d["ev15"]:
        t = e["i"]
        if t < 2 or not (a15[t] > 0):
            continue
        dr = 1 if e["tipo"].endswith("UP") else -1
        tc = float(b15["tc"][t])
        if una_a_la_vez and tc <= libre_hasta:
            continue
        if usa_sesgo:
            i4 = int(np.searchsorted(b4["tc"], tc, "right")) - 1
            if i4 < 0 or d["sesgo4"][i4] != dr:
                continue
        # imbalance que deja la vela del CHoCH
        if dr > 0:
            lo, hi = float(b15["h"][t - 2]), float(b15["l"][t])
        else:
            lo, hi = float(b15["h"][t]), float(b15["l"][t - 2])
        if not (hi - lo >= IMBALANCE_MIN_ATR * a15[t]):
            continue
        ib = int(np.searchsorted(b1["tc"], tc, "right")) - 1
        if ib < 0 or not (a1[ib] > 0):
            continue
        if usa_pool:
            niv = pools_vivos(d["pool_bajo"] if dr > 0 else d["pool_alto"], ib, tc)
            if len(niv) == 0:
                continue
            ancho = ZONA_POOL_ATR * a1[ib]
            if not np.any((niv + ancho >= lo) & (niv - ancho <= hi)):
                continue
        # confirmación de 5m
        i0 = int(np.searchsorted(t5, tc, "left"))
        seg = d["conf5"][dr][i0:i0 + VENTANA_CONFIRMACION]
        if len(seg) == 0 or not seg.any():
            continue
        u = i0 + int(np.argmax(seg))
        tu = float(t5[u] + 300)
        entrada = (lo + hi) / 2
        if (dr > 0 and not entrada < c5[u]) or (dr < 0 and not entrada > c5[u]):
            continue
        piv = e["piv"]
        if dr > 0:
            stop = float(b15["l"][piv:t + 1].min() - BUFFER_STOP_ATR * a15[t])
            ok = stop < entrada
        else:
            stop = float(b15["h"][piv:t + 1].max() + BUFFER_STOP_ATR * a15[t])
            ok = stop > entrada
        if not ok:
            continue
        # objetivo: el siguiente pool (pivote de 1H sin barrer) en el sentido de la operación
        ib2 = int(np.searchsorted(b1["tc"], tu, "right")) - 1
        niv2 = pools_vivos(d["pool_alto"] if dr > 0 else d["pool_bajo"], ib2, tu)
        cand = niv2[niv2 > entrada] if dr > 0 else niv2[niv2 < entrada]
        if len(cand) == 0:
            continue
        objetivo = float(cand.min() if dr > 0 else cand.max())
        rr = abs(objetivo - entrada) / abs(entrada - stop)
        if rr < rr_min:
            continue
        res, f, x = simular(h5, l5, u, dr, entrada, stop, objetivo)
        ordenes.append({"dir": dr, "u": u, "tu": tu, "entrada": float(entrada), "stop": stop, "objetivo": objetivo,
                        "rr": float(rr), "res": res, "fill": f, "salida": x, "c_u": float(c5[u]),
                        "r_neto": r_neto(res, rr, entrada, stop)})
        if res in ("nofill", "cancel"):
            libre_hasta = tu + VIGENCIA_ORDEN * 300
        elif res in ("win", "loss"):
            libre_hasta = float(t5[x] + 300)
        else:
            libre_hasta = np.inf
    return ordenes
