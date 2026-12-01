"""
Regla ESTRICTA de Ezequiel (30/11, tras corregir mis graficos):
 largo : (1) martillo en una PUNTA: su minimo es menor que el de las N velas anteriores ('sin velas atras'); (2) la vela inmediatamente
         anterior al martillo es ROJA; (3) la entrada ocurre al cierre de la primera vela (2da, 3ra o 4ta) que cierra POR ENCIMA DEL MAXIMO DE ESA
         VELA ROJA (no del martillo). Corto: espejo (estrella fugaz en un maximo, vela verde previa, cierra bajo el minimo de esa vela verde).
 Stop: extremo del martillo ('martillo') o minimo de las 2 ultimas velas -0,02 % ('min2'). Objetivos: fijo 0,375 / 0,625 %, FVG 50 % (minRR 2),
 'todo' (minRR 2), extremo previo con barrido (minRR 1). 5m, mecha >= 2x. Costos 5 y 10 pb. Dev 70 % / test 30 %.
Correr:  python backtests/martillo_15m/martillo_estricto.py
"""
import sys, json, itertools
import numpy as np, pandas as pd
sys.path.insert(0, "backtests/martillo_15m")
import martillo as M
import martillo_niveles as N
import martillo_barrido as B

X, t1, o1, h1, l1, c1, DAY, DL = N.X, N.t1, N.o1, N.h1, N.l1, N.c1, N.DAY, N.DL
NN = X.N
O, H, L, C = X.O, X.H, X.L, X.C
rng = H - L
body = np.abs(C - O)
mx, mn = np.maximum(O, C), np.minimum(O, C)
wick = {1: mn - L, -1: H - mx}
opp = {1: H - mx, -1: mn - L}
base = {s: (rng / C >= 0.0015) & (wick[s] >= 2.0 * np.maximum(body, 1e-9)) & (opp[s] <= body + 0.1 * rng) for s in (1, -1)}
prev_color = {1: np.r_[False, (C[:-1] < O[:-1])], -1: np.r_[False, (C[:-1] > O[:-1])]}


def candidatos(Nn):
    Lm = pd.Series(L).shift(1).rolling(Nn).min().values
    Hm = pd.Series(H).shift(1).rolling(Nn).max().values
    ext = {1: L < Lm, -1: H > Hm}
    return {s: np.where(base[s] & ext[s] & prev_color[s])[0] for s in (1, -1)}


def sim(i, side, tgt, smode):
    if i < 3 or i + 3 >= NN or X.T[i + 3] != X.T[i] + 900:
        return None
    p = i - 1
    lvl = H[p] if side == 1 else L[p]
    e5 = -1
    for j in range(i + 1, i + 4):
        if (side == 1 and C[j] > lvl) or (side == -1 and C[j] < lvl):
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
            return side * (px - e) / e, risk, tp, "sl", t1[q], e5
        if (side == 1 and h1[q] >= tpx) or (side == -1 and l1[q] <= tpx):
            return tp, risk, tp, "tp", t1[q], e5
    return side * (c1[last] - e) / e, risk, tp, "t", t1[last], e5


def correr(cands, tgt, smode, lo, hi):
    ev = sorted((int(i), s) for s in (1, -1) for i in cands[s][(cands[s] >= lo) & (cands[s] < hi)])
    out, libre = [], -1
    for i, s in ev:
        if X.T[i] <= libre:
            continue
        r = sim(i, s, tgt, smode)
        if r is None:
            continue
        out.append((i, s) + r[:5])
        libre = r[4]
    return out


if __name__ == "__main__":
    i_split = int(np.searchsorted(X.T, X.split))
    TG = {"fijo0.375": ("fijo", 0.00375), "fijo0.625": ("fijo", 0.00625), "fvg2": ("niv", "fvg", 2.0), "todo2": ("niv", "todo", 2.0), "barrido1": ("barr", 1.0)}
    res = {}
    cab = "| punta N velas | stop | objetivo | n dev | R dev 5pb | n test | win% | TP% | SL% | riesgo med % | R test 5pb (IC95) | R test 10pb | R test 0pb | ret 5pb % |"
    lines = [cab, "|" + "---|" * 14]
    print(cab, flush=True)
    for Nn in (8, 16, 32, 64):
        cands = candidatos(Nn)
        print("N", Nn, {s: len(v) for s, v in cands.items()}, flush=True)
        for sm, tn in itertools.product(["martillo", "min2"], TG):
            tgt = TG[tn]
            te = correr(cands, tgt, sm, i_split, NN - 5)
            dv = correr(cands, tgt, sm, 60, i_split)
            if len(te) < 20 or len(dv) < 20:
                print(f"| {Nn} | {sm} | {tn} | n dev {len(dv)} n test {len(te)} insuficiente |", flush=True)
                continue
            d5, t5, t10, t0 = N.est(dv, 5), N.est(te, 5), N.est(te, 10), N.est(te, 0)
            res[f"{Nn}|{sm}|{tn}"] = dict(dev_5=d5, test_5=t5, test_10=t10, test_0=t0)
            ln = (f"| {Nn} | {sm} | {tn} | {d5['n']} | {d5['exp_R']:+.3f} | {t5['n']} | {t5['win']} | {t5['tp']} | {t5['sl']} | {t5['riesgo_med']} | "
                  f"{t5['exp_R']:+.3f} {t5['ic_R']} | {t10['exp_R']:+.3f} | {t0['exp_R']:+.3f} | {t5['exp_pct']:+.4f} |")
            lines.append(ln)
            print(ln, flush=True)
            json.dump(res, open("backtests/martillo_15m/resultados_estricto.json", "w"), indent=1)
            open("backtests/martillo_15m/resultados_estricto.md", "w", encoding="utf-8").write("\n".join(lines))
    print("FIN", flush=True)
