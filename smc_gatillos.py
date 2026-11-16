"""
smc_gatillos.py — detectores de la Fase 17: barrido de máximos/mínimos iguales, order block con mitigación y clímax de volumen.

Preregistro: docs/INVESTIGACION_ESTRATEGIAS.md, Fase 17. Los parámetros son convenciones fijas, no se tunean.

TODO SE DECIDE CON VELAS CERRADAS, SIN MIRAR ADELANTE: cada evento lleva el índice de la vela en cuyo cierre se conoce. Hay un test que recorta el futuro y exige que los eventos ya detectados no cambien.

Dos lecturas del preregistro que el texto deja abiertas y que se fijan acá, ANTES de correr el estudio:
 - BARRIDO: un nivel "se barre" cuando una vela lo perfora en >= 0,1 ATR. Si esa vela cierra de vuelta adentro es evento; si cierra afuera es una ruptura y el nivel se consume SIN evento (no puede dar un evento más tarde).
 - ATR "previo" = ATR(14) hasta la vela anterior, para que el rango de la propia vela no entre en su umbral.
"""

from __future__ import annotations

from typing import Dict, List, Sequence

import numpy as np

from wyckoff_smc import ATR_PERIODO, N_PIVOTE, atr

EQ_TOL_ATR = 0.1           # dos pivotes son "iguales" si difieren <= 0,1 ATR
EQ_SEP_MIN = 5
EQ_SEP_MAX = 60
PENETRACION_ATR = 0.1
VIGENCIA = 100             # velas que vive un nivel / una zona

DESPLAZ_ATR = 2.0          # cuerpo de la vela de desplazamiento
DESPLAZ_VENTANA = 10       # tiene que cerrar más allá del extremo de las 10 anteriores
OB_BUSQUEDA = 5            # la vela del OB está entre las 5 anteriores

CLIMAX_VENTANA = 40
CLIMAX_VOL = 3.0
CLIMAX_RANGO_ATR = 2.0


def _arrs(*xs):
    return tuple(np.asarray(x, dtype=float) for x in xs)


def eventos_barrido(h: Sequence[float], l: Sequence[float], c: Sequence[float], n: int = N_PIVOTE) -> List[Dict]:
    """SWEEP_LOW (barrido de mínimos iguales, hipótesis alcista) y SWEEP_HIGH."""
    h, l, c = _arrs(h, l, c)
    a = atr(h, l, c)
    pivotes_bajos: List[tuple] = []     # (índice del pivote, precio)
    pivotes_altos: List[tuple] = []
    niveles: List[Dict] = []            # {"lado": "low"|"high", "precio", "nace", "i_pivote"}
    out: List[Dict] = []
    for t in range(len(c)):
        # 1) ¿esta vela barre un nivel ya vigente? (los niveles nacidos en t no cuentan en t)
        if t >= 1 and a[t - 1] == a[t - 1]:
            pen = PENETRACION_ATR * a[t - 1]
            vivos = []
            evento_low = evento_high = False
            for nv in niveles:
                if t - nv["nace"] > VIGENCIA:
                    continue
                if nv["lado"] == "low" and l[t] < nv["precio"] - pen:
                    if c[t] > nv["precio"]:
                        evento_low = True
                    continue
                if nv["lado"] == "high" and h[t] > nv["precio"] + pen:
                    if c[t] < nv["precio"]:
                        evento_high = True
                    continue
                vivos.append(nv)
            niveles = vivos
            if evento_low:
                out.append({"i": t, "tipo": "SWEEP_LOW"})
            if evento_high:
                out.append({"i": t, "tipo": "SWEEP_HIGH"})
        # 2) el pivote en p se conoce recién en t
        p = t - n
        if p >= n and a[t] == a[t]:
            vh, vl = h[p - n:p + n + 1], l[p - n:p + n + 1]
            tol = EQ_TOL_ATR * a[t]
            if l[p] == vl.min() and (vl == l[p]).sum() == 1:
                previo = next((q for q in reversed(pivotes_bajos) if EQ_SEP_MIN <= p - q[0] <= EQ_SEP_MAX), None)
                if previo is not None and abs(previo[1] - l[p]) <= tol:
                    niveles.append({"lado": "low", "precio": float(min(previo[1], l[p])), "nace": t})
                pivotes_bajos.append((p, float(l[p])))
            if h[p] == vh.max() and (vh == h[p]).sum() == 1:
                previo = next((q for q in reversed(pivotes_altos) if EQ_SEP_MIN <= p - q[0] <= EQ_SEP_MAX), None)
                if previo is not None and abs(previo[1] - h[p]) <= tol:
                    niveles.append({"lado": "high", "precio": float(max(previo[1], h[p])), "nace": t})
                pivotes_altos.append((p, float(h[p])))
    return out


