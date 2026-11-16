#!/usr/bin/env python3
"""
validar_resolutor_virtual.py — el resolutor de virtuales y paper del bot (`seguimiento._resolver_paper`, SIN cierre por tiempo desde el corte) contra `bot_sim`.

Toma las órdenes DEMO REALES del bot (modo LIVE de bot_trades.json), las trata como si fueran VIRTUAL (estado pendiente, mismas entrada/stop/objetivo/hora), las resuelve con el
resolutor alineado alimentado con velas de 15 min armadas desde las velas de 1 min de Bybit, y las compara con `bot_sim` (1 min, atraviesa) y con lo que pasó de verdad. No escribe nada.

    python3 validar_resolutor_virtual.py [--trades ruta] [--json salida.json]

Las diferencias que quedan son las de la granularidad (15 min contra 1 min) y de la regla de llenado (el resolutor llena al tocar y empieza en la vela SIGUIENTE a la colocación): se
reportan una por una en docs/SIMULADORES.md.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

import bot_sim as B
from execution import seguimiento as S
from validar_simulador_bot import _ts, velas_bybit

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
TOL_R = 0.15


def a_15m_binance(velas_1m: List[List[float]]) -> List[List]:
    """Velas de 1 min [t_s, o, h, l, c] -> velas de 15 min en el formato de Binance [ms, o, h, l, c, v] (cubetas alineadas a la hora UTC)."""
    cub: Dict[int, List[float]] = {}
    for t, o, h, l, c in velas_1m:
        k = int(t) // 900 * 900
        if k not in cub:
            cub[k] = [o, h, l, c]
        else:
            x = cub[k]
            x[1], x[2], x[3] = max(x[1], h), min(x[2], l), c
    return [[k * 1000, str(v[0]), str(v[1]), str(v[2]), str(v[3]), "1"] for k, v in sorted(cub.items())]


def comparar(trades: List[Dict], velas_fn_1m, ahora: int) -> List[Dict]:
    viejo = S.CORTE_SIN_TIEMPO
    S.CORTE_SIN_TIEMPO = 0                                  # todo se trata con la regla nueva
    filas = []
    try:
        for t in trades:
            if t.get("modo") != "LIVE" or not t.get("targets") or t.get("entry") is None:
                continue
            ts = _ts(t.get("abierto_at"))
            if ts is None:
                continue
            v1 = velas_fn_1m(t["symbol"])
            v15 = a_15m_binance(v1)
            S._velas = lambda *a, **k: [v for v in v15 if v[0] >= ts * 1000]           # Binance devuelve desde startTime
            virtual = {"modo": "VIRTUAL", "estado": "pendiente", "symbol": t["symbol"], "setup": t.get("setup"), "side": t["side"], "entry": t["entry"],
                       "stop": t["stop"], "targets": t["targets"], "abierto_at": t["abierto_at"]}
            res = S._resolver_paper(virtual)
            sim = B.simular({"symbol": t["symbol"], "side": t["side"], "ts": ts, "entry": t["entry"], "stop": t["stop"], "target": t["targets"][0]}, v1, ahora)
            est_res = res["estado"] if res else "pendiente"
            mapa = {"cerrado": "cerrada", "cancelado": "no_llenada", "abierto": "abierta", "pendiente": "pendiente_entrada"}
            d: List[str] = []
            if mapa.get(est_res) != sim["estado"] and not (est_res == "pendiente" and sim["estado"] in ("pendiente_entrada", "sin_velas")):
                d.append(f"estado: resolutor {est_res} y bot_sim {sim['estado']}")
            if est_res == "cerrado" and sim["estado"] == "cerrada":
                if res["motivo_cierre"].split(" ")[0] != sim["salida"]:
                    d.append(f"salida: resolutor {res['motivo_cierre']} y bot_sim {sim['salida']}")
                if abs(res["r_multiple"] - sim["r_neto"]) > TOL_R:
                    d.append(f"R: resolutor {res['r_multiple']:+.3f} y bot_sim {sim['r_neto']:+.3f}")
            real = t["estado"]
            if est_res == "cerrado" and real == "cerrado" and t.get("r_multiple") is not None and abs(res["r_multiple"] - t["r_multiple"]) > 0.3:
                d.append(f"R contra el real: resolutor {res['r_multiple']:+.3f} y real {t['r_multiple']:+.3f}")
            filas.append({"symbol": t["symbol"], "abierto_at": t["abierto_at"], "real": real, "resolutor": est_res, "bot_sim": sim["estado"],
                          "r_resolutor": (res or {}).get("r_multiple"), "r_bot_sim": sim.get("r_neto"), "r_real": t.get("r_multiple"), "discrepancias": d})
    finally:
        S.CORTE_SIN_TIEMPO = viejo
    return filas


def main(argv: List[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--trades", default=str(DATA_DIR / "bot_trades.json"))
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv[1:])
    trades = json.loads(Path(a.trades).read_text(encoding="utf-8")).get("trades") or []
    ahora = int(datetime.now(timezone.utc).timestamp())
    cache: Dict[str, List[List[float]]] = {}

    def vf(sym):
        if sym not in cache:
            ts = [_ts(t["abierto_at"]) for t in trades if t["symbol"] == sym and t.get("modo") == "LIVE" and _ts(t.get("abierto_at"))]
            cache[sym] = velas_bybit(sym, min(ts) - 600, ahora)
        return cache[sym]
    filas = comparar(trades, vf, ahora)
    for f in filas:
        print(f"{'OK ' if not f['discrepancias'] else 'DIF'} {f['symbol']:8} {f['abierto_at']}  real={f['real']:9} resolutor={f['resolutor']:9} bot_sim={f['bot_sim']:17} "
              f"R resolutor={f['r_resolutor']} bot_sim={f['r_bot_sim']} real={f['r_real']}")
        for d in f["discrepancias"]:
            print(f"      - {d}")
    print(f"\n{len(filas)} órdenes comparadas, {sum(1 for f in filas if f['discrepancias'])} con discrepancias")
    if a.json:
        Path(a.json).write_text(json.dumps(filas, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
