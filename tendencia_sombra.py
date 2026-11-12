#!/usr/bin/env python3
"""
tendencia_sombra.py — Fase 11b: las tres mejores configuraciones de tendencia, sin
dinero y hacia adelante. Preregistro en docs/INVESTIGACION_ESTRATEGIAS.md.

    python3 tendencia_sombra.py registrar   una vez por día (cron 00:12 UTC)
    python3 tendencia_sombra.py ver         las posiciones de hoy, sin registrar nada
    python3 tendencia_sombra.py evaluar     el avance; el veredicto sólo desde 180 días

POR QUÉ UN REGISTRO QUE SÓLO SE AGREGA
--------------------------------------
Las posiciones de cada día se escriben una vez y no se tocan. Si mañana alguien
cambia el código, el pasado no cambia: la evaluación lee lo que se decidió ese día,
no lo que el código de hoy habría decidido.

POR QUÉ UN ANCLA FIJA
---------------------
La ruptura de canal (Donchian) es una máquina de estados: su posición de hoy depende
de la historia. Con una ventana que empiece en otro lado, el estado podría diferir.
Siempre se calcula con velas diarias desde 2025-01-01.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

import tendencia_estudio as T

CONFIGS = ("T2_N20_LF_vt", "T2_N55_LF_vt", "T1_k50_LF_vt")
ANCLA = date(2025, 1, 1)
PRIMERA_FECHA = date(2026, 11, 12)     # el cierre de este día decide el retorno del 2026-11-13
DIAS_MIN_VEREDICTO = 180
DD_MAX = 0.35
DD_REFERENCIA_ESTRES = 0.25
FACTOR_RECORTE = 0.60
DIR = Path(os.path.expanduser(os.environ.get("TENDENCIA_DIR", "~/liq-sombra")))
LOG = DIR / "tendencia_posiciones.jsonl"


def _dia(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() // 86400)


def _fecha(dia: int) -> date:
    return datetime.fromtimestamp(dia * 86400, timezone.utc).date()


# --- Datos ------------------------------------------------------------------

def cierres_completos(symbol: str, desde: date, ahora: Optional[datetime] = None) -> Dict[int, float]:
    """Cierre de cada día UTC COMPLETO desde `desde` (el día en curso no entra)."""
    ahora = ahora or datetime.now(timezone.utc)
    hoy = int(ahora.timestamp() // 86400)
    ini = _dia(desde) * 86400 * 1000
    u = f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=1d&startTime={ini}&limit=1500"
    k = json.load(urllib.request.urlopen(u, timeout=30))
    return {int(x[0] // 1000 // 86400): float(x[4]) for x in k if int(x[0] // 1000 // 86400) < hoy}


def funding_desde(symbol: str, desde: date) -> Dict[int, float]:
    out: Dict[int, float] = {}
    cur = _dia(desde) * 86400 * 1000
    while True:
        u = f"https://fapi.binance.com/fapi/v1/fundingRate?symbol={symbol}&startTime={cur}&limit=1000"
        f = json.load(urllib.request.urlopen(u, timeout=30))
        if not f:
            break
        for x in f:
            d = int(x["fundingTime"] // 1000 // 86400)
            out[d] = out.get(d, 0.0) + float(x["fundingRate"])
        cur = f[-1]["fundingTime"] + 1
        if len(f) < 1000:
            break
    return out


def alinear(btc: Dict[int, float], eth: Dict[int, float]) -> Dict:
    """Días comunes y consecutivos: un día faltante rompe los retornos diarios."""
    dias = sorted(set(btc) & set(eth))
    dias = [d for i, d in enumerate(dias) if i == 0 or d == dias[i - 1] + 1]
    return {"dias": np.array(dias), "btc": np.array([btc[d] for d in dias]),
            "eth": np.array([eth[d] for d in dias])}


# --- Posiciones -------------------------------------------------------------

def _config(cid: str) -> Dict:
    return next(c for c in T.grilla() if c["id"] == cid)


def posiciones_de(cid: str, datos: Dict) -> Dict[str, np.ndarray]:
    """Posición al cierre de cada día, por activo, con las mismas funciones del estudio."""
    c = _config(cid)
    out = {}
    for clave in ("btc", "eth"):
        close = datos[clave]
        obj = c.get("obj", T.VOL_OBJETIVO) if c["vt"] else None
        out[clave] = T.posicion(T.raw_de(c, close), T.vol_ewma(T.retornos(close)), obj)
    return out


def leer_log(ruta: Path = LOG) -> List[Dict]:
    if not ruta.exists():
        return []
    return [json.loads(x) for x in ruta.read_text(encoding="utf-8").splitlines() if x.strip()]


def registrar(datos: Dict, ruta: Path = LOG, primera: date = PRIMERA_FECHA) -> List[Dict]:
    """
    Agrega las posiciones de los días completos desde `primera` que todavía no
    están. Nunca reescribe lo ya escrito. Devuelve lo agregado.
    """
    hechos = {(r["fecha"], r["config"]) for r in leer_log(ruta)}
    nuevas: List[Dict] = []
    pos = {cid: posiciones_de(cid, datos) for cid in CONFIGS}
    for i, d in enumerate(datos["dias"]):
        f = _fecha(int(d))
        if f < primera:
            continue
        for cid in CONFIGS:
            if (f.isoformat(), cid) in hechos:
                continue
            nuevas.append({"fecha": f.isoformat(), "config": cid,
                           "pos_btc": float(pos[cid]["btc"][i]), "pos_eth": float(pos[cid]["eth"][i]),
                           "cierre_btc": float(datos["btc"][i]), "cierre_eth": float(datos["eth"][i])})
    if nuevas:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with open(ruta, "a", encoding="utf-8") as f:
            for r in nuevas:
                f.write(json.dumps(r) + "\n")
    return nuevas


# --- Evaluación -------------------------------------------------------------

def retornos_registrados(log: List[Dict], cid: str, datos: Dict, f_btc: Dict[int, float],
                         f_eth: Dict[int, float]) -> Dict:
    """
    Retorno neto diario de la config con las posiciones REGISTRADAS: la posición
    del cierre del día t rinde el retorno del día t+1. Devuelve fechas y retornos
    (sólo los días t+1 que ya cerraron).
    """
    filas = sorted((r for r in log if r["config"] == cid), key=lambda r: r["fecha"])
    idx = {_dia_de(r["fecha"]): r for r in filas}
    dias = sorted(idx)
    precio = {"btc": dict(zip(datos["dias"].tolist(), datos["btc"].tolist())),
              "eth": dict(zip(datos["dias"].tolist(), datos["eth"].tolist()))}
    fund = {"btc": f_btc, "eth": f_eth}
    fechas, rets = [], []
    previo = {"btc": 0.0, "eth": 0.0}
    for d in dias:
        sig = d + 1
        if sig not in precio["btc"] or sig not in precio["eth"] or d not in precio["btc"]:
            break
        r = 0.0
        for k in ("btc", "eth"):
            p = idx[d]["pos_" + k]
            ret = precio[k][sig] / precio[k][d] - 1.0
            r += 0.5 * (p * ret - p * fund[k].get(sig, 0.0) - T.COSTO * abs(p - previo[k]))
            previo[k] = p
        fechas.append(_fecha(sig))
        rets.append(r)
    return {"fechas": fechas, "r": np.array(rets)}


def _dia_de(iso: str) -> int:
    y, m, d = (int(x) for x in iso.split("-"))
    return _dia(date(y, m, d))


def referencia_bh(datos: Dict, desde: date, hasta_n: int, desde_primero: Optional[List[date]] = None) -> np.ndarray:
    """Comprar y mantener 50/50 en los mismos días de retorno que la config."""
    rb, re_ = T.retornos(datos["btc"]), T.retornos(datos["eth"])
    fechas = [_fecha(int(d)) for d in datos["dias"]]
    sel = [i for i, f in enumerate(fechas) if f >= desde][:hasta_n]
    return 0.5 * (rb[sel] + re_[sel])


def veredicto(r: np.ndarray, r_bh: np.ndarray) -> Dict:
    """Las tres condiciones del preregistro; None si todavía no hay 180 días."""
    n = len(r)
    out: Dict = {"dias": n, "dd": T.max_drawdown(r) if n else 0.0, "sharpe": T.sharpe(r) if n > 1 else 0.0,
                 "dd_bh": T.max_drawdown(r_bh) if len(r_bh) else 0.0}
    if n < DIAS_MIN_VEREDICTO:
        out["veredicto"] = None
        return out
    c1 = out["dd"] <= DD_MAX
    c2 = out["sharpe"] > 0
    c3 = None if out["dd_bh"] < DD_REFERENCIA_ESTRES else out["dd"] <= FACTOR_RECORTE * out["dd_bh"]
    out.update({"c1_dd": c1, "c2_sharpe": c2, "c3_recorta": c3,
                "veredicto": "sostiene" if (c1 and c2 and c3 is not False) else "falla",
                "prueba_de_estres": c3 is not None})
    return out


# --- Línea de comandos ------------------------------------------------------

def _datos_en_vivo() -> Dict:
    return alinear(cierres_completos("BTCUSDT", ANCLA), cierres_completos("ETHUSDT", ANCLA))


def main(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("accion", choices=("registrar", "ver", "evaluar"))
    a = ap.parse_args(argv[1:])
    datos = _datos_en_vivo()
    ultimo = _fecha(int(datos["dias"][-1]))

    if a.accion == "registrar":
        nuevas = registrar(datos)
        print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M}Z último cierre completo {ultimo}; "
              f"registradas {len(nuevas)} posiciones nuevas")
        return 0

    if a.accion == "ver":
        print(f"último cierre completo: {ultimo}  (BTC {datos['btc'][-1]:,.0f}, ETH {datos['eth'][-1]:,.1f})")
        for cid in CONFIGS:
            p = posiciones_de(cid, datos)
            print(f"  {cid:14} BTC {p['btc'][-1]:+.2f}   ETH {p['eth'][-1]:+.2f}   "
                  "(fracción del capital de cada pata; 0 = fuera)")
        return 0

    log = leer_log()
    if not log:
        print("Sin posiciones registradas todavía.")
        return 0
    fb, fe = funding_desde("BTCUSDT", PRIMERA_FECHA), funding_desde("ETHUSDT", PRIMERA_FECHA)
    print(f"{'config':14} {'días':>5} {'retorno':>8} {'Sharpe':>7} {'DD':>5}")
    dias_por_config = []
    for cid in CONFIGS:
        rr = retornos_registrados(log, cid, datos, fb, fe)
        dias_por_config.append(len(rr["r"]))
        if not len(rr["r"]):
            print(f"{cid:14} sin retornos cerrados todavía")
            continue
        bh = referencia_bh(datos, rr["fechas"][0], len(rr["r"]))
        v = veredicto(rr["r"], bh)
        print(f"{cid:14} {v['dias']:>5} {np.prod(1 + rr['r']) - 1:>+8.1%} {v['sharpe']:>7.2f} {v['dd']:>5.0%}"
              + (f"   referencia DD {v['dd_bh']:.0%}" if len(bh) else ""))
        if v["veredicto"] is not None:
            print(f"   VEREDICTO: {v['veredicto']}  {v}")
    if min(dias_por_config) < DIAS_MIN_VEREDICTO:
        print(f"\nSin veredicto: el preregistro lo pide desde {DIAS_MIN_VEREDICTO} días de retornos "
              f"(hay {min(dias_por_config)}).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
