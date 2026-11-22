#!/usr/bin/env python3
"""
perfil_volumen.py — Fase 21: perfil de volumen del día anterior (VPOC, VAH, VAL) y los tres eventos del preregistro
(docs/INVESTIGACION_ESTRATEGIAS.md, Fase 21): R80 (regla del 80 %), RECHAZO de borde y ACEPTA fuera del valor.

Todo con velas CERRADAS: el perfil de D-1 se conoce al cerrar D-1; el día D se lee vela de 1h por vela de 1h.
Entrada: velas de 5 min como matriz (t[s], o, h, l, c, v), sin huecos.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import numpy as np

DIA = 86_400
HORA = 3_600
CASILLERO = 0.0005        # ancho de casillero: 0,05 % del cierre de D-1
AREA_VALOR = 0.70
VELAS_5M_DIA = 288


def perfil(h: np.ndarray, l: np.ndarray, v: np.ndarray, referencia: float) -> Optional[Dict[str, float]]:
    """Perfil de volumen: el volumen de cada vela se reparte uniforme entre su mínimo y su máximo. Devuelve VPOC, VAH, VAL."""
    if len(h) == 0 or referencia <= 0 or v.sum() <= 0:
        return None
    ancho = referencia * CASILLERO
    base = float(l.min())
    nb = int(np.floor((h.max() - base) / ancho)) + 1
    i0 = np.clip(np.floor((l - base) / ancho).astype(int), 0, nb - 1)
    i1 = np.clip(np.floor((h - base) / ancho).astype(int), 0, nb - 1)
    dif = np.zeros(nb + 1)
    por = v / (i1 - i0 + 1)
    np.add.at(dif, i0, por)
    np.add.at(dif, i1 + 1, -por)
    vol = np.cumsum(dif)[:nb]
    poc = int(np.argmax(vol))
    lo = hi = poc
    acum, meta = vol[poc], AREA_VALOR * vol.sum()
    while acum < meta - 1e-12 and (lo > 0 or hi < nb - 1):
        arriba = vol[hi + 1] if hi < nb - 1 else -1.0
        abajo = vol[lo - 1] if lo > 0 else -1.0
        if arriba >= abajo:
            hi += 1
            acum += arriba
        else:
            lo -= 1
            acum += abajo
    return {"vpoc": base + (poc + 0.5) * ancho, "val": base + lo * ancho, "vah": base + (hi + 1) * ancho}


def velas_1h(a5: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Agrega 5m a 1h (sólo horas completas, alineadas a la hora UTC): t (apertura), o, h, l, c."""
    t = a5[:, 0]
    k0 = int(np.argmax(t % HORA == 0))
    a = a5[k0:]
    n = len(a) // 12
    a = a[: n * 12].reshape(n, 12, a5.shape[1])
    return a[:, 0, 0], a[:, 0, 1], a[:, :, 2].max(1), a[:, :, 3].min(1), a[:, -1, 4]


def _dentro(x: float, p: Dict[str, float]) -> bool:
    return p["val"] <= x <= p["vah"]


def eventos_del_dia(o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, p: Dict[str, float]) -> List[Tuple[str, str, int]]:
    """Eventos de UN día (sus velas de 1h en orden; puede estar incompleto). Devuelve (familia, tipo, índice de vela del día)."""
    out: List[Tuple[str, str, int]] = []
    if len(c) == 0:
        return out
    apertura = o[0]
    if apertura < p["val"] or apertura > p["vah"]:                      # R80: abrió fuera del valor
        tipo = "R80_UP" if apertura < p["val"] else "R80_DN"
        for k in range(1, len(c)):
            if _dentro(c[k - 1], p) and _dentro(c[k], p):
                out.append(("R80", tipo, k))
                break
        return out
    for k in range(len(c)):                                              # RECHAZO: abrió dentro, perfora un borde y vuelve
        if l[k] < p["val"] and _dentro(c[k], p):
            out.append(("RECHAZO", "REJ_VAL", k))
            break
        if h[k] > p["vah"] and _dentro(c[k], p):
            out.append(("RECHAZO", "REJ_VAH", k))
            break
    for k in range(1, len(c)):                                           # ACEPTA: dos cierres seguidos fuera
        if c[k - 1] > p["vah"] and c[k] > p["vah"]:
            out.append(("ACEPTA", "ACC_UP", k))
            break
        if c[k - 1] < p["val"] and c[k] < p["val"]:
            out.append(("ACEPTA", "ACC_DN", k))
            break
    return out


def detectar(a5: np.ndarray) -> Tuple[List[Dict], Dict]:
    """
    Recorre todos los días. Devuelve los eventos (con índice global de vela de 1h, ts de CIERRE de la vela del evento y el perfil usado)
    y las velas de 1h. Un día D sólo se evalúa si D-1 tiene sus 288 velas de 5m.
    """
    t5 = a5[:, 0]
    dia5 = (t5 // DIA).astype(np.int64)
    t1, o1, h1, l1, c1 = velas_1h(a5)
    dia1 = (t1 // DIA).astype(np.int64)
    dias, inicio = np.unique(dia5, return_index=True)
    fin = np.append(inicio[1:], len(t5))
    rango5 = {int(d): (int(a), int(b)) for d, a, b in zip(dias, inicio, fin)}
    d1, i1 = np.unique(dia1, return_index=True)
    f1 = np.append(i1[1:], len(t1))
    eventos: List[Dict] = []
    for d, a, b in zip(d1, i1, f1):
        prev = rango5.get(int(d) - 1)
        if prev is None or prev[1] - prev[0] != VELAS_5M_DIA:
            continue
        s = slice(*prev)
        p = perfil(a5[s, 2], a5[s, 3], a5[s, 5], float(a5[prev[1] - 1, 4]))
        if p is None:
            continue
        for fam, tipo, k in eventos_del_dia(o1[a:b], h1[a:b], l1[a:b], c1[a:b], p):
            eventos.append({"fam": fam, "tipo": tipo, "i": int(a + k), "ts": float(t1[a + k] + HORA), "dia": int(d), "k": k, **p})
    return eventos, {"t": t1, "o": o1, "h": h1, "l": l1, "c": c1}


def toca_en_el_dia(a5: np.ndarray, desde_ts: float, nivel: float, arriba: bool) -> bool:
    """¿Alguna vela de 5m que abre en [desde_ts, fin del día UTC) llega al nivel?"""
    t = a5[:, 0]
    fin = (desde_ts // DIA + 1) * DIA
    a, b = np.searchsorted(t, desde_ts), np.searchsorted(t, fin)
    if a >= b:
        return False
    return bool((a5[a:b, 2] >= nivel).any() if arriba else (a5[a:b, 3] <= nivel).any())
