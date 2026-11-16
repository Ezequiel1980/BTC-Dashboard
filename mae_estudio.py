#!/usr/bin/env python3
"""
mae_estudio.py — Fase 16, parte B: excursión adversa máxima (MAE) de las señales históricas antes de llegar al pool.

Implementa el registro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 16), escrito ANTES de medir. SOLO DESARROLLO: las señales del 2026-11-13 en adelante
(la reserva) se cuentan pero NO se miden. No simula ninguna regla ni calcula ningún R de una estrategia: mide cuánto se mueve el precio en contra de la
posición desde el llenado hasta lo primero entre el toque del pool objetivo y las 72 h, y cuánto cuesta sostener 72 h (comisiones + funding real).

    python3 mae_estudio.py [--real ...] [--archivo-real ...] [--sombra ...]
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import gestion_salidas_test as G
import sombra_evaluar as S

CORTE_DESARROLLO = int(datetime(2026, 11, 13, tzinfo=timezone.utc).timestamp())      # reserva: desde acá, no se mide
PERCENTILES = (50, 75, 80, 90, 95)
HORIZONTE_S = G.HORIZONTE_H * 3600
COMISIONES_PB = G.COSTO_ENTRADA_PB + G.COSTO_SALIDA_PB            # 7,5 pb entre entrada y salida (Fase 9)


def percentil(valores: Sequence[float], p: float) -> Optional[float]:
    """Percentil con interpolación lineal. None si no hay datos."""
    v = sorted(valores)
    if not v:
        return None
    k = (len(v) - 1) * p / 100.0
    i = int(k)
    return v[i] if i + 1 >= len(v) else v[i] + (v[i + 1] - v[i]) * (k - i)


def trayectoria(evento: Dict, velas: Sequence[Sequence[float]], ahora: int) -> Optional[Dict]:
    """
    Desde el llenado de la entrada (primera vela de 5 min que toca el nivel, dentro de las 4 h) hasta lo primero entre el toque del pool
    objetivo y las 72 h. MAE = mayor movimiento EN CONTRA (con el extremo de cada vela). La vela que toca el objetivo cuenta su propio extremo
    adverso (convención conservadora del simulador: lo malo primero). None si no se llenó o si las 72 h todavía no terminaron.
    """
    lado = 1 if evento["side"] == "long" else -1
    e, tg = evento["entry"], evento["target"]
    cerradas = [v for v in velas if v[0] + G.PASO_S <= ahora]
    idx, tope = None, evento["ts"] + G.VENTANA_ENTRADA_H * 3600
    for i, v in enumerate(cerradas):
        if v[0] < evento["ts"]:
            continue
        if v[0] >= tope:
            break
        if (v[3] <= e) if lado == 1 else (v[2] >= e):
            idx = i
            break
    if idx is None:
        return None
    t_fill = cerradas[idx][0]
    fin = idx + HORIZONTE_S // G.PASO_S
    if fin > len(cerradas):
        return {"en_curso": True}                            # las 72 h no terminaron: no se mide todavía
    mae, toque = 0.0, None
    for j in range(idx, fin):
        _, _, hi, lo, _ = cerradas[j]
        adverso = (e - lo) / e if lado == 1 else (hi - e) / e
        mae = max(mae, adverso)
        if (hi >= tg) if lado == 1 else (lo <= tg):
            toque = j
            break
    atr = evento.get("atr_pct") or 0.0
    return {"en_curso": False, "llego": toque is not None, "t_fill": t_fill,
            "horas_hasta_toque": round((cerradas[toque][0] - t_fill) / 3600, 2) if toque is not None else None,
            "mae_pct": round(100 * mae, 4), "mae_atr": round(mae / atr, 3) if atr > 0 else None,
            "dist_pool_pct": round(100 * abs(tg - e) / e, 3)}


def funding_pb(tasas: Sequence[Sequence[float]], t_ini: int, t_fin: int, lado: str) -> float:
    """Costo de funding, en pb del nocional, entre t_ini y t_fin (segundos). El corto COBRA si la tasa es positiva."""
    signo = 1.0 if lado == "long" else -1.0
    return sum(signo * r for t, r in tasas if t_ini <= t < t_fin) * 1e4


def bajar_funding(symbol: str, desde_s: int, hasta_s: int) -> List[List[float]]:
    """[(t_segundos, tasa)] de /fapi/v1/fundingRate (publico, sin clave)."""
    out: List[List[float]] = []
    cur = desde_s * 1000
    while cur < hasta_s * 1000:
        u = f"https://fapi.binance.com/fapi/v1/fundingRate?symbol={symbol}&startTime={cur}&limit=1000"
        lote = json.load(urllib.request.urlopen(u, timeout=30))
        if not lote:
            break
        out += [[x["fundingTime"] / 1000, float(x["fundingRate"])] for x in lote]
        cur = lote[-1]["fundingTime"] + 1
        if len(lote) < 1000:
            break
    return out


def resumen(medidas: Sequence[Dict]) -> Dict:
    """Percentiles de MAE (% y ATR) por grupo, y la fracción de eventos que un stop en cada percentil de los que llegaron habría sacado."""
    def pct(lista, campo):
        v = [m[campo] for m in lista if m.get(campo) is not None]
        return {"n": len(v), **{f"p{p}": (round(percentil(v, p), 3) if v else None) for p in PERCENTILES}}
    llegaron = [m for m in medidas if m["llego"]]
    no = [m for m in medidas if not m["llego"]]
    out = {"n_llenados_medidos": len(medidas), "llegaron_al_pool": len(llegaron), "no_llegaron": len(no),
           "tasa_de_llegada_a_72h": round(len(llegaron) / len(medidas), 3) if medidas else None,
           "mae_pct": {"llegaron": pct(llegaron, "mae_pct"), "no_llegaron": pct(no, "mae_pct"), "todos": pct(medidas, "mae_pct")},
           "mae_atr": {"llegaron": pct(llegaron, "mae_atr"), "no_llegaron": pct(no, "mae_atr"), "todos": pct(medidas, "mae_atr")},
           "horas_hasta_toque": pct(llegaron, "horas_hasta_toque"),
           "dist_al_pool_pct": pct(medidas, "dist_pool_pct")}
    barrido = {}
    for p in PERCENTILES:
        thr = percentil([m["mae_pct"] for m in llegaron], p)
        if thr is not None:
            barrido[f"stop_en_p{p}_de_los_que_llegaron"] = {
                "stop_pct": round(thr, 3),
                "fraccion_de_todos_los_eventos_con_mae_mayor": round(sum(1 for m in medidas if m["mae_pct"] >= thr) / len(medidas), 3)}
    out["fraccion_barrida_por_un_stop_en_cada_percentil"] = barrido
    return out


def costos_en_r(medidas: Sequence[Dict], funding_por_evento: Sequence[float]) -> Dict:
    """Costo de sostener 72 h en R, para un stop justo en cada percentil del MAE de los que llegaron: comisiones, funding mediano y total."""
    llegaron = [m for m in medidas if m["llego"]]
    f = sorted(funding_por_evento)
    fmed = percentil(f, 50) if f else None
    out = {"funding_72h_pb": {"n": len(f), "p25": percentil(f, 25), "mediana": fmed, "p75": percentil(f, 75)}, "por_percentil_de_stop": {}}
    for p in PERCENTILES:
        thr = percentil([m["mae_pct"] for m in llegaron], p)
        if not thr:
            continue
        stop_pb = thr * 100.0
        out["por_percentil_de_stop"][f"p{p}"] = {
            "stop_pct": round(thr, 3), "comisiones_r": round(COMISIONES_PB / stop_pb, 3),
            "funding_r_mediano": round(fmed / stop_pb, 3) if fmed is not None else None,
            "total_r_mediano": round((COMISIONES_PB + (fmed or 0.0)) / stop_pb, 3)}
    return out


def senales_de_desarrollo(filas: Sequence[Dict]) -> Dict:
    """Extracción de la Fase 8 (más el filtro de liquidez de la Fase 9) con sólo las filas ANTERIORES al corte: la reserva no se toca."""
    dev, reserva_filas = [], 0
    for f in filas:
        if G._ts(f["ts"]) >= CORTE_DESARROLLO:
            reserva_filas += 1
            continue
        if any(str(r).startswith("liquidez") for r in f.get("rechazos") or []):
            continue
        dev.append(f)
    simbolos = sorted({f["symbol"] for f in dev})
    senales = G.extraer_senales(dev, simbolos)
    por_clave = {(f["symbol"], G._ts(f["ts"])): f for f in dev}
    for s in senales:
        ctx = (por_clave.get((s["symbol"], s["ts"])) or {}).get("context") or {}
        s["atr_pct"] = ((ctx.get("volatilidad") or {}).get("atr_pct") or 0) / 100.0
    return {"senales": senales, "filas_reserva_sin_abrir": reserva_filas}


def main(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--real", default="~/liq-collector/bot_decisiones.jsonl")
    ap.add_argument("--archivo-real", default="~/liq-archivo/bot_decisiones_*.jsonl.gz")
    ap.add_argument("--sombra", default="~/liq-sombra/sombra_archivo.jsonl")
    ap.add_argument("--salida", default=str(Path(__file__).parent / "investigacion" / "mae_resultado.json"))
    a = ap.parse_args(argv[1:])
    rutas = [Path(os.path.expanduser(a.real))] + [Path(p) for p in sorted(glob.glob(os.path.expanduser(a.archivo_real)))] \
        + [Path(os.path.expanduser(a.sombra))]
    filas = S.cargar_filas(rutas)
    ex = senales_de_desarrollo(filas)
    senales = ex["senales"]
    ahora = int(datetime.now(timezone.utc).timestamp())
    por_sym: Dict[str, List[Dict]] = defaultdict(list)
    for s in senales:
        por_sym[s["symbol"]].append(s)
    velas = S.velas_de(por_sym, ahora) if senales else {}
    evs = S.eventos(senales, velas, ahora)
    llenados = [e for e in evs if e["llenado"] is True]
    medidas, fund = [], []
    cache_f: Dict[str, list] = {}
    for e in llenados:
        t = trayectoria(e, velas.get(e["symbol"], []), ahora)
        if not t or t.get("en_curso"):
            continue
        medidas.append({**t, "symbol": e["symbol"], "side": e["side"]})
        if e["symbol"] not in cache_f:
            cache_f[e["symbol"]] = bajar_funding(e["symbol"], min(x["ts"] for x in por_sym[e["symbol"]]) - 3600,
                                                 min(ahora, max(x["ts"] for x in por_sym[e["symbol"]]) + HORIZONTE_S + 3600))
        fund.append(funding_pb(cache_f[e["symbol"]], t["t_fill"], t["t_fill"] + HORIZONTE_S, e["side"]))
    res = {
        "desarrollo_hasta": datetime.fromtimestamp(CORTE_DESARROLLO, timezone.utc).strftime("%Y-%m-%d"),
        "senales_desarrollo": len(senales), "eventos": len(evs), "eventos_llenados": len(llenados),
        "eventos_no_llenados": sum(1 for e in evs if e["llenado"] is False),
        "filas_de_la_reserva_sin_abrir": ex["filas_reserva_sin_abrir"],
        "por_moneda_eventos_llenados_medidos": dict(sorted(defaultdict(int, {k: sum(1 for m in medidas if m["symbol"] == k) for k in {m["symbol"] for m in medidas}}).items(), key=lambda kv: -kv[1])),
        "mae": resumen(medidas), "costos": costos_en_r(medidas, fund),
    }
    Path(a.salida).write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(res, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
