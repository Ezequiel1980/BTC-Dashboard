#!/usr/bin/env python3
"""
rebote_pools.py — ¿Rebota el precio en los pools de liquidación? Dos modelos, mismo criterio.

PRE-REGISTRO (escrito el 2026-12-17 ANTES de calcular ningún resultado)
=======================================================================
Pregunta: cuando el precio llega al pool que el mapa señalaba de antemano, ¿rebota
más de lo que daría el azar, lo bastante para pagar las comisiones?

Esto NO es nuevo en su idea y se solapa con resultados ya cerrados: Setup B (barrido)
dio expectativa negativa en 72/72 configuraciones; la carrera hacia el pool dio −0,54R
neto; las fases 21 y 27 (perfil/niveles) dieron 0/3 y 0/22; la familia "imán" quedó
cerrada. Lo que SÍ es nuevo acá: (a) se usan los pools *tal como se conocían en ese
momento* (as-of), sin reconstruir el pasado; (b) se comparan los dos modelos de mapa
con la misma definición; (c) se reportan TODAS las celdas, no la mejor.

Fuentes (as-of, ninguna reconstruida desde `pools`/`barridos`, que tienen anticipación):
  COHORTES  `~/liq-archivo/bot_decisiones_*.jsonl.gz`, campo `context.nivel_objetivo`:
            el pool que el bot eligió con el modelo de cohortes (liq_heatmap). Es el
            ÚNICO registro as-of de ese modelo. Cubre sólo pools que cumplieron la
            regla del Setup A (desbalance >= 0,35 y pool en 1,2-4,5 %): es una muestra
            seleccionada por esa regla, no "todos los pools".
  EVENTOS   `~/liq-archivo/mapa_ciclo/<SIM>/*.json.xz`: el mapa por eventos tal como
            se mostró. Se toma un archivo cada 6 h y, por lado, el mayor racimo de
            pools (bins de 0,25 % del precio, 1h, sólo segmentos sin barrer) entre
            1,2 % y 4,5 % del precio. Regla de ESTE estudio, no la del bot.
Velas: `historia_velas_<SIM>_5m.json` (termina el 14/12). Sólo BTC y ETH.

Evento = (símbolo, lado, precio del pool P, t0 = instante en que se conocía).
Se descartan repeticiones: mismo símbolo y lado, P a menos de 0,2 %, dentro de 72 h
del evento anterior que se conservó.

Toque: primera vela de 5 m con apertura >= t0 cuyo máximo >= P (pool arriba) o cuyo
mínimo <= P (pool abajo), dentro de 72 h. Sin toque -> no entra al cálculo de rebote
(se informa la tasa de toque aparte, sin contraste: ya se midió antes que es > azar).

Operación de rebote (la "fade"): en el toque se entra en P en contra del movimiento
(pool arriba -> corto; pool abajo -> largo), con ejecución perfecta al precio P
(supuesto OPTIMISTA, se dice). Stop a s % más allá de P; objetivo a s*RR % de vuelta.
En la propia vela del toque sólo se mira el stop; si en una vela caben stop y objetivo
se cuenta el stop (conservador). Sin resolución en 48 h: se cierra a la apertura de
la última vela, en R.
Grilla ÚNICA y cerrada: s ∈ {0,4 %, 0,8 %} × RR ∈ {1, 2, 3} = 6 celdas por modelo.
Costos: 7,5 pb del nocional por operación (medido en ~/memoria: ~0,18R con stop de
0,4 %), o sea costo_R = 0,075 / s[%].
Nulo: precio sin deriva -> P(ganar) = 1/(1+RR), expectativa bruta 0, neta −costo_R.

Contraste PRIMARIO (uno solo): COHORTES, s = 0,8 %, RR = 2, R medio BRUTO vs 0.
Estadístico: media de R por operación; IC95 y p por bootstrap por BLOQUES (bloque =
símbolo-día del toque) con 10.000 remuestreos. p de Holm sobre las 12 celdas
(2 modelos x 6) para el panorama completo.

Tres puertas para decir "hay algo" (todas):
  1. R medio NETO > 0 con IC95 que no incluye 0.
  2. Mismo signo en las dos mitades del período y en BTC y en ETH.
  3. p de Holm < 0,05 sobre las 12 celdas.
Si falla alguna: "sin evidencia", sin reinterpretar.

Comparación entre modelos: SÓLO sobre la ventana común (desde 2026-11-22, cuando
empieza `mapa_ciclo`, hasta donde las velas dan 120 h de seguimiento); misma grilla.

Límites declarados antes de ver nada: ventana corta (~17 días en común, ~53 de
cohortes), un solo régimen (BTC 80.000 -> 45.000, bajista), eventos solapados en el
tiempo (por eso el bootstrap por bloques), selección de COHORTES por la regla del
Setup A, supuesto de ejecución perfecta, velas de 5 m sin orden intra-vela. Potencia
baja: "no se detectó" no es "demostrado cero". El resultado es CONTEXTO, no una
recomendación de cambiar el bot.

Uso:
  extraer-cohortes  (en la VM, sólo lectura)  -> JSON por stdout
  extraer-eventos   (en la VM, sólo lectura)  -> JSON por stdout
  analizar <cohortes.json> <eventos.json> <dir_velas>
"""
from __future__ import annotations

