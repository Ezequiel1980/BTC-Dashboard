#!/usr/bin/env python3
"""
gestion_salidas_test.py — Fase 8: ¿alguna regla de stop/salida mejora a la actual?

Implementa el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 8, commit
anterior a la primera corrida). Reproduce las señales del bot contra velas de
5 minutos con seis reglas fijas y compara cada una contra B0, la que corre hoy.

    python3 gestion_salidas_test.py ~/liq-collector/bot_decisiones.jsonl

Convenciones (todas fijadas de antemano, y conservadoras):
  - una vela que toca el stop y el objetivo a la vez cuenta como STOP;
  - un cambio de stop a la entrada rige desde la vela SIGUIENTE a la que lo
    disparó (no se sabe el orden dentro de la vela);
  - la entrada se busca desde la vela siguiente a la de la señal.
"""

from __future__ import annotations

import json
import math
import random
import sys
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

PISO_STOP = 0.00375          # el piso del bot (BOT_MIN_STOP_PCT)
RR_MIN = 3.0
VENTANA_ENTRADA_H = 4
HORIZONTE_H = 72
HUECO_NUEVA_SENAL_H = 12
COSTO_ENTRADA_PB = 2.0       # maker
COSTO_SALIDA_PB = 5.5        # taker, sobre la fracción que sale
PASO_S = 300                 # velas de 5 minutos

REGLAS = ("B0", "W75", "W100", "M15", "M20", "P20")
STOP_ANCHO = {"W75": 0.0075, "W100": 0.0100}
# Fase 9: el stop ancho en múltiplos de ATR 1h, no en % fijo (en un activo volátil
# 0,75% es menos de un ATR). 1,6 y 2,1 ATR equivalen a W75 y W100 en BTC/ETH.
STOP_ATR = {"WA16": 1.6, "WA21": 2.1}
REGLAS_F9 = ("B0", "WA16", "WA21", "M15", "M20", "P20")
DISPARO_BE = {"M15": 1.5, "M20": 2.0, "P20": 2.0}


def _ts(s: str) -> int:
    return int(datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")
               .replace(tzinfo=timezone.utc).timestamp())


# --- Señales ---------------------------------------------------------------

def extraer_senales(filas: Sequence[Dict], simbolos: Sequence[str],
                    rr_min: float = RR_MIN) -> List[Dict]:
    """
    Primera fila de cada (símbolo, lado, nivel objetivo) con V1 aprobada y
    R:R >= 3. Una fila del mismo nivel que reaparece tras HUECO horas sin
    verse es una señal nueva: el bot la habría vuelto a armar.
    """
    ultimo_visto: Dict[tuple, int] = {}
    out: List[Dict] = []
    for f in sorted(filas, key=lambda x: x["ts"]):
        if f.get("symbol") not in simbolos or f.get("setup") != "A":
            continue
        ctx = f.get("context") or {}
        if not (ctx.get("variantes") or {}).get("V1"):
            continue
        if (f.get("rr") or 0) < rr_min or not f.get("targets"):
            continue
        if f.get("entry_type") != "limit":
            continue
        nivel = ctx.get("nivel_objetivo")
        if nivel is None:
            continue
        clave = (f["symbol"], f["side"], round(float(nivel), 6))
        t = _ts(f["ts"])
        previo = ultimo_visto.get(clave)
        ultimo_visto[clave] = t
        if previo is not None and t - previo <= HUECO_NUEVA_SENAL_H * 3600:
            continue
        out.append({
            "symbol": f["symbol"], "side": f["side"], "ts": t,
            "entry": float(f["entry"]), "stop": float(f["stop"]),
            "target": float(f["targets"][0]),
        })
    return out


# --- Simulación ------------------------------------------------------------

