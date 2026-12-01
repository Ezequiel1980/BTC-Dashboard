"""
Martillo 5m + ruptura con objetivo = extremo del dia previo (PDL en cortos, PDH en largos), separando si AYER hubo barrido:
  barrido  : el extremo de ayer barrio al del dia anterior (low_ayer < low_antes y cierre de ayer > low_antes; espejo para maximos)
  cualquiera: sin esa condicion (control)
Entrada, stop (extremo del martillo, 1R) y simulacion como en martillo_niveles.py; salida TP/SL/240 min. minRR 1, 2, 3.
Correr:  python backtests/martillo_15m/martillo_barrido.py [repeticiones_placebo]
"""
import sys, json, itertools
import numpy as np
sys.path.insert(0, "backtests/martillo_15m")
import martillo as M
import martillo_niveles as N
from martillo_caida import frena

X, DL, DAY, t1, o1, h1, l1, c1 = N.X, N.DL, N.DAY, N.t1, N.o1, N.h1, N.l1, N.c1
DCLOSE = {}
for d in np.unique(DAY):
    m = np.where(DAY == d)[0]
    DCLOSE[int(d)] = X.C[m[-1]]


def barrido_ayer(d, side):
    """Para cortos (objetivo PDL): ayer barrio el minimo del dia anterior. Para largos (PDH): barrio el maximo."""
    a, b = DL.get(d - 1), DL.get(d - 2)
    if not a or not b:
        return False
    if side == -1:
        return a[4] < b[4] and DCLOSE[d - 1] > b[4]
    return a[3] > b[3] and DCLOSE[d - 1] < b[3]


def sim(i, side, modo, minrr):
    if i + 3 >= N.N or X.T[i + 3] != X.T[i] + 900:
        return None
    lvl = X.H[i] if side == 1 else X.L[i]
    ext = X.L[i] if side == 1 else X.H[i]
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
    d = int(DAY[e5])
    p = DL.get(d - 1)
    if not p:
        return None
    if modo == "barrido" and not barrido_ayer(d, side):
        return None
    tpx = p[3] if side == 1 else p[4]
    if (side == 1 and tpx <= e) or (side == -1 and tpx >= e):
        return None
    tp = abs(tpx - e) / e
    if tp < minrr * risk:
        return None
    start = X.s1[e5] + 5
    last = min(start + 240, len(t1) - 1)
    for q in range(start, last + 1):
        if (side == 1 and l1[q] <= ext) or (side == -1 and h1[q] >= ext):
            px = min(ext, o1[q]) if side == 1 else max(ext, o1[q])
            return side * (px - e) / e, risk, tp, "sl", t1[q]
        if (side == 1 and h1[q] >= tpx) or (side == -1 and l1[q] <= tpx):
            return tp, risk, tp, "tp", t1[q]
    return side * (c1[last] - e) / e, risk, tp, "t", t1[last]


def correr(fn, modo, minrr, lo, hi):
    out, libre = [], -1
    for i in range(max(lo, 60), hi):
        if X.T[i] <= libre:
            continue
        for side in (1, -1):
            if not fn(i, side):
                continue
            r = sim(i, side, modo, minrr)
            if r is None:
                continue
            out.append((i, side) + r)
            libre = r[4]
            break
    return out


if __name__ == "__main__":
    REPS = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    i_split = int(np.searchsorted(X.T, X.split))
    por_q = {k: np.where(X.Q == k)[0] for k in np.unique(X.Q)}
    res = {}
    cab = "| objetivo | minRR | contexto | mecha | n dev | R dev 7,5pb | n test | win% | TP% | SL% | RR obj mediano | riesgo mediano % | R test 7,5pb (IC95) | R test 0pb | margen x40 (0pb) | placebo p |"
    lines = [cab, "|" + "---|" * 16]
    print(cab, flush=True)
    for modo, minrr, ctx, mx in itertools.product(["barrido", "cualquiera"], [1.0, 2.0, 3.0], ["libre", "frena"], [2.0, 3.0]):
        if ctx == "libre":
            fn = lambda i, sd: X.martillo(i, sd, mx, True)
        else:
            fn = lambda i, sd: X.martillo(i, sd, mx, False) and frena(X, i, sd, 0.003)
        dev = correr(fn, modo, minrr, 60, i_split)
        te = correr(fn, modo, minrr, i_split, N.N - 5)
        if len(dev) < 20 or len(te) < 20:
            print(f"| {modo} | {minrr} | {ctx} | {mx} | n dev {len(dev)} n test {len(te)} insuficiente |", flush=True)
            continue
        d75, t75, t0 = N.est(dev, 7.5), N.est(te, 7.5), N.est(te, 0)
        bruto = float(np.mean([a[2] / a[3] for a in te]))
        pl = []
        for _ in range(REPS):
            rr = []
            for (i, side, *_r) in te:
                c = por_q[X.Q[i]]
                c = c[(c > 60) & (c < N.N - 5)]
                r = sim(int(M.RNG.choice(c)), side, modo, minrr)
                if r is not None:
                    rr.append(r[0] / r[1])
            if rr:
                pl.append(np.mean(rr))
        p = float((np.array(pl) >= bruto).mean())
        res[f"{modo}|{minrr}|{ctx}|{mx}"] = dict(dev_7_5=d75, test_7_5=t75, test_0=t0, placebo_p=p, bruto_R=bruto)
        ln = (f"| {modo} | {minrr} | {ctx} | {mx} | {d75['n']} | {d75['exp_R']:+.3f} | {t75['n']} | {t75['win']} | {t75['tp']} | {t75['sl']} | "
              f"{t75['rr_obj_med']} | {t75['riesgo_med']} | {t75['exp_R']:+.3f} {t75['ic_R']} | {t0['exp_R']:+.3f} | {t0['margen40']:+.1f} | {p:.2f} |")
        lines.append(ln)
        print(ln, flush=True)
        json.dump(res, open("backtests/martillo_15m/resultados_barrido.json", "w"), indent=1)
        open("backtests/martillo_15m/resultados_barrido.md", "w", encoding="utf-8").write("\n".join(lines))
    print("FIN", flush=True)
