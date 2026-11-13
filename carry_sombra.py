#!/usr/bin/env python3
"""
carry_sombra.py — Fase 12b: el carry cruzado (C7 y C30), sin dinero y hacia adelante.
Preregistro en docs/INVESTIGACION_ESTRATEGIAS.md.

    python3 carry_sombra.py registrar   cada lunes 00:17 UTC (cron)
    python3 carry_sombra.py ver         los pesos de la semana, sin registrar nada
    python3 carry_sombra.py evaluar     el avance; el veredicto sólo desde 26 semanas

Reusa las funciones del estudio (universo, puntaje, pesos) para que la sombra mida exactamente la regla
que se estudió. El registro sólo se agrega: lo ya escrito no se reescribe, y un domingo que no se
registró dentro de los 3 días no se registra después (no hubo decisión ese día).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

import transversal_estudio as T

CONFIGS = ("C7", "C30")
PRIMERA_FECHA = date(2026, 11, 15)          # primer domingo desde el preregistro
SEMANAS_MIN_VEREDICTO = 26
DD_MAX = 0.35
DIAS_ATRAS = 230                             # alcanza para 91 de historia + 90 del filtro de precio atado
GRACIA_DIAS = 3
PRESELECCION = 80                            # perpetuos de mayor volumen de 24h que se descargan
DIR = Path(os.path.expanduser(os.environ.get("CARRY_DIR", "~/liq-sombra")))
LOG = DIR / "carry_posiciones.jsonl"


def _dia(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() // 86400)


def _fecha(dia: int) -> date:
    return datetime.fromtimestamp(dia * 86400, timezone.utc).date()


# --- Datos ------------------------------------------------------------------

def simbolos_vivos(ahora: Optional[datetime] = None) -> List[Dict]:
    """Perpetuos USDT en operación con al menos 100 días de alta. (Sin el corte de 2024-10 del estudio.)"""
    ahora = ahora or datetime.now(timezone.utc)
    corte = (ahora - timedelta(days=100)).timestamp() * 1000
    ex = T._get("https://fapi.binance.com/fapi/v1/exchangeInfo")
    vivos = {s["symbol"] for s in ex["symbols"]
             if s["contractType"] == "PERPETUAL" and s["quoteAsset"] == "USDT"
             and s["status"] == "TRADING" and s["onboardDate"] <= corte}
    # Preselección: sólo los PRESELECCION de mayor volumen de 24h (una consulta). Bajar los ~500 perpetuos
    # tardaría más de 20 minutos por corrida y el universo final son los 20 de mayor volumen de 30 días,
    # que están de sobra entre estos. El ranking definitivo lo sigue haciendo `elegibles` con 30 días.
    tick = T._get("https://fapi.binance.com/fapi/v1/ticker/24hr")
    orden = sorted((t for t in tick if t["symbol"] in vivos), key=lambda t: -float(t["quoteVolume"]))
    return sorted(({"symbol": t["symbol"]} for t in orden[:PRESELECCION]), key=lambda x: x["symbol"])


def bajar_panel(simbolos: List[Dict], ahora: Optional[datetime] = None) -> Dict[str, Dict]:
    """Cierre, volumen y funding diarios de los últimos DIAS_ATRAS días (el día en curso no entra)."""
    ahora = ahora or datetime.now(timezone.utc)
    desde_ms = int((ahora - timedelta(days=DIAS_ATRAS)).timestamp() * 1000)
    out: Dict[str, Dict] = {}
    for n, s in enumerate(simbolos, 1):
        if n % 20 == 0:
            print(f"  descargando {n}/{len(simbolos)}", file=sys.stderr, flush=True)
        try:
            out[s["symbol"]] = T.bajar_simbolo(s["symbol"], desde_ms)
        except Exception as e:  # noqa: BLE001 — una moneda que falla no tira la semana entera
            print(f"  {s['symbol']}: {e!r}, se saltea", file=sys.stderr)
    return out


# --- Decisión de la semana ---------------------------------------------------

def pesos_del_domingo(paneles: Dict[str, Dict], dia: int) -> Optional[Dict]:
    """
    Pesos de cada config al cierre del día `dia` (un domingo), o None si no hay universo suficiente.
    Sólo usa datos hasta `dia`: lo posterior no puede cambiar la decisión.
    """
    p = T.construir(paneles)
    i = dia - p["d0"]
    if not (0 <= i < len(p["close"])) or not T.es_domingo(dia):
        return None
    idx = T.elegibles(p, i)
    if len(idx) < T.MIN_ELEGIBLES:
        return None
    out = {}
    for cid in CONFIGS:
        w = T.pesos(T.puntaje(cid, p, i, idx))
        out[cid] = {p["simbolos"][int(j)]: float(wi) for j, wi in zip(idx, w) if wi != 0.0}
    cierres = {p["simbolos"][int(j)]: float(p["close"][i, j]) for j in idx}
    return {"pesos": out, "cierres": cierres, "universo": [p["simbolos"][int(j)] for j in idx]}


def leer_log(ruta: Path = LOG) -> List[Dict]:
    if not ruta.exists():
        return []
    return [json.loads(x) for x in ruta.read_text(encoding="utf-8").splitlines() if x.strip()]


def registrar(paneles: Dict[str, Dict], ahora: Optional[datetime] = None, ruta: Path = LOG,
              primera: date = PRIMERA_FECHA) -> List[Dict]:
    """Agrega los domingos recientes que faltan. Nunca reescribe. Devuelve lo agregado."""
    ahora = ahora or datetime.now(timezone.utc)
    hoy = int(ahora.timestamp() // 86400)
    hechos = {r["fecha"] for r in leer_log(ruta)}
    nuevas: List[Dict] = []
    for dia in range(hoy - GRACIA_DIAS, hoy):                    # sólo días completos y recientes
        f = _fecha(dia)
        if not T.es_domingo(dia) or f < primera or f.isoformat() in hechos:
            continue
        d = pesos_del_domingo(paneles, dia)
        if d is None:
            continue
        nuevas.append({"fecha": f.isoformat(), **d})
    if nuevas:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with open(ruta, "a", encoding="utf-8", newline="\n") as fh:
            for r in nuevas:
                fh.write(json.dumps(r) + "\n")
    return nuevas


# --- Evaluación -------------------------------------------------------------

def retornos_registrados(log: List[Dict], cid: str, cierres: Dict[str, Dict[int, float]],
                         funding: Dict[str, Dict[int, float]], hoy: int,
                         mult_costo: float = 1.0, mult_fund: float = 1.0) -> Dict:
    """
    Retorno neto de cada semana CERRADA con los pesos registrados: la posición del cierre del domingo d
    rinde hasta el cierre de d+7 (largo paga el funding positivo, corto lo cobra). Una moneda sin precio
    al cierre de la semana cuenta con retorno 0 (se asume cerrada a la entrada) y se informa en `faltantes`.
    """
    filas = sorted((r for r in log if cid in r["pesos"]), key=lambda r: r["fecha"])
    fechas, rets, faltantes = [], [], 0
    previo: Dict[str, float] = {}
    for r in filas:
        d0 = _dia(date.fromisoformat(r["fecha"]))
        if d0 + 7 >= hoy:                                         # la semana todavía no cerró
            break
        w = r["pesos"][cid]
        bruto = fund_pnl = 0.0
        for s, wi in w.items():
            fin = cierres.get(s, {}).get(d0 + 7)
            if fin is None:
                faltantes += 1
            else:
                bruto += wi * (fin / r["cierres"][s] - 1.0)
            fund_pnl -= wi * sum(funding.get(s, {}).get(d, 0.0) for d in range(d0 + 1, d0 + 8))
        turnover = sum(abs(w.get(s, 0.0) - previo.get(s, 0.0)) for s in set(w) | set(previo))
        rets.append(bruto + mult_fund * fund_pnl - mult_costo * T.COSTO * turnover)
        fechas.append(_fecha(d0 + 7))
        previo = w
    return {"fechas": fechas, "r": np.array(rets), "faltantes": faltantes}


def veredicto(r: np.ndarray, r_estres: np.ndarray) -> Dict:
    """Las tres condiciones del preregistro; None si todavía no hay 26 semanas."""
    n = len(r)
    out: Dict = {"semanas": n, "dd": T.max_drawdown(r) if n else 0.0, "sharpe": T.sharpe(r) if n > 1 else 0.0,
                 "sharpe_estres": T.sharpe(r_estres) if n > 1 else 0.0}
    if n < SEMANAS_MIN_VEREDICTO:
        out["veredicto"] = None
        return out
    out.update({"c1_dd": out["dd"] <= DD_MAX, "c2_sharpe": out["sharpe"] > 0,
                "c3_estres": out["sharpe_estres"] > 0})
    out["veredicto"] = "sostiene" if (out["c1_dd"] and out["c2_sharpe"] and out["c3_estres"]) else "falla"
    return out


# --- Línea de comandos ------------------------------------------------------

def _paneles_en_vivo() -> Dict[str, Dict]:
    return bajar_panel(simbolos_vivos())


def _precios_de(log: List[Dict]) -> Dict[str, Dict]:
    """Cierres y funding de los símbolos que tuvieron peso, desde la primera semana registrada."""
    syms = sorted({s for r in log for c in r["pesos"].values() for s in c})
    d0 = _dia(date.fromisoformat(min(r["fecha"] for r in log)))
    return {s: T.bajar_simbolo(s, d0 * 86400_000) for s in syms}


def main(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("accion", choices=("registrar", "ver", "evaluar"))
    a = ap.parse_args(argv[1:])

    if a.accion in ("registrar", "ver"):
        paneles = _paneles_en_vivo()
        if a.accion == "registrar":
            nuevas = registrar(paneles)
            print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M}Z panel de {len(paneles)} símbolos; "
                  f"registrados {len(nuevas)} domingos nuevos")
            return 0
        hoy = int(time.time() // 86400)
        dom = max(d for d in range(hoy - 7, hoy) if T.es_domingo(d))
        d = pesos_del_domingo(paneles, dom)
        if d is None:
            print("sin universo suficiente")
            return 1
        print(f"domingo {_fecha(dom)} — universo: {', '.join(d['universo'])}")
        for cid in CONFIGS:
            w = d["pesos"][cid]
            print(f"  {cid:4} largo: {', '.join(s for s, x in w.items() if x > 0)}   "
                  f"corto: {', '.join(s for s, x in w.items() if x < 0)}")
        return 0

    log = leer_log()
    if not log:
        print("Sin posiciones registradas todavía.")
        return 0
    px = _precios_de(log)
    cierres = {s: {int(k): v for k, v in d["c"].items()} for s, d in px.items()}
    fund = {s: {int(k): v for k, v in d["f"].items()} for s, d in px.items()}
    hoy = int(time.time() // 86400)
    print(f"{'config':6} {'semanas':>7} {'retorno':>8} {'Sharpe':>7} {'DD':>5} {'estrés':>7}")
    minimo = 10 ** 9
    for cid in CONFIGS:
        rr = retornos_registrados(log, cid, cierres, fund, hoy)
        re_ = retornos_registrados(log, cid, cierres, fund, hoy, mult_costo=3.0, mult_fund=0.5)
        minimo = min(minimo, len(rr["r"]))
        if not len(rr["r"]):
            print(f"{cid:6} sin semanas cerradas todavía")
            continue
        v = veredicto(rr["r"], re_["r"])
        print(f"{cid:6} {v['semanas']:>7} {np.prod(1 + rr['r']) - 1:>+8.1%} {v['sharpe']:>7.2f} "
              f"{v['dd']:>5.0%} {v['sharpe_estres']:>7.2f}")
        if v["veredicto"] is not None:
            print(f"   VEREDICTO: {v['veredicto']}  {v}")
    if minimo < SEMANAS_MIN_VEREDICTO:
        print(f"\nSin veredicto: el preregistro lo pide desde {SEMANAS_MIN_VEREDICTO} semanas (hay {minimo}).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
