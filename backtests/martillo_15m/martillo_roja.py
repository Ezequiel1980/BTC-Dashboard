"""
Martillo 5m con disparo en la vela PREVIA (parametro nuevo de Ezequiel, 30/11):
  largo : la vela anterior al martillo es roja (la de la caida); las velas 2-4 deben superar el MAXIMO de esa vela roja
          (y del martillo) y la entrada es al cierre de la primera que cierra por encima. Corto: espejo (vela verde previa, mina su minimo).
  control 'martillo': disparo en el maximo del martillo solamente (regla anterior), sobre las mismas senales.
Stop = extremo del martillo (1R). Objetivos: fijo 0,375 / 0,625 %, FVG 50 % (minRR 2, 3), 'todo' (FVG+VWAP+perfil+PDH/PDL, minRR 3),
extremo del dia previo con barrido ayer (minRR 1, 3). Salida TP/SL/240 min. Costos 0 y 5 pb (los reales de Ezequiel). Dev 70 % / test 30 %.
Correr:  python backtests/martillo_15m/martillo_roja.py [repeticiones_placebo]
"""
import sys, json, itertools
import numpy as np
sys.path.insert(0, "backtests/martillo_15m")
import martillo as M
import martillo_niveles as N
import martillo_barrido as B
from martillo_caida import frena

X, t1, o1, h1, l1, c1, DAY, DL = N.X, N.t1, N.o1, N.h1, N.l1, N.c1, N.DAY, N.DL


def sim(i, side, trig, tgt):
    if i < 2 or i + 3 >= N.N or X.T[i + 3] != X.T[i] + 900:
        return None
    ext = X.L[i] if side == 1 else X.H[i]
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
    risk = abs(e - ext) / e
    if risk < N.MINRISK or (side == 1 and ext >= e) or (side == -1 and ext <= e):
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


def correr(fn, trig, tgt, lo, hi):
    out, libre = [], -1
    for i in range(max(lo, 60), hi):
        if X.T[i] <= libre:
            continue
        for side in (1, -1):
            if not fn(i, side):
                continue
            r = sim(i, side, trig, tgt)
            if r is None:
                continue
            out.append((i, side) + r)
            libre = r[4]
            break
    return out


if __name__ == "__main__":
    REPS = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    i_split = int(np.searchsorted(X.T, X.split))
    por_q = {k: np.where(X.Q == k)[0] for k in np.unique(X.Q)}
    TG = {"fijo0.375": ("fijo", 0.00375), "fijo0.625": ("fijo", 0.00625), "fvg2": ("niv", "fvg", 2.0), "fvg3": ("niv", "fvg", 3.0),
          "todo3": ("niv", "todo", 3.0), "barrido1": ("barr", 1.0), "barrido3": ("barr", 3.0)}
    res = {}
    cab = "| disparo | objetivo | contexto | mecha | n dev | R dev 5pb | n test | win% | TP% | SL% | riesgo med % | R test 5pb (IC95) | R test 0pb | placebo p |"
    lines = [cab, "|" + "---|" * 14]
    print(cab, flush=True)
    for tn, trig, ctx, mx in itertools.product(TG, ["roja", "martillo"], ["libre", "frena"], [2.0, 3.0]):
        tgt = TG[tn]
        if ctx == "libre":
            fn = lambda i, sd: X.martillo(i, sd, mx, True)
        else:
            fn = lambda i, sd: X.martillo(i, sd, mx, False) and frena(X, i, sd, 0.003)
        dev = correr(fn, trig, tgt, 60, i_split)
        te = correr(fn, trig, tgt, i_split, N.N - 5)
        if len(dev) < 20 or len(te) < 20:
            print(f"| {trig} | {tn} | {ctx} | {mx} | n dev {len(dev)} n test {len(te)} insuficiente |", flush=True)
            continue
        d5, t5, t0 = N.est(dev, 5), N.est(te, 5), N.est(te, 0)
        bruto = float(np.mean([a[2] / a[3] for a in te]))
        pl = []
        for _ in range(REPS):
            rr = []
            for (i, side, *_r) in te:
                c = por_q[X.Q[i]]
                c = c[(c > 60) & (c < N.N - 5)]
                r = sim(int(M.RNG.choice(c)), side, trig, tgt)
                if r is not None:
                    rr.append(r[0] / r[1])
            if rr:
                pl.append(np.mean(rr))
        p = float((np.array(pl) >= bruto).mean())
        res[f"{trig}|{tn}|{ctx}|{mx}"] = dict(dev_5=d5, test_5=t5, test_0=t0, placebo_p=p, bruto_R=bruto)
        ln = (f"| {trig} | {tn} | {ctx} | {mx} | {d5['n']} | {d5['exp_R']:+.3f} | {t5['n']} | {t5['win']} | {t5['tp']} | {t5['sl']} | {t5['riesgo_med']} | "
              f"{t5['exp_R']:+.3f} {t5['ic_R']} | {t0['exp_R']:+.3f} | {p:.2f} |")
        lines.append(ln)
        print(ln, flush=True)
        json.dump(res, open("backtests/martillo_15m/resultados_roja.json", "w"), indent=1)
        open("backtests/martillo_15m/resultados_roja.md", "w", encoding="utf-8").write("\n".join(lines))
    print("FIN", flush=True)
