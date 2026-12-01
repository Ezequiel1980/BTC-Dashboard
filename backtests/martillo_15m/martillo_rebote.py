"""
Filtro de entrada: el martillo rebota en un nivel del dia previo (pedido de Ezequiel, 30/11).
  largo : el MINIMO del martillo esta a <= tol del nivel y el cierre queda de vuelta arriba (>= nivel -tol); corto: espejo con el MAXIMO.
  'val_vah' : largos en VAL de ayer, cortos en VAH de ayer.
  'todos'   : cualquiera de VAL/POC/PDL (largos) o VAH/POC/PDH (cortos) de ayer.
tol = 0,15 / 0,30 / 0,60 %. Se compara con la MISMA regla sin filtro (base). 5m, disparo en el martillo o en la vela roja previa,
objetivos fijo 0,375 / 0,625 %, FVG (minRR 2), 'todo' (minRR 2) y extremo previo con barrido (minRR 1). Stop: extremo del martillo ('martillo')
o minimo de las 2 ultimas velas -0,02 % ('min2'). Costos 5 pb. Dev 70 % / test 30 %.
Correr:  python backtests/martillo_15m/martillo_rebote.py
"""
import sys, json, itertools
import numpy as np
sys.path.insert(0, "backtests/martillo_15m")
import martillo as M
import martillo_niveles as N
import martillo_roja as R
import martillo_stop as S

X, DAY, DL = N.X, N.DAY, N.DL


def rebote(i, side, tol, which):
    p = DL.get(int(DAY[i]) - 1)
    if not p:
        return False
    poc, vah, val, pdh, pdl = p
    if side == 1:
        lv = [val] if which == "val_vah" else [val, poc, pdl]
        return any(abs(X.L[i] - v) / v <= tol and X.C[i] >= v * (1 - tol) for v in lv)
    lv = [vah] if which == "val_vah" else [vah, poc, pdh]
    return any(abs(X.H[i] - v) / v <= tol and X.C[i] <= v * (1 + tol) for v in lv)


def correr(fn, trig, tgt, smode, lo, hi):
    out, libre = [], -1
    for i in range(max(lo, 60), hi):
        if X.T[i] <= libre:
            continue
        for side in (1, -1):
            if not fn(i, side):
                continue
            r = R.sim(i, side, trig, tgt) if smode == "martillo" else S.sim(i, side, trig, tgt, "min2", 0.0002)
            if r is None:
                continue
            out.append((i, side) + r)
            libre = r[4]
            break
    return out


def pack(tr):
    if len(tr) < 20:
        return None
    return N.est(tr, 5)


if __name__ == "__main__":
    i_split = int(np.searchsorted(X.T, X.split))
    TG = {"fijo0.375": ("fijo", 0.00375), "fijo0.625": ("fijo", 0.00625), "fvg2": ("niv", "fvg", 2.0), "todo2": ("niv", "todo", 2.0), "barrido1": ("barr", 1.0)}
    base_fn = lambda i, sd: X.martillo(i, sd, 2.0, True)
    res, lines = {}, []
    cab = "| disparo | stop | objetivo | filtro | tol % | n dev | R dev 5pb | n test | win% | R test 5pb (IC95) | R base test | n base |"
    lines = [cab, "|" + "---|" * 12]
    print(cab, flush=True)
    for trig, sm, tn in itertools.product(["roja", "martillo"], ["martillo", "min2"], TG):
        tgt = TG[tn]
        bt = correr(base_fn, trig, tgt, sm, i_split, N.N - 5)
        b = pack(bt)
        for which, tol in itertools.product(["val_vah", "todos"], [0.0015, 0.003, 0.006]):
            fn = lambda i, sd: X.martillo(i, sd, 2.0, True) and rebote(i, sd, tol, which)
            dv = pack(correr(fn, trig, tgt, sm, 60, i_split))
            te = pack(correr(fn, trig, tgt, sm, i_split, N.N - 5))
            if dv is None or te is None:
                continue
            res[f"{trig}|{sm}|{tn}|{which}|{tol}"] = dict(dev=dv, test=te, base_test=b)
            ln = (f"| {trig} | {sm} | {tn} | {which} | {tol*100:.2f} | {dv['n']} | {dv['exp_R']:+.3f} | {te['n']} | {te['win']} | "
                  f"{te['exp_R']:+.3f} {te['ic_R']} | {b['exp_R']:+.3f} | {b['n']} |")
            lines.append(ln)
            print(ln, flush=True)
            json.dump(res, open("backtests/martillo_15m/resultados_rebote.json", "w"), indent=1)
            open("backtests/martillo_15m/resultados_rebote.md", "w", encoding="utf-8").write("\n".join(lines))
    print("FIN", flush=True)
