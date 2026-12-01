"""
Grafica lo que el backtest entiende por 'martillo + ruptura' (5m, BTCUSDT):
  hoy.png      : velas de hoy (Binance perp) con cada senal detectada (disparo en la vela roja previa y/o en el martillo)
  ejemplos.png : 3 senales historicas ganadoras y 3 perdedoras (objetivo = 50 % de un FVG de 5m, minRR 2, stop = extremo del martillo)
Correr:  python backtests/martillo_15m/graficar.py <carpeta_salida>
"""
import sys, json, time, urllib.request, datetime as dt
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

OUT = sys.argv[1]
ART = dt.timezone(dt.timedelta(hours=-3))


def hammer(o, h, l, c, i, side, mx=2.0):
    rng = h[i] - l[i]
    if rng <= 0 or rng / c[i] < 0.0015:
        return False
    body = abs(c[i] - o[i])
    if side == 1:
        wick, opp = min(o[i], c[i]) - l[i], h[i] - max(o[i], c[i])
    else:
        wick, opp = h[i] - max(o[i], c[i]), min(o[i], c[i]) - l[i]
    if wick < mx * max(body, 1e-9) or opp > body + 0.1 * rng:
        return False
    if i >= 4:
        return (c[i - 1] < c[i - 4]) if side == 1 else (c[i - 1] > c[i - 4])
    return True


def senales(o, h, l, c, trig):
    out = []
    n = len(o)
    for i in range(4, n - 1):
        for side in (1, -1):
            if not hammer(o, h, l, c, i, side):
                continue
            p = i - 1
            if trig == "roja":
                if (side == 1 and not c[p] < o[p]) or (side == -1 and not c[p] > o[p]):
                    continue
                lvl = max(h[i], h[p]) if side == 1 else min(l[i], l[p])
            else:
                lvl = h[i] if side == 1 else l[i]
            e = -1
            for j in range(i + 1, min(i + 4, n)):
                if (side == 1 and c[j] > lvl) or (side == -1 and c[j] < lvl):
                    e = j
                    break
            ext = l[i] if side == 1 else h[i]
            out.append(dict(i=i, side=side, lvl=lvl, e=e, ext=ext, trig=trig))
            break
    return out


def senales_estrictas(o, h, l, c, Nn=24, vF=0.0, er=0.0, K=12):
    """Regla de Ezequiel: martillo en una punta de las N velas previas, vela previa del color de la caida, entrada al cerrar mas alla del extremo de ESA vela."""
    out = []
    n = len(o)
    for i in range(Nn + 1, n - 1):
        for side in (1, -1):
            if not hammer(o, h, l, c, i, side):
                continue
            if side == 1 and not l[i] < l[i - Nn:i].min():
                continue
            if side == -1 and not h[i] > h[i - Nn:i].max():
                continue
            p = i - 1
            if (side == 1 and not c[p] < o[p]) or (side == -1 and not c[p] > o[p]):
                continue
            if vF > 0 and i > K + 1:
                if side == 1:
                    caida = (h[i - K:i].max() - l[i]) / h[i - K:i].max()
                    net = c[i - 1] - c[i - K]
                else:
                    caida = (h[i] - l[i - K:i].min()) / l[i - K:i].min()
                    net = c[i - K] - c[i - 1]
                path = np.abs(np.diff(c[i - K:i])).sum()
                if caida < vF or net >= 0 or (path > 0 and abs(net) / path < er):
                    continue
            lvl = h[p] if side == 1 else l[p]
            e = -1
            for j in range(i + 1, min(i + 4, n)):
                if (side == 1 and c[j] > lvl) or (side == -1 and c[j] < lvl):
                    e = j
                    break
            out.append(dict(i=i, side=side, lvl=lvl, e=e, ext=l[i] if side == 1 else h[i], trig="estricta"))
            break
    return out


