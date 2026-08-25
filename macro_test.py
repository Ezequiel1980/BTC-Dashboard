#!/usr/bin/env python3
"""
macro_test.py - ¿Las señales macro del informe diario predicen algo en BTC?

Tercera ronda del framework de signal_test.py (Fibonacci y funding ya
cayeron; la regla Mayer+NUPL de btc_cycle también, en regime_test.py). Acá
se testean las tres señales del informe que tienen historia YA disponible —
a diferencia del imán de pools, que sigue bloqueado por los 30 días de OI:

  1. LIQUIDEZ NETA DE LA FED (dirección): expandiendo -> alcista para BTC.
     Es la capa "macro" del régimen del informe y una de las creencias más
     citadas del análisis macro-cripto. FRED da décadas de historia.
  2. FLUJOS DE ETF "SOSTENIDOS": mayoría de las últimas 7 ruedas en positivo
     -> continuación alcista (y el espejo negativo -> bajista). Es la pata
     que completa la rama RISK-ON del régimen. SoSoValue da 300 ruedas.
  3. FEAR & GREED extremo: contrarian (<20 -> comprar, >85 -> vender) y su
     inversa momentum. alternative.me da la historia completa desde 2018.

MISMA DISCIPLINA QUE LAS RONDAS ANTERIORES, porque cada pieza existe por una
lección ya pagada:
  - Carrera favorable-vs-adversa idéntica a collector.reversal_race (medir
    con otro criterio haría incomparables los resultados entre rondas).
  - Nulo por desplazamiento circular con MIN_SHIFT grande (el control
    positivo de la segunda ronda encontró que offsets chicos meten copias
    casi alineadas en el nulo y esconden efectos reales).
  - Control positivo POR HORIZONTE y POR VENTANA de datos: sólo se reporta
    la señal en horizontes donde el framework demuestra poder detectando el
    clustering de volatilidad en ESA misma ventana (lección de regime_test:
    en 4 años diarios el control moría más allá de ~2 semanas).
  - Bonferroni sobre TODAS las celdas variante×horizonte testeadas.

REZAGOS DE PUBLICACIÓN, aplicados antes de operar la señal — sin esto el
test usaría datos que en ese momento nadie tenía:
  - WALCL/WTREGEN: as-of miércoles, publicado jueves por la tarde. La señal
    se opera recién 3 días después del as-of (conservador).
  - Flujos ETF: liquidación T+1 -> operable al día siguiente del dato.
  - F&G: se publica a la medianoche UTC del propio día -> operable al día
    siguiente.

Uso:
    FRED_API_KEY=... SOSOVALUE_API_KEY=... python macro_test.py
    (con cache ya descargado no hacen falta las keys)
"""

import json
import os
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import requests

import signal_test as ST

warnings.filterwarnings("ignore")

CACHE_DIR = Path(__file__).parent / "_macro_test_cache"
CACHE_DIR.mkdir(exist_ok=True)

TARGET_ATR = 1.0
N_SHIFTS = 400
CANDIDATE_HORIZONS = [7, 14, 21, 30]   # días


# ============================================================================
# Descargas, todas cacheadas en disco (reproducibilidad + cuotas)
# ============================================================================

def cached(name: str, fetch_fn):
    path = CACHE_DIR / f"{name}.json"
    if path.exists():
        print(f"{name}: cache local")
        return json.loads(path.read_text(encoding="utf-8"))
    data = fetch_fn()
    path.write_text(json.dumps(data), encoding="utf-8")
    print(f"{name}: descargado y cacheado ({len(data)} filas)")
    return data


def fetch_btc_daily() -> list:
    """Binance SPOT diario desde 2017-08 (el par BTCUSDT existe desde ahí)."""
    rows, cursor = [], int(pd.Timestamp("2017-08-17", tz="UTC").timestamp() * 1000)
    while True:
        data = requests.get("https://api.binance.com/api/v3/klines", timeout=20, params={
            "symbol": "BTCUSDT", "interval": "1d", "startTime": cursor, "limit": 1000,
        }).json()
        if not data:
            break
        rows += data
        if len(data) < 1000:
            break
        cursor = data[-1][0] + 1
        time.sleep(0.1)
    return [[r[0], r[1], r[2], r[3], r[4]] for r in rows]