def simular(senal: Dict, velas: Sequence[Sequence[float]], regla: str, *,
            extra_salida_pb: float = 0.0, extra_stop_pb: float = 0.0,
            mult_costo: float = 1.0, rr_min: float = RR_MIN) -> Dict:
    """
    `velas`: [t_apertura_s, open, high, low, close], ordenadas, de 5 minutos.
    Devuelve {"llenado": bool, "r": float (neto de costos, 0 si no operó),
    "motivo": str}.

    Costos extra, por señal (Fase 9): `extra_salida_pb` se suma a cada salida
    (el spread de la señal) y `extra_stop_pb` a la fracción que sale por stop o
    break-even (deslizamiento). `mult_costo` multiplica el costo total.
    """
    if regla not in REGLAS and regla not in STOP_ATR:
        raise ValueError(regla)
    s = 1 if senal["side"] == "long" else -1
    e, tg = senal["entry"], senal["target"]
    if (tg - e) * s <= 0 or e <= 0:
        return {"llenado": False, "r": 0.0, "motivo": "señal inválida"}

    d0 = abs(e - senal["stop"]) / e
    if regla in STOP_ANCHO:
        d = max(d0, STOP_ANCHO[regla])
    elif regla in STOP_ATR:
        atr = senal.get("atr_pct")
        if not atr:
            return {"llenado": False, "r": 0.0, "motivo": "sin ATR"}
        d = max(d0, STOP_ATR[regla] * atr)
    else:
        d = max(d0, PISO_STOP)
        if abs(tg - e) / (e * d) < rr_min:
            return {"llenado": False, "r": 0.0, "motivo": "R:R < 3 tras el piso"}
    riesgo = e * d
    stop = e - s * riesgo

    # Primera vela posible: la siguiente a la señal.
    i = 0
    while i < len(velas) and velas[i][0] < senal["ts"]:
        i += 1
    tope_fill = senal["ts"] + VENTANA_ENTRADA_H * 3600
    idx = None
    while i < len(velas) and velas[i][0] < tope_fill:
        _, _, hi, lo, _ = velas[i]
        if (lo <= e) if s == 1 else (hi >= e):
            idx = i
            break
        i += 1
    if idx is None:
        return {"llenado": False, "r": 0.0, "motivo": "no se llenó"}

    k = DISPARO_BE.get(regla)
    disparo = None if k is None else e + s * k * riesgo
    stop_act = stop
    restante = 1.0
    bruto = 0.0
    salidas = 0.0            # fracción total que salió (para el costo)
    frac_stop = 0.0          # la parte que salió por stop o break-even
    armado = False
    motivo = "horizonte"
    fin = min(len(velas), idx + HORIZONTE_H * 3600 // PASO_S)
    j_salida = fin - 1       # vela de la salida (para el seguimiento; no cambia ningún resultado)

    def sale(precio: float, frac: float) -> None:
        nonlocal bruto, restante, salidas
        bruto += frac * s * (precio - e) / riesgo
        restante -= frac
        salidas += frac

    for j in range(idx, fin):
        _, _, hi, lo, cl = velas[j]
        if (lo <= stop_act) if s == 1 else (hi >= stop_act):
            motivo = "stop" if stop_act != e else "entrada"
            frac_stop = restante
            sale(stop_act, restante)
            j_salida = j
            break
        ext = hi if s == 1 else lo
        if disparo is not None and not armado and ((ext >= disparo) if s == 1 else (ext <= disparo)):
            armado = True
            if regla == "P20":
                sale(disparo, 0.5)
        if (ext >= tg) if s == 1 else (ext <= tg):
            motivo = "objetivo"
            sale(tg, restante)
            j_salida = j
            break
        if armado:
            stop_act = e
    else:
        sale(velas[fin - 1][4], restante)

    costo_pb = mult_costo * (COSTO_ENTRADA_PB
                             + (COSTO_SALIDA_PB + extra_salida_pb) * salidas
                             + extra_stop_pb * frac_stop)
    r = bruto - (costo_pb / 1e4) / d
    return {"llenado": True, "r": r, "motivo": motivo, "t_fill": velas[idx][0], "t_salida": velas[j_salida][0],
            "riesgo_pct": d}


# --- Estadística -----------------------------------------------------------

def contraste_dias(dif_por_dia: Dict[str, float], n_senales: int,
                   n_perm: int = 10000, semilla: int = 20261112) -> Dict:
    """
    Media de la diferencia por señal y p unilateral por inversión de signo de
    las sumas diarias. Las señales de un mismo día no son independientes: el
    día es la unidad que se invierte.
    """
    dias = sorted(dif_por_dia)
    sumas = [dif_por_dia[d] for d in dias]
    if not sumas or n_senales == 0:
        return {"media": 0.0, "p": 1.0, "n_dias": 0}
    obs = sum(sumas) / n_senales
    rng = random.Random(semilla)
    mayores = 0
    for _ in range(n_perm):
        tot = sum(x if rng.random() < 0.5 else -x for x in sumas)
        if tot / n_senales >= obs - 1e-12:
            mayores += 1
    return {"media": obs, "p": (mayores + 1) / (n_perm + 1), "n_dias": len(dias)}


def evaluar(resultados: Dict[str, List[float]], dias: List[str],
            reglas: Sequence[str] = REGLAS) -> Dict[str, Dict]:
    """
    `resultados[regla]` = R por señal (0 si no operó), alineado con `dias`.
    Aplica las cuatro condiciones del preregistro a cada alternativa a B0.
    """
    n = len(dias)
    base = resultados["B0"]
    mediana = sorted(set(dias))[len(set(dias)) // 2] if dias else ""
    out: Dict[str, Dict] = {}
    for regla in reglas:
        r = resultados[regla]
        info = {
            "r_medio": sum(r) / n if n else 0.0,
            "acierto": (sum(1 for x in r if x > 0) / max(1, sum(1 for x in r if x != 0))),
            "operadas": sum(1 for x in r if x != 0),
        }
        if regla != "B0":
            por_dia: Dict[str, float] = defaultdict(float)
            for x, b, d in zip(r, base, dias):
                por_dia[d] += x - b
            c = contraste_dias(por_dia, n)
            mitad_a = [x - b for x, b, d in zip(r, base, dias) if d < mediana]
            mitad_b = [x - b for x, b, d in zip(r, base, dias) if d >= mediana]
            ma = sum(mitad_a) / len(mitad_a) if mitad_a else 0.0
            mb = sum(mitad_b) / len(mitad_b) if mitad_b else 0.0
            cond = {
                "1_mejora>=+0.15R": c["media"] >= 0.15,
                "2_p<0.01": c["p"] < 0.01,
                "3_r_medio>0": info["r_medio"] > 0,
                "4_ambas_mitades": ma > 0 and mb > 0,
            }
            info.update({"dif_media": c["media"], "p": c["p"], "n_dias": c["n_dias"],
                         "mitad_1": ma, "mitad_2": mb, "condiciones": cond,
                         "pasa": all(cond.values())})
        out[regla] = info
    return out


# --- Datos y corrida -------------------------------------------------------

def bajar_velas(symbol: str, desde_s: int, hasta_s: int, cache: Path) -> List[List[float]]:
    cache.mkdir(parents=True, exist_ok=True)
    ruta = cache / f"velas5m_{symbol}.json"
    velas: List[List[float]] = []
    if ruta.exists():
        velas = json.loads(ruta.read_text())
    if velas and velas[0][0] <= desde_s and velas[-1][0] >= hasta_s - PASO_S:
        return [v for v in velas if desde_s <= v[0] <= hasta_s]
    velas = []
    cur = desde_s * 1000
    while cur < hasta_s * 1000:
        u = (f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=5m"
             f"&startTime={cur}&limit=1500")
        k = json.load(urllib.request.urlopen(u, timeout=30))
        if not k:
            break
        velas += [[x[0] / 1000, float(x[1]), float(x[2]), float(x[3]), float(x[4])] for x in k]
        cur = k[-1][0] + 300_000
        if len(k) < 1500:
            break
    ruta.write_text(json.dumps(velas))
    return [v for v in velas if desde_s <= v[0] <= hasta_s]


def main(argv: List[str]) -> int:
    ruta = Path(argv[1] if len(argv) > 1 else "~/liq-collector/bot_decisiones.jsonl").expanduser()
    filas = [json.loads(l) for l in ruta.read_text().splitlines() if l.strip()]
    cache = Path(__file__).parent / "investigacion" / "cache"
    ahora = int(datetime.now(timezone.utc).timestamp())

    reporte: Dict[str, Dict] = {}
    for nombre, simbolos in (("PRINCIPAL (BTC+ETH)", ["BTCUSDT", "ETHUSDT"]),
                             ("ROBUSTEZ (resto de símbolos)", None)):
        if simbolos is None:
            simbolos = sorted({f["symbol"] for f in filas} - {"BTCUSDT", "ETHUSDT"})
        senales = extraer_senales(filas, simbolos)
        if not senales:
            continue
        por_simbolo = defaultdict(list)
        for sg in senales:
            por_simbolo[sg["symbol"]].append(sg)
        res = {r: [] for r in REGLAS}
        dias: List[str] = []
        for sym, lista in sorted(por_simbolo.items()):
            ini = min(x["ts"] for x in lista)
            fin = min(ahora, max(x["ts"] for x in lista) + (HORIZONTE_H + VENTANA_ENTRADA_H + 1) * 3600)
            velas = bajar_velas(sym, ini - 600, fin, cache)
            for sg in lista:
                dias.append(datetime.fromtimestamp(sg["ts"], timezone.utc).strftime("%Y-%m-%d"))
                for r in REGLAS:
                    res[r].append(simular(sg, velas, r)["r"])
        ev = evaluar(res, dias)
        reporte[nombre] = {"n_senales": len(dias), "dias_distintos": len(set(dias)), "reglas": ev}

        print(f"\n=== {nombre}: {len(dias)} señales en {len(set(dias))} días ===")
        print(f"{'regla':5} {'operadas':>8} {'acierto':>8} {'R medio':>8} {'Δ vs B0':>8} {'p':>7} "
              f"{'mitad1':>7} {'mitad2':>7}  pasa")
        for r in REGLAS:
            x = ev[r]
            if r == "B0":
                print(f"{r:5} {x['operadas']:>8} {x['acierto']:>7.0%} {x['r_medio']:>+8.3f}")
            else:
                print(f"{r:5} {x['operadas']:>8} {x['acierto']:>7.0%} {x['r_medio']:>+8.3f} "
                      f"{x['dif_media']:>+8.3f} {x['p']:>7.4f} {x['mitad_1']:>+7.3f} "
                      f"{x['mitad_2']:>+7.3f}  {'SI' if x['pasa'] else 'no'}")

    destino = Path(__file__).parent / "investigacion" / "gestion_salidas_resultado.json"
    destino.write_text(json.dumps(reporte, indent=2, default=float))
    print(f"\nGuardado en {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