def eventos_order_block(o: Sequence[float], h: Sequence[float], l: Sequence[float], c: Sequence[float]) -> List[Dict]:
    """OB_BULL / OB_BEAR: primera mitigación de la zona de la última vela contraria antes de un desplazamiento."""
    o, h, l, c = _arrs(o, h, l, c)
    a = atr(h, l, c)
    zonas: List[Dict] = []              # {"dir": "bull"|"bear", "bajo", "alto", "nace"}
    out: List[Dict] = []
    for t in range(DESPLAZ_VENTANA + ATR_PERIODO, len(c)):
        # 1) mitigación de zonas vigentes (las nacidas en t no cuentan en t)
        vivas = []
        evento_bull = evento_bear = False
        for z in zonas:
            if t - z["nace"] > VIGENCIA:
                continue
            if z["dir"] == "bull":
                if c[t] < z["bajo"]:
                    continue                       # el cierre pasó el borde lejano: OB invalidado, sin evento
                if l[t] <= z["alto"]:
                    evento_bull = True
                    continue
            else:
                if c[t] > z["alto"]:
                    continue
                if h[t] >= z["bajo"]:
                    evento_bear = True
                    continue
            vivas.append(z)
        zonas = vivas
        if evento_bull:
            out.append({"i": t, "tipo": "OB_BULL"})
        if evento_bear:
            out.append({"i": t, "tipo": "OB_BEAR"})
        # 2) ¿esta vela es un desplazamiento? Si sí, nace una zona
        if not (a[t - 1] > 0):
            continue
        cuerpo = abs(c[t] - o[t])
        if cuerpo < DESPLAZ_ATR * a[t - 1]:
            continue
        ventana = slice(t - DESPLAZ_VENTANA, t)
        if c[t] > o[t] and c[t] > h[ventana].max():
            for j in range(t - 1, t - OB_BUSQUEDA - 1, -1):
                if c[j] < o[j]:
                    zonas.append({"dir": "bull", "bajo": float(l[j]), "alto": float(h[j]), "nace": t})
                    break
        elif c[t] < o[t] and c[t] < l[ventana].min():
            for j in range(t - 1, t - OB_BUSQUEDA - 1, -1):
                if c[j] > o[j]:
                    zonas.append({"dir": "bear", "bajo": float(l[j]), "alto": float(h[j]), "nace": t})
                    break
    return out


def eventos_climax(o: Sequence[float], h: Sequence[float], l: Sequence[float], c: Sequence[float],
                   v: Sequence[float]) -> List[Dict]:
    """SC (clímax de venta, hipótesis alcista) y BC (clímax de compra)."""
    o, h, l, c, v = _arrs(o, h, l, c, v)
    a = atr(h, l, c)
    out: List[Dict] = []
    for t in range(CLIMAX_VENTANA + ATR_PERIODO, len(c)):
        prom = v[t - CLIMAX_VENTANA:t].mean()
        if not (prom > 0 and a[t - 1] > 0):
            continue
        if v[t] < CLIMAX_VOL * prom or (h[t] - l[t]) < CLIMAX_RANGO_ATR * a[t - 1]:
            continue
        if c[t] < o[t] and l[t] <= l[t - CLIMAX_VENTANA + 1:t + 1].min():
            out.append({"i": t, "tipo": "SC"})
        elif c[t] > o[t] and h[t] >= h[t - CLIMAX_VENTANA + 1:t + 1].max():
            out.append({"i": t, "tipo": "BC"})
    return out
