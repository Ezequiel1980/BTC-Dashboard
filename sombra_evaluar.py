#!/usr/bin/env python3
"""
sombra_evaluar.py — Fase 9: las reglas de salida sobre señales NUEVAS de activos
más volátiles. Implementa el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md.

Dos modos:

  python3 sombra_evaluar.py              parcial: conteos, tasas de llenado y
                                         spreads. NINGÚN resultado en R.
  python3 sombra_evaluar.py --evaluar    la evaluación única. Se niega a correr
                                         antes de 250 señales, 45 días distintos
                                         y el 2027-01-15 (`--forzar` lo salta y
                                         deja la corrida marcada como violación
                                         del preregistro).

Fuentes: el log de decisiones del bot real (BTC y ETH), sus copias diarias en
~/liq-archivo y el archivo de la sombra (los otros diez símbolos).
"""

from __future__ import annotations

import argparse
import glob
import gzip
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Sequence

import gestion_salidas_test as G

INICIO = int(datetime(2026, 11, 13, tzinfo=timezone.utc).timestamp())
FECHA_MIN = datetime(2027, 1, 15, tzinfo=timezone.utc)
SENALES_MIN = 250
DIAS_MIN = 45
SOMBRA_SIMBOLOS = ["AAVEUSDT", "ARBUSDT", "BNBUSDT", "HYPEUSDT", "NEARUSDT",
                   "RUNEUSDT", "SOLUSDT", "XAUTUSDT", "XRPUSDT", "ZECUSDT"]
REAL_SIMBOLOS = ["BTCUSDT", "ETHUSDT"]
SLIP_STOP_FRAC_ATR = 0.10     # deslizamiento en salidas por stop: 10% del ATR 1h


def _filas(ruta: Path) -> List[Dict]:
    if not ruta.exists():
        return []
    op = gzip.open if str(ruta).endswith(".gz") else open
    out = []
    with op(ruta, "rt", encoding="utf-8") as f:
        for linea in f:
            linea = linea.strip()
            if linea:
                try:
                    out.append(json.loads(linea))
                except ValueError:
                    pass
    return out


def cargar_filas(rutas: Sequence[Path]) -> List[Dict]:
    """Todas las filas, sin repetidas (los archivos se superponen)."""
    vistas, out = set(), []
    for r in rutas:
        for f in _filas(r):
            k = (f.get("symbol"), f.get("ts"), f.get("side"), f.get("entry"))
            if k not in vistas:
                vistas.add(k)
                out.append(f)
    return out


def extraer(filas: Sequence[Dict], simbolos: Sequence[str]) -> Dict:
    """
    La regla de la Fase 8 sobre filas posteriores a INICIO, más el filtro de
    liquidez. Devuelve {"senales": [...], "excluidas_liquidez": n}. Cada señal
    lleva el ATR 1h y el spread medidos al generarla.
    """
    sin_liq = []
    excluidas = 0
    for f in filas:
        if G._ts(f["ts"]) < INICIO:
            continue
        if any(str(r).startswith("liquidez") for r in f.get("rechazos") or []):
            # Se cuentan las FILAS (una señal se repite en cada ciclo), no señales.
            sin_liq.append(None)
            excluidas += 1
            continue
        sin_liq.append(f)
    # `extraer_senales` no conoce el filtro: se le pasan sólo las filas que sí pasan.
    pasan = [f for f in sin_liq if f is not None]
    senales = G.extraer_senales(pasan, simbolos)
    # Se agrega ATR y spread de la fila original de cada señal.
    por_clave = {(f["symbol"], G._ts(f["ts"])): f for f in pasan}
    for s in senales:
        ctx = (por_clave.get((s["symbol"], s["ts"])) or {}).get("context") or {}
        vol = ctx.get("volatilidad") or {}
        liq = ctx.get("liquidez") or {}
        s["atr_pct"] = (vol.get("atr_pct") or 0) / 100.0
        s["spread_bp"] = (liq.get("spread_pct") or 0) * 100.0
    return {"senales": senales, "excluidas_liquidez": excluidas}


def _costos(senal: Dict) -> Dict[str, float]:
    return {"extra_salida_pb": senal.get("spread_bp", 0.0),
            "extra_stop_pb": SLIP_STOP_FRAC_ATR * senal.get("atr_pct", 0.0) * 1e4}


def evaluar_f9(res: Dict[str, List[float]], res_doble: Dict[str, List[float]],
               dias: List[str]) -> Dict[str, Dict]:
    """Las cinco condiciones del preregistro (la quinta: R medio > 0 con costo x2)."""
    ev = G.evaluar(res, dias, G.REGLAS_F9)
    n = len(dias)
    for regla in G.REGLAS_F9:
        if regla == "B0":
            continue
        doble = sum(res_doble[regla]) / n if n else 0.0
        ev[regla]["r_medio_costo_doble"] = doble
        ev[regla]["condiciones"]["5_r_medio>0_con_costo_x2"] = doble > 0
        ev[regla]["pasa"] = all(ev[regla]["condiciones"].values())
    return ev


def velas_de(simbolos_senales: Dict[str, List[Dict]], ahora: int) -> Dict[str, list]:
    cache = Path(__file__).parent / "investigacion" / "cache"
    out = {}
    for sym, lista in simbolos_senales.items():
        ini = min(x["ts"] for x in lista)
        fin = min(ahora, max(x["ts"] for x in lista)
                  + (G.HORIZONTE_H + G.VENTANA_ENTRADA_H + 1) * 3600)
        out[sym] = G.bajar_velas(sym, ini - 600, fin, cache)
    return out


