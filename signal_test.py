#!/usr/bin/env python3
"""
signal_test.py - Framework para preguntarle a cualquier señal si tiene edge.

Generalización de lo que se construyó para testear Fibonacci (fib_test.py),
que resultó no superar al azar. La lección de esa ronda no fue sobre
Fibonacci: fue que el NULO es la parte difícil, y que construir primero y
creerle después es la forma cara de equivocarse. Esto permite hacer la
pregunta en minutos, antes de invertir días.

Primera hipótesis apuntada: FUNDING RATE EXTREMO -> REVERSIÓN.

Se eligió con dos criterios explícitos:

  1. MECANISMO REAL, no una convención numérica. Funding muy positivo
     significa que los longs le están pagando a los shorts para sostener la
     posición: posicionamiento saturado con costo de carry creciente. Hay una
     razón económica por la que eso podría revertir. Fibonacci no tenía
     ninguna — sólo la afirmación de que el precio "respeta" ciertos ratios.

  2. DATOS SUFICIENTES. /fapi/v1/fundingRate se pagina años hacia atrás. Se
     descartó testear el imán de pools de liquidación (la premisa central del
     proyecto) justamente por lo contrario: Binance sólo da 30 días de
     histórico de Open Interest, y ese test sería inconcluyente por diseño.
     Esa hipótesis está bloqueada por acumulación de datos, no por falta de
     ganas — es lo que el scorecard del collector ya está juntando solo.

EL NULO: DESPLAZAMIENTO CIRCULAR.
Una señal como el funding cambia lento: velas consecutivas no son
observaciones independientes, y tratarlas como tales infla cualquier
significancia. El nulo correcto acá no es barajar (destruiría la
autocorrelación y haría al nulo artificialmente fácil de vencer), sino
DESPLAZAR la serie de señal contra la de precios en un offset aleatorio,
circularmente. Eso preserva la estructura temporal de ambas series y destruye
sólo la alineación entre ellas — que es exactamente la hipótesis a testear.

EL DESPLAZAMIENTO TIENE QUE SER GRANDE (MIN_SHIFT).
Este bug lo encontró el control positivo, no la teoría: muestrear offsets
desde 1 mete en el "nulo" copias casi idénticas del original. Sobre una serie
autocorrelacionada, correrla una vela no rompe nada — sigue alineada. El
resultado era un nulo con cola derecha inflada que escondía un efecto real
(el clustering de volatilidad pasó de p=0.015 a p=0.002 al arreglarlo). El
offset mínimo tiene que superar la longitud de autocorrelación de la señal.

Uso:
    python3 signal_test.py
    python3 signal_test.py --horizon 6 --target-atr 1.5
"""

import argparse
import time
import warnings

import numpy as np
import pandas as pd
import requests

warnings.filterwarnings("ignore")

BINANCE_API = "https://fapi.binance.com"

# Desplazamiento mínimo para el nulo circular, en velas. Tiene que superar
# holgadamente la longitud de autocorrelación de la señal, o el "nulo" incluye
# versiones casi alineadas del original. Con velas de 8h, 200 son ~66 días:
# muy por encima de la persistencia del funding y del ATR(14).
MIN_SHIFT = 200


def random_offset(n: int, rng) -> int:
    """Offset circular que de verdad desalinea: ni cerca de 0 ni cerca de n
    (que por ser circular es lo mismo que 0)."""
    return int(rng.integers(MIN_SHIFT, max(MIN_SHIFT + 1, n - MIN_SHIFT)))


# ============================================================================
# DESCARGA
# ============================================================================

def fetch_klines(symbol: str, interval: str, start_ms: int) -> pd.DataFrame:
    """Klines paginadas hacia adelante desde start_ms."""
    rows, cursor = [], start_ms
    while True:
        data = requests.get(f"{BINANCE_API}/fapi/v1/klines", timeout=20, params={
            "symbol": symbol, "interval": interval, "startTime": cursor, "limit": 1000,
        }).json()
        if not data:
            break
        rows += data
        if len(data) < 1000:
            break
        cursor = data[-1][0] + 1
        time.sleep(0.15)

    df = pd.DataFrame(rows, columns=[
        "timestamp", "open", "high", "low", "close", "volume",
        "close_time", "quote_volume", "trades", "tb", "tbq", "ignore",
    ])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df["close_time"] = pd.to_datetime(df["close_time"], unit="ms", utc=True)
    for c in ("open", "high", "low", "close"):
        df[c] = df[c].astype(float)
    df = df[df["close_time"] <= pd.Timestamp.now(tz="UTC")]
    return df.drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)


