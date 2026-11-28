"""
WAR Scalp (WAR Radar 3) reimplementado desde el manual, BTC 5m. NO es el codigo del indicador (no disponible):
S1/R1 = nivel estructural mas cercano bajo/sobre el cierre previo entre {PDH, PDL, POC/VAH/VAL del dia previo,
ultimo pivote confirmado 5m alto/bajo}. SWEEP = mecha cruza S1/R1 y la vela 5m cierra de vuelta adentro.
Entrada: apertura de la vela siguiente. Stop: extremo de la mecha + 3 pb. Salida: TP (1R, 2R o VWAP diario) o 12 velas.
Costo ida y vuelta 7,5 pb (medido), tambien 4 y 0 pb. Dev = 70 % inicial, test = 30 % final.
Correr desde la raiz del repo:  python backtests/war_scalp/war_scalp.py
"""
import sys, json, itertools
import numpy as np, pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
RNG = np.random.default_rng(7)
H = 12
RAW = np.load("investigacion/cache/BTCUSDT_5m_full.npy")
df = pd.DataFrame(RAW, columns=["t", "o", "h", "l", "c", "v"])
df = df[~((df.o == 10000) & (df.h == 10000))].drop_duplicates("t").sort_values("t").reset_index(drop=True)
df["dt"] = pd.to_datetime(df.t, unit="s", utc=True)
gaps = int((df.t.diff().fillna(300) != 300).sum())
df["day"] = df.dt.dt.floor("D")
df["tp"] = (df.h + df.l + df.c) / 3
g = df.groupby("day")
cv = g.v.cumsum()
cvp = (df.tp * df.v).groupby(df.day).cumsum()
cvp2 = (df.tp * df.tp * df.v).groupby(df.day).cumsum()
df["vwap"] = cvp / cv
df["sig"] = np.sqrt(np.maximum(cvp2 / cv - df.vwap ** 2, 0))

daily = g.agg(pdh=("h", "max"), pdl=("l", "min")).shift(1)
poc = {}
for d, x in g:
    if len(x) < 100:
        continue
    step = x.c.mean() * 0.0005
    bins = np.arange(x.l.min(), x.h.max() + step, step)
    hist, edges = np.histogram(x.tp, bins=bins, weights=x.v)
    k = hist.argmax(); lo = hi = k; acc = hist[k]; tot = hist.sum()
    while acc < 0.7 * tot and (lo > 0 or hi < len(hist) - 1):
        up = hist[hi + 1] if hi < len(hist) - 1 else -1
        dn = hist[lo - 1] if lo > 0 else -1
        if up >= dn:
            hi += 1; acc += up
        else:
            lo -= 1; acc += dn
    poc[d] = ((edges[k] + edges[k + 1]) / 2, edges[hi + 1], edges[lo])
pv = pd.DataFrame(poc, index=["poc", "vah", "val"]).T.reindex(daily.index).shift(1)
for k in ["pdh", "pdl"]:
    df[k] = df.day.map(daily[k])
for k in ["poc", "vah", "val"]:
    df["p" + k] = df.day.map(pv[k])

n = 6
ph = df.h.rolling(2 * n + 1, center=True).max() == df.h
pl = df.l.rolling(2 * n + 1, center=True).min() == df.l
df["swh"] = df.h.where(ph).shift(n).ffill()
df["swl"] = df.l.where(pl).shift(n).ffill()

o, h, l, c = (df[k].values for k in "ohlc")
cp = np.r_[np.nan, c[:-1]]
cand = np.vstack([df[k].values for k in ["pdh", "pdl", "ppoc", "pvah", "pval", "swh", "swl"]])
above = np.where(cand > cp, cand, np.inf).min(0)
below = np.where(cand < cp, cand, -np.inf).max(0)
R1 = np.where(np.isinf(above), np.nan, above)
S1 = np.where(np.isinf(below), np.nan, below)
vw = df.vwap.values
sw_up = (l < S1) & (c > S1)
sw_dn = (h > R1) & (c < R1)
valid = np.arange(len(df)) > 300
t = df.t.values
split = t[int(len(t) * 0.7)]
Q = df.dt.dt.to_period("Q").astype(str).values


def senales():
    out = []
    for side, m in ((1, sw_up), (-1, sw_dn)):
        for i in np.where(m & valid)[0]:
            if i + H + 2 < len(df):
                out.append((i, side))
    out.sort()
    return out


SIG = senales()