def fvg_mid(h, l, c, e, side, win=48):
    cand = []
    for k in range(max(2, e - win), e + 1):
        if side == 1 and l[k - 2] > h[k]:
            mid = (l[k - 2] + h[k]) / 2
            if mid > c[e] and (k == e or h[k + 1:e + 1].max() < mid):
                cand.append(mid)
        elif side == -1 and h[k - 2] < l[k]:
            mid = (h[k - 2] + l[k]) / 2
            if mid < c[e] and (k == e or l[k + 1:e + 1].min() > mid):
                cand.append(mid)
    return cand


def velas(ax, t, o, h, l, c, x0, x1):
    for k in range(x0, x1):
        col = "#26a69a" if c[k] >= o[k] else "#ef5350"
        ax.vlines(k, l[k], h[k], color=col, lw=1)
        ax.add_patch(Rectangle((k - 0.3, min(o[k], c[k])), 0.6, max(abs(c[k] - o[k]), 1e-9), color=col))


def etiquetas_tiempo(ax, t, x0, x1, step):
    ticks = list(range(x0, x1, step))
    ax.set_xticks(ticks)
    ax.set_xticklabels([dt.datetime.fromtimestamp(t[k], ART).strftime("%H:%M") for k in ticks], fontsize=8)


def dibujar(ax, t, o, h, l, c, s, tpx=None, salida=None, texto=""):
    i, e, side = s["i"], s["e"], s["side"]
    ax.scatter([i], [l[i] if side == 1 else h[i]], s=70, facecolors="none", edgecolors="gold", linewidths=2, zorder=5)
    ax.hlines(s["lvl"], i, (e if e >= 0 else i + 3), colors="gold", linestyles="--", lw=1)
    if e >= 0:
        ax.scatter([e], [c[e]], marker="^" if side == 1 else "v", s=90, color="deepskyblue", zorder=6)
        xe = salida if salida else e + 8
        ax.hlines(s["ext"], e, xe, colors="red", lw=1.5)
        if tpx:
            ax.hlines(tpx, e, xe, colors="lime", lw=1.5)
    if texto:
        ax.set_title(texto, fontsize=9)