import glob
import gzip
import json
import lzma
import math
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

SIMBOLOS = ("BTCUSDT", "ETHUSDT")
BANDA = (1.2, 4.5)           # % del precio, igual que el Setup A
BIN_PCT = 0.25
PASO_H = 6
VENTANA_TOQUE_H = 72
VENTANA_OPERACION_H = 48
COSTO_PB = 7.5
STOPS = (0.4, 0.8)
RRS = (1, 2, 3)
DEDUP_PCT = 0.2
INICIO_COMUN = "2026-11-22T00:00:00Z"


def _ts(s):
    return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)


# ───────────────────────── extracción (corre en la VM, sólo lectura) ─────────────────────────

def extraer_cohortes(dir_archivo="~/liq-archivo"):
    base = os.path.expanduser(dir_archivo)
    vistos = []
    for f in sorted(glob.glob(os.path.join(base, "bot_decisiones_*.jsonl.gz"))):
        for linea in gzip.open(f, "rt", encoding="utf-8"):
            try:
                r = json.loads(linea)
            except ValueError:
                continue
            if r.get("symbol") not in SIMBOLOS:
                continue
            ctx = r.get("context") or {}
            P, px = ctx.get("nivel_objetivo"), ctx.get("precio_actual")
            if not (P and px) or ctx.get("nivel_medido") is False:
                continue
            vistos.append({"symbol": r["symbol"], "ts": r["ts"], "pool": float(P), "precio": float(px)})
    vistos.sort(key=lambda e: e["ts"])
    return vistos


def extraer_eventos(dir_ciclo="~/liq-archivo/mapa_ciclo"):
    out = []
    for sym in SIMBOLOS:
        archivos = sorted(glob.glob(os.path.join(os.path.expanduser(dir_ciclo), sym, "*.json.xz")))
        ultima_marca = None
        for f in archivos:
            nombre = os.path.basename(f)[:13]       # 20261122T0043
            t = datetime.strptime(nombre, "%Y%m%dT%H%M").replace(tzinfo=timezone.utc)
            marca = t.replace(minute=0, second=0) - timedelta(hours=t.hour % PASO_H)
            if marca == ultima_marca:
                continue
            ultima_marca = marca
            d = json.load(lzma.open(f))
            tf = d["timeframes"]["1h"]
            n, P = len(tf["times"]), tf["prices"]
            precio = d["precio"]
            masa = defaultdict(float)
            for lev, por_lado in (tf.get("segments") or {}).items():
                if lev not in ("x10", "x25", "x50", "x100"):
                    continue
                for _lado, segs in por_lado.items():
                    for r, c0, c1, v in segs:
                        if c1 < n or not 0 <= r < len(P):
                            continue
                        dist = 100 * (P[r] - precio) / precio
                        if BANDA[0] <= abs(dist) <= BANDA[1]:
                            masa[math.floor(dist / BIN_PCT)] += v
            for signo in (1, -1):
                cand = {k: v for k, v in masa.items() if (k >= 0) == (signo > 0)}
                if not cand:
                    continue
                k = max(cand, key=cand.get)
                centro = precio * (1 + (k + 0.5) * BIN_PCT / 100)
                out.append({"symbol": sym, "ts": d["generado_at"], "pool": centro, "precio": precio,
                            "masa": cand[k], "masa_lado": sum(cand.values())})
    out.sort(key=lambda e: e["ts"])
    return out


# ───────────────────────── análisis (en la máquina de desarrollo) ─────────────────────────

def deduplicar(eventos):
    """Un evento por pool: se descarta el repetido (mismo símbolo y lado, P a < 0,2 %, dentro de 72 h)."""
    conservados = []
    for e in sorted(eventos, key=lambda e: e["ts"]):
        lado = "arriba" if e["pool"] > e["precio"] else "abajo"
        e = {**e, "lado": lado}
        t = _ts(e["ts"])
        repetido = any(
            c["symbol"] == e["symbol"] and c["lado"] == lado
            and abs(c["pool"] - e["pool"]) / e["pool"] * 100 < DEDUP_PCT
            and t - _ts(c["ts"]) <= timedelta(hours=VENTANA_TOQUE_H)
            for c in conservados[-400:]
        )
        if not repetido:
            conservados.append(e)
    return conservados


def cargar_velas(dir_velas, sym):
    import numpy as np
    v = json.load(open(os.path.join(dir_velas, f"historia_velas_{sym}_5m.json")))
    a = np.array([[x[0], float(x[1]), float(x[2]), float(x[3]), float(x[4])] for x in v])
    return a            # t_ms, o, h, l, c