def main(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--evaluar", action="store_true")
    ap.add_argument("--forzar", action="store_true")
    ap.add_argument("--real", default="~/liq-collector/bot_decisiones.jsonl")
    ap.add_argument("--archivo-real", default="~/liq-archivo/bot_decisiones_*.jsonl.gz")
    ap.add_argument("--sombra", default="~/liq-sombra/sombra_archivo.jsonl")
    a = ap.parse_args(argv[1:])

    rutas_real = [Path(os.path.expanduser(a.real))] + [
        Path(p) for p in sorted(glob.glob(os.path.expanduser(a.archivo_real)))]
    filas_real = cargar_filas(rutas_real)
    filas_sombra = cargar_filas([Path(os.path.expanduser(a.sombra))])

    ex_real = extraer(filas_real, REAL_SIMBOLOS)
    ex_sombra = extraer(filas_sombra, SOMBRA_SIMBOLOS)
    senales = ex_real["senales"] + ex_sombra["senales"]
    dias = [datetime.fromtimestamp(s["ts"], timezone.utc).strftime("%Y-%m-%d") for s in senales]
    n, nd = len(senales), len(set(dias))
    ahora = int(datetime.now(timezone.utc).timestamp())

    print(f"Señales posteriores a {datetime.fromtimestamp(INICIO, timezone.utc):%Y-%m-%d}: "
          f"{n} (bot real {len(ex_real['senales'])}, sombra {len(ex_sombra['senales'])}) "
          f"en {nd} días distintos")
    print(f"Excluidas por liquidez: bot real {ex_real['excluidas_liquidez']}, "
          f"sombra {ex_sombra['excluidas_liquidez']} filas")
    por_sym = defaultdict(int)
    for s in senales:
        por_sym[s["symbol"]] += 1
    print("por símbolo:", dict(sorted(por_sym.items(), key=lambda kv: -kv[1])))
    if n:
        sp = sorted(s["spread_bp"] for s in senales)
        at = sorted(s["atr_pct"] * 100 for s in senales)
        print(f"spread (pb): mediana {sp[n // 2]:.1f}, p90 {sp[int(n * .9)]:.1f}, máx {sp[-1]:.1f}"
              f" · ATR 1h (%): mediana {at[n // 2]:.2f}, p90 {at[int(n * .9)]:.2f}")

    listo = n >= SENALES_MIN and nd >= DIAS_MIN and datetime.now(timezone.utc) >= FECHA_MIN
    if not a.evaluar:
        print(f"\nPARCIAL — sin resultados. Para evaluar hacen falta {SENALES_MIN} señales "
              f"({n}), {DIAS_MIN} días ({nd}) y llegar al {FECHA_MIN:%Y-%m-%d}.")
        return 0
    if not listo and not a.forzar:
        print("\nNO SE EVALÚA: el preregistro pide una sola evaluación, con la muestra y la "
              "fecha fijadas. Hoy no se cumplen.")
        return 1
    if not listo:
        print("\n*** CORRIDA FORZADA: VIOLA EL PREREGISTRO. No es la evaluación; no decide nada. ***")

    por_simbolo = defaultdict(list)
    for s in senales:
        por_simbolo[s["symbol"]].append(s)
    velas = velas_de(por_simbolo, ahora)
    res = {r: [] for r in G.REGLAS_F9}
    res2 = {r: [] for r in G.REGLAS_F9}
    orden: List[Dict] = []
    for sym, lista in sorted(por_simbolo.items()):
        for sg in lista:
            c = _costos(sg)
            orden.append(sg)
            for r in G.REGLAS_F9:
                res[r].append(G.simular(sg, velas[sym], r, **c)["r"])
                res2[r].append(G.simular(sg, velas[sym], r, mult_costo=2.0, **c)["r"])
    dias_o = [datetime.fromtimestamp(s["ts"], timezone.utc).strftime("%Y-%m-%d") for s in orden]
    ev = evaluar_f9(res, res2, dias_o)

    print(f"\n{'regla':5} {'operadas':>8} {'acierto':>8} {'R medio':>8} {'R x2 costo':>10} "
          f"{'Δ vs B0':>8} {'p':>7} {'mitad1':>7} {'mitad2':>7}  pasa")
    for r in G.REGLAS_F9:
        x = ev[r]
        if r == "B0":
            print(f"{r:5} {x['operadas']:>8} {x['acierto']:>7.0%} {x['r_medio']:>+8.3f}")
        else:
            print(f"{r:5} {x['operadas']:>8} {x['acierto']:>7.0%} {x['r_medio']:>+8.3f} "
                  f"{x['r_medio_costo_doble']:>+10.3f} {x['dif_media']:>+8.3f} {x['p']:>7.4f} "
                  f"{x['mitad_1']:>+7.3f} {x['mitad_2']:>+7.3f}  {'SI' if x['pasa'] else 'no'}")
    print("\npor símbolo (R medio de B0 / de la mejor alternativa):")
    for sym in sorted(por_simbolo):
        idx = [i for i, s in enumerate(orden) if s["symbol"] == sym]
        b0 = sum(res["B0"][i] for i in idx) / len(idx)
        alt = max(sum(res[r][i] for i in idx) / len(idx) for r in G.REGLAS_F9 if r != "B0")
        print(f"  {sym:9} n={len(idx):>3}  B0 {b0:+.3f}  mejor alt {alt:+.3f}")
    destino = Path(__file__).parent / "investigacion" / (
        "sombra_resultado.json" if listo else "sombra_resultado_FORZADO.json")
    destino.write_text(json.dumps({"listo": listo, "n": n, "dias": nd, "reglas": ev},
                                  indent=2, default=float))
    print(f"\nGuardado en {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
