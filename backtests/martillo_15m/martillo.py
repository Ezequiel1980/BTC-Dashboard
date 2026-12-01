"""
Scalp martillo / estrella fugaz en 5m y 15m (BTC), resolucion intravela con velas de 1 minuto.
Reversion = vela 1 (martillo: mecha >= 2x o 3x el cuerpo, mecha opuesta corta, rango >= 0,15 %; opcional contexto: caida previa).
Entrada en las velas 2, 3 o 4 al romper el extremo del martillo, en dos variantes:
  toque    : a mercado en cuanto el precio cruza el extremo (entrada en el extremo, o en la apertura si hay hueco)
  cierre1m : a mercado al cierre de la primera vela de 1m que cierra mas alla del extremo
Salida: TP fijo en % de precio (0,375 % y 0,625 % = 15 % y 25 % de margen a 40x), o cierre de la primera vela del
timeframe que va en contra (de color contrario) posterior a la de entrada; tope 96 velas. Sin stop duro.
En la 1m de entrada por 'toque' el TP no cuenta (conservador). Sin solapamiento de operaciones.
Costo ida y vuelta 0 / 4 / 7,5 pb. Dev 70 % inicial, test 30 % final. Placebo: velas al azar del mismo trimestre, mismo lado.
Correr desde la raiz:  python backtests/martillo_15m/martillo.py [repeticiones_placebo]
"""
import sys, json, itertools, warnings
import numpy as np, pandas as pd

warnings.filterwarnings("ignore")
sys.stdout.reconfigure(encoding="utf-8")
RNG = np.random.default_rng(11)
RAW = np.load("investigacion/cache/BTCUSDT_1m_taker.npy")[:, :5]
d1 = pd.DataFrame(RAW, columns=["t", "o", "h", "l", "c"])
d1 = d1[~((d1.o == 10000) & (d1.h == 10000))].drop_duplicates("t").sort_values("t").reset_index(drop=True)
t1 = d1.t.values.astype(np.int64)
o1, h1, l1, c1 = (d1[k].values for k in "ohlc")
MAXV = 96
LIQ40 = 0.0245


