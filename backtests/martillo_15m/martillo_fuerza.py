"""
Filtro de FUERZA de la vela de entrada (pedido de Ezequiel, 30/11: "las velas siguientes no tenian fuerza").
Sobre la regla estricta (punta de 16 velas, vela previa roja, entrada al cierre de una de las 3 velas siguientes que supera el extremo de esa vela roja),
la vela de entrada, ademas de cerrar mas alla del extremo, debe ser FUERTE (se ignoran las rupturas debiles y vale una posterior fuerte dentro de las 3):
  F1: color a favor, cuerpo >= 60 % del rango y cierre en el 25 % mas favorable del rango
  F2: F1 + cuerpo >= 1,0 x el cuerpo medio de las 20 velas previas
  F3: F2 + volumen >= 1,2 x el volumen medio de las 20 velas previas
Preregistrado: 3 filtros x 10 (stop x objetivo) = 30 configs. Costos 5 y 10 pb. Dev 70 % / test 30 %.
Correr:  python backtests/martillo_15m/martillo_fuerza.py
"""
import sys, json, itertools
import numpy as np, pandas as pd
sys.path.insert(0, "backtests/martillo_15m")
import martillo_estricto as E
import martillo_niveles as N
import martillo_barrido as B

X, t1, o1, h1, l1, c1, DAY, DL = E.X, E.t1, E.o1, E.h1, E.l1, E.c1, E.DAY, E.DL
O, H, L, C = E.O, E.H, E.L, E.C
NN = E.NN
V = N.V
rng = np.maximum(H - L, 1e-9)
body = np.abs(C - O)
avgbody = pd.Series(body).shift(1).rolling(20).mean().values
avgvol = pd.Series(V).shift(1).rolling(20).mean().values
F1 = {1: (C > O) & (body / rng >= 0.6) & ((C - L) / rng >= 0.75), -1: (C < O) & (body / rng >= 0.6) & ((H - C) / rng >= 0.75)}
F2 = {s: F1[s] & (body >= avgbody) for s in (1, -1)}
F3 = {s: F2[s] & (V >= 1.2 * avgvol) for s in (1, -1)}
FIL = {"F1": F1, "F2": F2, "F3": F3}


def sim(i, side, tgt, smode, strong):
    if i < 3 or i + 3 >= NN or X.T[i + 3] != X.T[i] + 900:
        return None
    p = i - 1
    lvl = H[p] if side == 1 else L[p]
    e5 = -1
    for j in range(i + 1, i + 4):
        if ((side == 1 and C[j] > lvl) or (side == -1 and C[j] < lvl)) and strong[side][j]:
            e5 = j
            break
    if e5 < 0:
        return None
    e = C[e5]
    if smode == "martillo":
        ext = L[i] if side == 1 else H[i]
    else:
        ext = min(L[e5], L[e5 - 1]) * 0.9998 if side == 1 else max(H[e5], H[e5 - 1]) * 1.0002
    risk = abs(e - ext) / e
    if (side == 1 and ext >= e) or (side == -1 and ext <= e) or risk < 0.0005:
        return None
    kind = tgt[0]
    if kind == "fijo":
        tpx = e * (1 + side * tgt[1])
    elif kind == "niv":
        cand = [x for x in N.niveles(e5, side, tgt[1]) if abs(x - e) / e >= tgt[2] * risk]
        if not cand:
            return None
        tpx = min(cand) if side == 1 else max(cand)
    else:
        d = int(DAY[e5])
        pdl = DL.get(d - 1)
        if not pdl or not B.barrido_ayer(d, side):
            return None
        tpx = pdl[3] if side == 1 else pdl[4]
        if (side == 1 and tpx <= e) or (side == -1 and tpx >= e) or abs(tpx - e) / e < tgt[1] * risk:
            return None
    tp = abs(tpx - e) / e
    start = X.s1[e5] + 5
    last = min(start + 240, len(t1) - 1)
    for q in range(start, last + 1):
        if (side == 1 and l1[q] <= ext) or (side == -1 and h1[q] >= ext):
            px = min(ext, o1[q]) if side == 1 else max(ext, o1[q])
            return side * (px - e) / e, risk, tp, "sl", t1[q]
        if (side == 1 and h1[q] >= tpx) or (side == -1 and l1[q] <= tpx):
            return tp, risk, tp, "tp", t1[q]
    return side * (c1[last] - e) / e, risk, tp, "t", t1[last]


def correr(cands, tgt, smode, strong, lo, hi):
    ev = sorted((int(i), s) for s in (1, -1) for i in cands[s][(cands[s] >= lo) & (cands[s] < hi)])
    out, libre = [], -1
    for i, s in ev:
        if X.T[i] <= libre:
            continue
        r = sim(i, s, tgt, smode, strong)
        if r is None:
            continue
        out.append((i, s) + r)
        libre = r[4]
    return out


if __name__ == "__main__":
    i_split = int(np.searchsorted(X.T, X.split))
    base = E.candidatos(16)
    TG = {"fijo0.375": ("fijo", 0.00375), "fijo0.625": ("fijo", 0.00625), "fvg2": ("niv", "fvg", 2.0), "todo2": ("niv", "todo", 2.0), "barrido1": ("barr", 1.0)}
    bres = json.load(open("backtests/martillo_15m/resultados_estricto.json"))
    res = {}
    cab = "| fuerza | stop | objetivo | n dev | R dev 5pb | n test | win% | TP% | SL% | riesgo med % | R test 5pb (IC95) | R base | R test 10pb | R test 0pb |"
    lines = [cab, "|" + "---|" * 14]
    print(cab, flush=True)
    for fn_, sm, tn in itertools.product(FIL, ["martillo", "min2"], TG):
        tgt, strong = TG[tn], FIL[fn_]
        te = correr(base, tgt, sm, strong, i_split, NN - 5)
        dv = correr(base, tgt, sm, strong, 60, i_split)
        if len(te) < 20 or len(dv) < 20:
            print(f"| {fn_} | {sm} | {tn} | n dev {len(dv)} n test {len(te)} insuficiente |", flush=True)
            continue
        d5, t5, t10, t0 = N.est(dv, 5), N.est(te, 5), N.est(te, 10), N.est(te, 0)
        b = bres.get(f"16|{sm}|{tn}", {}).get("test_5", {}).get("exp_R", float("nan"))
        res[f"{fn_}|{sm}|{tn}"] = dict(dev_5=d5, test_5=t5, test_10=t10, test_0=t0, base_R=b)
        ln = (f"| {fn_} | {sm} | {tn} | {d5['n']} | {d5['exp_R']:+.3f} | {t5['n']} | {t5['win']} | {t5['tp']} | {t5['sl']} | {t5['riesgo_med']} | "
              f"{t5['exp_R']:+.3f} {t5['ic_R']} | {b:+.3f} | {t10['exp_R']:+.3f} | {t0['exp_R']:+.3f} |")
        lines.append(ln)
        print(ln, flush=True)
        json.dump(res, open("backtests/martillo_15m/resultados_fuerza.json", "w"), indent=1)
        open("backtests/martillo_15m/resultados_fuerza.md", "w", encoding="utf-8").write("\n".join(lines))
    print("FIN", flush=True)