def fetch_funding(symbol: str, start_ms: int) -> pd.DataFrame:
    """Histórico completo de funding. OJO: el campo es 'fundingTime'."""
    rows, cursor = [], start_ms
    while True:
        data = requests.get(f"{BINANCE_API}/fapi/v1/fundingRate", timeout=20, params={
            "symbol": symbol, "startTime": cursor, "limit": 1000,
        }).json()
        if not data:
            break
        rows += data
        if len(data) < 1000:
            break
        cursor = data[-1]["fundingTime"] + 1
        time.sleep(0.15)

    df = pd.DataFrame(rows)
    df["timestamp"] = pd.to_datetime(df["fundingTime"], unit="ms", utc=True)
    df["funding"] = df["fundingRate"].astype(float)
    return df[["timestamp", "funding"]].drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)


def atr_series(df: pd.DataFrame, period: int = 14) -> np.ndarray:
    prev_close = df["close"].shift(1)
    tr = pd.concat([
        df["high"] - df["low"],
        (df["high"] - prev_close).abs(),
        (df["low"] - prev_close).abs(),
    ], axis=1).max(axis=1)
    return tr.rolling(period).mean().to_numpy()


# ============================================================================
# EL TEST
# ============================================================================

def race(highs, lows, start: int, ref: float, is_long: bool, target: float, horizon: int) -> bool:
    """
    ¿La excursión favorable llegó antes que la adversa? Idéntica a
    collector.reversal_race y a fib_test.race: si mido cosas distintas con
    criterios distintos no las puedo comparar. Empate en la misma vela = fallo.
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


def hit_rate(df, atr, side: np.ndarray, target_atr: float, horizon: int):
    """
    Tasa de acierto de una señal. `side` es +1 (apostar a la suba), -1 (a la
    baja) o 0 (sin señal) por vela.
    """
    highs = df["high"].to_numpy()
    lows = df["low"].to_numpy()
    closes = df["close"].to_numpy()
    n = len(df)

    hits, count = 0, 0
    for i in range(n - horizon - 1):
        s = side[i]
        if s == 0 or not np.isfinite(atr[i]) or atr[i] <= 0:
            continue
        hits += race(highs, lows, i, closes[i], s > 0, target_atr * atr[i], horizon)
        count += 1
    return (hits / count if count else np.nan), count


def test_signal(df, atr, side: np.ndarray, target_atr: float, horizon: int, n_shifts: int, rng):
    """
    Compara la señal contra su nulo por desplazamiento circular.

    Cada iteración corre la MISMA señal (mismo número de disparos, misma
    mezcla long/short, misma autocorrelación) contra precios desalineados. Si
    la señal no aporta información, quedar por encima del nulo es sólo suerte.
    """
    real, n = hit_rate(df, atr, side, target_atr, horizon)
    if not np.isfinite(real) or n < 30:
        return {"n": n, "real": real, "null": np.nan, "p": np.nan}

    valid_shifts = len(side)
    null = []
    for _ in range(n_shifts):
        shifted = np.roll(side, random_offset(valid_shifts, rng))
        h, c = hit_rate(df, atr, shifted, target_atr, horizon)
        if c >= 30:
            null.append(h)

    null = np.array(null)
    p = (np.sum(null >= real) + 1) / (len(null) + 1)
    return {"n": n, "real": real, "null": null.mean(), "sd": null.std(), "p": p}


# ============================================================================
# HIPÓTESIS: FUNDING EXTREMO
# ============================================================================

def funding_signal(merged: pd.DataFrame, pct: float, contrarian: bool, warmup: int = 200) -> np.ndarray:
    """
    Señal por percentil EXPANDIDO (causal): "extremo" se define contra el
    funding visto hasta esa vela, nunca contra la serie completa. Usar el
    percentil global sería look-ahead — en 2021 nadie sabía cuál iba a ser el
    percentil 95 del funding de 2026.

    contrarian=True: funding muy alto (longs saturados) -> apostar a la baja.
    contrarian=False: la hipótesis opuesta, momentum, testeada por separado
    porque suponer la dirección es la mitad de la afirmación.
    """
    f = merged["funding"].to_numpy()
    n = len(f)
    side = np.zeros(n, dtype=int)

    s = pd.Series(f)
    hi = s.expanding(min_periods=warmup).quantile(pct).to_numpy()
    lo = s.expanding(min_periods=warmup).quantile(1 - pct).to_numpy()

    for i in range(n):
        if not np.isfinite(hi[i]) or not np.isfinite(lo[i]):
            continue
        if f[i] >= hi[i]:
            side[i] = -1 if contrarian else 1
        elif f[i] <= lo[i]:
            side[i] = 1 if contrarian else -1
    return side


def positive_control(merged, atr, horizon: int, n_shifts: int, rng):
    """
    CONTROL POSITIVO: ¿el framework es capaz de detectar algo que sabemos
    que es real?

    Sin esto, una racha de resultados negativos es ambigua: puede significar
    "no hay edge" o puede significar "el test está roto". Un test que nunca
    encuentra nada no prueba nada.

    El efecto elegido es el clustering de volatilidad — que la volatilidad
    alta viene seguida de volatilidad alta. Es uno de los hechos empíricos
    más robustos de todas las finanzas (es la razón de existir de toda la
    familia GARCH) y no tiene nada de controversial. Si el framework NO lo
    detecta, hay que arreglar el framework antes de creerle a sus negativos.

    Ojo: la volatilidad predice MAGNITUD, no dirección. Por eso acá se mide
    correlación de rangos y no la carrera favorable-vs-adversa: preguntarle a
    un efecto no direccional por dirección sería la pregunta equivocada.
    """
    from scipy import stats

    highs = merged["high"].to_numpy()
    lows = merged["low"].to_numpy()
    closes = merged["close"].to_numpy()
    n = len(merged)

    x, y = [], []
    for i in range(n - horizon - 1):
        if not np.isfinite(atr[i]) or atr[i] <= 0:
            continue
        fwd = highs[i + 1:i + 1 + horizon].max() - lows[i + 1:i + 1 + horizon].min()
        x.append(atr[i] / closes[i])
        y.append(fwd / closes[i])

    x, y = np.array(x), np.array(y)
    rho = stats.spearmanr(x, y).statistic

    null = []
    for _ in range(n_shifts):
        null.append(stats.spearmanr(np.roll(x, random_offset(len(x), rng)), y).statistic)
    null = np.array(null)
    p = (np.sum(null >= rho) + 1) / (len(null) + 1)
    return {"rho": rho, "null": null.mean(), "sd": null.std(), "p": p, "n": len(x)}


def veto_test(merged, atr, threshold: float, target_atr: float, horizon: int):
    """
    Test directo del veto por funding que ya vive en signal_tracker.py.

    `SETUP_A_FUNDING_VETO = 0.0005` descarta un trade cuando el funding
    contradice la dirección con esa magnitud. Ese número lo inventé yo — no
    salió de ningún dato. La premisa del veto es concreta y se puede testear:
    "entrar largo con el funding muy positivo sale peor que entrar largo sin
    funding extremo". Si las dos tasas son iguales, el veto sólo está
    rechazando señales válidas a cambio de nada.

    A diferencia del test de dirección de arriba, esto es CONDICIONAL: no
    pregunta si el funding predice, sino si empeora una apuesta ya tomada.
    """
    from scipy import stats

    highs = merged["high"].to_numpy()
    lows = merged["low"].to_numpy()
    closes = merged["close"].to_numpy()
    f = merged["funding"].to_numpy()
    n = len(merged)

    out = {}
    for label, is_long in (("largos", True), ("shorts", False)):
        vetoed, allowed = [], []
        for i in range(n - horizon - 1):
            if not np.isfinite(atr[i]) or atr[i] <= 0:
                continue
            hit = race(highs, lows, i, closes[i], is_long, target_atr * atr[i], horizon)
            # El veto dispara cuando el funding contradice la dirección
            contradicts = (f[i] > threshold) if is_long else (f[i] < -threshold)
            (vetoed if contradicts else allowed).append(hit)

        if len(vetoed) < 30:
            out[label] = None
            continue

        tbl = [[sum(vetoed), len(vetoed) - sum(vetoed)],
               [sum(allowed), len(allowed) - sum(allowed)]]
        p = stats.fisher_exact(tbl).pvalue
        out[label] = {
            "vetoed_rate": np.mean(vetoed), "vetoed_n": len(vetoed),
            "allowed_rate": np.mean(allowed), "allowed_n": len(allowed),
            "p": p,
        }
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--horizon", type=int, default=9, help="velas de 8h hacia adelante (9 = 3 días)")
    ap.add_argument("--target-atr", type=float, default=1.0)
    ap.add_argument("--shifts", type=int, default=400)
    ap.add_argument("--seed", type=int, default=11)
    args = ap.parse_args()

    start = int(pd.Timestamp("2019-09-01", tz="UTC").timestamp() * 1000)
    print("Descargando funding y klines de 8h (años de histórico, tarda)...")
    fund = fetch_funding(args.symbol, start)
    kl = fetch_klines(args.symbol, "8h", start)

    merged = pd.merge(kl, fund, on="timestamp", how="inner").reset_index(drop=True)
    atr = atr_series(merged)

    print(f"\n{args.symbol}: {len(merged)} eventos de funding alineados a velas de 8h")
    print(f"({merged['timestamp'].iloc[0]:%Y-%m-%d} -> {merged['timestamp'].iloc[-1]:%Y-%m-%d})")
    print(f"funding: mediana {merged['funding'].median():.4%}, "
          f"p1 {merged['funding'].quantile(.01):.4%}, p99 {merged['funding'].quantile(.99):.4%}")
    print(f"\nObjetivo y stop simétricos a {args.target_atr}×ATR, horizonte {args.horizon} velas "
          f"({args.horizon * 8}h)")
    print(f"Nulo: {args.shifts} desplazamientos circulares de la señal contra el precio\n")

    rng = np.random.default_rng(args.seed)

    ctrl = positive_control(merged, atr, args.horizon, args.shifts, rng)
    print("CONTROL POSITIVO - clustering de volatilidad (efecto conocido y real)")
    print(f"  correlación ATR actual vs rango futuro: rho={ctrl['rho']:.3f} "
          f"vs nulo {ctrl['null']:+.3f} (±{ctrl['sd']:.3f}), p={ctrl['p']:.4f}, n={ctrl['n']}")
    if ctrl["p"] < 0.01:
        print("  -> el framework SÍ detecta un efecto real. Sus negativos son creíbles.\n")
    else:
        print("  -> ¡ATENCIÓN! No detecta ni un efecto conocido. Revisar el test antes\n"
              "     de creerle a cualquier resultado negativo de abajo.\n")

    grid = [(p, c) for p in (0.90, 0.95, 0.99) for c in (True, False)]
    print(f"{'hipótesis':<28} {'señales':>8} {'acierto':>9} {'nulo':>8} {'±sd':>7} {'p':>7}")
    print("-" * 74)

    results = []
    for pct, contrarian in grid:
        side = funding_signal(merged, pct, contrarian)
        r = test_signal(merged, atr, side, args.target_atr, args.horizon, args.shifts, rng)
        label = f"p{int(pct*100)} {'contrarian' if contrarian else 'momentum'}"
        results.append((label, r))
        if not np.isfinite(r.get("p", np.nan)):
            print(f"{label:<28} {r['n']:>8}  muestra insuficiente")
            continue
        print(f"{label:<28} {r['n']:>8} {r['real']:>8.1%} {r['null']:>7.1%} "
              f"{r['sd']:>6.1%} {r['p']:>7.3f}")

    alpha = 0.05 / len(grid)
    print(f"\nSe testearon {len(grid)} variantes a la vez, así que el umbral honesto es")
    print(f"Bonferroni: p < {alpha:.4f}, no 0.05.")

    winners = [(l, r) for l, r in results if np.isfinite(r.get("p", np.nan)) and r["p"] < alpha]
    if winners:
        print("\nSUPERA el umbral corregido:")
        for l, r in winners:
            print(f"  {l}: {r['real']:.1%} vs nulo {r['null']:.1%} (n={r['n']}, p={r['p']:.4f})")
        print("\nSiguiente paso obligatorio antes de creerle: verificar que se sostiene")
        print("fuera de muestra (partir la serie en dos mitades por tiempo).")
    else:
        print("\nNinguna variante supera el umbral corregido: sin evidencia de edge.")

    print("\n" + "=" * 74)
    print("VETO POR FUNDING de signal_tracker.py (SETUP_A_FUNDING_VETO = 0.0005)")
    print("Premisa a testear: entrar a favor con el funding en contra sale peor.\n")
    vt = veto_test(merged, atr, 0.0005, args.target_atr, args.horizon)
    print(f"{'dirección':<10} {'vetado':>18} {'permitido':>18} {'dif':>8} {'p':>8}")
    print("-" * 68)
    for label, r in vt.items():
        if r is None:
            print(f"{label:<10}  muestra insuficiente")
            continue
        diff = r["vetoed_rate"] - r["allowed_rate"]
        print(f"{label:<10} {r['vetoed_rate']:>8.1%} (n={r['vetoed_n']:>4}) "
              f"{r['allowed_rate']:>8.1%} (n={r['allowed_n']:>4}) {diff:>+7.1%} {r['p']:>8.3f}")
    print("\nSi la diferencia no es significativa, el veto rechaza señales a cambio de nada.")


if __name__ == "__main__":
    main()