def fetch_fred_full(series_id: str) -> list:
    key = os.environ.get("FRED_API_KEY")
    if not key:
        raise RuntimeError(f"Falta FRED_API_KEY para descargar {series_id}")
    j = requests.get("https://api.stlouisfed.org/fred/series/observations", timeout=30, params={
        "series_id": series_id, "file_type": "json", "api_key": key,
        "observation_start": "2016-01-01",
    }).json()
    return [[o["date"], o["value"]] for o in j["observations"] if o["value"] != "."]


def fetch_etf() -> list:
    key = os.environ.get("SOSOVALUE_API_KEY")
    if not key:
        raise RuntimeError("Falta SOSOVALUE_API_KEY")
    r = requests.post("https://api.sosovalue.xyz/openapi/v2/etf/historicalInflowChart",
                       headers={"x-soso-api-key": key}, json={"type": "us-btc-spot"}, timeout=20)
    r.raise_for_status()
    j = r.json()
    if j.get("code") != 0:
        raise RuntimeError(f"SoSoValue: {j.get('msg')}")
    return [[row["date"], row["totalNetInflow"]] for row in j["data"]]


def fetch_fng() -> list:
    j = requests.get("https://api.alternative.me/fng/", params={"limit": 0}, timeout=30).json()
    return [[int(row["timestamp"]), int(row["value"])] for row in j["data"]]


# ============================================================================
# Construcción del frame diario y las señales
# ============================================================================

def build_frames():
    btc_raw = cached("btc_daily", fetch_btc_daily)
    btc = pd.DataFrame(btc_raw, columns=["ts", "open", "high", "low", "close"])
    btc["date"] = pd.to_datetime(btc["ts"], unit="ms", utc=True).dt.normalize()
    for c in ("open", "high", "low", "close"):
        btc[c] = btc[c].astype(float)
    # la última fila es la vela en formación de hoy: fuera (misma lección de siempre)
    btc = btc.iloc[:-1].reset_index(drop=True)

    cal = pd.DataFrame({"date": btc["date"]})

    def fred_daily(name):
        raw = cached(name.lower(), lambda: fetch_fred_full(name))
        s = pd.DataFrame(raw, columns=["date", "value"])
        s["date"] = pd.to_datetime(s["date"], utc=True)
        s["value"] = s["value"].astype(float)
        return cal.merge(s, on="date", how="left")["value"].ffill()

    walcl = fred_daily("WALCL") / 1_000_000     # millones -> billones
    wtregen = fred_daily("WTREGEN") / 1_000_000
    rrp = fred_daily("RRPONTSYD") / 1_000       # miles de millones -> billones
    net_liq = walcl - wtregen - rrp

    # Dirección semana contra semana sobre la serie diaria ffilled, operable
    # 3 días después (rezago de publicación de WALCL).
    direction = np.sign(net_liq.diff(7))
    netliq_side = direction.shift(3).fillna(0).astype(int).to_numpy()

    etf_raw = cached("etf_flows", fetch_etf)
    etf = pd.DataFrame(etf_raw, columns=["date", "flow"]).sort_values("date")
    etf["date"] = pd.to_datetime(etf["date"], utc=True)
    etf["flow"] = etf["flow"].astype(float)
    pos = (etf["flow"] > 0).rolling(7).sum()
    wk = etf["flow"].rolling(7).sum()
    etf["state"] = np.where((pos >= 5) & (wk > 0), 1, np.where((pos <= 2) & (wk < 0), -1, 0))
    etf_state = cal.merge(etf[["date", "state"]], on="date", how="left")["state"].ffill(limit=4)
    etf_side = etf_state.shift(1).fillna(0).astype(int).to_numpy()
    etf_start_idx = int(cal["date"].searchsorted(etf["date"].min()))

    fng_raw = cached("fng", fetch_fng)
    fng = pd.DataFrame(fng_raw, columns=["ts", "value"])
    fng["date"] = pd.to_datetime(fng["ts"], unit="s", utc=True).dt.normalize()
    fng_daily = cal.merge(fng[["date", "value"]], on="date", how="left")["value"]
    contrarian = np.where(fng_daily < 20, 1, np.where(fng_daily > 85, -1, 0))
    fng_contrarian = pd.Series(contrarian).shift(1).fillna(0).astype(int).to_numpy()
    fng_momentum = -fng_contrarian

    return btc, {
        "liquidez neta (dir.)": netliq_side,
        "ETF sostenido (mom.)": etf_side,
        "F&G contrarian": fng_contrarian,
        "F&G momentum": fng_momentum,
    }, etf_start_idx


