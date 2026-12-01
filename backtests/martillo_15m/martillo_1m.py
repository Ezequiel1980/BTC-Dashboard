"""
Martillo + ruptura detectados en velas de 1 MINUTO (pedido de Ezequiel, 30/11).
 - martillo 1m: mecha >= 2x el cuerpo, mecha opuesta corta, rango >= 0,07 %; contexto 'libre' (cierre previo bajo el de 4 velas antes)
   o 'frena' (minimo nuevo de 8 velas y caida previa >= 0,10 %; espejo en cortos).
 - disparo: maximo del martillo ('martillo') o maximo de la vela previa roja + martillo ('roja'); entrada al CIERRE de la primera 1m
   (2da, 3ra o 4ta) que cierra mas alla. Stop: extremo del martillo o minimo de las 2 ultimas 1m -0,02 % ('min2').
 - objetivos con distancia minima 0,20 %: fijo 0,375 / 0,625 %, FVG 50 % de 5m (ultima 5m cerrada), 'todo' (FVG+VWAP+perfil+PDH/PDL del dia previo),
   extremo del dia previo con barrido ayer.
 Salida TP/SL/240 min. Costos 5 y 10 pb ida y vuelta (comision de Ezequiel: 0,05 % o 0,10 %; sin confirmar). Dev 70 % / test 30 %.
Correr:  python backtests/martillo_15m/martillo_1m.py
"""
import sys, json, itertools
import numpy as np, pandas as pd
sys.path.insert(0, "backtests/martillo_15m")
import martillo as M
import martillo_niveles as N
import martillo_barrido as B

t1, o1, h1, l1, c1 = M.t1, M.o1, M.h1, M.l1, M.c1
T, O, H, L, C = t1, o1, h1, l1, c1
NN = len(T)
MIND = 0.0020
MINR = 0.0003
LB = 8
split_idx = int(NN * 0.7)
cont = (T[3:] - T[:-3]) == 180
CONT3 = np.r_[cont, [False, False, False]]          # velas i..i+3 consecutivas

# candidatos vectorizados
rng = H - L
body = np.abs(C - O)
mx_oc, mn_oc = np.maximum(O, C), np.minimum(O, C)
wick_up = {1: mn_oc - L, -1: H - mx_oc}
opp_up = {1: H - mx_oc, -1: mn_oc - L}
base = {s: (rng / C >= 0.0007) & (wick_up[s] >= 2.0 * np.maximum(body, 1e-9)) & (opp_up[s] <= body + 0.1 * rng) for s in (1, -1)}
Cs = pd.Series(C)
libre = {1: (Cs.shift(1) < Cs.shift(4)).values, -1: (Cs.shift(1) > Cs.shift(4)).values}
Hmax = pd.Series(H).shift(1).rolling(LB).max().values
Lmin = pd.Series(L).shift(1).rolling(LB).min().values
frena = {1: (L <= Lmin) & ((Hmax - L) / Hmax >= 0.001), -1: (H >= Hmax) & ((H - Lmin) / Lmin >= 0.001)}
cands = {}
for ctx in ("libre", "frena"):
    for s in (1, -1):
        m = base[s] & (libre[s] if ctx == "libre" else frena[s]) & CONT3
        cands[(ctx, s)] = np.where(m)[0]
print({k: len(v) for k, v in cands.items()}, flush=True)


