"""
Martillo 5m + ruptura con OBJETIVO ESTRUCTURAL (descripcion de Ezequiel, 30/11):
 - Vela 1 = martillo (estrella fugaz en cortos) en 5m. Entrada al CIERRE de la primera vela 5m (la 2da, 3ra o 4ta) que cierra
   mas alla de su maximo (minimo). Stop = extremo del martillo (1R = distancia entrada-stop; riesgo minimo 0,10 %).
 - Objetivo = nivel mas cercano a favor que de >= minRR, entre:
     'fvg'  : 50 % de un FVG de 5m sin llenar formado en las ultimas 48 velas (en largos, FVG bajista; en cortos, alcista)
     'todo' : lo anterior + VWAP diario (00:00 UTC) + POC/VAH/VAL y PDH/PDL del dia previo (perfil de 5m, area de valor 70 %)
 - Salida por TP, SL (si ambos en la misma 1m, SL primero), tope de 240 min; variante 'contra1m': cierre de la primera 1m en contra.
 Costos 0 y 7,5 pb ida y vuelta. Resultados en R. Dev 70 % / test 30 %. Placebo: velas al azar del mismo trimestre y lado.
Correr:  python backtests/martillo_15m/martillo_niveles.py [repeticiones_placebo]
"""
import sys, json, itertools
import numpy as np, pandas as pd
sys.path.insert(0, "backtests/martillo_15m")
import martillo as M
from martillo_caida import frena

