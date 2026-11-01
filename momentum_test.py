"""Momentum de series de tiempo semanal (Liu & Tsyvinski 2021) FUERA de su muestra.
Ellos usan 2014-2018. Aca: cierres diarios de Binance spot desde 2017-08, semanas de 7 dias.

Uso:
    python3 momentum_test.py   # baja ~9 anios de cierres diarios de Binance spot
"""
import math, requests, statistics as st
from datetime import datetime, timezone

def diarias(sym):
    out, ini = [], int(datetime(2017, 8, 17, tzinfo=timezone.utc).timestamp() * 1000)
    while True:
        r = requests.get("https://api.binance.com/api/v3/klines",
                         params={"symbol": sym, "interval": "1d", "startTime": ini, "limit": 1000}, timeout=30)
        r.raise_for_status(); b = r.json()
        if not b: break
        out += [(int(k[0]), float(k[4])) for k in b]
        ini = int(b[-1][0]) + 86_400_000
        if len(b) < 1000: break
    return out

def semanales(d):
    cierres = [c for _, c in d]; t0 = d[0][0]
    # una observacion cada 7 dias, alineada al primer dia disponible
    idx = list(range(0, len(cierres), 7))
    return [(d[i][0], cierres[i]) for i in idx]

def t_welch(a, b):
    if len(a) < 5 or len(b) < 5: return float("nan")
    va, vb = st.variance(a), st.variance(b)
    return (st.mean(a) - st.mean(b)) / math.sqrt(va / len(a) + vb / len(b))

for sym in ("BTCUSDT", "ETHUSDT"):
    w = semanales(diarias(sym))
    r = [(w[i][0], w[i][1] / w[i - 1][1] - 1) for i in range(1, len(w))]      # retorno de cada semana
    f = lambda ms: datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")
    print(f"\n=== {sym}: {len(r)} semanas, {f(r[0][0])} a {f(r[-1][0])}   retorno semanal medio {st.mean(x for _,x in r):+.2%} (incondicional)")
    print(f"{'k sem':>5} | {'N':>4} {'tras +':>8} {'tras -':>8} {'spread':>8} {'t':>6} | 2017-18: spread | 2019+: spread {'t':>6} | Sharpe L/S  Sharpe B&H")
    base_sharpe = st.mean(x for _, x in r) / st.pstdev([x for _, x in r]) * math.sqrt(52)
    for k in range(1, 9):
        pos, neg, pos_a, neg_a, pos_b, neg_b, ls = [], [], [], [], [], [], []
        for i in range(k, len(r)):
            pasado = math.prod(1 + r[j][1] for j in range(i - k, i)) - 1
            fut = r[i][1]; s = 1 if pasado > 0 else -1
            (pos if s > 0 else neg).append(fut)
            ya = r[i][0] < int(datetime(2019, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
            ((pos_a if s > 0 else neg_a) if ya else (pos_b if s > 0 else neg_b)).append(fut)
            ls.append(s * fut)
        sh = st.mean(ls) / st.pstdev(ls) * math.sqrt(52)
        sp = lambda p, n: (st.mean(p) - st.mean(n)) if p and n else float("nan")
        print(f"{k:>5} | {len(pos)+len(neg):>4} {st.mean(pos):>+8.2%} {st.mean(neg):>+8.2%} {sp(pos,neg):>+8.2%} {t_welch(pos,neg):>6.2f} | "
              f"{sp(pos_a,neg_a):>+14.2%} | {sp(pos_b,neg_b):>+13.2%} {t_welch(pos_b,neg_b):>6.2f} | {sh:>10.2f} {base_sharpe:>11.2f}")
