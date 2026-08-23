#!/usr/bin/env python3
"""
regime_test.py - ¿La regla que clasificó hoy como R2 predice algo?

btc_cycle/index.html clasifica "alcista" cuando Mayer sale de la banda de
histéresis (>1.05) Y NUPL > 0.25. Esa regla es folklore de análisis on-chain
heredado del repo original — nunca se testeó contra retornos reales. El
usuario preguntó directamente "¿esto confirma que se terminó el bear
market?" y la respuesta honesta requiere el mismo tratamiento que ya le dimos
a Fibonacci y al funding: correrlo contra un nulo por desplazamiento circular,
con un control positivo que demuestre que el framework detecta algo real.

Reutiliza race/hit_rate/test_signal/random_offset/positive_control de
signal_test.py en vez de reimplementarlos — la carrera favorable-vs-adversa
tiene que ser IDÉNTICA en todos los tests de esta sesión, o estaríamos
comparando resultados de experimentos distintos como si fueran el mismo.

LIMITACIÓN DE DATOS, explícita: bitcoin-data.com da sólo 4 años de NUPL
(1461 días, tope duro del plan gratuito — no depende del startday pedido).
Cubre un ciclo completo (bear 2022 + bull 2023-25 + tramo actual), pero no
es el histórico completo de Bitcoin. Con esta muestra se puede contestar
"¿esta regla tuvo algo de razón en los últimos 4 años?", no "¿la tiene
siempre?". Además esto testea SÓLO la condición Mayer+NUPL que clasificó hoy
como R2 — no las 8 señales de suelo/techo ni las ramas R1/R3, que
necesitarían más historia de la que hay barata disponible.

Uso:
    python3 regime_test.py
"""

import json
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import requests

import signal_test as ST

warnings.filterwarnings("ignore")

CACHE_PATH = Path(__file__).parent / "_regime_test_nupl_cache.json"
MAYER_BAND = 0.05          # igual que btc_cycle/index.html
NUPL_THRESHOLD = 0.25      # igual que btc_cycle/index.html


