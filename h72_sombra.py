#!/usr/bin/env python3
"""
h72_sombra.py — Fase 16: el setup H72 en SOMBRA (sin dinero). Implementa el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md
("Fase 16 — Setup H72 en sombra", 2026-11-16), escrito y commiteado ANTES de registrar la primera señal.

    python3 h72_sombra.py registrar       # cron: agrega a ~/liq-sombra/h72_sombra.jsonl lo que haya de nuevo
    python3 h72_sombra.py conteos         # sólo conteos (eventos, llenados, no llenados): ningún R
    python3 h72_sombra.py --futilidad     # la ÚNICA mirada de futilidad, a los 60 eventos llenados
    python3 h72_sombra.py --evaluar       # la evaluación única (se niega antes de 150 eventos, 60 días y 2027-02-01)

Sólo AGREGA a su archivo: nunca modifica una fila, ni toca el bot (config v8), la sombra de la Fase 9 ni el paper.
Filas: `evento` (se abre con la primera señal y queda congelado), `llenado` (cuando se sabe) y `resolucion` (a las 72 h del llenado, con el
R neto del evento y el de su control emparejado).
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import random
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

import gestion_salidas_test as G
import mae_estudio as M
import sombra_evaluar as S

# --- Preregistro (no se tunea) ----------------------------------------------------------------
SEMILLA = 20261116
N_CONTROLES = 200
K_ATR = 3.2
PISO_STOP = G.PISO_STOP                                      # 0,375% del precio
INICIO = int(datetime(2026, 11, 17, tzinfo=timezone.utc).timestamp())
EVENTOS_MIN = 150
DIAS_MIN = 60
LADO_MIN = 40
TOPE_POR_MONEDA = 22
FECHA_MIN = datetime(2027, 2, 1, tzinfo=timezone.utc)
FUTILIDAD_N = 60
SIMBOLOS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "NEARUSDT", "HYPEUSDT", "AAVEUSDT", "ARBUSDT", "XAUTUSDT",
            "ZECUSDT", "RUNEUSDT"]
HORIZONTE_VELAS = G.HORIZONTE_H * 3600 // G.PASO_S           # 864 velas de 5 min = 72 h
COSTO_ENTRADA_PB, COSTO_SALIDA_PB, SLIP_STOP_FRAC_ATR = G.COSTO_ENTRADA_PB, G.COSTO_SALIDA_PB, S.SLIP_STOP_FRAC_ATR
P_CORTE = 0.01
MIN_R = 0.15

DIR_SOMBRA = Path(os.path.expanduser(os.environ.get("H72_DIR", "~/liq-sombra")))
ARCHIVO = DIR_SOMBRA / "h72_sombra.jsonl"


# --- Simulación ---------------------------------------------------------------------------------

def parametros(entry: float, atr_pct: float, lado: str) -> Dict:
    """Stop a K×ATR 1h de la entrada (piso 0,375%). Devuelve el stop en precio y en fracción."""
    s = 1 if lado == "long" else -1
    d = max(K_ATR * atr_pct, PISO_STOP)
    return {"stop_pct": d, "stop": entry * (1 - s * d)}


def recorrer(lado: str, stop: float, target: float, velas: Sequence[Sequence[float]], idx: int):
    """Desde la vela `idx` (la del llenado o de la entrada): stop primero, luego objetivo; si no, el cierre de la vela 72 h. (precio, motivo, j)."""
    s = 1 if lado == "long" else -1
    fin = idx + HORIZONTE_VELAS
    for j in range(idx, fin):
        _, _, hi, lo, _ = velas[j]
        if (lo <= stop) if s == 1 else (hi >= stop):
            return stop, "stop", j
        if (hi >= target) if s == 1 else (lo <= target):
            return target, "objetivo", j
    return velas[fin - 1][4], "tiempo", fin - 1


def costo_pb(motivo: str, spread_bp: float, atr_pct: float, funding_pb: float, mult: float = 1.0) -> float:
    """Comisiones + spread + deslizamiento del stop (x mult) + funding (el que se COBRA, negativo, no se multiplica)."""
    base = COSTO_ENTRADA_PB + COSTO_SALIDA_PB + spread_bp + (SLIP_STOP_FRAC_ATR * atr_pct * 1e4 if motivo == "stop" else 0.0)
    return mult * base + (mult * funding_pb if funding_pb > 0 else funding_pb)


def resultado(lado: str, entry: float, stop: float, target: float, velas, idx: int, atr_pct: float, spread_bp: float,
              tasas: Sequence[Sequence[float]]) -> Dict:
    """R neto (normal y con costo al doble) de entrar en `entry` en la vela `idx`."""
    s = 1 if lado == "long" else -1
    salida, motivo, j = recorrer(lado, stop, target, velas, idx)
    riesgo = abs(entry - stop)
    bruto = s * (salida - entry) / riesgo
    t_ini, t_fin = int(velas[idx][0]), int(velas[j][0]) + G.PASO_S
    f = M.funding_pb(tasas, t_ini, t_fin, lado)
    d = riesgo / entry
    return {"salida": motivo, "t_salida": t_fin, "r_bruto": bruto, "funding_pb": f,
            "r_neto": bruto - costo_pb(motivo, spread_bp, atr_pct, f, 1.0) / 1e4 / d,
            "r_neto_costo_x2": bruto - costo_pb(motivo, spread_bp, atr_pct, f, 2.0) / 1e4 / d,
            "costo_pb": costo_pb(motivo, spread_bp, atr_pct, f, 1.0), "stop_dist": d}


def semana_de(t: int) -> int:
    """Lunes 00:00 UTC de la semana que contiene `t` (segundos)."""
    dt = datetime.fromtimestamp(t, timezone.utc)
    lunes = (dt - timedelta(days=dt.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(lunes.timestamp())


def controles(ev: Dict, velas: Sequence[Sequence[float]], tasas: Sequence[Sequence[float]], n: int = N_CONTROLES) -> Optional[Dict]:
    """
    N entradas al azar en la misma moneda, lado y semana UTC, con la misma distancia de stop y de objetivo (en %) y salida a 72 h.
    El generador se siembra con SEMILLA y el id del evento: determinista. Devuelve el promedio de R neto de las N.
    """
    s = 1 if ev["side"] == "long" else -1
    w0 = semana_de(ev["t0"])
    cand = [i for i, v in enumerate(velas) if w0 <= v[0] < w0 + 7 * 86400 and i + HORIZONTE_VELAS <= len(velas)]
    if not cand:
        return None
    rng = random.Random(f"{SEMILLA}|{ev['id']}")
    elegidos = rng.sample(cand, n) if len(cand) >= n else [rng.choice(cand) for _ in range(n)]
    r1, r2 = [], []
    for i in elegidos:
        e = velas[i][1]
        stop, target = e * (1 - s * ev["stop_pct"]), e * (1 + s * ev["target_pct"])
        x = resultado(ev["side"], e, stop, target, velas, i, ev["atr_pct"], ev["spread_bp"], tasas)
        r1.append(x["r_neto"])
        r2.append(x["r_neto_costo_x2"])
    return {"n": len(elegidos), "semana": w0, "r_neto_medio": sum(r1) / len(r1), "r_neto_medio_costo_x2": sum(r2) / len(r2)}


# --- Señales y eventos -----------------------------------------------------------------------------

def senales(filas: Sequence[Dict]) -> List[Dict]:
    """Extracción de la Fase 8 + filtro de liquidez de la Fase 9, sobre las filas desde INICIO, para los 12 símbolos."""
    desde = [f for f in filas if G._ts(f["ts"]) >= INICIO and f.get("symbol") in SIMBOLOS
             and not any(str(r).startswith("liquidez") for r in f.get("rechazos") or [])]
    out = G.extraer_senales(desde, SIMBOLOS)
    por = {(f["symbol"], G._ts(f["ts"])): f for f in desde}
    for sg in out:
        ctx = (por.get((sg["symbol"], sg["ts"])) or {}).get("context") or {}
        sg["atr_pct"] = ((ctx.get("volatilidad") or {}).get("atr_pct") or 0) / 100.0
        sg["spread_bp"] = ((ctx.get("liquidez") or {}).get("spread_pct") or 0) * 100.0
    return out


def _leer() -> List[Dict]:
    out = []
    if ARCHIVO.exists():
        for ln in ARCHIVO.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(ln))
            except ValueError:
                pass
    return out


def _agregar(filas: Sequence[Dict]) -> None:
    if not filas:
        return
    DIR_SOMBRA.mkdir(parents=True, exist_ok=True)
    with open(ARCHIVO, "a", encoding="utf-8", newline="\n") as f:
        for r in filas:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _indice_llenado(ev: Dict, cerradas: Sequence[Sequence[float]]) -> Optional[int]:
    lado = 1 if ev["side"] == "long" else -1
    tope = ev["t0"] + G.VENTANA_ENTRADA_H * 3600
    for i, v in enumerate(cerradas):
        if v[0] < ev["t0"]:
            continue
        if v[0] >= tope:
            return None
        if (v[3] <= ev["entry"]) if lado == 1 else (v[2] >= ev["entry"]):
            return i
    return None


def cargar_filas_decisiones() -> List[Dict]:
    real = Path(os.path.expanduser("~/liq-collector/bot_decisiones.jsonl"))
    arch = [Path(p) for p in sorted(glob.glob(os.path.expanduser("~/liq-archivo/bot_decisiones_*.jsonl.gz")))]
    sombra = Path(os.path.expanduser("~/liq-sombra/sombra_archivo.jsonl"))
    return S.cargar_filas([real] + arch + [sombra])


def registrar(ahora: Optional[int] = None, filas: Optional[Sequence[Dict]] = None, velas_fn=None,
              funding_fn: Optional[Callable] = None) -> Dict:
    """Agrega lo nuevo (idempotente): eventos abiertos, llenados conocidos y resoluciones a las 72 h."""
    ahora = ahora or int(datetime.now(timezone.utc).timestamp())
    filas = cargar_filas_decisiones() if filas is None else filas
    sg = senales(filas)
    previas = _leer()
    ids_evento = {r["id"] for r in previas if r["tipo"] == "evento"}
    ids_llenado = {r["id"] for r in previas if r["tipo"] == "llenado"}
    ids_resuelto = {r["id"] for r in previas if r["tipo"] == "resolucion"}
    por_sym: Dict[str, List[Dict]] = defaultdict(list)
    for x in sg:
        por_sym[x["symbol"]].append(x)
    velas = (velas_fn or S.velas_de)(por_sym, ahora) if sg else {}
    evs = S.eventos(sg, velas, ahora)
    funding_fn = funding_fn or M.bajar_funding
    cache_f: Dict[str, list] = {}
    nuevas: List[Dict] = []
    iso = datetime.fromtimestamp(ahora, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    for e in evs:
        id_ = f"{e['symbol']}|{e['side']}|{e['t0']}"
        e = {**e, "id": id_}
        atr = e.get("atr_pct") or 0.0
        if id_ not in ids_evento:
            p = parametros(e["entry"], atr, e["side"]) if atr > 0 else None
            nuevas.append({"tipo": "evento", "id": id_, "symbol": e["symbol"], "side": e["side"], "t0": e["t0"], "entry": e["entry"],
                           "target": e["target"], "atr_pct": atr, "spread_bp": e.get("spread_bp", 0.0),
                           "stop_pct": p["stop_pct"] if p else None, "stop": p["stop"] if p else None,
                           "target_pct": abs(e["target"] - e["entry"]) / e["entry"], "k_atr": K_ATR,
                           "invalido": None if p else "sin ATR", "registrado": iso})
            ids_evento.add(id_)
        if e["llenado"] is not None and id_ not in ids_llenado:
            nuevas.append({"tipo": "llenado", "id": id_, "llenado": bool(e["llenado"]), "registrado": iso})
            ids_llenado.add(id_)
        if e["llenado"] is True and id_ not in ids_resuelto and atr > 0:
            cerradas = [v for v in velas.get(e["symbol"], []) if v[0] + G.PASO_S <= ahora]
            idx = _indice_llenado({**e, "entry": e["entry"]}, cerradas)
            if idx is None or idx + HORIZONTE_VELAS > len(cerradas):
                continue                                           # las 72 h todavía no terminaron
            if e["symbol"] not in cache_f:
                cache_f[e["symbol"]] = funding_fn(e["symbol"], int(cerradas[0][0]) - 3600, ahora)
            tasas = cache_f[e["symbol"]]
            p = parametros(e["entry"], atr, e["side"])
            ev = {**e, "stop_pct": p["stop_pct"], "target_pct": abs(e["target"] - e["entry"]) / e["entry"],
                  "spread_bp": e.get("spread_bp", 0.0)}
            x = resultado(e["side"], e["entry"], p["stop"], e["target"], cerradas, idx, atr, ev["spread_bp"], tasas)
            c = controles(ev, cerradas, tasas)
            nuevas.append({"tipo": "resolucion", "id": id_, "t_fill": int(cerradas[idx][0]), **x,
                           "llego_al_pool": x["salida"] == "objetivo", "control": c, "registrado": iso})
            ids_resuelto.add(id_)
    _agregar(nuevas)
    return {"agregadas": len(nuevas)}


def conteos() -> Dict:
    """Sólo conteos: ningún R."""
    f = _leer()
    ev = {r["id"]: r for r in f if r["tipo"] == "evento"}
    ll = {r["id"]: r["llenado"] for r in f if r["tipo"] == "llenado"}
    res = {r["id"] for r in f if r["tipo"] == "resolucion"}
    return {"eventos": len(ev), "llenados": sum(1 for v in ll.values() if v), "no_llenados": sum(1 for v in ll.values() if not v),
            "en_curso": len(ev) - len(ll), "resueltos": len(res),
            "por_lado_llenados": {lado: sum(1 for i, v in ll.items() if v and ev[i]["side"] == lado) for lado in ("long", "short")}}


# --- Evaluación ----------------------------------------------------------------------------------------

def p_inversion(sumas: Sequence[float], reps: int = 20000, semilla: int = SEMILLA) -> float:
    """p unilateral (H0: media <= 0) por inversión de signo de las sumas diarias. Determinista."""
    obs = sum(sumas)
    rng = random.Random(semilla)
    mayores = sum(1 for _ in range(reps) if sum(x if rng.random() < 0.5 else -x for x in sumas) >= obs - 1e-12)
    return (1 + mayores) / (reps + 1)


def _dia(t: int) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")


def resueltos() -> List[Dict]:
    f = _leer()
    ev = {r["id"]: r for r in f if r["tipo"] == "evento" and not r.get("invalido")}
    out = []
    for r in f:
        if r["tipo"] == "resolucion" and r["id"] in ev and r.get("control"):
            out.append({**ev[r["id"]], **{k: v for k, v in r.items() if k not in ("tipo", "id", "registrado")}})
    return sorted(out, key=lambda e: e["t0"])


def aplicar_tope(evs: Sequence[Dict], tope: int = TOPE_POR_MONEDA) -> List[Dict]:
    por: Dict[str, List[Dict]] = defaultdict(list)
    for e in sorted(evs, key=lambda x: x["t0"]):
        por[e["symbol"]].append(e)
    return sorted([e for lista in por.values() for e in lista[:tope]], key=lambda e: e["t0"])


def criterios(evs: Sequence[Dict]) -> Dict:
    """Las condiciones 1 a 4 del preregistro sobre un conjunto de eventos."""
    if not evs:
        return {"n": 0}
    r = [e["r_neto"] for e in evs]
    dif = [e["r_neto"] - e["control"]["r_neto_medio"] for e in evs]
    dias: Dict[str, List[int]] = defaultdict(list)
    for i, e in enumerate(evs):
        dias[_dia(e["t0"])].append(i)
    sr = [sum(r[i] for i in idx) for idx in dias.values()]
    sd = [sum(dif[i] for i in idx) for idx in dias.values()]
    corte = sorted(e["t0"] for e in evs)[len(evs) // 2]
    mit = [[i for i, e in enumerate(evs) if (e["t0"] < corte) == (k == 0)] for k in (0, 1)]
    media = lambda xs: sum(xs) / len(xs) if xs else None
    out = {"n": len(evs), "dias": len(dias),
           "r_neto_medio": media(r), "p_contra_cero": p_inversion(sr),
           "dif_vs_control_media": media(dif), "p_vs_control": p_inversion(sd),
           "mitades": [{"r_medio": media([r[i] for i in m]), "dif_media": media([dif[i] for i in m]), "n": len(m)} for m in mit],
           "r_neto_medio_costo_x2": media([e["r_neto_costo_x2"] for e in evs])}
    c = out
    out["condiciones"] = {
        "1_R>=0,15_y_p<0,01": c["r_neto_medio"] >= MIN_R and c["p_contra_cero"] < P_CORTE,
        "2_supera_al_control_p<0,01": c["dif_vs_control_media"] > 0 and c["p_vs_control"] < P_CORTE,
        "3_positivo_en_las_dos_mitades": all((m["r_medio"] or 0) > 0 and (m["dif_media"] or 0) > 0 for m in out["mitades"]),
        "4_R>0_con_costo_x2": c["r_neto_medio_costo_x2"] > 0}
    out["pasa"] = all(out["condiciones"].values())
    return out


def evaluar(ahora: Optional[datetime] = None, forzar: bool = False) -> Dict:
    ahora = ahora or datetime.now(timezone.utc)
    base = aplicar_tope(resueltos())
    lados = {lado: [e for e in base if e["side"] == lado] for lado in ("long", "short")}
    dias = {_dia(e["t0"]) for e in base}
    listo = len(base) >= EVENTOS_MIN and len(dias) >= DIAS_MIN and ahora >= FECHA_MIN
    if not listo and not forzar:
        return {"evaluado": False, "motivo": f"se necesitan {EVENTOS_MIN} eventos llenados tras el tope ({len(base)}), {DIAS_MIN} días ({len(dias)}) "
                                              f"y llegar al {FECHA_MIN:%Y-%m-%d}"}
    con_veredicto = [lado for lado, v in lados.items() if len(v) >= LADO_MIN]
    if len(con_veredicto) == 2:
        alcance, conjunto = "general (largos y cortos)", base
    elif len(con_veredicto) == 1:
        alcance, conjunto = f"LIMITADO a {'largos' if con_veredicto[0] == 'long' else 'cortos'}: el otro lado no llegó a {LADO_MIN} eventos", lados[con_veredicto[0]]
    else:
        alcance, conjunto = f"SIN VEREDICTO: ningún lado llegó a {LADO_MIN} eventos", []
    res = {"evaluado": True, "violacion_del_preregistro": not listo, "n_tras_tope": len(base),
           "por_lado": {k: len(v) for k, v in lados.items()}, "alcance": alcance, "resultado": criterios(conjunto)}
    return res


def futilidad() -> Dict:
    """La ÚNICA mirada, a los 60 eventos llenados: ¿el IC95 del R medio queda bajo +0,05 R, o el de la tasa de llegada bajo el equilibrio?"""
    evs = aplicar_tope(resueltos())
    if len(evs) < FUTILIDAD_N:
        return {"mirada": False, "motivo": f"faltan eventos llenados resueltos: {len(evs)} de {FUTILIDAD_N}"}
    n = len(evs)
    r = [e["r_neto"] for e in evs]
    m = sum(r) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in r) / (n - 1))
    sup_r = m + 1.96 * sd / math.sqrt(n)
    k = sum(e["target_pct"] / e["stop_pct"] for e in evs) / n
    c = sum(e["costo_pb"] / 1e4 / e["stop_dist"] for e in evs) / n
    equilibrio = (1 + c) / (1 + k)
    p = sum(1 for e in evs if e["llego_al_pool"]) / n
    z = 1.96
    centro = (p + z * z / (2 * n)) / (1 + z * z / n)
    margen = z / (1 + z * z / n) * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    sup_p = centro + margen
    futil = sup_r < 0.05 or sup_p < equilibrio
    return {"mirada": True, "n": n, "limite_superior_ic95_r_medio": sup_r, "limite_superior_ic95_tasa_de_llegada": sup_p,
            "equilibrio": equilibrio, "k_medio": k, "c_medio": c, "futil": futil}


def main(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cmd", nargs="?", default="conteos", choices=["registrar", "conteos"])
    ap.add_argument("--evaluar", action="store_true")
    ap.add_argument("--futilidad", action="store_true")
    ap.add_argument("--forzar", action="store_true")
    a = ap.parse_args(argv[1:])
    if a.evaluar:
        res = evaluar(forzar=a.forzar)
        if res.get("evaluado"):
            destino = Path(__file__).parent / "investigacion" / ("h72_resultado.json" if not res["violacion_del_preregistro"] else "h72_resultado_FORZADO.json")
            destino.write_text(json.dumps(res, indent=2, default=float, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(res, indent=2, default=float, ensure_ascii=False))
        return 0 if res.get("evaluado") else 1
    if a.futilidad:
        print(json.dumps(futilidad(), indent=2, default=float))
        return 0
    print(json.dumps(registrar() if a.cmd == "registrar" else conteos(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
