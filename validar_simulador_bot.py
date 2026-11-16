#!/usr/bin/env python3
"""
validar_simulador_bot.py — corre `bot_sim.simular` sobre las órdenes DEMO REALES del bot (bot_trades.json, modo LIVE) y las compara con lo que pasó:
llenado, salida (stop u objetivo), tiempos y R. Reporta CADA discrepancia. Con velas de 1 min de Bybit (donde opera el bot), no de Binance.

    python3 validar_simulador_bot.py [--trades ruta] [--json salida.json]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

import bot_sim as B

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
TOL_R = 0.15                 # tolerancia entre el R real (PnL de Bybit) y el modelado, en R
POLL_S = 16 * 60             # el bot anota el llenado al pollear (cada 15 min): su `llenado_at` llega hasta ~15 min después del real


def _ts(s):
    if not s:
        return None
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())


def velas_bybit(symbol: str, desde_s: int, hasta_s: int) -> List[List[float]]:
    """Velas de 1 min de Bybit (publico). Devuelve [t_apertura_s, o, h, l, c], de la más vieja a la más nueva."""
    out: Dict[int, List[float]] = {}
    fin_ms = hasta_s * 1000
    while True:
        u = (f"https://api.bybit.com/v5/market/kline?category=linear&symbol={symbol}&interval=1&start={desde_s * 1000}"
             f"&end={fin_ms}&limit=1000")
        lista = None
        for intento in range(5):                       # Bybit limita el ritmo: se reintenta con espera, no se rinde ni inventa
            try:
                lista = json.load(urllib.request.urlopen(u, timeout=30))["result"]["list"]
                break
            except (KeyError, OSError, ValueError):
                time.sleep(1.5 * (intento + 1))
        if lista is None:
            raise RuntimeError(f"no se pudieron bajar las velas de {symbol} de Bybit")
        time.sleep(0.2)
        if not lista:
            break
        for k in lista:
            out[int(k[0]) // 1000] = [int(k[0]) // 1000, float(k[1]), float(k[2]), float(k[3]), float(k[4])]
        mas_vieja = min(int(k[0]) for k in lista)
        if mas_vieja <= desde_s * 1000 or len(lista) < 1000:
            break
        fin_ms = mas_vieja - 1
    return [out[t] for t in sorted(out)]


def comparar(trades: List[Dict], velas_fn, ahora: int, estricto: bool = True) -> List[Dict]:
    filas = []
    for t in trades:
        if t.get("modo") != "LIVE" or not t.get("targets") or t.get("entry") is None:
            continue
        ts = _ts(t.get("abierto_at"))
        if ts is None:
            continue
        sg = {"symbol": t["symbol"], "side": t["side"], "ts": ts, "entry": t["entry"], "stop": t["stop"], "target": t["targets"][0]}
        velas = velas_fn(t["symbol"], ts - 600, ahora)
        sim = B.simular(sg, velas, ahora, estricto)
        real = t["estado"]
        d: List[str] = []
        # 1) llenado
        real_lleno = real in ("cerrado", "abierto")
        real_pend = real in ("pendiente", "colocada")
        sim_lleno = sim["estado"] in ("cerrada", "abierta")
        if real_pend:
            if sim_lleno:
                d.append("el bot la tiene pendiente y el simulador la llena")
        elif real == "cancelado":
            if sim_lleno:
                d.append("el exchange NO la llenó (cancelada) y el simulador la llena")
        elif real_lleno and not sim_lleno:
            d.append(f"el exchange la llenó y el simulador no ({sim['estado']})")
        # 2) tiempo de llenado
        if real_lleno and sim_lleno and t.get("llenado_at"):
            dt = _ts(t["llenado_at"]) - sim["t_fill"]
            if not (-300 <= dt <= POLL_S):
                d.append(f"llenado: el bot anotó {t['llenado_at']} y el simulador {datetime.fromtimestamp(sim['t_fill'], timezone.utc):%H:%M} "
                         f"({dt / 60:+.0f} min)")
        # 3) salida
        if real == "cerrado" and sim["estado"] == "cerrada":
            sal = t.get("salida")
            real_motivo = None
            if sal is not None:
                real_motivo = "stop" if abs(sal - t["stop"]) < abs(sal - t["targets"][0]) else "objetivo"
            if real_motivo and real_motivo != sim["salida"]:
                d.append(f"salida: real {real_motivo} ({sal}) y simulador {sim['salida']}")
            cerr = _ts(t.get("cerrado_at"))
            if cerr is not None and abs(cerr - (sim["t_exit"] + B.PASO_S)) > 900:
                d.append(f"hora de salida: real {t['cerrado_at']} y simulador {datetime.fromtimestamp(sim['t_exit'], timezone.utc):%Y-%m-%dT%H:%MZ} "
                         f"({(cerr - sim['t_exit'] - B.PASO_S) / 60:+.0f} min)")
            # 4) R
            if t.get("r_multiple") is not None and abs(t["r_multiple"] - sim["r_neto"]) > TOL_R:
                d.append(f"R: real {t['r_multiple']:+.3f} y simulador {sim['r_neto']:+.3f} (dif {t['r_multiple'] - sim['r_neto']:+.3f})")
        elif real == "cerrado" and sim["estado"] == "abierta":
            d.append("el exchange la cerró y el simulador la ve abierta (no encontró el stop/objetivo en las velas)")
        filas.append({"symbol": t["symbol"], "side": t["side"], "abierto_at": t["abierto_at"], "real": real, "sim": sim["estado"],
                      "r_real": t.get("r_multiple"), "r_sim": sim.get("r_neto"), "salida_sim": sim.get("salida"), "discrepancias": d})
    return filas


def main(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--trades", default=str(DATA_DIR / "bot_trades.json"))
    ap.add_argument("--json", default=None)
    ap.add_argument("--toque", action="store_true", help="llenar al TOCAR el nivel (para comparar con la regla de atravesar)")
    a = ap.parse_args(argv[1:])
    trades = json.loads(Path(a.trades).read_text(encoding="utf-8")).get("trades") or []
    ahora = int(datetime.now(timezone.utc).timestamp())
    cache: Dict[str, List[List[float]]] = {}

    def vf(sym, desde, hasta):
        if sym not in cache:
            ts = [_ts(t["abierto_at"]) for t in trades if t["symbol"] == sym and t.get("modo") == "LIVE" and _ts(t.get("abierto_at"))]
            cache[sym] = velas_bybit(sym, min(ts) - 600, ahora)
        return cache[sym]
    filas = comparar(trades, vf, ahora, not a.toque)
    n_d = 0
    for f in filas:
        marca = "OK " if not f["discrepancias"] else "DIF"
        print(f"{marca} {f['symbol']:8} {f['abierto_at']}  real={f['real']:9} sim={f['sim']:17} R real={f['r_real']} sim={f['r_sim']}")
        for d in f["discrepancias"]:
            print(f"      - {d}")
            n_d += 1
    print(f"\n{len(filas)} órdenes LIVE comparadas, {sum(1 for f in filas if f['discrepancias'])} con discrepancias ({n_d} en total)")
    if a.json:
        Path(a.json).write_text(json.dumps(filas, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