def fetch_nupl_cached() -> pd.DataFrame:
    """bitcoin-data.com limita a 10 req/hora, 15/día. Cachea en disco para
    no volver a gastar cuota reintentando durante el desarrollo del test."""
    if CACHE_PATH.exists():
        rows = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        print(f"NUPL: {len(rows)} filas desde cache local ({CACHE_PATH.name})")
    else:
        r = requests.get(
            "https://api.bitcoin-data.com/v1/nupl",
            params={"startday": "2010-01-01", "endday": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d")},
            timeout=30,
        )
        r.raise_for_status()
        rows = r.json()
        if not rows or "d" not in rows[0]:
            raise RuntimeError(f"Respuesta inesperada de bitcoin-data.com: {rows}")
        CACHE_PATH.write_text(json.dumps(rows), encoding="utf-8")
        print(f"NUPL: {len(rows)} filas descargadas y cacheadas")

    df = pd.DataFrame(rows)
    df["timestamp"] = pd.to_datetime(df["d"], utc=True)
    df["nupl"] = df["nupl"].astype(float)
    return df[["timestamp", "nupl"]].sort_values("timestamp").reset_index(drop=True)


def fetch_daily_klines(symbol: str, start_ms: int) -> pd.DataFrame:
    rows, cursor = [], start_ms
    while True:
        data = requests.get("https://api.binance.com/api/v3/klines", timeout=20, params={
            "symbol": symbol, "interval": "1d", "startTime": cursor, "limit": 1000,
        }).json()
        if not data:
            break
        rows += data
        if len(data) < 1000:
            break
        cursor = data[-1][0] + 1
        time.sleep(0.1)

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


def main():
    nupl = fetch_nupl_cached()
    start_ms = int((nupl["timestamp"].iloc[0] - pd.Timedelta(days=210)).timestamp() * 1000)
    kl = fetch_daily_klines("BTCUSDT", start_ms)

    closes = kl["close"].to_numpy()
    sma200 = pd.Series(closes).rolling(200).mean().to_numpy()
    kl["mayer"] = closes / sma200

    merged = pd.merge(kl, nupl, on="timestamp", how="inner").reset_index(drop=True)
    atr = ST.atr_series(merged)

    print(f"\nBTCUSDT diario: {len(merged)} días alineados con NUPL "
          f"({merged['timestamp'].iloc[0]:%Y-%m-%d} -> {merged['timestamp'].iloc[-1]:%Y-%m-%d})")
    print(f"Regla testeada: Mayer > {1+MAYER_BAND} (banda de histéresis) Y NUPL > {NUPL_THRESHOLD}")
    print("(la misma condición que hoy clasificó el estado actual como R2 'alcista')\n")

    rng = np.random.default_rng(17)

    # Control positivo POR HORIZONTE: el clustering de volatilidad es un
    # hecho establecido, pero eso no garantiza que ESTE dataset (4 años,
    # diario) tenga poder estadístico para detectarlo a CUALQUIER horizonte.
    # Barrido: a 7 días se detecta limpio (p=0.0025); a partir de ~21 días se
    # degrada y hasta cambia de signo. No es que el efecto no exista en el
    # mercado real — es que esta muestra no alcanza para distinguirlo del
    # ruido ahí. Sólo se testea la regla en los horizontes donde el propio
    # control pasa: reportar un resultado en un horizonte sin poder
    # estadístico sería inventar precisión que los datos no dan.
    candidate_horizons = [7, 14, 21, 30, 45, 60, 90]
    print("Control positivo por horizonte (clustering de volatilidad, efecto conocido):")
    usable_horizons = []
    for h in candidate_horizons:
        ctrl = ST.positive_control(merged, atr, horizon=h, n_shifts=400, rng=rng)
        ok = ctrl["p"] < 0.01
        print(f"  {h:>3}d: rho={ctrl['rho']:+.3f} vs nulo {ctrl['null']:+.3f}, "
              f"p={ctrl['p']:.4f}  {'OK' if ok else '-- sin poder suficiente, se descarta'}")
        if ok:
            usable_horizons.append(h)

    if not usable_horizons:
        print("\nNingún horizonte pasa el control: este dataset no alcanza para testear")
        print("nada de forma confiable. No sigo.")
        return
    print(f"\nHorizontes con poder estadístico confirmado: {usable_horizons}\n")

    side = np.where(
        (merged["mayer"].to_numpy() > 1 + MAYER_BAND) & (merged["nupl"].to_numpy() > NUPL_THRESHOLD),
        1, 0,
    )
    n_signal_days = int((side == 1).sum())
    print(f"Días con la condición activa: {n_signal_days} de {len(merged)} "
          f"({n_signal_days/len(merged):.0%} del período)\n")

    print(f"{'horizonte':<12} {'señales':>8} {'acierto':>9} {'nulo':>8} {'±sd':>7} {'p':>7}")
    print("-" * 58)
    results = []
    for h in usable_horizons:
        r = ST.test_signal(merged, atr, side, target_atr=1.0, horizon=h, n_shifts=400, rng=rng)
        results.append((h, r))
        if not np.isfinite(r.get("p", np.nan)):
            print(f"{h:<12} {r['n']:>8}  muestra insuficiente")
            continue
        print(f"{h:<12} {r['n']:>8} {r['real']:>8.1%} {r['null']:>7.1%} {r['sd']:>6.1%} {r['p']:>7.3f}")

    alpha = 0.05 / len(usable_horizons)
    print(f"\n{len(usable_horizons)} horizontes testeados a la vez -> umbral Bonferroni: p < {alpha:.4f}")

    winners = [(h, r) for h, r in results if np.isfinite(r.get("p", np.nan)) and r["p"] < alpha]
    if winners:
        print("\nSUPERA el umbral corregido:")
        for h, r in winners:
            print(f"  horizonte {h}d: {r['real']:.1%} vs nulo {r['null']:.1%} (n={r['n']}, p={r['p']:.4f})")
    else:
        print("\nNinguna variante supera el umbral corregido: sin evidencia de que la")
        print("condición Mayer+NUPL prediga nada, en los 4 años de muestra disponibles.")

    print("\nOJO: esto testea sólo la condición central de R2 (Mayer+NUPL), no las 8")
    print("señales de suelo/techo ni las ramas R1/R3 — esas necesitarían más historia")
    print("de la que da gratis bitcoin-data.com. Y 4 años es un ciclo, no una ley.")


if __name__ == "__main__":
    main()