def montar(modo_stop, modo_tp, filtro):
    rows, last = [], -10 ** 9
    for i, side in SIG:
        if i - last < H + 1:
            continue
        if filtro == "vwap_a_favor" and not ((side == 1 and c[i] > vw[i]) or (side == -1 and c[i] < vw[i])):
            continue
        if filtro == "vwap_contra" and not ((side == 1 and c[i] < vw[i]) or (side == -1 and c[i] > vw[i])):
            continue
        e = o[i + 1]
        ext = l[i] if side == 1 else h[i]
        sp = abs(e - ext) / e + 0.0003
        if modo_stop == "piso025":
            sp = max(sp, 0.0025)
        if modo_tp in ("vwap", "target"):
            lvl = vw[i] if modo_tp == "vwap" else (R1[i] if side == 1 else S1[i])
            d = side * (lvl - e) / e
            if not d >= 0.0005:
                continue
            tpp = d
        else:
            tpp = sp * float(modo_tp)
        rows.append((i, side, sp, tpp))
        last = i
    return rows


def _sim(j, sd, sp, tpp):
    e = o[j + 1]
    W = j[:, None] + 1 + np.arange(H)[None, :]
    hi, lo, cl = h[W], l[W], c[W]
    stp = e * (1 - sd * sp)
    tpx = e * (1 + sd * tpp)
    s_hit = np.where(sd[:, None] == 1, lo <= stp[:, None], hi >= stp[:, None])
    t_hit = np.where(sd[:, None] == 1, hi >= tpx[:, None], lo <= tpx[:, None])
    fs = np.where(s_hit.any(1), s_hit.argmax(1), 99)
    ft = np.where(t_hit.any(1), t_hit.argmax(1), 99)
    ex = np.where(fs <= ft, stp, tpx)
    ex = np.where((fs == 99) & (ft == 99), cl[:, -1], ex)
    return sd * (ex - e) / e / sp


def correr(rows, costo_bp):
    idx = np.array([x[0] for x in rows]); sd = np.array([x[1] for x in rows])
    sp = np.array([x[2] for x in rows]); tpp = np.array([x[3] for x in rows])
    rg = _sim(idx, sd, sp, tpp)
    return rg, rg - costo_bp / 1e4 / sp, idx, sd, sp, tpp


def placebo(idx, sd, sp, tpp, reps=200):
    por_q = {k: np.where((Q == k) & valid)[0] for k in np.unique(Q)}
    por_q = {k: v[v + H + 2 < len(df)] for k, v in por_q.items()}
    qi = Q[idx]
    res = []
    for _ in range(reps):
        j = np.array([RNG.choice(por_q[k]) for k in qi])
        res.append(_sim(j, sd, sp, tpp).mean())
    return np.array(res)


def stats(r):
    se = r.std(ddof=1) / np.sqrt(len(r))
    gp, gl = r[r > 0].sum(), -r[r < 0].sum()
    return dict(n=len(r), win=round(100 * (r > 0).mean(), 1), exp=round(float(r.mean()), 3),
                ic=[round(float(r.mean() - 1.96 * se), 3), round(float(r.mean() + 1.96 * se), 3)],
                pf=round(float(gp / gl), 2) if gl else None)


if __name__ == "__main__":
    print(f"velas {len(df)} desde {df.dt.iloc[0]} hasta {df.dt.iloc[-1]}; huecos {gaps}; barridas {len(SIG)}; corte dev/test {pd.to_datetime(split, unit='s')}")
    out = {}
    lines = ["| stop | TP | filtro | n dev | bruto dev | neto dev | n test | win% | bruto test | neto test (IC95) | neto 4pb | stop mediano % | placebo p |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for ms, mt, fl in itertools.product(["raw", "piso025"], ["1", "2", "vwap", "target"], ["ninguno", "vwap_a_favor", "vwap_contra"]):
        rows = montar(ms, mt, fl)
        dev = [r for r in rows if t[r[0]] < split]
        te = [r for r in rows if t[r[0]] >= split]
        if len(dev) < 30 or len(te) < 30:
            continue
        gd, nd, *_ = correr(dev, 7.5)
        gt, nt, idx, sd, sp, tpp = correr(te, 7.5)
        pl = placebo(idx, sd, sp, tpp)
        p = float((pl >= gt.mean()).mean())
        s = stats(nt)
        n4 = float((gt - 4 / 1e4 / sp).mean())
        out[f"{ms}|{mt}|{fl}"] = dict(dev_n=len(dev), dev_bruto=float(gd.mean()), dev_neto=float(nd.mean()), test=s,
                                      test_bruto=float(gt.mean()), placebo_media=float(pl.mean()), placebo_p=p,
                                      neto_4bp=n4, mediana_stop_pct=float(np.median(sp) * 100))
        lines.append(f"| {ms} | {mt}R | {fl} | {len(dev)} | {gd.mean():+.3f} | {nd.mean():+.3f} | {len(te)} | {s['win']} | "
                     f"{gt.mean():+.3f} | {s['exp']:+.3f} {s['ic']} | {n4:+.3f} | {np.median(sp) * 100:.2f} | {p:.2f} |")
    txt = "\n".join(lines)
    print(txt)
    open("backtests/war_scalp/resultados.md", "w", encoding="utf-8").write(txt)
    json.dump(out, open("backtests/war_scalp/resultados.json", "w"), indent=1)