def sim(i, side, trig, tgt, smode):
    if i < 3 or i + 3 >= NN or not CONT3[i]:
        return None
    if trig == "roja":
        p = i - 1
        if (side == 1 and not C[p] < O[p]) or (side == -1 and not C[p] > O[p]):
            return None
        lvl = max(H[i], H[p]) if side == 1 else min(L[i], L[p])
    else:
        lvl = H[i] if side == 1 else L[i]
    e1 = -1
    for j in range(i + 1, i + 4):
        if (side == 1 and C[j] > lvl) or (side == -1 and C[j] < lvl):
            e1 = j
            break
    if e1 < 0:
        return None
    e = C[e1]
    if smode == "martillo":
        ext = L[i] if side == 1 else H[i]
    else:
        ext = min(L[e1], L[e1 - 1]) * 0.9998 if side == 1 else max(H[e1], H[e1 - 1]) * 1.0002
    risk = abs(e - ext) / e
    if (side == 1 and ext >= e) or (side == -1 and ext <= e) or risk < MINR:
        return None
    kind = tgt[0]
    if kind == "fijo":
        tpx = e * (1 + side * tgt[1])
    elif kind == "niv":
        j5 = int(np.searchsorted(N.X.T, T[e1] - 240, side="right")) - 1
        if j5 < 50:
            return None
        cand = [x for x in N.niveles(j5, side, tgt[1]) if (x - e) * side > 0 and abs(x - e) / e >= MIND]
        if not cand:
            return None
        tpx = min(cand) if side == 1 else max(cand)
    else:
        d = int(T[e1] // 86400)
        pdl = N.DL.get(d - 1)
        if not pdl or not B.barrido_ayer(d, side):
            return None
        tpx = pdl[3] if side == 1 else pdl[4]
        if (side == 1 and tpx <= e) or (side == -1 and tpx >= e) or abs(tpx - e) / e < MIND:
            return None
    tp = abs(tpx - e) / e
    last = min(e1 + 240, NN - 1)
    for q in range(e1 + 1, last + 1):
        if (side == 1 and L[q] <= ext) or (side == -1 and H[q] >= ext):
            px = min(ext, O[q]) if side == 1 else max(ext, O[q])
            return side * (px - e) / e, risk, tp, "sl", T[q]
        if (side == 1 and H[q] >= tpx) or (side == -1 and L[q] <= tpx):
            return tp, risk, tp, "tp", T[q]
    return side * (C[last] - e) / e, risk, tp, "t", T[last]


def correr(ctx, trig, tgt, smode, lo, hi):
    ev = []
    for s in (1, -1):
        a = cands[(ctx, s)]
        for i in a[(a >= lo) & (a < hi)]:
            ev.append((int(i), s))
    ev.sort()
    out, libre_t = [], -1
    for i, s in ev:
        if T[i] <= libre_t:
            continue
        r = sim(i, s, trig, tgt, smode)
        if r is None:
            continue
        out.append((i, s) + r)
        libre_t = r[4]
    return out


if __name__ == "__main__":
    TG = {"fijo0.375": ("fijo", 0.00375), "fijo0.625": ("fijo", 0.00625), "fvg": ("niv", "fvg"), "todo": ("niv", "todo"), "barrido": ("barr",)}
    res = {}
    cab = "| disparo | stop | contexto | objetivo | n dev | R dev 5pb | n test | win% | TP% | SL% | riesgo med % | R test 5pb (IC95) | R test 10pb | R test 0pb | ret 5pb % | ret 10pb % |"
    lines = [cab, "|" + "---|" * 16]
    print(cab, flush=True)
    for trig, sm, ctx, tn in itertools.product(["roja", "martillo"], ["martillo", "min2"], ["libre", "frena"], TG):
        tgt = TG[tn]
        te = correr(ctx, trig, tgt, sm, split_idx, NN - 5)
        dv = correr(ctx, trig, tgt, sm, 60, split_idx)
        if len(te) < 30 or len(dv) < 30:
            print(f"| {trig} | {sm} | {ctx} | {tn} | n dev {len(dv)} n test {len(te)} insuficiente |", flush=True)
            continue
        d5, t5, t10, t0 = N.est(dv, 5), N.est(te, 5), N.est(te, 10), N.est(te, 0)
        res[f"{trig}|{sm}|{ctx}|{tn}"] = dict(dev_5=d5, test_5=t5, test_10=t10, test_0=t0)
        ln = (f"| {trig} | {sm} | {ctx} | {tn} | {d5['n']} | {d5['exp_R']:+.3f} | {t5['n']} | {t5['win']} | {t5['tp']} | {t5['sl']} | {t5['riesgo_med']} | "
              f"{t5['exp_R']:+.3f} {t5['ic_R']} | {t10['exp_R']:+.3f} | {t0['exp_R']:+.3f} | {t5['exp_pct']:+.4f} | {t10['exp_pct']:+.4f} |")
        lines.append(ln)
        print(ln, flush=True)
        json.dump(res, open("backtests/martillo_15m/resultados_1m.json", "w"), indent=1)
        open("backtests/martillo_15m/resultados_1m.md", "w", encoding="utf-8").write("\n".join(lines))
    print("FIN", flush=True)
