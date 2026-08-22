#!/usr/bin/env python3
"""
fib_test.py - ¿Los retrocesos terminan en niveles de Fibonacci más seguido
que por azar? La pregunta que decide si vale la pena construir Elliott.

Antes de invertir días en un contador de ondas, hay que verificar la premisa
que lo sostiene: que después de un tramo direccional, el retroceso se detiene
cerca de 0.382 / 0.5 / 0.618 / 0.786 más seguido de lo que daría el azar. Si
eso no aparece en los datos, todo lo construido encima es decoración.

EL NULO ES LA PARTE DIFÍCIL, y donde casi todos los tests de Fibonacci que
circulan por internet están mal. Dos trampas:

1. Comparar contra una distribución uniforme en [0,1] es un falso positivo
   garantizado. El propio zigzag impone estructura: NUNCA registra un
   retroceso menor a k×ATR, así que la distribución observada ya viene
   truncada y con forma antes de que Fibonacci tenga nada que ver.

2. Los 4 niveles clásicos con una tolerancia razonable cubren buena parte del
   rango [0,1]. "El 40% de los retrocesos cae cerca de un nivel de Fibonacci"
   suena impresionante hasta que calculás cuánto del rango ocupan esas bandas.

La comparación correcta es contra series SINTÉTICAS que tengan la misma
volatilidad y la misma forma de vela que BTC, pasadas por EL MISMO detector.
Se generan con bootstrap por bloques de barras enteras: preserva la forma de
cada vela (dónde caen high/low respecto de open/close), las colas gordas y la
dependencia de corto plazo, pero destruye cualquier estructura de ondas de
largo alcance. Si Fibonacci es real, el BTC real tiene que despegarse de eso.

Uso:
    python3 fib_test.py
    python3 fib_test.py --interval 1d --bootstraps 500
"""

import argparse
import warnings

import numpy as np
import pandas as pd
import requests

import waves

warnings.filterwarnings("ignore")

BINANCE_API = "https://fapi.binance.com"

# Los niveles clásicos de retroceso. 0.236 queda afuera a propósito: está tan
# cerca del piso que el zigzag lo recorta (con k×ATR de umbral, retrocesos tan
# chicos raramente llegan a registrarse) y contaminaría el conteo.
FIB_LEVELS = (0.382, 0.5, 0.618, 0.786)
TOLERANCE = 0.025          # ±2.5% de ratio; 4 niveles => 20% del rango [0,1]

BLOCK = 20                 # velas por bloque en el bootstrap


def fetch_history(symbol: str, interval: str, total: int) -> pd.DataFrame:
    """Pagina hacia atrás: Binance da 1000 velas por request y hace falta más
    muestra que eso para decir algo con n razonable."""
    out, end = [], None
    while len(out) < total:
        params = {"symbol": symbol, "interval": interval, "limit": 1000}
        if end:
            params["endTime"] = end
        data = requests.get(f"{BINANCE_API}/fapi/v1/klines", params=params, timeout=20).json()
        if not data:
            break
        out = data + out
        end = data[0][0] - 1
        if len(data) < 1000:
            break

    df = pd.DataFrame(out, columns=[
        "timestamp", "open", "high", "low", "close", "volume",
        "close_time", "quote_volume", "trades", "tb", "tbq", "ignore",
    ])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df["close_time"] = pd.to_datetime(df["close_time"], unit="ms", utc=True)
    for c in ("open", "high", "low", "close"):
        df[c] = df[c].astype(float)
    df = df[df["close_time"] <= pd.Timestamp.now(tz="UTC")]
    return df.drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)


def retracement_ratios(df: pd.DataFrame, k_atr: float) -> np.ndarray:
    """
    Para cada tramo A->B seguido de B->C, el retroceso |C-B| / |B-A|.

    Sólo pivotes confirmados: el tentativo todavía puede moverse y usarlo
    sería mirar el futuro. Se descartan los que comparten vela (duración cero,
    orden intra-vela desconocido) y los retrocesos >= 1, que ya no son
    retrocesos sino una reversión completa del tramo.
    """
    pv = [p for p in waves.find_pivots(df, k_atr=k_atr) if not p.tentative]
    ratios = []
    for a, b, c in zip(pv, pv[1:], pv[2:]):
        if b.order_ambiguous or c.order_ambiguous:
            continue
        leg = abs(b.price - a.price)
        if leg <= 0:
            continue
        r = abs(c.price - b.price) / leg
        if 0 < r < 1:
            ratios.append(r)
    return np.array(ratios)


def near_fib_fraction(ratios: np.ndarray, tol: float = TOLERANCE) -> float:
    """Fracción de retrocesos que cae dentro de ±tol de algún nivel."""
    if len(ratios) == 0:
        return np.nan
    hit = np.zeros(len(ratios), dtype=bool)
    for lvl in FIB_LEVELS:
        hit |= np.abs(ratios - lvl) <= tol
    return hit.mean()


