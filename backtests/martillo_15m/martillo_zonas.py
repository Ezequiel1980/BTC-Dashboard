"""
Regla estricta de Ezequiel (martillo en punta de 16 velas, vela previa del color de la caida, entrada al superar su extremo) + el martillo
debe ocurrir EN una zona de negociacion (pedido de Ezequiel, 30/11). Zonas (por tipo, y 'any' = cualquiera):
  perfil : VAL / VAH / POC del dia previo (extremo del martillo a <= tol del nivel)
  pd     : PDH / PDL del dia previo
  vwap   : VWAP diario (acumulado desde 00:00 UTC) en la vela del martillo
  fvg5   : zona de un FVG de 5m sin violar, formado en las ultimas 288 velas, en el sentido del rebote (largos: FVG alcista = soporte; cortos: bajista)
  fvg1h  : lo mismo con FVG de 1h (ultimas 72 horas cerradas)
  any    : alguna de las anteriores
tol = 0,15 % / 0,30 % (para zonas FVG: la zona ampliada en tol). Preregistrado: 6 tipos x 2 tol x 10 (stop x objetivo) = 120 configs.
Correr:  python backtests/martillo_15m/martillo_zonas.py
"""
import sys, json, itertools, bisect
import numpy as np, pandas as pd
sys.path.insert(0, "backtests/martillo_15m")
import martillo_estricto as E
import martillo_niveles as N

X = E.X
O, H, L, C = X.O, X.H, X.L, X.C
NN = X.N
# FVG 5m
gu = {1: np.where((L[2:] > H[:-2]))[0] + 2, -1: np.where((H[2:] < L[:-2]))[0] + 2}   # k: tercera vela del hueco
# velas 1h
_g = pd.DataFrame({"t": X.T // 3600 * 3600, "h": H, "l": L}).groupby("t").agg(h=("h", "max"), l=("l", "min"), n=("h", "size"))
_g = _g[_g.n == 12]
T1, H1, L1 = _g.index.values.astype(np.int64), _g.h.values, _g.l.values
gu1 = {1: np.where(L1[2:] > H1[:-2])[0] + 2, -1: np.where(H1[2:] < L1[:-2])[0] + 2}


def fvg_hit(i, side, tol, tipo):
    ext = L[i] if side == 1 else H[i]
    if tipo == "fvg5":
        lst, hh, ll, lo_k = gu[side], H, L, max(2, i - 288)
        a, b = bisect.bisect_left(lst, lo_k), bisect.bisect_left(lst, i - 1)
        for k in lst[a:b]:
            if side == 1:
                bot, top = hh[k - 2], ll[k]
                if ll[k + 1:i].size and ll[k + 1:i].min() <= bot:
                    continue
            else:
                bot, top = hh[k], ll[k - 2]
                if hh[k + 1:i].size and hh[k + 1:i].max() >= top:
                    continue
            if bot * (1 - tol) <= ext <= top * (1 + tol):
                return True
        return False
    pos = int(np.searchsorted(T1, X.T[i] // 3600 * 3600)) - 1
    lst = gu1[side]
    a, b = bisect.bisect_left(lst, pos - 72), bisect.bisect_right(lst, pos)
    for k in lst[a:b]:
        if side == 1:
            bot, top = H1[k - 2], L1[k]
            if k + 1 <= pos and L1[k + 1:pos + 1].min() <= bot:
                continue
        else:
            bot, top = H1[k], L1[k - 2]
            if k + 1 <= pos and H1[k + 1:pos + 1].max() >= top:
                continue
        if bot * (1 - tol) <= ext <= top * (1 + tol):
            return True
    return False


def en_zona(i, side, tol, tipo):
    ext = L[i] if side == 1 else H[i]
    p = N.DL.get(int(N.DAY[i]) - 1)
    if tipo in ("perfil", "any") and p and any(abs(ext - v) / v <= tol for v in (p[0], p[1], p[2])):
        return True
    if tipo in ("pd", "any") and p and any(abs(ext - v) / v <= tol for v in (p[3], p[4])):
        return True
    if tipo in ("vwap", "any"):
        v = N.VWAP[i]
        if not np.isnan(v) and abs(ext - v) / v <= tol:
            return True
    if tipo in ("fvg5", "any") and fvg_hit(i, side, tol, "fvg5"):
        return True
    if tipo in ("fvg1h", "any") and fvg_hit(i, side, tol, "fvg1h"):
        return True
    return False


if __name__ == "__main__":
    i_split = int(np.searchsorted(X.T, X.split))
    base = E.candidatos(16)
    TG = {"fijo0.375": ("fijo", 0.00375), "fijo0.625": ("fijo", 0.00625), "fvg2": ("niv", "fvg", 2.0), "todo2": ("niv", "todo", 2.0), "barrido1": ("barr", 1.0)}
    res = {}
    cab = "| zona | tol % | stop | objetivo | martillos | n dev | R dev 5pb | n test | win% | TP% | SL% | R test 5pb (IC95) | R test 10pb | R test 0pb |"
    lines = [cab, "|" + "---|" * 14]
    print(cab, flush=True)
    for tipo, tol in itertools.product(["perfil", "pd", "vwap", "fvg5", "fvg1h", "any"], [0.0015, 0.003]):
        cands = {s: np.array([i for i in base[s] if en_zona(int(i), s, tol, tipo)], dtype=int) for s in (1, -1)}
        nh = sum(len(v) for v in cands.values())
        print(tipo, tol, "martillos en zona:", nh, "de", sum(len(v) for v in base.values()), flush=True)
        for sm, tn in itertools.product(["martillo", "min2"], TG):
            tgt = TG[tn]
            te = E.correr(cands, tgt, sm, i_split, NN - 5)
            dv = E.correr(cands, tgt, sm, 60, i_split)
            if len(te) < 20 or len(dv) < 20:
                continue
            d5, t5, t10, t0 = N.est(dv, 5), N.est(te, 5), N.est(te, 10), N.est(te, 0)
            res[f"{tipo}|{tol}|{sm}|{tn}"] = dict(martillos=nh, dev_5=d5, test_5=t5, test_10=t10, test_0=t0)
            ln = (f"| {tipo} | {tol*100:.2f} | {sm} | {tn} | {nh} | {d5['n']} | {d5['exp_R']:+.3f} | {t5['n']} | {t5['win']} | {t5['tp']} | {t5['sl']} | "
                  f"{t5['exp_R']:+.3f} {t5['ic_R']} | {t10['exp_R']:+.3f} | {t0['exp_R']:+.3f} |")
            lines.append(ln)
            print(ln, flush=True)
            json.dump(res, open("backtests/martillo_15m/resultados_zonas.json", "w"), indent=1)
            open("backtests/martillo_15m/resultados_zonas.md", "w", encoding="utf-8").write("\n".join(lines))
    print("FIN", flush=True)
