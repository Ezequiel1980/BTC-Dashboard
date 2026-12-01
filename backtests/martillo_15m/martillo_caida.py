"""
Variante estricta (pedido de Ezequiel): el martillo debe FRENAR un movimiento previo.
Largo: en las 8 velas previas el precio cayo >= THR desde su maximo hasta el minimo del martillo, y el minimo del martillo
es el mas bajo de esas 8 velas (nuevo extremo). Corto: espejo (estrella fugaz tras una suba).
Resto igual que martillo.py. Correr:  python backtests/martillo_15m/martillo_caida.py [repeticiones_placebo]
"""
import sys, json, itertools
import numpy as np
sys.path.insert(0, "backtests/martillo_15m")
import martillo as M

LB = 8


def frena(X, i, side, thr):
    if i < LB + 1:
        return False
    if side == 1:
        hi = X.H[i - LB:i].max()
        return X.L[i] <= X.L[i - LB:i].min() and (hi - X.L[i]) / hi >= thr
    lo = X.L[i - LB:i].min()
    return X.H[i] >= X.H[i - LB:i].max() and (X.H[i] - lo) / lo >= thr


if __name__ == "__main__":
    REPS = int(sys.argv[1]) if len(sys.argv) > 1 else 25
    res, lines = {}, []
    cab = "| TF | entrada | mecha | caida previa >= % | TP % | n dev | exp dev 7,5pb % | n test | win% | bruto test % | neto 7,5pb % (IC95) | neto 4pb % | neto 0pb % | margen x40 (0pb) | peor % | liq 40x | placebo p |"
    lines = [cab, "|" + "---|" * 17]
    print(cab, flush=True)
    for tf, thrs in ((15, (0.005, 0.010)), (5, (0.003, 0.006))):
        X = M.TF(tf)
        i_split = int(np.searchsorted(X.T, X.split))
        por_q = {k: np.where(X.Q == k)[0] for k in np.unique(X.Q)}
        for thr, modo, mx, tp in itertools.product(thrs, ["toque", "cierre1m"], [2.0, 3.0], [0.00375, 0.00625]):
            fn = lambda i, sd: X.martillo(i, sd, mx, False) and frena(X, i, sd, thr)
            dev = X.correr(fn, tp, modo, 10, i_split)
            te = X.correr(fn, tp, modo, i_split, X.N - 5)
            if len(dev) < 30 or len(te) < 30:
                print(f"| {tf}m | {modo} | {mx} | {thr*100} | {tp*100} | n dev {len(dev)} n test {len(te)} (insuficiente) |", flush=True)
                continue
            sd_, st, s4, s0 = M.stats(dev, 7.5), M.stats(te, 7.5), M.stats(te, 4), M.stats(te, 0)
            bruto = float(np.mean([a[2] for a in te]))
            pl = []
            for _ in range(REPS):
                rr = []
                for (i, side, *_r) in te:
                    cand = por_q[X.Q[i]]
                    cand = cand[(cand > 10) & (cand < X.N - 5)]
                    r = X.sim(int(M.RNG.choice(cand)), side, tp, modo)
                    if r is not None:
                        rr.append(r[0])
                pl.append(np.mean(rr))
            p = float((np.array(pl) >= bruto).mean())
            res[f"{tf}m|{modo}|{mx}|{thr}|{tp}"] = dict(dev=sd_, test=st, test_4pb=s4, test_0pb=s0, placebo_p=p, bruto_test_pct=bruto * 100)
            ln = (f"| {tf}m | {modo} | {mx} | {thr*100:.1f} | {tp*100:.3f} | {sd_['n']} | {sd_['exp_pct']:+.3f} | {st['n']} | {st['win']} | {bruto*100:+.3f} | "
                  f"{st['exp_pct']:+.3f} {st['ic']} | {s4['exp_pct']:+.3f} | {s0['exp_pct']:+.3f} | {s0['margen40']:+.1f} | {st['peor']} | {st['liq']} | {p:.2f} |")
            lines.append(ln)
            print(ln, flush=True)
            json.dump(res, open("backtests/martillo_15m/resultados_caida.json", "w"), indent=1)
            open("backtests/martillo_15m/resultados_caida.md", "w", encoding="utf-8").write("\n".join(lines))
    print("FIN", flush=True)