class TF:
    def __init__(s, tf):
        s.tf, s.sec = tf, 60 * tf
        g = d1.groupby(d1.t // s.sec * s.sec)
        d = g.agg(o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"), n=("t", "size"))
        d = d[d.n == tf]
        s.T = d.index.values.astype(np.int64)
        s.O, s.H, s.L, s.C = (d[k].values for k in "ohlc")
        s.s1 = np.searchsorted(t1, s.T)
        s.N = len(s.T)
        s.Q = pd.to_datetime(s.T, unit="s", utc=True).to_period("Q").astype(str).values
        s.Y = pd.to_datetime(s.T, unit="s", utc=True).year.values
        s.split = s.T[int(s.N * 0.7)]

    def martillo(s, i, side, mx, ctx):
        H, L, O, C = s.H[i], s.L[i], s.O[i], s.C[i]
        rng = H - L
        if rng <= 0 or rng / C < 0.0015:
            return False
        body = abs(C - O)
        wick, opp = (min(O, C) - L, H - max(O, C)) if side == 1 else (H - max(O, C), min(O, C) - L)
        if wick < mx * max(body, 1e-9) or opp > body + 0.1 * rng:
            return False
        if ctx and i >= 4:
            return (s.C[i - 1] < s.C[i - 4]) if side == 1 else (s.C[i - 1] > s.C[i - 4])
        return True

    def contra(s, j, side):
        return (s.C[j] < s.O[j]) if side == 1 else (s.C[j] > s.O[j])

    def sim(s, i, side, tp, modo):
        tf, sec = s.tf, s.sec
        if i + 3 >= s.N or s.T[i + 3] != s.T[i] + 3 * sec:
            return None
        lvl = s.H[i] if side == 1 else s.L[i]
        a, b = s.s1[i] + tf, min(s.s1[i] + 4 * tf, len(t1))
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
        ce = t1[k] // sec * sec
        tpx = e * (1 + side * tp)
        adv = 0.0
        last = min(k + MAXV * tf, len(t1) - 1)
        for q in range(k, last + 1):
            adv = max(adv, side * (e - (l1[q] if side == 1 else h1[q])) / e)
            if q > k and ((side == 1 and h1[q] >= tpx) or (side == -1 and l1[q] <= tpx)):
                return tp, adv, t1[q]
            tc = t1[q] // sec * sec
            if t1[q] - tc == sec - 60 and tc > ce:
                j = int(np.searchsorted(s.T, tc))
                if j < s.N and s.T[j] == tc and s.contra(j, side):
                    return side * (c1[q] - e) / e, adv, t1[q]
        return side * (c1[last] - e) / e, adv, t1[last]

    def correr(s, fn, tp, modo, lo, hi):
        out, libre = [], -1
        for i in range(max(lo, 5), hi):
            if s.T[i] <= libre:
                continue
            for side in (1, -1):
                if not fn(i, side):
                    continue
                r = s.sim(i, side, tp, modo)
                if r is None:
                    continue
                out.append((i, side, r[0], r[1]))
                libre = r[2]
                break
        return out


def stats(r, costo):
    x = np.array([a[2] for a in r]) - costo / 1e4
    se = x.std(ddof=1) / np.sqrt(len(x))
    return dict(n=len(x), win=round(100 * float((x > 0).mean()), 1), exp_pct=round(float(x.mean() * 100), 4),
                margen40=round(float(x.mean() * 4000), 2),
                ic=[round(float((x.mean() - 1.96 * se) * 100), 4), round(float((x.mean() + 1.96 * se) * 100), 4)],
                peor=round(float(x.min() * 100), 2), liq=int(sum(1 for a in r if a[3] >= LIQ40)))


if __name__ == "__main__":
    REPS = int(sys.argv[1]) if len(sys.argv) > 1 else 25
    res = {}
    cab = "| TF | entrada | mecha | ctx | TP % | n dev | exp dev 7,5pb % | n test | win% | bruto test % | neto 7,5pb % (IC95) | neto 4pb % | neto 0pb % | margen x40 (7,5pb) | peor % | liq 40x | placebo p |"
    lines = [cab, "|" + "---|" * 17]
    print(cab, flush=True)
    for tf in (15, 5):
        X = TF(tf)
        i_split = int(np.searchsorted(X.T, X.split))
        por_q = {k: np.where(X.Q == k)[0] for k in np.unique(X.Q)}
        for modo, mx, ctx, tp in itertools.product(["toque", "cierre1m"], [2.0, 3.0], [False, True], [0.00375, 0.00625]):
            fn = lambda i, sd: X.martillo(i, sd, mx, ctx)
            dev = X.correr(fn, tp, modo, 5, i_split)
            te = X.correr(fn, tp, modo, i_split, X.N - 5)
            if len(dev) < 30 or len(te) < 30:
                continue
            sd_, st, s4, s0 = stats(dev, 7.5), stats(te, 7.5), stats(te, 4), stats(te, 0)
            bruto = float(np.mean([a[2] for a in te]))
            pl = []
            for _ in range(REPS):
                rr = []
                for (i, side, *_r) in te:
                    cand = por_q[X.Q[i]]
                    cand = cand[(cand > 5) & (cand < X.N - 5)]
                    r = X.sim(int(RNG.choice(cand)), side, tp, modo)
                    if r is not None:
                        rr.append(r[0])
                pl.append(np.mean(rr))
            p = float((np.array(pl) >= bruto).mean())
            anual = {}
            for y in np.unique(X.Y[[a[0] for a in te]]):
                v = [a[2] - 7.5e-4 for a in te if X.Y[a[0]] == y]
                anual[int(y)] = [len(v), round(float(np.mean(v) * 100), 3)]
            res[f"{tf}m|{modo}|{mx}|{ctx}|{tp}"] = dict(dev=sd_, test=st, test_4pb=s4, test_0pb=s0, placebo_media_pct=float(np.mean(pl) * 100),
                                                       placebo_p=p, bruto_test_pct=bruto * 100, anual_neto_7_5pb=anual)
            ln = (f"| {tf}m | {modo} | {mx} | {ctx} | {tp*100:.3f} | {sd_['n']} | {sd_['exp_pct']:+.3f} | {st['n']} | {st['win']} | {bruto*100:+.3f} | "
                  f"{st['exp_pct']:+.3f} {st['ic']} | {s4['exp_pct']:+.3f} | {s0['exp_pct']:+.3f} | {st['margen40']:+.1f} | {st['peor']} | {st['liq']} | {p:.2f} |")
            lines.append(ln)
            print(ln, flush=True)
            json.dump(res, open("backtests/martillo_15m/resultados.json", "w"), indent=1)
            open("backtests/martillo_15m/resultados.md", "w", encoding="utf-8").write("\n".join(lines))
    print("FIN", flush=True)
