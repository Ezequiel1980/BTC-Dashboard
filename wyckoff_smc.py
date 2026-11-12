"""
wyckoff_smc.py — detectores de estructura y de Wyckoff sobre velas.

Preregistro: docs/INVESTIGACION_ESTRATEGIAS.md, Fase 10. Los parámetros son
convenciones fijas, no se tunean.

TODO SE DECIDE CON VELAS CERRADAS, SIN MIRAR ADELANTE
-----------------------------------------------------
Cada evento lleva el índice de la vela en cuyo CIERRE se conoce. Un pivote de
3 velas se conoce 3 velas después de ocurrir: se informa en ese momento, no en
el de su extremo. Hay un test que recorta el futuro y exige que los eventos ya
detectados no cambien.

QUÉ NO ES
---------
No automatiza las fases de Wyckoff (clímax, test, SOS, LPS): son juicio visual y
cualquier regla sería una elección sin respaldo. Detecta el subconjunto objetivo:
rangos, spring y upthrust, y la estructura (BOS / CHoCH).
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence

import numpy as np

N_PIVOTE = 3            # velas a cada lado de un pivote
VENTANA = 40            # velas del rango
ALTURA_MAX_ATR = 6.0    # altura máxima del rango, en ATR
TOQUE = 0.15            # un toque es estar a <= 15% de la altura del extremo
TOQUES_MIN = 2
SEPARACION_TOQUES = 3   # velas entre dos toques distintos
PENETRACION_ATR = 0.1   # cuánto tiene que pasarse del extremo la mecha
ATR_PERIODO = 14
SEPARACION_EVENTOS = 24 # velas mínimas entre eventos aceptados


def atr(h: Sequence[float], l: Sequence[float], c: Sequence[float],
        periodo: int = ATR_PERIODO) -> np.ndarray:
    """ATR simple (media del rango verdadero). El valor de la vela i usa hasta i."""
    h, l, c = (np.asarray(x, dtype=float) for x in (h, l, c))
    tr = np.empty(len(h))
    tr[0] = h[0] - l[0]
    tr[1:] = np.maximum.reduce([h[1:] - l[1:], np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])])
    out = np.full(len(h), np.nan)
    if len(h) >= periodo:
        cs = np.cumsum(tr)
        out[periodo - 1:] = (cs[periodo - 1:] - np.concatenate(([0.0], cs[:-periodo]))) / periodo
    return out


# --- Estructura ------------------------------------------------------------

def eventos_estructura(h: Sequence[float], l: Sequence[float], c: Sequence[float],
                       n: int = N_PIVOTE) -> List[Dict]:
    """
    BOS y CHoCH por cierre más allá del último pivote conocido.

    La tendencia arranca sin definir: la primera ruptura la fija y no cuenta como
    evento. Un pivote roto no vuelve a servir. Cada evento: {"i", "tipo"} con
    tipo en BOS_UP, BOS_DOWN, CHOCH_UP, CHOCH_DOWN.
    """
    h, l, c = (np.asarray(x, dtype=float) for x in (h, l, c))
    sh: Optional[float] = None     # último pivote alto sin romper
    sl: Optional[float] = None
    tendencia: Optional[str] = None
    out: List[Dict] = []
    for t in range(len(c)):
        p = t - n
        if p >= n:                  # el pivote en p se conoce recién en t
            ventana_h = h[p - n:p + n + 1]
            ventana_l = l[p - n:p + n + 1]
            if h[p] == ventana_h.max() and (ventana_h == h[p]).sum() == 1:
                sh = float(h[p])
            if l[p] == ventana_l.min() and (ventana_l == l[p]).sum() == 1:
                sl = float(l[p])
        if sh is not None and c[t] > sh:
            if tendencia is not None:
                out.append({"i": t, "tipo": "BOS_UP" if tendencia == "up" else "CHOCH_UP"})
            tendencia = "up"
            sh = None
        elif sl is not None and c[t] < sl:
            if tendencia is not None:
                out.append({"i": t, "tipo": "BOS_DOWN" if tendencia == "down" else "CHOCH_DOWN"})
            tendencia = "down"
            sl = None
    return out


# --- Wyckoff: rango, spring, upthrust -------------------------------------

def _toques(serie: np.ndarray, umbral: float, hacia_arriba: bool) -> int:
    """Cuántos toques distintos (separados >= SEPARACION_TOQUES velas)."""
    idx = np.flatnonzero(serie >= umbral) if hacia_arriba else np.flatnonzero(serie <= umbral)
    if len(idx) == 0:
        return 0
    return 1 + int((np.diff(idx) >= SEPARACION_TOQUES).sum())


def rango_previo(h: np.ndarray, l: np.ndarray, a: np.ndarray, t: int) -> Optional[Dict]:
    """
    El rango formado por las VENTANA velas anteriores a t (t no entra), o None.
    Una consolidación: poca altura en ATR y al menos dos toques a cada extremo.
    """
    if t < VENTANA + ATR_PERIODO:
        return None
    hh, ll = h[t - VENTANA:t], l[t - VENTANA:t]
    techo, piso = float(hh.max()), float(ll.min())
    altura = techo - piso
    atr_t = a[t - 1]
    if not (atr_t > 0) or altura <= 0 or altura > ALTURA_MAX_ATR * atr_t:
        return None
    if _toques(hh, techo - TOQUE * altura, True) < TOQUES_MIN:
        return None
    if _toques(ll, piso + TOQUE * altura, False) < TOQUES_MIN:
        return None
    return {"techo": techo, "piso": piso, "atr": float(atr_t)}


def eventos_wyckoff(h: Sequence[float], l: Sequence[float], c: Sequence[float]) -> List[Dict]:
    """
    Spring: la vela perfora el piso del rango en >= 0,1 ATR y CIERRA de vuelta
    adentro. Upthrust: simétrico sobre el techo. Cada evento lleva el rango.
    """
    h, l, c = (np.asarray(x, dtype=float) for x in (h, l, c))
    a = atr(h, l, c)
    out: List[Dict] = []
    for t in range(VENTANA + ATR_PERIODO, len(c)):
        r = rango_previo(h, l, a, t)
        if r is None:
            continue
        pen = PENETRACION_ATR * r["atr"]
        if l[t] < r["piso"] - pen and r["piso"] < c[t] < r["techo"]:
            out.append({"i": t, "tipo": "SPRING", **r})
        elif h[t] > r["techo"] + pen and r["piso"] < c[t] < r["techo"]:
            out.append({"i": t, "tipo": "UPTHRUST", **r})
    return out


# --- Utilidades ------------------------------------------------------------

def espaciar(eventos: Sequence[Dict], separacion: int = SEPARACION_EVENTOS) -> List[Dict]:
    """Se queda con un evento y descarta los que siguen a menos de `separacion` velas."""
    out: List[Dict] = []
    ultimo = None
    for e in sorted(eventos, key=lambda x: x["i"]):
        if ultimo is None or e["i"] - ultimo >= separacion:
            out.append(e)
            ultimo = e["i"]
    return out


def retorno_futuro(c: Sequence[float], i: int, horizonte: int) -> Optional[float]:
    """log(c[i+h]/c[i]); None si no hay velas suficientes."""
    if i + horizonte >= len(c) or c[i] <= 0:
        return None
    return float(np.log(c[i + horizonte] / c[i]))
