#!/usr/bin/env python3
"""
starter_somosbulls_test.py — la "Trend Follower Conservadora (STARTER)" de la guía
de Somosbulls OpenClaw, reproducida tal cual sobre BTC y ETH (futuros USDT, 1H).

Reglas (las del STRATEGY.md de la guía):
  filtro 4H : último cierre 4H cerrado > SMA(24) de los cierres 1H
  señal 1H  : cierre > SMA(24) y los últimos 4 cierres 1H estrictamente crecientes
  volumen   : volumen de la última vela > SMA(24) del volumen 1H
  entrada   : a mercado al cierre de la vela de la señal (sólo LARGOS)
  salida    : SL -3%, TP +6%, a +4% el SL pasa a la entrada, time stop 48 h
  tamaño    : riesgo 2% del equity con SL del 3% -> nocional 66,7% del equity
  posiciones: 1 por activo, 2 en total

Convenciones conservadoras: una vela con SL y TP cuenta SL; el paso a break-even
rige desde la vela siguiente. Costo 15 pb ida y vuelta (taker + deslizamiento);
no incluye funding (que a un largo en 48 h le resta unos pb más).

El contraste es contra ENTRADAS AL AZAR con las mismas salidas: un largo con SL 3%
y TP 6% gana en un mercado que sube aunque la señal no valga nada, así que el
número que importa es cuánto agrega la señal sobre eso.

    python3 starter_somosbulls_test.py
"""

from __future__ import annotations

import json
import random
import sys
import urllib.request
from pathlib import Path
from typing import Dict, List, Sequence

SL, TP, BE_DISPARO = 0.03, 0.06, 0.04
HORIZONTE_H = 48
COSTO = 0.0015
RIESGO_EQUITY = 0.02
MAX_POSICIONES = 2
H = 3600


def bajar(symbol: str, intervalo: str, cache: Path) -> List[List[float]]:
    cache.mkdir(parents=True, exist_ok=True)
    ruta = cache / f"{symbol}_{intervalo}.json"
    if ruta.exists():
        return json.loads(ruta.read_text())
    paso = {"1h": 3600, "4h": 14400}[intervalo] * 1000
    cur = 1567296000000          # 2019-09-01
    out: List[List[float]] = []
    while True:
        u = (f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval={intervalo}"
             f"&startTime={cur}&limit=1500")
        k = json.load(urllib.request.urlopen(u, timeout=30))
        if not k:
            break
        out += [[x[0] / 1000, float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5])] for x in k]
        cur = k[-1][0] + paso
        if len(k) < 1500:
            break
    ruta.write_text(json.dumps(out))
    return out