def simular(evento, velas, s_pct, rr):
    """R bruto de la operación de rebote, o None si no hubo toque / no alcanza seguimiento."""
    import numpy as np
    t0 = int(_ts(evento["ts"]).timestamp() * 1000)
    fin_datos = velas[-1, 0]
    if t0 + (VENTANA_TOQUE_H + VENTANA_OPERACION_H) * 3600_000 > fin_datos:
        return "censurado"
    i0 = int(np.searchsorted(velas[:, 0], t0))
    i1 = int(np.searchsorted(velas[:, 0], t0 + VENTANA_TOQUE_H * 3600_000))
    P = evento["pool"]
    arriba = evento["lado"] == "arriba"
    seg = velas[i0:i1]
    hit = np.nonzero(seg[:, 2] >= P)[0] if arriba else np.nonzero(seg[:, 3] <= P)[0]
    if not len(hit):
        return None
    j = i0 + int(hit[0])
    s = s_pct / 100
    stop = P * (1 + s) if arriba else P * (1 - s)
    obj = P * (1 - s * rr) if arriba else P * (1 + s * rr)
    jf = j + VENTANA_OPERACION_H * 12
    for k in range(j, min(jf, len(velas))):
        _, o, h, l, c = velas[k]
        if (h >= stop) if arriba else (l <= stop):
            return {"R": -1.0, "t": int(velas[j, 0]), "motivo": "stop"}
        if k > j and ((l <= obj) if arriba else (h >= obj)):
            return {"R": float(rr), "t": int(velas[j, 0]), "motivo": "objetivo"}
    cierre = velas[min(jf, len(velas) - 1), 1]
    r = ((P - cierre) if arriba else (cierre - P)) / (P * s)
    return {"R": float(r), "t": int(velas[j, 0]), "motivo": "tiempo"}


def bootstrap_bloques(valores, bloques, n=10000, seed=7):
    import numpy as np
    rng = np.random.default_rng(seed)
    claves = sorted(set(bloques))
    por = {k: [v for v, b in zip(valores, bloques) if b == k] for k in claves}
    medias = np.empty(n)
    for i in range(n):
        elegido = rng.choice(len(claves), size=len(claves), replace=True)
        tot = [x for j in elegido for x in por[claves[j]]]
        medias[i] = np.mean(tot)
    media = float(np.mean(valores))
    lo, hi = np.percentile(medias, [2.5, 97.5])
    p = 2 * min((medias <= 0).mean(), (medias >= 0).mean())
    return media, float(lo), float(hi), float(min(1.0, max(p, 1 / n)))


def holm(ps):
    orden = sorted(range(len(ps)), key=lambda i: ps[i])
    ajust, previo = [0.0] * len(ps), 0.0
    for rango, i in enumerate(orden):
        previo = max(previo, min(1.0, (len(ps) - rango) * ps[i]))
        ajust[i] = previo
    return ajust


def analizar(cohortes, eventos, dir_velas):
    velas = {s: cargar_velas(dir_velas, s) for s in SIMBOLOS}
    modelos = {"COHORTES": deduplicar(cohortes), "EVENTOS": deduplicar(eventos)}
    filas, celdas = [], []
    for nombre, evs in modelos.items():
        for s in STOPS:
            for rr in RRS:
                rs, bl, lados, syms, ts = [], [], [], [], []
                n_cens = n_sin = 0
                for e in evs:
                    r = simular(e, velas[e["symbol"]], s, rr)
                    if r == "censurado":
                        n_cens += 1
                    elif r is None:
                        n_sin += 1
                    else:
                        rs.append(r["R"])
                        dia = datetime.fromtimestamp(r["t"] / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
                        bl.append(e["symbol"] + dia)
                        lados.append(e["lado"]); syms.append(e["symbol"]); ts.append(r["t"])
                celdas.append(dict(modelo=nombre, s=s, rr=rr, n=len(rs), cens=n_cens, sin_toque=n_sin,
                                   rs=rs, bl=bl, lados=lados, syms=syms, ts=ts, eventos=len(evs)))
    return modelos, celdas


def resumen(celdas):
    import numpy as np
    pend = []
    for c in celdas:
        if c["n"] < 5:
            c.update(media=None, lo=None, hi=None, p=1.0)
        else:
            c["media"], c["lo"], c["hi"], c["p"] = bootstrap_bloques(c["rs"], c["bl"])
        pend.append(c["p"])
    for c, ph in zip(celdas, holm(pend)):
        c["p_holm"] = ph
        if c["n"]:
            cost = COSTO_PB / 100 / c["s"]
            c["neto"] = None if c["media"] is None else c["media"] - cost
            c["gana"] = float(np.mean([r > 0 for r in c["rs"]]))
            c["nulo_gana"] = 1 / (1 + c["rr"])
    return celdas


if __name__ == "__main__":
    modo = sys.argv[1]
    if modo == "extraer-cohortes":
        json.dump(extraer_cohortes(), sys.stdout)
    elif modo == "extraer-eventos":
        json.dump(extraer_eventos(), sys.stdout)
    elif modo == "analizar":
        co = json.load(open(sys.argv[2]))
        ev = json.load(open(sys.argv[3]))
        _, cel = analizar(co, ev, sys.argv[4])
        cel = resumen(cel)
        json.dump(cel, open(sys.argv[5], "w"))
