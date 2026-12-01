"""
Martillo + ruptura con la SALIDA evaluada en 1 minuto (pedido de Ezequiel): la posicion se cierra al cierre de la primera
vela de 1m posterior a la entrada que va en contra. Dos definiciones de "en contra" (largos; cortos espejo):
  color : la 1m cierra bajo su apertura
  rompe : la 1m cierra bajo el minimo de la 1m anterior (mas laxa)
Mas TP fijo (0,375 / 0,625 %), con o sin SL en el extremo del martillo. TF 5m y 15m. SL/TP/salida no cuentan en la 1m de entrada.
Correr:  python backtests/martillo_15m/martillo_salida1m.py [repeticiones_placebo]
"""
import sys, json, itertools
import numpy as np
sys.path.insert(0, "backtests/martillo_15m")
import martillo as M
from martillo_caida import frena

t1, o1, h1, l1, c1 = M.t1, M.o1, M.h1, M.l1, M.c1


def sim1(X, i, side, tp, modo, sl_on, salida):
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
    risk = abs(e - ext) / e
    if sl_on and risk < 0.0003:
        return None
    sl = e * (1 - side * risk)
    tpx = e * (1 + side * tp)
    last = min(k + 240, len(t1) - 1)
    for q in range(k + 1, last + 1):
        if sl_on and ((side == 1 and l1[q] <= sl) or (side == -1 and h1[q] >= sl)):
            px = min(sl, o1[q]) if side == 1 else max(sl, o1[q])
            return side * (px - e) / e, t1[q]
        if (side == 1 and h1[q] >= tpx) or (side == -1 and l1[q] <= tpx):
            return tp, t1[q]
        if salida == "color":
            ctr = (c1[q] < o1[q]) if side == 1 else (c1[q] > o1[q])
        else:
            ctr = (c1[q] < l1[q - 1]) if side == 1 else (c1[q] > h1[q - 1])
        if ctr:
            return side * (c1[q] - e) / e, t1[q]
    return side * (c1[last] - e) / e, t1[last]


def correr(X, fn, tp, modo, sl_on, salida, lo, hi):
    out, libre = [], -1
    for i in range(max(lo, 10), hi):
        if X.T[i] <= libre:
            continue
        for side in (1, -1):
            if not fn(i, side):
                continue
            r = sim1(X, i, side, tp, modo, sl_on, salida)
            if r is None:
                continue
            out.append((i, side, r[0]))
            libre = r[1]
            break
    return out


def st(r, costo):
    x = np.array([a[2] for a in r]) - costo / 1e4
    se = x.std(ddof=1) / np.sqrt(len(x))
    return dict(n=len(x), win=round(100 * float((x > 0).mean()), 1), exp_pct=round(float(x.mean() * 100), 4),
                margen40=round(float(x.mean() * 4000), 2),
                ic=[round(float((x.mean() - 1.96 * se) * 100), 4), round(float((x.mean() + 1.96 * se) * 100), 4)])


if __name__ == "__main__":
    REPS = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    res = {}
    cab = "| TF | entrada | salida 1m | SL extremo | contexto | mecha | TP % | n test | win% | bruto % | neto 7,5pb % (IC95) | neto 0pb % | margen x40 (0pb) | placebo p |"
    lines = [cab, "|" + "---|" * 14]
    print(cab, flush=True)
    for tf, thr in ((15, 0.005), (5, 0.003)):
        X = M.TF(tf)
        i_split = int(np.searchsorted(X.T, X.split))
        por_q = {k: np.where(X.Q == k)[0] for k in np.unique(X.Q)}
        for salida, sl_on, ctx, modo, mx, tp in itertools.product(["color", "rompe"], [False, True], ["libre", "frena"], ["toque", "cierre1m"], [2.0, 3.0], [0.00375, 0.00625]):
            if ctx == "libre":
                fn = lambda i, sd: X.martillo(i, sd, mx, True)
            else:
                fn = lambda i, sd: X.martillo(i, sd, mx, False) and frena(X, i, sd, thr)
            te = correr(X, fn, tp, modo, sl_on, salida, i_split, X.N - 5)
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
                    r = sim1(X, int(M.RNG.choice(cand)), side, tp, modo, sl_on, salida)
                    if r is not None:
                        rr.append(r[0])
                pl.append(np.mean(rr))
            p = float((np.array(pl) >= bruto).mean())
            res[f"{tf}m|{modo}|{salida}|{sl_on}|{ctx}|{mx}|{tp}"] = dict(test_7_5pb=s75, test_0pb=s0, bruto_pct=bruto * 100, placebo_p=p)
            ln = (f"| {tf}m | {modo} | {salida} | {sl_on} | {ctx} | {mx} | {tp*100:.3f} | {s75['n']} | {s75['win']} | {bruto*100:+.3f} | "
                  f"{s75['exp_pct']:+.3f} {s75['ic']} | {s0['exp_pct']:+.3f} | {s0['margen40']:+.1f} | {p:.2f} |")
            lines.append(ln)
            print(ln, flush=True)
            json.dump(res, open("backtests/martillo_15m/resultados_salida1m.json", "w"), indent=1)
            open("backtests/martillo_15m/resultados_salida1m.md", "w", encoding="utf-8").write("\n".join(lines))
    print("FIN", flush=True)
