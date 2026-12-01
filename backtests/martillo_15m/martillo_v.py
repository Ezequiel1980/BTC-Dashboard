"""
Filtro 'forma de V' (pedido de Ezequiel, 30/11): los ejemplos ganadores llegan al martillo con una caida FUERTE y DIRECTA (no lateral).
Sobre la regla estricta (martillo en punta de 16 velas, vela previa roja, entrada al superar su maximo), agrega para largos:
  caida >= F: (maximo de las 12 velas previas - minimo del martillo) / ese maximo >= F  (F = 0,6 % o 1,0 %)
  direccional: eficiencia de Kaufman de los cierres de las 12 velas previas (|cambio neto| / suma de |cambios|) >= ER (0 = sin filtro, 0,4)
  y el cierre previo es menor que el de 12 velas antes. Cortos: espejo.
Preregistrado: 4 variantes (F x ER) x 10 (stop x objetivo). Mismo motor y costos que martillo_estricto.py.
Correr:  python backtests/martillo_15m/martillo_v.py
"""
import sys, json, itertools
import numpy as np, pandas as pd
sys.path.insert(0, "backtests/martillo_15m")
import martillo_estricto as E
import martillo_niveles as N

X = E.X
K = 12
Cs = pd.Series(E.C)
net = (Cs.shift(1) - Cs.shift(K))
path = Cs.diff().abs().shift(1).rolling(K - 1).sum()
ER = (net.abs() / path).values
Hmax = pd.Series(E.H).shift(1).rolling(K).max().values
Lmin = pd.Series(E.L).shift(1).rolling(K).min().values
fall = {1: (Hmax - E.L) / Hmax, -1: (E.H - Lmin) / Lmin}
dirok = {1: (net < 0).values, -1: (net > 0).values}


def candidatos(Nn, F, er):
    Lm = pd.Series(E.L).shift(1).rolling(Nn).min().values
    Hm = pd.Series(E.H).shift(1).rolling(Nn).max().values
    ext = {1: E.L < Lm, -1: E.H > Hm}
    out = {}
    for s in (1, -1):
        m = E.base[s] & ext[s] & E.prev_color[s] & (fall[s] >= F) & dirok[s] & (ER >= er)
        out[s] = np.where(m)[0]
    return out


if __name__ == "__main__":
    i_split = int(np.searchsorted(X.T, X.split))
    TG = {"fijo0.375": ("fijo", 0.00375), "fijo0.625": ("fijo", 0.00625), "fvg2": ("niv", "fvg", 2.0), "todo2": ("niv", "todo", 2.0), "barrido1": ("barr", 1.0)}
    res = {}
    cab = "| caida >= % | ER >= | stop | objetivo | n dev | R dev 5pb | n test | win% | TP% | SL% | riesgo med % | R test 5pb (IC95) | R test 10pb | R test 0pb |"
    lines = [cab, "|" + "---|" * 14]
    print(cab, flush=True)
    for F, er in itertools.product([0.006, 0.010], [0.0, 0.4]):
        cands = candidatos(16, F, er)
        print("F", F, "ER", er, {s: len(v) for s, v in cands.items()}, flush=True)
        for sm, tn in itertools.product(["martillo", "min2"], TG):
            tgt = TG[tn]
            te = E.correr(cands, tgt, sm, i_split, E.NN - 5)
            dv = E.correr(cands, tgt, sm, 60, i_split)
            if len(te) < 20 or len(dv) < 20:
                print(f"| {F*100} | {er} | {sm} | {tn} | n dev {len(dv)} n test {len(te)} insuficiente |", flush=True)
                continue
            d5, t5, t10, t0 = N.est(dv, 5), N.est(te, 5), N.est(te, 10), N.est(te, 0)
            res[f"{F}|{er}|{sm}|{tn}"] = dict(dev_5=d5, test_5=t5, test_10=t10, test_0=t0)
            ln = (f"| {F*100:.1f} | {er} | {sm} | {tn} | {d5['n']} | {d5['exp_R']:+.3f} | {t5['n']} | {t5['win']} | {t5['tp']} | {t5['sl']} | {t5['riesgo_med']} | "
                  f"{t5['exp_R']:+.3f} {t5['ic_R']} | {t10['exp_R']:+.3f} | {t0['exp_R']:+.3f} |")
            lines.append(ln)
            print(ln, flush=True)
            json.dump(res, open("backtests/martillo_15m/resultados_v.json", "w"), indent=1)
            open("backtests/martillo_15m/resultados_v.md", "w", encoding="utf-8").write("\n".join(lines))
    print("FIN", flush=True)
