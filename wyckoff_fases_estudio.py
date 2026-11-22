#!/usr/bin/env python3
"""
wyckoff_fases_estudio.py — Fase 22: ¿la secuencia completa de Wyckoff (con volumen, y con delta) predice algo? Estudio de eventos.

Implementa el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 22), tal cual. Mismo método que las Fases 10, 17 y 21:
D = media(log-ret. 24 velas tras LPS) - media(tras LPSY), nulo por permutación dentro de (símbolo, trimestre).

    python3 wyckoff_fases_estudio.py            # baja las velas si faltan y corre UNA vez
"""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Dict, List

import numpy as np

import validacion
import wyckoff_estudio as E
import wyckoff_fases as F
import wyckoff_smc as W

HORIZONTE = 24
N_HIPOTESIS = 4
ALFA = 0.05 / N_HIPOTESIS
D_MIN = 0.0030
N_MIN = 30
SEMILLA = 20261123                 # la semilla del preregistro de la Fase 22
E.permutacion_estratificada.__defaults__ = (E.N_PERM, SEMILLA)
E.SIMBOLOS = SIMBOLOS = ("BTCUSDT", "ETHUSDT")
TIMEFRAMES = ("1h", "4h")
CACHE = Path(__file__).parent / "investigacion" / "cache"
SEG = {"1h": 3600, "4h": 14400}


def bajar_taker(symbol: str, tf: str) -> np.ndarray:
    """Velas de Binance perpetuo con volumen comprador agresivo: t[s], o, h, l, c, v, taker_buy. Sólo velas ya cerradas."""
    ruta = CACHE / f"klines_taker_{symbol}_{tf}.json"
    if not ruta.exists():
        paso = SEG[tf] * 1000
        cur, out = 1567296000000, []                     # 2019-09-01
        ahora = time.time() * 1000
        while True:
            u = f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval={tf}&startTime={cur}&limit=1500"
            for intento in range(6):
                try:
                    k = json.load(urllib.request.urlopen(u, timeout=30))
                    break
                except OSError:
                    if intento == 5:
                        raise
                    time.sleep(3 * (intento + 1))
            if not k:
                break
            out += [[x[0] / 1000, float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5]), float(x[9])]
                    for x in k if x[6] < ahora]
            cur = k[-1][0] + paso
            if len(k) < 1500:
                break
            time.sleep(0.4)
        ruta.write_text(json.dumps(out))
    return np.array(json.loads(ruta.read_text()), float)


def recolectar(tf: str, usar_volumen: bool = True):
    out: List[Dict] = []
    embudos = {}
    for sym in SIMBOLOS:
        a = bajar_taker(sym, tf)
        t, o, h, l, c, v, tk = (a[:, k] for k in range(7))
        evs, emb = F.estructuras(o, h, l, c, v, tk, usar_volumen)
        embudos[sym] = emb
        for e in evs:
            r = W.retorno_futuro(c, e["i"], HORIZONTE)
            if r is not None:
                out.append({**e, "sym": sym, "ret": r, "ts": float(t[e["i"]] + SEG[tf])})
    return out, embudos


def condiciones(c: Dict) -> Dict[str, bool]:
    return {
        "1_D>0_y_p<alfa": bool(c["D"] > 0 and c["p"] < ALFA),
        "2_D>=0.30%": bool(c["D"] >= D_MIN),
        "3_D>0_en_BTC_y_ETH": all(c["por_simbolo"][s] > 0 for s in SIMBOLOS),
        "4_D>0_en_ambas_mitades": all(x > 0 for x in c["mitades"]),
    }


def evaluar(evs: List[Dict]) -> Dict:
    c = E.contraste(evs, "LPS", "LPSY")
    if c["n1"] < N_MIN or c["n0"] < N_MIN:
        c["veredicto"] = "SIN POTENCIA"
    else:
        c["condiciones"] = condiciones(c)
        c["veredicto"] = "SE CUMPLE" if all(c["condiciones"].values()) else "no se cumple"
    return c


def linea(nombre: str, c: Dict) -> str:
    if not c["n1"] or not c["n0"]:
        return f"{nombre:16} LPS={c['n1']:>4} LPSY={c['n0']:>4}  -> {c.get('veredicto', 'SIN POTENCIA')}"
    return (f"{nombre:16} LPS={c['n1']:>4} LPSY={c['n0']:>4}  D={c['D'] * 100:+.3f}%  p={c['p']:.4f}  "
            + " ".join(f"{s[:3]} {x * 100:+.2f}%" for s, x in c["por_simbolo"].items())
            + f"  mitades {c['mitades'][0] * 100:+.2f}% / {c['mitades'][1] * 100:+.2f}%  -> {c.get('veredicto', '')}")


def main() -> int:
    validacion.registrar_intento("wyckoff/fases", "Fase 22: secuencia SC-AR-ST-Spring-SOS-LPS con volumen (H1) y con delta (H2), 1H y 4H, BTC y ETH, horizonte 24 velas",
                                 n_configs=N_HIPOTESIS, fuente="wyckoff_fases_estudio.py")
    reporte: Dict = {}
    for tf in TIMEFRAMES:
        evs, embudos = recolectar(tf)
        sin_vol, _ = recolectar(tf, usar_volumen=False)
        h1 = evaluar(evs)
        h2 = evaluar([e for e in evs if e["delta_ok"]])
        info = E.contraste(sin_vol, "LPS", "LPSY")
        print(f"\n===== {tf} (horizonte {HORIZONTE} velas, alfa {ALFA:.4f}) =====")
        print("embudo:", json.dumps(embudos))
        print(linea("H1 volumen", h1))
        print(linea("H2 vol+delta", h2))
        print(linea("info sin volumen", info))
        for nombre, sub in (("LPS", "LPS"), ("LPSY", "LPSY")):
            r = [e["ret"] for e in evs if e["tipo"] == sub]
            if r:
                print(f"   {nombre}: n={len(r)} ret medio {np.mean(r) * 100:+.3f}%")
        reporte[tf] = {"embudo": embudos, "H1_volumen": h1, "H2_volumen_delta": h2, "info_sin_volumen": info,
                       "eventos": [{k: e[k] for k in ("sym", "tipo", "ts", "ret", "delta_ok")} for e in evs]}
    destino = Path(__file__).parent / "investigacion" / "wyckoff_fases_resultado.json"
    destino.write_text(json.dumps(reporte, indent=2, default=float))
    print(f"\nGuardado en {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