t1, o1, h1, l1, c1 = M.t1, M.o1, M.h1, M.l1, M.c1
X = M.TF(5)
N = X.N
# volumen por vela 5m (mismo filtrado que martillo.py)
_raw = np.load("investigacion/cache/BTCUSDT_1m_taker.npy")[:, :6]
_d = pd.DataFrame(_raw, columns=["t", "o", "h", "l", "c", "v"])
_d = _d[~((_d.o == 10000) & (_d.h == 10000))].drop_duplicates("t").sort_values("t").reset_index(drop=True)
V = _d.groupby(_d.t // 300 * 300).v.sum().reindex(X.T).values
TP_ = (X.H + X.L + X.C) / 3
DAY = X.T // 86400
cv = pd.Series(V).groupby(DAY).cumsum().values
cpv = pd.Series(TP_ * V).groupby(DAY).cumsum().values
VWAP = cpv / np.where(cv > 0, cv, np.nan)
# niveles del dia previo
DL = {}
for d in np.unique(DAY):
    m = np.where(DAY == d)[0]
    if len(m) < 200:
        continue
    st_ = X.C[m].mean() * 0.0005
    bins = np.arange(X.L[m].min(), X.H[m].max() + st_, st_)
    hist, edges = np.histogram(TP_[m], bins=bins, weights=V[m])
    k = hist.argmax(); lo = hi = k; acc = hist[k]; tot = hist.sum()
    while acc < 0.7 * tot and (lo > 0 or hi < len(hist) - 1):
        up = hist[hi + 1] if hi < len(hist) - 1 else -1
        dn = hist[lo - 1] if lo > 0 else -1
        if up >= dn:
            hi += 1; acc += up
        else:
            lo -= 1; acc += dn
    DL[int(d)] = ((edges[k] + edges[k + 1]) / 2, edges[hi + 1], edges[lo], X.H[m].max(), X.L[m].min())
MINRISK = 0.0010
FVGW = 48


def niveles(e5, side, conjunto):
    """Precios candidatos a objetivo (a favor de la operacion) en la vela de entrada e5."""
    c = X.C[e5]
    out = []
    lo_k = max(2, e5 - FVGW)
    for k in range(lo_k, e5 + 1):
        if side == 1 and X.L[k - 2] > X.H[k]:
            mid = (X.L[k - 2] + X.H[k]) / 2
            if mid > c and (k == e5 or X.H[k + 1:e5 + 1].max() < mid):
                out.append(mid)
        elif side == -1 and X.H[k - 2] < X.L[k]:
            mid = (X.H[k - 2] + X.L[k]) / 2
            if mid < c and (k == e5 or X.L[k + 1:e5 + 1].min() > mid):
                out.append(mid)
    if conjunto == "todo":
        v = VWAP[e5]
        if not np.isnan(v):
            out.append(v)
        p = DL.get(int(DAY[e5]) - 1)
        if p:
            out.extend(p)
        out = [x for x in out if (x > c if side == 1 else x < c)]
    return out


def sim(i, side, conjunto, minrr, salida):
    if i + 3 >= N or X.T[i + 3] != X.T[i] + 900:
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
    if risk < MINRISK or (side == 1 and ext >= e) or (side == -1 and ext <= e):
        return None
    cand = [x for x in niveles(e5, side, conjunto) if abs(x - e) / e >= minrr * risk]
    if not cand:
        return None
    tpx = min(cand) if side == 1 else max(cand)
    tp = abs(tpx - e) / e
    sl = ext
    start = X.s1[e5] + 5
    last = min(start + 240, len(t1) - 1)
    for q in range(start, last + 1):
        if (side == 1 and l1[q] <= sl) or (side == -1 and h1[q] >= sl):
            px = min(sl, o1[q]) if side == 1 else max(sl, o1[q])
            return side * (px - e) / e, risk, tp, "sl", t1[q]
        if (side == 1 and h1[q] >= tpx) or (side == -1 and l1[q] <= tpx):
            return tp, risk, tp, "tp", t1[q]
        if salida == "contra1m" and ((side == 1 and c1[q] < o1[q]) or (side == -1 and c1[q] > o1[q])):
            return side * (c1[q] - e) / e, risk, tp, "c1m", t1[q]
    return side * (c1[last] - e) / e, risk, tp, "t", t1[last]


def correr(fn, conjunto, minrr, salida, lo, hi):
    out, libre = [], -1
    for i in range(max(lo, 60), hi):
        if X.T[i] <= libre:
            continue
        for side in (1, -1):
            if not fn(i, side):
                continue
            r = sim(i, side, conjunto, minrr, salida)
            if r is None:
                continue
            out.append((i, side) + r)
            libre = r[4]
            break
    return out


def est(tr, costo):
    ret = np.array([a[2] for a in tr]); rk = np.array([a[3] for a in tr])
    x = ret - costo / 1e4
    R = x / rk
    se = R.std(ddof=1) / np.sqrt(len(R))
    kinds = [a[5] for a in tr]
    return dict(n=len(R), win=round(100 * float((x > 0).mean()), 1), exp_R=round(float(R.mean()), 3),
                ic_R=[round(float(R.mean() - 1.96 * se), 3), round(float(R.mean() + 1.96 * se), 3)],
                exp_pct=round(float(x.mean() * 100), 4), margen40=round(float(x.mean() * 4000), 2),
                tp=round(100 * kinds.count("tp") / len(tr), 1), sl=round(100 * kinds.count("sl") / len(tr), 1),
                rr_obj_med=round(float(np.median([a[4] / a[3] for a in tr])), 2), riesgo_med=round(float(np.median(rk) * 100), 3))


if __name__ == "__main__":
    REPS = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    i_split = int(np.searchsorted(X.T, X.split))
    por_q = {k: np.where(X.Q == k)[0] for k in np.unique(X.Q)}
    res = {}
    cab = "| objetivo | minRR | salida | contexto | mecha | n dev | R dev 7,5pb | n test | win% | TP% | SL% | RR obj mediano | riesgo mediano % | R test 7,5pb (IC95) | R test 0pb | margen x40 (0pb) | placebo p |"
    lines = [cab, "|" + "---|" * 17]
    print(cab, flush=True)
    for conj, minrr, salida, ctx, mx in itertools.product(["fvg", "todo"], [1.0, 2.0, 3.0], ["tp_sl", "contra1m"], ["libre", "frena"], [2.0, 3.0]):
        if ctx == "libre":
            fn = lambda i, sd: X.martillo(i, sd, mx, True)
        else:
            fn = lambda i, sd: X.martillo(i, sd, mx, False) and frena(X, i, sd, 0.003)
        dev = correr(fn, conj, minrr, salida, 60, i_split)
        te = correr(fn, conj, minrr, salida, i_split, N - 5)
        if len(dev) < 30 or len(te) < 30:
            print(f"| {conj} | {minrr} | {salida} | {ctx} | {mx} | n dev {len(dev)} n test {len(te)} insuficiente |", flush=True)
            continue
        d75, t75, t0 = est(dev, 7.5), est(te, 7.5), est(te, 0)
        bruto = float(np.mean([a[2] / a[3] for a in te]))
        pl = []
        for _ in range(REPS):
            rr = []
            for (i, side, *_r) in te:
                c = por_q[X.Q[i]]
                c = c[(c > 60) & (c < N - 5)]
                r = sim(int(M.RNG.choice(c)), side, conj, minrr, salida)
                if r is not None:
                    rr.append(r[0] / r[1])
            pl.append(np.mean(rr))
        p = float((np.array(pl) >= bruto).mean())
        res[f"{conj}|{minrr}|{salida}|{ctx}|{mx}"] = dict(dev_7_5=d75, test_7_5=t75, test_0=t0, placebo_p=p, placebo_R=float(np.mean(pl)), bruto_R=bruto)
        ln = (f"| {conj} | {minrr} | {salida} | {ctx} | {mx} | {d75['n']} | {d75['exp_R']:+.3f} | {t75['n']} | {t75['win']} | {t75['tp']} | {t75['sl']} | "
              f"{t75['rr_obj_med']} | {t75['riesgo_med']} | {t75['exp_R']:+.3f} {t75['ic_R']} | {t0['exp_R']:+.3f} | {t0['margen40']:+.1f} | {p:.2f} |")
        lines.append(ln)
        print(ln, flush=True)
        json.dump(res, open("backtests/martillo_15m/resultados_niveles.json", "w"), indent=1)
        open("backtests/martillo_15m/resultados_niveles.md", "w", encoding="utf-8").write("\n".join(lines))
    print("FIN", flush=True)