def bootstrap_bars(df: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """
    Serie sintética por bootstrap de BARRAS ENTERAS en bloques.

    Se muestrean bloques de velas consecutivas y de cada vela se conserva su
    geometría relativa completa (gap contra el cierre previo, y dónde caen
    high/low/close respecto del open). Tomar los cuatro componentes de la
    MISMA vela original garantiza barras válidas (high >= max(open,close),
    low <= min(open,close)) sin tener que forzarlo.

    Qué preserva: volatilidad, colas gordas, forma de vela, dependencia
    dentro del bloque. Qué destruye: la estructura de ondas de largo alcance,
    que es justamente lo que Elliott dice que existe.
    """
    o = df["open"].to_numpy()
    h = df["high"].to_numpy()
    l = df["low"].to_numpy()
    c = df["close"].to_numpy()

    gap = np.log(o[1:] / c[:-1])
    ho = np.log(h[1:] / o[1:])
    lo = np.log(l[1:] / o[1:])
    co = np.log(c[1:] / o[1:])
    n = len(gap)

    starts = rng.integers(0, max(1, n - BLOCK), size=n // BLOCK + 1)
    idx = np.concatenate([np.arange(s, min(s + BLOCK, n)) for s in starts])[:n]

    price = float(c[0])
    O = np.empty(n); H = np.empty(n); L = np.empty(n); C = np.empty(n)
    for i, j in enumerate(idx):
        O[i] = price * np.exp(gap[j])
        H[i] = O[i] * np.exp(ho[j])
        L[i] = O[i] * np.exp(lo[j])
        C[i] = O[i] * np.exp(co[j])
        price = C[i]

    return pd.DataFrame({
        "timestamp": df["timestamp"].to_numpy()[1:n + 1],
        "open": O, "high": H, "low": L, "close": C,
    })


def race(highs, lows, start: int, ref: float, is_long: bool, target: float, horizon: int) -> bool:
    """
    ¿La excursión favorable llegó antes que la adversa? Misma definición que
    collector.reversal_race — si mido dos cosas con criterios distintos no
    las puedo comparar entre sí. Empate en la misma vela cuenta como fallo.
    """
    up_t, dn_t = ref + target, ref - target
    end = min(start + horizon, len(highs) - 1)
    for k in range(start + 1, end + 1):
        up_hit = highs[k] >= up_t
        dn_hit = lows[k] <= dn_t
        adv = dn_hit if is_long else up_hit
        fav = up_hit if is_long else dn_hit
        if adv:
            return False
        if fav:
            return True
    return False


def entry_test(df: pd.DataFrame, k_atr: float, target_atr: float = 1.0, horizon: int = 30):
    """
    La pregunta tradeable, distinta de la anterior: aunque los retrocesos no
    TERMINEN en niveles de Fibonacci, ¿entrar cuando el precio toca uno tiene
    expectativa positiva?

    Son preguntas independientes. Un nivel puede no ser un imán (el test de
    clustering) y aun así ser un buen punto de entrada, si lo que sigue
    después de tocarlo está sesgado a favor.

    Sin look-ahead: en cada vela sólo se usan pivotes ya CONFIRMADOS en esa
    vela (waves.Pivot.confirmed_idx), nunca el pivote tentativo. Una señal
    por tramo, para no contar diez veces el mismo movimiento.
    """
    atr = waves.atr_series(df).to_numpy()
    highs = df["high"].to_numpy()
    lows = df["low"].to_numpy()
    closes = df["close"].to_numpy()
    n = len(df)

    pivots = [p for p in waves.find_pivots(df, k_atr=k_atr) if not p.tentative]
    if len(pivots) < 3:
        return None

    by_conf = {}
    for p in pivots:
        by_conf.setdefault(p.confirmed_idx, []).append(p)

    known, signals, seen_legs = [], [], set()
    for i in range(n):
        known.extend(by_conf.get(i, []))
        if len(known) < 2 or not np.isfinite(atr[i]) or atr[i] <= 0:
            continue

        a, b = known[-2], known[-1]
        leg = b.price - a.price
        if leg == 0:
            continue

        retr = (b.price - closes[i]) / leg      # >0 = retrocediendo hacia A
        if not (0 < retr < 1):
            continue
        if not any(abs(retr - lvl) <= TOLERANCE for lvl in FIB_LEVELS):
            continue

        key = (a.idx, b.idx)
        if key in seen_legs:
            continue
        seen_legs.add(key)

        signals.append((i, leg > 0, closes[i], atr[i]))

    if len(signals) < 20:
        return {"n": len(signals)}

    hits = [race(highs, lows, i, ref, is_long, target_atr * a, horizon)
            for i, is_long, ref, a in signals]

    # Tasa base con la MISMA mecánica: misma mezcla de direcciones, mismo
    # objetivo relativo al ATR, mismo horizonte, pero desde velas cualesquiera.
    longs = sum(1 for _, is_long, _, _ in signals if is_long)
    share_long = longs / len(signals)
    base = []
    for i in range(len(df) - horizon - 1):
        if not np.isfinite(atr[i]) or atr[i] <= 0:
            continue
        base.append(race(highs, lows, i, closes[i], True, target_atr * atr[i], horizon))
    base_long = np.mean(base) if base else np.nan

    base = []
    for i in range(len(df) - horizon - 1):
        if not np.isfinite(atr[i]) or atr[i] <= 0:
            continue
        base.append(race(highs, lows, i, closes[i], False, target_atr * atr[i], horizon))
    base_short = np.mean(base) if base else np.nan

    benchmark = share_long * base_long + (1 - share_long) * base_short
    return {
        "n": len(signals),
        "hit": float(np.mean(hits)),
        "base": float(benchmark),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--interval", default="4h")
    ap.add_argument("--candles", type=int, default=6000)
    ap.add_argument("--bootstraps", type=int, default=300)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    df = fetch_history(args.symbol, args.interval, args.candles)
    print(f"{args.symbol} {args.interval}: {len(df)} velas "
          f"({df['timestamp'].iloc[0]:%Y-%m-%d} -> {df['timestamp'].iloc[-1]:%Y-%m-%d})")
    print(f"Niveles testeados: {FIB_LEVELS}, tolerancia ±{TOLERANCE}")
    print(f"Nulo: {args.bootstraps} series sintéticas (bootstrap de barras en bloques de {BLOCK})\n")

    rng = np.random.default_rng(args.seed)

    print(f"{'grado':<10} {'n':>5} {'real':>8} {'nulo':>8} {'±sd':>7} {'z':>7} {'p':>7}  veredicto")
    print("-" * 78)

    for name, k in waves.DEGREES.items():
        real_ratios = retracement_ratios(df, k)
        n = len(real_ratios)
        if n < 20:
            print(f"{name:<10} {n:>5}  muestra insuficiente para concluir")
            continue

        real = near_fib_fraction(real_ratios)

        null = []
        for _ in range(args.bootstraps):
            syn = bootstrap_bars(df, rng)
            r = retracement_ratios(syn, k)
            if len(r) >= 10:
                null.append(near_fib_fraction(r))
        null = np.array(null)

        mu, sd = null.mean(), null.std()
        z = (real - mu) / sd if sd > 0 else 0.0
        # p empírico de una cola: ¿cuántas series sintéticas igualaron o
        # superaron al BTC real? Es más honesto que asumir normalidad.
        p = (np.sum(null >= real) + 1) / (len(null) + 1)

        if p < 0.05:
            verdict = "SEÑAL (supera al azar)"
        elif p < 0.15:
            verdict = "sugerente, no concluyente"
        else:
            verdict = "indistinguible del azar"

        print(f"{name:<10} {n:>5} {real:>7.1%} {mu:>7.1%} {sd:>6.1%} {z:>7.2f} {p:>7.3f}  {verdict}")

    print()
    print("real  = % de retrocesos de BTC que caen cerca de un nivel de Fibonacci")
    print("nulo  = lo mismo, promediado sobre las series sintéticas")
    print("p     = fracción de sintéticas que igualó o superó al real (bajo = señal)")

    print("\n" + "=" * 78)
    print("TEST 2 - ¿Sirve como ENTRADA? (pregunta distinta e independiente)")
    print("Entrar cuando el precio toca un nivel de Fibonacci, a favor del tramo previo.")
    print("Objetivo y stop simétricos a 1×ATR, horizonte 30 velas, sin look-ahead.\n")
    print(f"{'grado':<10} {'señales':>8} {'acierto':>9} {'tasa base':>10} {'edge':>8}  veredicto")
    print("-" * 78)

    for name, k in waves.DEGREES.items():
        r = entry_test(df, k)
        if r is None or "hit" not in r:
            got = r["n"] if r else 0
            print(f"{name:<10} {got:>8}  muestra insuficiente para concluir")
            continue
        edge = r["hit"] - r["base"]
        verdict = "supera la base" if edge > 0.03 else (
            "por debajo de la base" if edge < -0.03 else "indistinguible del azar")
        print(f"{name:<10} {r['n']:>8} {r['hit']:>8.1%} {r['base']:>9.1%} {edge:>+7.1%}  {verdict}")


if __name__ == "__main__":
    main()
