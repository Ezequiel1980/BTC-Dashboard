"""
¿Cuanto cuesta el stop? Misma entrada (martillo 5m; disparo en el martillo o en la vela roja previa) y mismos objetivos,
con tres stops: 'martillo' (extremo del martillo), 'min2' (minimo de las 2 ultimas velas -0,02 %) y 'liq' (sin stop: solo la
liquidacion a x40, -2,45 % de precio). Objetivo con distancia minima fija de 0,30 % (para que no dependa del stop):
fijo 0,375 / 0,625 %, FVG 50 %, 'todo' (FVG+VWAP+perfil+PDH/PDL), extremo del dia previo con barrido.
Mide: retorno neto de 5 pb en % de precio y en % de margen x40, % que toca stop, % liquidado, % objetivo, % salida por tiempo (4 h),
y de las que tocaron el stop, % en que el precio habria alcanzado el objetivo despues (dentro de la misma ventana de 4 h).
Correr:  python backtests/martillo_15m/martillo_sinstop.py
"""
import sys, json, itertools
import numpy as np
sys.path.insert(0, "backtests/martillo_15m")
import martillo as M
import martillo_niveles as N
import martillo_barrido as B
from martillo_caida import frena

X, t1, o1, h1, l1, c1, DAY, DL = N.X, N.t1, N.o1, N.h1, N.l1, N.c1, N.DAY, N.DL
LIQ = 0.0245
MIND = 0.0030
COST = 5e-4


def sim(i, side, trig, tgt, smode):
    if i < 2 or i + 3 >= N.N or X.T[i + 3] != X.T[i] + 900:
        return None
    if trig == "roja":
        p = i - 1
        if (side == 1 and not X.C[p] < X.O[p]) or (side == -1 and not X.C[p] > X.O[p]):
            return None
        lvl = max(X.H[i], X.H[p]) if side == 1 else min(X.L[i], X.L[p])
    else:
        lvl = X.H[i] if side == 1 else X.L[i]
    e5 = -1
    for j in range(i + 1, i + 4):
        if (side == 1 and X.C[j] > lvl) or (side == -1 and X.C[j] < lvl):
            e5 = j
            break
    if e5 < 0:
        return None
    e = X.C[e5]
    if smode == "martillo":
        ext = X.L[i] if side == 1 else X.H[i]
    elif smode == "min2":
        ext = min(X.L[e5], X.L[e5 - 1]) * 0.9998 if side == 1 else max(X.H[e5], X.H[e5 - 1]) * 1.0002
    else:
        ext = e * (1 - side * LIQ)
    risk = abs(e - ext) / e
    if (side == 1 and ext >= e) or (side == -1 and ext <= e) or risk < 0.0005:
        return None
    kind = tgt[0]
    if kind == "fijo":
        tpx = e * (1 + side * tgt[1])
    elif kind == "niv":
        cand = [x for x in N.niveles(e5, side, tgt[1]) if abs(x - e) / e >= MIND]
        if not cand:
            return None
        tpx = min(cand) if side == 1 else max(cand)
    else:
        d = int(DAY[e5])
        pdl = DL.get(d - 1)
        if not pdl or not B.barrido_ayer(d, side):
            return None
        tpx = pdl[3] if side == 1 else pdl[4]
        if (side == 1 and tpx <= e) or (side == -1 and tpx >= e) or abs(tpx - e) / e < MIND:
            return None
    tp = abs(tpx - e) / e
    start = X.s1[e5] + 5
    last = min(start + 240, len(t1) - 1)
    for q in range(start, last + 1):
        if (side == 1 and l1[q] <= ext) or (side == -1 and h1[q] >= ext):
            px = min(ext, o1[q]) if side == 1 else max(ext, o1[q])
            alcanza = False
            for r in range(q + 1, last + 1):
                if (side == 1 and h1[r] >= tpx) or (side == -1 and l1[r] <= tpx):
                    alcanza = True
                    break
            return side * (px - e) / e, "liq" if smode == "liq" else "sl", alcanza, t1[q]
        if (side == 1 and h1[q] >= tpx) or (side == -1 and l1[q] <= tpx):
            return tp, "tp", False, t1[q]
    return side * (c1[last] - e) / e, "t", False, t1[last]


def correr(fn, trig, tgt, smode, lo, hi):
    out, libre = [], -1
    for i in range(max(lo, 60), hi):
        if X.T[i] <= libre:
            continue
        for side in (1, -1):
            if not fn(i, side):
                continue
            r = sim(i, side, trig, tgt, smode)
            if r is None:
                continue
            out.append((i, side) + r)
            libre = r[3]
            break
    return out


def resumen(tr):
    ret = np.array([a[2] for a in tr]) - COST
    k = [a[3] for a in tr]
    sl = [a for a in tr if a[3] in ("sl", "liq")]
    return dict(n=len(tr), ret_pct=round(float(ret.mean() * 100), 4), margen40=round(float(ret.mean() * 4000), 2),
                win=round(100 * float((ret > 0).mean()), 1), tp=round(100 * k.count("tp") / len(tr), 1),
                sl=round(100 * k.count("sl") / len(tr), 1), liq=round(100 * k.count("liq") / len(tr), 1),
                tiempo=round(100 * k.count("t") / len(tr), 1),
                sl_luego_tp=round(100 * sum(1 for a in sl if a[4]) / max(1, len(sl)), 1),
                peor_pct=round(float(ret.min() * 100), 2))


if __name__ == "__main__":
    i_split = int(np.searchsorted(X.T, X.split))
    TG = {"fijo0.375": ("fijo", 0.00375), "fijo0.625": ("fijo", 0.00625), "fvg": ("niv", "fvg"), "todo": ("niv", "todo"), "barrido": ("barr",)}
    res = {}
    cab = "| disparo | contexto | objetivo | stop | n test | ret neto 5pb % | margen x40 % | win% | TP% | SL% | liquidado% | tiempo% | SL y luego TP% | peor % | ret dev % |"
    lines = [cab, "|" + "---|" * 15]
    print(cab, flush=True)
    for trig, ctx, tn, sm in itertools.product(["roja", "martillo"], ["libre", "frena"], TG, ["martillo", "min2", "liq"]):
        tgt = TG[tn]
        if ctx == "libre":
            fn = lambda i, sd: X.martillo(i, sd, 2.0, True)
        else:
            fn = lambda i, sd: X.martillo(i, sd, 2.0, False) and frena(X, i, sd, 0.003)
        te = correr(fn, trig, tgt, sm, i_split, N.N - 5)
        dv = correr(fn, trig, tgt, sm, 60, i_split)
        if len(te) < 30 or len(dv) < 30:
            continue
        a, b = resumen(te), resumen(dv)
        res[f"{trig}|{ctx}|{tn}|{sm}"] = dict(test=a, dev=b)
        ln = (f"| {trig} | {ctx} | {tn} | {sm} | {a['n']} | {a['ret_pct']:+.3f} | {a['margen40']:+.1f} | {a['win']} | {a['tp']} | {a['sl']} | {a['liq']} | "
              f"{a['tiempo']} | {a['sl_luego_tp']} | {a['peor_pct']} | {b['ret_pct']:+.3f} |")
        lines.append(ln)
        print(ln, flush=True)
        json.dump(res, open("backtests/martillo_15m/resultados_sinstop.json", "w"), indent=1)
        open("backtests/martillo_15m/resultados_sinstop.md", "w", encoding="utf-8").write("\n".join(lines))
    print("FIN", flush=True)