def traer(intervalo, ini, fin):
    out, cur = [], ini
    while cur < fin:
        u = f"https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval={intervalo}&startTime={cur}&limit=1500"
        d = json.loads(urllib.request.urlopen(u, timeout=15).read())
        if not d:
            break
        out += d
        cur = d[-1][0] + 1
        time.sleep(0.2)
    return np.array([[x[0] // 1000, float(x[1]), float(x[2]), float(x[3]), float(x[4])] for x in out])


# ---------------- hoy (regla estricta) ----------------
ahora = int(time.time() * 1000)
a = traer("5m", ahora - 30 * 3600 * 1000, ahora)
t, o, h, l, c = a[:, 0], a[:, 1], a[:, 2], a[:, 3], a[:, 4]
se = senales_estrictas(o, h, l, c, 24)
fig, ax = plt.subplots(figsize=(15, 7))
velas(ax, t, o, h, l, c, 0, len(t))
for s in se:
    dibujar(ax, t, o, h, l, c, s)
    ax.annotate("M", (s["i"], l[s["i"]] if s["side"] == 1 else h[s["i"]]), fontsize=8, color="gold",
                xytext=(0, -14 if s["side"] == 1 else 8), textcoords="offset points", ha="center")
    if s["e"] >= 0:
        ax.hlines(s["lvl"], s["i"] - 1, s["e"], colors="magenta", lw=1)
etiquetas_tiempo(ax, t, 0, len(t), 18)
ax.set_title("REGLA ESTRICTA (hora Argentina). Dorado = martillo en punta de 24 velas; magenta = maximo (minimo) de la vela previa que hay que superar; "
             "triangulo = entrada al cierre de la vela que lo supera; roja = stop en el extremo del martillo", fontsize=8)
ax.grid(alpha=0.15)
plt.tight_layout()
plt.savefig(OUT + "/hoy_estricto.png", dpi=110)
plt.close()
print("senales estrictas:", [(dt.datetime.fromtimestamp(t[s['i']], ART).strftime('%d %H:%M'), s['side'], None if s['e'] < 0 else dt.datetime.fromtimestamp(t[s['e']], ART).strftime('%H:%M'), None if s['e'] < 0 else round(c[s['e']], 1)) for s in se])

# ---------------- ejemplos historicos ----------------
raw = np.load("investigacion/cache/BTCUSDT_5m_full.npy")
raw = raw[~((raw[:, 1] == 10000) & (raw[:, 2] == 10000))]
raw = raw[raw[:, 0] > time.time() - 2 * 365 * 86400]
t, o, h, l, c = raw[:, 0], raw[:, 1], raw[:, 2], raw[:, 3], raw[:, 4]
sr = senales_estrictas(o, h, l, c, 16, vF=0.010, er=0.4)
res = []
rng = np.random.default_rng(5)
for s in sr:
    if s["e"] < 0:
        continue
    e, side = s["e"], s["side"]
    ent = c[e]
    risk = abs(ent - s["ext"]) / ent
    if risk < 0.001 or (side == 1 and s["ext"] >= ent) or (side == -1 and s["ext"] <= ent):
        continue
    cand = [x for x in fvg_mid(h, l, c, e, side) if abs(x - ent) / ent >= 2 * risk]
    if not cand:
        continue
    tpx = min(cand) if side == 1 else max(cand)
    sal, kind = None, "t"
    for q in range(e + 1, min(e + 49, len(c))):
        if (side == 1 and l[q] <= s["ext"]) or (side == -1 and h[q] >= s["ext"]):
            sal, kind = q, "sl"
            break
        if (side == 1 and h[q] >= tpx) or (side == -1 and l[q] <= tpx):
            sal, kind = q, "tp"
            break
    if sal is None:
        continue
    res.append((s, tpx, sal, kind, risk))
gan = [r for r in res if r[3] == "tp"]
per = [r for r in res if r[3] == "sl"]
pick = [gan[k] for k in rng.choice(len(gan), 3, replace=False)] + [per[k] for k in rng.choice(len(per), 3, replace=False)]
fig, axs = plt.subplots(2, 3, figsize=(17, 8))
for ax, (s, tpx, sal, kind, risk) in zip(axs.ravel(), pick):
    x0, x1 = max(0, s["i"] - 14), min(len(c), sal + 8)
    velas(ax, t, o, h, l, c, x0, x1)
    dibujar(ax, t, o, h, l, c, s, tpx=tpx, salida=sal)
    ax.set_xlim(x0 - 1, x1 + 1)
    lo, hi = min(l[x0:x1].min(), s["ext"], tpx), max(h[x0:x1].max(), s["ext"], tpx)
    ax.set_ylim(lo - (hi - lo) * 0.05, hi + (hi - lo) * 0.05)
    ax.set_xticks([])
    f = dt.datetime.fromtimestamp(t[s["i"]], ART).strftime("%Y-%m-%d %H:%M")
    ax.set_title(f"{f} {'LARGO' if s['side'] == 1 else 'CORTO'}  {'TP' if kind == 'tp' else 'STOP'}  riesgo {risk * 100:.2f}%  objetivo {abs(tpx - c[s['e']]) / c[s['e']] * 100:.2f}%", fontsize=9,
                 color="green" if kind == "tp" else "red")
plt.suptitle("Ejemplos con forma de V (caida >=1% en 12 velas, direccional) 5m: circulo dorado = martillo, punteada = disparo (max de la vela previa al martillo), triangulo = entrada, roja = stop, verde = 50% del FVG", fontsize=9)
plt.tight_layout()
plt.savefig(OUT + "/ejemplos_v.png", dpi=100)
print("ejemplos ok", len(res), len(gan), len(per))
