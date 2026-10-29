#!/usr/bin/env python3
"""
rango_test.py — ¿Fadear el extremo del rango hacia el pool grande sirve?

DE DÓNDE VIENE ESTA PREGUNTA
----------------------------
`carrera_test.py` midió que ir HACIA un pool lejano en un mercado lateral
pierde: BTC −0,51R, ETH +0,07R. Tiene sentido estructural — apuntar a un pool
a 1,2–4,5% en un rango es apostar a que el rango se rompa, que es lo que un
rango justamente no hace.

La consecuencia de diseño es que una estrategia de lateral tiene que ser al
revés: **fadear el extremo**. Entrar contra el movimiento cuando el precio
llega a un borde del rango, y apuntar al otro lado.

Esto mide eso, a escala y antes de construir nada en el bot.

QUÉ SE SIMULA
-------------
Cuando el 4h está lateral y el precio entra en el X% extremo de su rango
reciente:

    entrada   a mercado, contra el extremo (abajo se compra, arriba se vende)
    objetivo  el pool VIVO más grande del otro lado, dentro del rango
    stop      más allá del extremo, con un margen en ATR

El objetivo sale del mapa y no del medio del rango porque eso es lo único del
mapa que `carrera_test.py` mostró que vale: a igual distancia y dirección, el
pool grande se alcanza más que el chico (+0,2 a +0,4R).

LOS POOLS VIVOS SE RECONSTRUYEN
-------------------------------
El archivo del modelo trae los pools de HOY, no los de hace tres semanas. Pero
cada pool sabe cuándo nació, y los barridos saben cuándo murieron, así que el
conjunto vivo en cualquier momento de la ventana se puede rearmar. Sin eso
habría que medir con la foto de hoy sobre el pasado, que es mirar el futuro.

    python3 rango_test.py BTCUSDT ETHUSDT
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))

MIN_POR_VELA = 5

# Cuántas velas de 5m definen el rango de referencia. 240 son 20 horas: el
# rango del día, no el de la semana.
VELAS_RANGO = int(os.environ.get("RANGO_VELAS", "240"))

# Qué fracción del rango cuenta como "extremo". 0,2 es el mismo valor que usa
# el Setup S (EXTREMO_PCT en setups_cs.py).
EXTREMO = float(os.environ.get("RANGO_EXTREMO", "0.2"))

# Margen del stop más allá del extremo del rango, en ATR de 5m.
MARGEN_ATR = float(os.environ.get("RANGO_MARGEN_ATR", "1.0"))

# Enfriamiento entre entradas, en velas. La señal se dispara cuando el precio
# ENTRA en la zona extrema, no mientras está adentro: estando adentro, cada
# vela daría otra observación casi idéntica y un n inflado que miente. 12
# velas (una hora) evita además contar dos veces el mismo toque del borde.
ENFRIAMIENTO = int(os.environ.get("RANGO_ENFRIAMIENTO", "12"))

HORIZONTE_H = float(os.environ.get("RANGO_HORIZONTE_H", "24"))
COSTO_R = float(os.environ.get("RANGO_COSTO_R", "0.19"))


def _ts(s: str) -> int:
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
               .replace(tzinfo=timezone.utc).timestamp() * 1000)


def cargar_velas(symbol: str):
    ruta = DATA_DIR / f"historia_velas_{symbol}_5m.json"
    if not ruta.exists():
        return None
    v = json.loads(ruta.read_text(encoding="utf-8"))
    return (np.array([int(k[0]) for k in v], dtype=np.int64),
            np.array([float(k[4]) for k in v]),
            np.array([float(k[2]) for k in v]),
            np.array([float(k[3]) for k in v]))


def regimen_4h(symbol: str):
    """Sesgo de 4h: cierre contra la media de 50 barras, banda de ±1%."""
    ruta = DATA_DIR / f"historia_velas_{symbol}_4h.json"
    if not ruta.exists():
        return None
    v = json.loads(ruta.read_text(encoding="utf-8"))
    t = np.array([int(k[0]) for k in v], dtype=np.int64)
    c = np.array([float(k[4]) for k in v])
    if len(c) < 60:
        return None
    media = np.convolve(c, np.ones(50) / 50, mode="valid")
    t, c = t[49:], c[49:]
    dist = 100 * (c - media) / media
    return t, np.where(dist > 1, 1, np.where(dist < -1, -1, 0)).astype(np.int8)


def linea_de_pools(symbol: str):
    """
    Los pools como series paralelas: nacimiento, muerte, precio, notional, lado.

    `muerto` es infinito para los que siguen vivos. Con esto, el conjunto vivo
    en un instante T es una máscara vectorizada y no un filtro en Python sobre
    140.000 diccionarios.
    """
    ruta = DATA_DIR / f"liq_pools_eventos_{symbol}.json"
    if not ruta.exists():
        return None
    d = json.loads(ruta.read_text(encoding="utf-8"))

    nac, mue, pre, no_, arr = [], [], [], [], []
    for p in d.get("pools") or []:
        if not (p.get("nacido_en") and p.get("precio")):
            continue
        nac.append(p["nacido_en"])
        mue.append(np.inf)
        pre.append(p["precio"])
        no_.append(p.get("notional_usd") or 0.0)
        # En el mapa "short" es liquidez de shorts, que vive ARRIBA del precio.
        arr.append(p.get("lado") == "short")
    for b in d.get("barridos") or []:
        velas = b.get("velas_vivo")
        if velas is None or not b.get("precio"):
            continue
        t_muerte = _ts(b["t"])
        nac.append(t_muerte - int(velas * MIN_POR_VELA * 60 * 1000))
        mue.append(float(t_muerte))
        pre.append(b["precio"])
        no_.append(b.get("notional_usd") or 0.0)
        arr.append(b.get("lado") == "short")

    if not nac:
        return None
    return (np.array(nac, dtype=np.float64), np.array(mue),
            np.array(pre), np.array(no_), np.array(arr, dtype=bool))


def atr_5m(h, l, c, periodo=14):
    prev = np.concatenate(([c[0]], c[:-1]))
    tr = np.maximum(h - l, np.maximum(np.abs(h - prev), np.abs(l - prev)))
    out = np.full(len(tr), np.nan)
    acum = np.cumsum(tr)
    out[periodo:] = (acum[periodo:] - acum[:-periodo]) / periodo
    return out


def correr(symbol: str, usar_mapa: bool = True) -> Optional[Dict]:
    velas = cargar_velas(symbol)
    reg = regimen_4h(symbol)
    pools = linea_de_pools(symbol)
    if velas is None or reg is None or pools is None:
        print(f"{symbol}: faltan datos")
        return None

    t, c, h, l = velas
    rt, rc = reg
    p_nac, p_mue, p_pre, p_not, p_arr = pools
    atr = atr_5m(h, l, c)
    horizonte = int(HORIZONTE_H * 60 / MIN_POR_VELA)

    # Sólo el tramo donde hay pools reconstruibles.
    desde = int(np.searchsorted(t, p_nac.min()))
    hasta = len(t) - horizonte - 1

    res = []
    ultima = -10 ** 9
    dentro_antes = False
    for i in range(max(desde, VELAS_RANGO), hasta):
        j = int(np.searchsorted(rt, t[i])) - 1
        if j < 0 or j >= len(rc) or rc[j] != 0:
            continue                      # sólo lateral

        ventana_h = h[i - VELAS_RANGO:i]
        ventana_l = l[i - VELAS_RANGO:i]
        alto, bajo = float(ventana_h.max()), float(ventana_l.min())
        ancho = alto - bajo
        if ancho <= 0:
            continue

        precio = float(c[i])
        pos = (precio - bajo) / ancho
        dentro = pos < EXTREMO or pos > 1 - EXTREMO
        if not dentro:
            dentro_antes = False
            continue
        # Sólo el cruce hacia adentro de la zona, y con enfriamiento.
        if dentro_antes or (i - ultima) < ENFRIAMIENTO:
            dentro_antes = True
            continue
        dentro_antes = True

        largo = pos < EXTREMO
        a = atr[i]
        if not np.isfinite(a) or a <= 0:
            continue

        # Stop más allá del extremo del rango.
        stop = bajo - MARGEN_ATR * a if largo else alto + MARGEN_ATR * a
        riesgo = abs(precio - stop)
        if riesgo <= 0:
            continue

        # Objetivo: el pool vivo más grande del otro lado, dentro del rango.
        vivos = (p_nac <= t[i]) & (p_mue > t[i])
        if largo:
            cand = vivos & p_arr & (p_pre > precio) & (p_pre <= alto)
        else:
            cand = vivos & (~p_arr) & (p_pre < precio) & (p_pre >= bajo)
        if not cand.any():
            continue

        idx = np.flatnonzero(cand)
        if usar_mapa:
            objetivo = float(p_pre[idx[np.argmax(p_not[idx])]])
        else:
            # Control: el pool más cercano, ignorando el tamaño. Es el nulo
            # que dice si el mapa aporta algo por encima de la geometría.
            objetivo = float(p_pre[idx[np.argmin(np.abs(p_pre[idx] - precio))]])

        rr = abs(objetivo - precio) / riesgo
        if rr < 0.5:
            continue

        hs, ls = h[i + 1:i + 1 + horizonte], l[i + 1:i + 1 + horizonte]
        if largo:
            gana = np.flatnonzero(hs >= objetivo)
            pierde = np.flatnonzero(ls <= stop)
        else:
            gana = np.flatnonzero(ls <= objetivo)
            pierde = np.flatnonzero(hs >= stop)

        ig = gana[0] if gana.size else len(hs) + 1
        ip = pierde[0] if pierde.size else len(hs) + 1
        if ig > len(hs) and ip > len(hs):
            continue                      # sin resolver, no cuenta
        ultima = i
        res.append({"gano": ig < ip, "rr": rr})

    if len(res) < 30:
        print(f"{symbol}: sólo {len(res)} observaciones, muestra insuficiente")
        return None

    n = len(res)
    g = sum(1 for x in res if x["gano"])
    acierto = g / n
    rr_medio = sum(x["rr"] for x in res) / n
    rr_ganado = (sum(x["rr"] for x in res if x["gano"]) / g) if g else 0.0
    exp = acierto * rr_ganado - (1 - acierto)

    # NO se publica un "nulo geométrico" acá, a diferencia de carrera_test.
    # Allá todas las operaciones tenían el mismo R:R por construcción, así que
    # 1/(1+RR) era EL nulo. Acá el objetivo es un pool a distancia variable: el
    # R:R que se cobra (el de las ganadoras, 1,11 en BTC) y el R:R promedio de
    # todas (10,2) son números distintos, porque las que pierden son justo las
    # de objetivo lejano. Un nulo calculado sobre el promedio compara contra
    # una apuesta que nadie hizo, y da una ventaja enorme que es un artefacto.
    # La expectativa en R ya es la medida honesta y no necesita el nulo.
    return {"n": n, "acierto": acierto, "rr_medio": rr_medio,
            "rr_ganado": rr_ganado,
            "exp": exp, "exp_neta": exp - COSTO_R}


def main() -> int:
    print(f"\nFade del extremo del rango · sólo 4h lateral · extremo {EXTREMO:.0%} "
          f"· stop {MARGEN_ATR:g} ATR fuera · costo {COSTO_R}R")
    print(f"{'':28} {'n':>6} {'acierto':>9} {'R:R cobrado':>12} "
          f"{'exp':>7} {'exp neta':>9}")
    for s in (sys.argv[1:] or ["BTCUSDT"]):
        s = s.upper()
        for usar, etq in ((True, "objetivo = pool GRANDE"),
                          (False, "objetivo = pool cercano")):
            r = correr(s, usar_mapa=usar)
            if not r:
                continue
            print(f"{s[:3] + ' ' + etq:28} {r['n']:>6} {r['acierto']:>9.1%} "
                  f"{r['rr_ganado']:>12.2f} "
                  f"{r['exp']:>+7.2f} {r['exp_neta']:>+9.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