def usable_horizons(df, atr, rng, label):
    print(f"\nControl positivo — ventana '{label}' ({len(df)} días):")
    usable = []
    for h in CANDIDATE_HORIZONS:
        ctrl = ST.positive_control(df, atr, horizon=h, n_shifts=N_SHIFTS, rng=rng)
        # rho > 0 es parte del criterio, no un adorno: el p-valor es de una
        # cola (¿cuántos nulos igualan o superan al real?), así que un rho
        # NEGATIVO puede dar p chico si el nulo es aún más negativo — eso no
        # es detectar clustering, es un artefacto de la cola equivocada.
        # Encontrado en la ventana corta de ETF a 30d: rho=-0.13 con
        # p=0.0025. Sin este chequeo, ese horizonte habría contado como
        # "con poder confirmado".
        ok = ctrl["p"] < 0.01 and ctrl["rho"] > 0.1
        print(f"  {h:>3}d: rho={ctrl['rho']:+.3f}, p={ctrl['p']:.4f}  {'OK' if ok else '-- sin poder real, se descarta'}")
        if ok:
            usable.append(h)
    return usable


def main():
    btc, signals, etf_start_idx = build_frames()
    atr = ST.atr_series(btc)
    rng = np.random.default_rng(23)

    print(f"\nBTCUSDT diario: {len(btc)} velas "
          f"({btc['date'].iloc[0]:%Y-%m-%d} -> {btc['date'].iloc[-1]:%Y-%m-%d})")
    print(f"Carrera favorable-vs-adversa, objetivo/stop {TARGET_ATR}×ATR, "
          f"nulo con {N_SHIFTS} desplazamientos circulares")

    full_h = usable_horizons(btc, atr, rng, "completa 2017->hoy")

    # La ventana de ETF es mucho más corta (300 ruedas): su control corre
    # aparte — que el framework tenga poder en 8 años no garantiza que lo
    # tenga en 14 meses (lección de regime_test).
    etf_btc = btc.iloc[etf_start_idx:].reset_index(drop=True)
    etf_atr = ST.atr_series(etf_btc)
    etf_h = usable_horizons(etf_btc, etf_atr, rng, "ETF 2025->hoy")

    plan = []
    for name, side in signals.items():
        if name.startswith("ETF"):
            plan += [(name, etf_btc, etf_atr, side[etf_start_idx:], h) for h in etf_h]
        else:
            plan += [(name, btc, atr, side, h) for h in full_h]

    total_tests = len(plan)
    alpha = 0.05 / total_tests if total_tests else 0.05
    print(f"\n{total_tests} celdas variante×horizonte -> umbral Bonferroni: p < {alpha:.4f}\n")

    print(f"{'señal':<24} {'horiz':>6} {'n':>6} {'acierto':>9} {'nulo':>8} {'±sd':>7} {'p':>7}")
    print("-" * 74)
    winners = []
    for name, df, a, side, h in plan:
        active = int(np.sum(side != 0))
        r = ST.test_signal(df, a, side, target_atr=TARGET_ATR, horizon=h, n_shifts=N_SHIFTS, rng=rng)
        if not np.isfinite(r.get("p", np.nan)):
            print(f"{name:<24} {h:>5}d {r['n']:>6}  muestra insuficiente")
            continue
        print(f"{name:<24} {h:>5}d {r['n']:>6} {r['real']:>8.1%} {r['null']:>7.1%} {r['sd']:>6.1%} {r['p']:>7.3f}")
        if r["p"] < alpha:
            winners.append((name, h, r))

    print()
    if winners:
        print("SUPERA el umbral corregido (siguiente paso obligatorio antes de creerle:")
        print("partir la muestra en dos mitades por tiempo y verificar que se sostiene):")
        for name, h, r in winners:
            print(f"  {name} @ {h}d: {r['real']:.1%} vs nulo {r['null']:.1%} (n={r['n']}, p={r['p']:.4f})")
    else:
        print("Ninguna señal supera el umbral corregido: sin evidencia de edge en las")
        print("señales macro del informe, con los datos disponibles.")


if __name__ == "__main__":
    main()
