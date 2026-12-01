"""
Regla estricta (punta de 16 velas, vela previa roja) + martillo en la zona del VWAP diario (extremo a <= tol, tol 0,15 / 0,30 %)
+ vela de entrada FUERTE (F1/F2/F3 de martillo_fuerza.py). Pedido de Ezequiel, 30/11. Preregistrado: 3 F x 2 tol x 10 (stop x objetivo) = 60 configs.
Compara contra: la misma regla solo con zona VWAP (resultados_zonas.json) y solo con fuerza (resultados_fuerza.json).
Correr:  python backtests/martillo_15m/martillo_fuerza_vwap.py
"""
import sys, json, itertools
import numpy as np
sys.path.insert(0, "backtests/martillo_15m")
import martillo_estricto as E
import martillo_niveles as N
import martillo_zonas as Z
import martillo_fuerza as F

X = E.X
NN = E.NN

if __name__ == "__main__":
    i_split = int(np.searchsorted(X.T, X.split))
    base = E.candidatos(16)
    TG = {"fijo0.375": ("fijo", 0.00375), "fijo0.625": ("fijo", 0.00625), "fvg2": ("niv", "fvg", 2.0), "todo2": ("niv", "todo", 2.0), "barrido1": ("barr", 1.0)}
    zres = json.load(open("backtests/martillo_15m/resultados_zonas.json"))
    fres = json.load(open("backtests/martillo_15m/resultados_fuerza.json"))
    res = {}
    cab = "| fuerza | tol VWAP % | stop | objetivo | n dev | R dev 5pb | n test | win% | TP% | SL% | riesgo med % | R test 5pb (IC95) | R solo VWAP | R solo fuerza | R test 10pb | R test 0pb |"
    lines = [cab, "|" + "---|" * 16]
    print(cab, flush=True)
    for tol in (0.0015, 0.003):
        cands = {s: np.array([i for i in base[s] if Z.en_zona(int(i), s, tol, "vwap")], dtype=int) for s in (1, -1)}
        print("tol", tol, "martillos en VWAP:", sum(len(v) for v in cands.values()), flush=True)
        for fn_, sm, tn in itertools.product(F.FIL, ["martillo", "min2"], TG):
            tgt, strong = TG[tn], F.FIL[fn_]
            te = F.correr(cands, tgt, sm, strong, i_split, NN - 5)
            dv = F.correr(cands, tgt, sm, strong, 60, i_split)
            if len(te) < 20 or len(dv) < 20:
                print(f"| {fn_} | {tol*100} | {sm} | {tn} | n dev {len(dv)} n test {len(te)} insuficiente |", flush=True)
                continue
            d5, t5, t10, t0 = N.est(dv, 5), N.est(te, 5), N.est(te, 10), N.est(te, 0)
            zv = zres.get(f"vwap|{tol}|{sm}|{tn}", {}).get("test_5", {}).get("exp_R", float("nan"))
            fv = fres.get(f"{fn_}|{sm}|{tn}", {}).get("test_5", {}).get("exp_R", float("nan"))
            res[f"{fn_}|{tol}|{sm}|{tn}"] = dict(dev_5=d5, test_5=t5, test_10=t10, test_0=t0, solo_vwap=zv, solo_fuerza=fv)
            ln = (f"| {fn_} | {tol*100:.2f} | {sm} | {tn} | {d5['n']} | {d5['exp_R']:+.3f} | {t5['n']} | {t5['win']} | {t5['tp']} | {t5['sl']} | {t5['riesgo_med']} | "
                  f"{t5['exp_R']:+.3f} {t5['ic_R']} | {zv:+.3f} | {fv:+.3f} | {t10['exp_R']:+.3f} | {t0['exp_R']:+.3f} |")
            lines.append(ln)
            print(ln, flush=True)
            json.dump(res, open("backtests/martillo_15m/resultados_fuerza_vwap.json", "w"), indent=1)
            open("backtests/martillo_15m/resultados_fuerza_vwap.md", "w", encoding="utf-8").write("\n".join(lines))
    print("FIN", flush=True)
