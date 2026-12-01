"""
Martillo + ruptura con STOP de 1R. Dos definiciones de 1R:
  extremo : SL en el extremo del martillo (minimo en largos / maximo en cortos); 1R = distancia entrada-SL. TP fijo en % (0,375 / 0,625).
  simetrico: SL a la misma distancia que el TP (1:1; = -15 % / -25 % de margen a 40x).
Si TP y SL caen en la misma vela de 1m, se asume SL primero (conservador). SL/TP no cuentan en la 1m de entrada.
Tambien sale por la primera vela del timeframe en contra posterior a la de entrada (como antes). Reporta en % de precio, R y margen a 40x.
Correr:  python backtests/martillo_15m/martillo_sl.py [repeticiones_placebo]
"""
import sys, json, itertools
import numpy as np
sys.path.insert(0, "backtests/martillo_15m")
import martillo as M
from martillo_caida import frena

t1, o1, h1, l1, c1 = M.t1, M.o1, M.h1, M.l1, M.c1


def sim_sl(X, i, side, tp, modo, slmod):
    tf, sec = X.tf, X.sec
    if i + 3 >= X.N or X.T[i + 3] != X.T[i] + 3 * sec:
        return None
    lvl = X.H[i] if side == 1 else X.L[i]
    ext = X.L[i] if side == 1 else X.H[i]
    a, b = X.s1[i] + tf, min(X.s1[i] + 4 * tf, len(t1))
    k = -1
    for q in range(a, b):
        if modo == "toque":
            if (side == 1 and h1[q] > lvl) or (side == -1 and l1[q] < lvl):
                k = q
                break
        elif (side == 1 and c1[q] > lvl) or (side == -1 and c1[q] < lvl):
            k = q
            break
    if k < 0:
        return None
    e = (max(lvl, o1[k]) if side == 1 else min(lvl, o1[k])) if modo == "toque" else c1[k]
    risk = abs(e - ext) / e if slmod == "extremo" else tp
    if risk < 0.0003:
        return None
    sl = e * (1 - side * risk)
    tpx = e * (1 + side * tp)
    ce = t1[k] // sec * sec
    last = min(k + M.MAXV * tf, len(t1) - 1)
    for q in range(k + 1, last + 1):
        if (side == 1 and l1[q] <= sl) or (side == -1 and h1[q] >= sl):
            px = min(sl, o1[q]) if side == 1 else max(sl, o1[q])
            return side * (px - e) / e, risk, t1[q]
        if (side == 1 and h1[q] >= tpx) or (side == -1 and l1[q] <= tpx):
            return tp, risk, t1[q]
        tc = t1[q] // sec * sec
        if t1[q] - tc == sec - 60 and tc > ce:
            j = int(np.searchsorted(X.T, tc))
            if j < X.N and X.T[j] == tc and X.contra(j, side):
                return side * (c1[q] - e) / e, risk, t1[q]
    return side * (c1[last] - e) / e, risk, t1[last]


def correr(X, fn, tp, modo, slmod, lo, hi):
    out, libre = [], -1
    for i in range(max(lo, 10), hi):
        if X.T[i] <= libre:
            continue
        for side in (1, -1):
            if not fn(i, side):
                continue
            r = sim_sl(X, i, side, tp, modo, slmod)
            if r is None:
                continue
            out.append((i, side, r[0], r[1]))
            libre = r[2]
            break
    return out


def st(r, costo):
    x = np.array([a[2] for a in r]) - costo / 1e4
    rr = x / np.array([a[3] for a in r])
    se = x.std(ddof=1) / np.sqrt(len(x))
    return dict(n=len(x), win=round(100 * float((x > 0).mean()), 1), exp_pct=round(float(x.mean() * 100), 4),
                exp_R=round(float(rr.mean()), 3), margen40=round(float(x.mean() * 4000), 2),
                ic=[round(float((x.mean() - 1.96 * se) * 100), 4), round(float((x.mean() + 1.96 * se) * 100), 4)],
                riesgo_med_pct=round(float(np.median([a[3] for a in r]) * 100), 3))


if __name__ == "__main__":
    REPS = int(sys.argv[1]) if len(sys.argv) > 1 else 15
    res = {}
    cab = "| TF | entrada | SL | contexto | mecha | TP % | n test | win% | riesgo mediano % | bruto % | neto 7,5pb % (IC95) | neto 7,5pb R | neto 0pb % | neto 0pb R | margen x40 (0pb) | placebo p |"
    lines = [cab, "|" + "---|" * 16]
    print(cab, flush=True)
    for tf, thr in ((15, 0.005), (5, 0.003)):
        X = M.TF(tf)
        i_split = int(np.searchsorted(X.T, X.split))
        por_q = {k: np.where(X.Q == k)[0] for k in np.unique(X.Q)}
        for slmod, ctx, modo, mx, tp in itertools.product(["extremo", "simetrico"], ["libre", "frena"], ["toque", "cierre1m"], [2.0, 3.0], [0.00375, 0.00625]):
            if ctx == "libre":
                fn = lambda i, sd: X.martillo(i, sd, mx, True)
            else:
                fn = lambda i, sd: X.martillo(i, sd, mx, False) and frena(X, i, sd, thr)
            te = correr(X, fn, tp, modo, slmod, i_split, X.N - 5)
            if len(te) < 30:
                continue
            s75, s0 = st(te, 7.5), st(te, 0)
            bruto = float(np.mean([a[2] for a in te]))
            pl = []
            for _ in range(REPS):
                rr = []
                for (i, side, *_r) in te:
                    cand = por_q[X.Q[i]]
                    cand = cand[(cand > 10) & (cand < X.N - 5)]
                    r = sim_sl(X, int(M.RNG.choice(cand)), side, tp, modo, slmod)
                    if r is not None:
                        rr.append(r[0])
                pl.append(np.mean(rr))
            p = float((np.array(pl) >= bruto).mean())
            res[f"{tf}m|{modo}|{slmod}|{ctx}|{mx}|{tp}"] = dict(test_7_5pb=s75, test_0pb=s0, bruto_pct=bruto * 100, placebo_p=p)
            ln = (f"| {tf}m | {modo} | {slmod} | {ctx} | {mx} | {tp*100:.3f} | {s75['n']} | {s75['win']} | {s75['riesgo_med_pct']} | {bruto*100:+.3f} | "
                  f"{s75['exp_pct']:+.3f} {s75['ic']} | {s75['exp_R']:+.2f} | {s0['exp_pct']:+.3f} | {s0['exp_R']:+.2f} | {s0['margen40']:+.1f} | {p:.2f} |")
            lines.append(ln)
            print(ln, flush=True)
            json.dump(res, open("backtests/martillo_15m/resultados_sl.json", "w"), indent=1)
            open("backtests/martillo_15m/resultados_sl.md", "w", encoding="utf-8").write("\n".join(lines))
    print("FIN", flush=True)
