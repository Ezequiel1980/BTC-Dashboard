"""Replica del hallazgo de Kitron & Wengrowicz (arXiv 2608.21888): a 15 minutos,
apostar CONTRA el signo de la vela anterior. Mide acierto y edge bruto en pb.

Uso:
    python3 reversion15_test.py   # corre en la VM: lee historia_velas_<SYM>_15m.json
"""
import json, math, sys
from collections import defaultdict
from datetime import datetime, timezone

def wilson(k, n):
    p = k / n; z = 1.96; d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - m, c + m

for sym in ("BTCUSDT", "ETHUSDT"):
    v = json.load(open(f"historia_velas_{sym}_15m.json"))
    t = [int(k[0]) for k in v]
    o = [float(k[1]) for k in v]; c = [float(k[4]) for k in v]
    vol = [float(k[5]) for k in v]; tb = [float(k[9]) for k in v]
    ret = [(c[i] / o[i] - 1) for i in range(len(v))]
    imb = [(2 * tb[i] - vol[i]) / vol[i] if vol[i] else 0.0 for i in range(len(v))]  # +1 = todo agresor comprador

    filas = []   # (mes, pnl_pb, gano, flujo_alineado, |ret|)
    for i in range(1, len(v)):
        if ret[i - 1] == 0 or ret[i] == 0:
            continue
        pos = -1 if ret[i - 1] > 0 else 1                  # contra la vela previa
        pnl = pos * ret[i] * 1e4                            # en puntos basicos, bruto
        mes = datetime.fromtimestamp(t[i] / 1000, tz=timezone.utc).strftime("%Y-%m")
        # el movimiento previo "lo empujo el flujo agresivo" si el desbalance apunta en su misma direccion
        alineado = imb[i - 1] * ret[i - 1] > 0
        filas.append((mes, pnl, pnl > 0, alineado, abs(imb[i - 1]), abs(ret[i - 1])))

    n = len(filas); g = sum(1 for f in filas if f[2])
    lo, hi = wilson(g, n)
    print(f"\n=== {sym} · {n} velas de 15m · {v and datetime.fromtimestamp(t[0]/1000, tz=timezone.utc).strftime('%Y-%m-%d')} a {datetime.fromtimestamp(t[-1]/1000, tz=timezone.utc).strftime('%Y-%m-%d')}")
    print(f"apostar contra la vela previa: acierto {g/n:.2%}  IC95 [{lo:.2%}, {hi:.2%}]  edge bruto medio {sum(f[1] for f in filas)/n:+.2f} pb por trade")

    # estabilidad por mes
    pm = defaultdict(list)
    for f in filas: pm[f[0]].append(f)
    print("por mes (acierto | edge pb):  " + "  ".join(
        f"{m[2:]}:{sum(1 for x in xs if x[2])/len(xs):.1%}|{sum(x[1] for x in xs)/len(xs):+.1f}" for m, xs in sorted(pm.items())))

    # condicionado a flujo agresivo: tercio superior de |desbalance| ALINEADO con el movimiento previo
    al = sorted([f for f in filas if f[3]], key=lambda f: f[4])
    cut = al[len(al) * 2 // 3:]
    resto = [f for f in filas if f not in cut]
    for etq, xs in (("flujo agresivo alineado, tercio mas fuerte", cut), ("todo lo demas", resto)):
        gg = sum(1 for x in xs if x[2]); a, b = wilson(gg, len(xs))
        print(f"  {etq:44} n={len(xs):6} acierto {gg/len(xs):.2%} [{a:.2%},{b:.2%}]  edge {sum(x[1] for x in xs)/len(xs):+.2f} pb")

    # contra el costo: ida y vuelta de 5 pb (maker/maker del paper) y de 11 pb (taker/taker de Bybit, 0,055% x 2)
    bruto = sum(f[1] for f in filas) / n
    print(f"  neto de 5 pb: {bruto-5:+.2f} pb   ·   neto de 11 pb (taker Bybit): {bruto-11:+.2f} pb")