def sma(x: Sequence[float], n: int) -> List[float]:
    out = [float("nan")] * len(x)
    s = 0.0
    for i, v in enumerate(x):
        s += v
        if i >= n:
            s -= x[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def senales(h1: List[List[float]], h4: List[List[float]]) -> List[int]:
    """Índices de vela 1H (al cierre) donde se cumplen A, B y C."""
    cierre = [c[4] for c in h1]
    vol = [c[5] for c in h1]
    m24, v24 = sma(cierre, 24), sma(vol, 24)
    # Último cierre 4H YA cerrado al cerrar cada vela 1H (la vela 1H de apertura t
    # cierra en t+1h; una 4H de apertura u cierra en u+4h).
    t4 = [c[0] + 4 * H for c in h4]
    j = -1
    out = []
    for i in range(len(h1)):
        t_cierre = h1[i][0] + H
        while j + 1 < len(h4) and t4[j + 1] <= t_cierre:
            j += 1
        if j < 0 or i < 24 or m24[i] != m24[i]:
            continue
        a = h4[j][4] > m24[i]
        b = cierre[i] > m24[i] and cierre[i - 3] < cierre[i - 2] < cierre[i - 1] < cierre[i]
        c = vol[i] > v24[i]
        if a and b and c:
            out.append(i)
    return out


def operar(h1: List[List[float]], i: int) -> Dict:
    """Entra al cierre de la vela i; devuelve resultado como fracción del nocional."""
    e = h1[i][4]
    sl, tp, disp = e * (1 - SL), e * (1 + TP), e * (1 + BE_DISPARO)
    stop = sl
    armado = False
    fin = min(len(h1), i + 1 + HORIZONTE_H)
    for j in range(i + 1, fin):
        _, _, hi, lo, cl, _ = h1[j]
        if lo <= stop:
            px = stop
            return {"ret": px / e - 1 - COSTO, "salida": "BE" if armado else "SL", "j": j}
        if hi >= tp:
            return {"ret": tp / e - 1 - COSTO, "salida": "TP", "j": j}
        if not armado and hi >= disp:
            armado = True
        if armado:
            stop = e
    px = h1[fin - 1][4]
    return {"ret": px / e - 1 - COSTO, "salida": "48h", "j": fin - 1}


def cartera(datos: Dict[str, Dict]) -> Dict:
    """Simula la cartera completa: 2% de riesgo, máx. 1 por activo y 2 en total."""
    eventos = []
    for sym, d in datos.items():
        for i in d["senales"]:
            eventos.append((d["h1"][i][0] + H, sym, i))
    eventos.sort()
    equity, pico, dd_max = 1.0, 1.0, 0.0
    abiertas: Dict[str, int] = {}      # símbolo -> tiempo de cierre
    trades = []
    for t, sym, i in eventos:
        abiertas = {s: tc for s, tc in abiertas.items() if tc > t}
        if sym in abiertas or len(abiertas) >= MAX_POSICIONES:
            continue
        r = operar(datos[sym]["h1"], i)
        abiertas[sym] = datos[sym]["h1"][r["j"]][0] + H
        # nocional = riesgo / SL del equity al abrir
        equity *= 1 + (RIESGO_EQUITY / SL) * r["ret"]
        pico = max(pico, equity)
        dd_max = max(dd_max, 1 - equity / pico)
        trades.append((t, sym, r["ret"], r["salida"]))
    return {"equity": equity, "dd_max": dd_max, "trades": trades}


def main() -> int:
    cache = Path(__file__).parent / "investigacion" / "cache"
    datos: Dict[str, Dict] = {}
    for sym in ("BTCUSDT", "ETHUSDT"):
        h1, h4 = bajar(sym, "1h", cache), bajar(sym, "4h", cache)
        datos[sym] = {"h1": h1, "h4": h4, "senales": senales(h1, h4)}
    ini = max(d["h1"][0][0] for d in datos.values())
    fin = min(d["h1"][-1][0] for d in datos.values())
    anios = (fin - ini) / (365.25 * 86400)
    print(f"período {anios:.1f} años; señales: "
          + ", ".join(f"{s} {len(d['senales'])}" for s, d in datos.items()))

    res = cartera(datos)
    tr = res["trades"]
    n = len(tr)
    gan = sum(1 for x in tr if x[2] > 0)
    rets = [x[2] for x in tr]
    print(f"\nESTRATEGIA TAL CUAL: {n} operaciones  acierto {gan / n:.0%}  "
          f"retorno medio {sum(rets) / n * 100:+.3f}% del nocional por operación")
    salidas = {k: sum(1 for x in tr if x[3] == k) for k in ("TP", "SL", "BE", "48h")}
    print("salidas:", salidas)
    print(f"equity final {res['equity']:.2f}x  ({res['equity'] ** (1 / anios) - 1:+.1%} anual)  "
          f"drawdown máximo {res['dd_max']:.0%}")
    por_anio: Dict[int, float] = {}
    eq = 1.0
    from datetime import datetime, timezone
    for t, _, r, _ in tr:
        y = datetime.fromtimestamp(t, timezone.utc).year
        antes = eq
        eq *= 1 + (RIESGO_EQUITY / SL) * r
        por_anio[y] = por_anio.get(y, 1.0) * (eq / antes)
    print("por año:", "  ".join(f"{y}: {v - 1:+.0%}" for y, v in sorted(por_anio.items())))

    # Comprar y mantener 50/50 en el mismo período.
    bh = 1.0
    for d in datos.values():
        a = next(c for c in d["h1"] if c[0] >= ini)[4]
        b = d["h1"][-1][4]
        bh *= (b / a) ** 0.5
    print(f"comprar y mantener BTC/ETH 50/50 (sin rebalanceo): {bh:.2f}x  ({bh ** (1 / anios) - 1:+.1%} anual)")

    # Nulo: mismas salidas, entradas al azar con la misma frecuencia por activo.
    rng = random.Random(20261112)
    media_obs = sum(rets) / n
    mayores, medias = 0, []
    for _ in range(300):
        suma, k = 0.0, 0
        for sym, d in datos.items():
            m = len(d["senales"])
            for i in rng.sample(range(30, len(d["h1"]) - 60), m):
                suma += operar(d["h1"], i)["ret"]
                k += 1
        medias.append(suma / k)
        mayores += suma / k >= media_obs
    medias.sort()
    print(f"\nNULO (entradas al azar, mismas salidas, 300 repeticiones): "
          f"retorno medio por operación {sum(medias) / len(medias) * 100:+.3f}%  "
          f"[p5 {medias[15] * 100:+.3f}%, p95 {medias[285] * 100:+.3f}%]")
    print(f"observado {media_obs * 100:+.3f}%  ->  p = {(mayores + 1) / 301:.3f}  "
          f"(parte de la ganancia que viene sólo de ser largo con SL3/TP6: "
          f"{sum(medias) / len(medias) * 100:+.3f}% de {media_obs * 100:+.3f}%)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
