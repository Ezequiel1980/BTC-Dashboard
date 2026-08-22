#!/usr/bin/env python3
"""
waves.py - Detección de pivotes (swings) multi-grado.

La capa 1 de todo el análisis de ondas: antes de contar Elliott hay que saber
DÓNDE están los giros, y a qué escala. Todo lo demás (Fibonacci, conteo de
ondas, Wyckoff) se construye sobre esto, así que si esta capa está mal, lo de
arriba no se puede salvar.

Tres decisiones de diseño que valen la pena explicar:

1. UMBRAL ADAPTATIVO POR ATR, no un porcentaje fijo.
   Un zigzag de "3%" significa cosas distintas con ATR de $400 que de $2.000:
   en calma inventa swings de ruido, en pánico se pierde giros reales. El
   umbral es k × ATR, igual que ya hacemos con los buckets del collector.

2. `confirmed_idx`: CUÁNDO SE SUPO, no cuándo pasó.
   Un pivote máximo en la vela 100 no se puede saber en la vela 100 — recién
   se confirma cuando el precio cae k×ATR desde ahí, quizá en la vela 107.
   Este campo es lo único que separa un backtest honesto de uno fraudulento.
   En un gráfico ya cerrado cualquier conteo de Elliott se ve perfecto; el
   truco está en que en tiempo real la última onda siempre es ambigua. Sin
   `confirmed_idx` no hay forma de simular esa ambigüedad, y todo lo que se
   mida después es una ilusión.

3. MULTI-GRADO por diseño.
   Elliott es fractal: las ondas de un grado contienen ondas de grado menor.
   Correr el mismo detector con varios k da esa jerarquía de forma natural,
   sin inventar nada — los pivotes de k grande son un subconjunto aproximado
   de los de k chico.

Uso:
    python3 waves.py                  # BTCUSDT 4h, todos los grados
    python3 waves.py --interval 1d
    python3 waves.py --degree 3.0 --show 20
"""

import argparse
from dataclasses import dataclass, asdict
from typing import List, Optional

import numpy as np
import pandas as pd
import requests

BINANCE_API = "https://fapi.binance.com"

# Grados de swing. Cada uno es un multiplicador de ATR: k chico ve el detalle
# (subondas), k grande ve la estructura mayor. Los nombres son deliberadamente
# neutros y NO son los grados oficiales de Elliott (Primary, Intermediate,
# Minor...): asignar esas etiquetas requiere el conteo ya hecho, no el swing
# crudo. Ponerlas acá sería afirmar algo que todavía no sabemos.
#
# La escalera está calibrada, no elegida a ojo. Barrido sobre 999 velas de 4h
# de BTCUSDT (k -> pivotes, separación mediana en velas):
#     1.0 -> 577, mediana 1     <- ruido: casi cada vela es "pivote"
#     1.5 -> 280, mediana 3
#     2.0 -> 165, mediana 4
#     3.5 ->  51, mediana 16
#     6.0 ->  13, mediana 63
#    10.0 ->   9, mediana 85
# Cada escalón divide los pivotes por ~3-4, que es la proporción que Elliott
# espera entre grados (una onda contiene ~5 subondas del grado menor). k=1.0
# quedó AFUERA a propósito: con separación mediana de 1 vela no detecta
# swings, sólo etiqueta ruido, y arrastraría basura a todo lo que se
# construya encima.
DEGREES = {
    "menor": 2.0,
    "medio": 3.5,
    "mayor": 6.0,
    "primario": 10.0,
}

ATR_PERIOD = 14

# Pivotes mínimos para que un grado pueda contener un ciclo completo: un
# impulso de 5 ondas necesita 6 pivotes (inicio + 5), y la corrección ABC
# otros 3. Por debajo de esto el grado existe pero no alcanza para contar.
MIN_PIVOTS_FOR_CYCLE = 9


@dataclass
class Pivot:
    """Un giro del precio, con la distinción crítica entre cuándo ocurrió y
    cuándo se pudo saber que había ocurrido."""
    idx: int                    # vela donde está el extremo
    price: float
    kind: str                   # 'high' | 'low'
    confirmed_idx: int          # vela en la que el giro quedó confirmado
    time: pd.Timestamp
    confirmed_time: pd.Timestamp
    tentative: bool = False     # True = extremo en curso, todavía sin confirmar
    # True cuando este pivote comparte vela con el anterior. Con OHLC solo no
    # se puede saber si el máximo vino antes o después del mínimo DENTRO de
    # una vela — la secuencia ahí es genuinamente desconocida, no un bug.
    # Importa porque una onda entre dos pivotes de la misma vela tiene
    # duración cero, y eso no es una onda. Se resuelve bajando de timeframe
    # en esa vela puntual (ver resolve_intrabar_order).
    order_ambiguous: bool = False

    @property
    def lag(self) -> int:
        """Velas entre que el pivote ocurrió y que se supo. El costo real de
        operar esto: nunca entrás en el extremo, entrás `lag` velas después."""
        return self.confirmed_idx - self.idx


def atr_series(df: pd.DataFrame, period: int = ATR_PERIOD) -> pd.Series:
    """
    ATR como serie (no un escalar como collector.compute_atr): acá hace falta
    el valor vela por vela porque el umbral se recalcula en cada barra.

    True Range incluye los gaps entre velas, no sólo el rango intra-vela.
    """
    prev_close = df["close"].shift(1)
    tr = pd.concat([
        df["high"] - df["low"],
        (df["high"] - prev_close).abs(),
        (df["low"] - prev_close).abs(),
    ], axis=1).max(axis=1)
    return tr.rolling(period).mean()


def find_pivots(
    df: pd.DataFrame,
    k_atr: float = 2.0,
    atr_period: int = ATR_PERIOD,
    include_tentative: bool = True,
) -> List[Pivot]:
    """
    Zigzag con umbral adaptativo: un extremo se vuelve pivote confirmado
    cuando el precio retrocede k × ATR desde él.

    El pivote se registra en la vela del EXTREMO (idx), pero se marca con la
    vela en que se confirmó (confirmed_idx). Cualquier consumidor que simule
    decisiones en tiempo real tiene que filtrar por confirmed_idx <= ahora,
    nunca por idx.

    El último extremo queda como `tentative`: es el que en vivo todavía puede
    seguir extendiéndose o resultar no ser un giro. Se devuelve marcado
    porque ignorarlo esconde justamente la ambigüedad que hace difícil contar
    ondas en tiempo real — pero nunca hay que tratarlo como un hecho.
    """
    atr = atr_series(df, atr_period).to_numpy()
    highs = df["high"].to_numpy()
    lows = df["low"].to_numpy()
    times = df["timestamp"].tolist()
    n = len(df)

    start = atr_period
    if n <= start + 1:
        return []

    pivots: List[Pivot] = []

    def emit(idx: int, price: float, kind: str, confirmed_idx: int):
        pivots.append(Pivot(
            idx=idx, price=float(price), kind=kind,
            confirmed_idx=confirmed_idx,
            time=times[idx], confirmed_time=times[confirmed_idx],
        ))

    direction: Optional[str] = None      # 'up' = buscando un máximo
    hi, hi_idx = highs[start], start
    lo, lo_idx = lows[start], start

    for i in range(start + 1, n):
        th = atr[i] * k_atr
        if not np.isfinite(th) or th <= 0:
            continue

        if direction is None:
            # Todavía no sabemos hacia dónde va: seguimos ambos extremos y
            # gana el primero que dispare el umbral.
            if highs[i] > hi:
                hi, hi_idx = highs[i], i
            if lows[i] < lo:
                lo, lo_idx = lows[i], i

            if hi - lows[i] >= th:
                emit(hi_idx, hi, "high", i)
                direction = "down"
                lo, lo_idx = lows[i], i
            elif highs[i] - lo >= th:
                emit(lo_idx, lo, "low", i)
                direction = "up"
                hi, hi_idx = highs[i], i

        elif direction == "up":          # buscando el máximo de este tramo
            if highs[i] > hi:
                hi, hi_idx = highs[i], i
            if hi - lows[i] >= th:
                emit(hi_idx, hi, "high", i)
                direction = "down"
                lo, lo_idx = lows[i], i

        else:                            # 'down': buscando el mínimo
            if lows[i] < lo:
                lo, lo_idx = lows[i], i
            if highs[i] - lo >= th:
                emit(lo_idx, lo, "low", i)
                direction = "up"
                hi, hi_idx = highs[i], i

    # Marca los pivotes que comparten vela con el anterior: ahí el orden
    # intra-vela es desconocido y la "onda" entre ambos dura cero.
    for prev, cur in zip(pivots, pivots[1:]):
        if cur.idx == prev.idx:
            cur.order_ambiguous = True

    if include_tentative and direction is not None:
        # El tramo en curso: su extremo todavía puede moverse.
        if direction == "up":
            pivots.append(Pivot(
                idx=hi_idx, price=float(hi), kind="high", confirmed_idx=n - 1,
                time=times[hi_idx], confirmed_time=times[n - 1], tentative=True,
            ))
        else:
            pivots.append(Pivot(
                idx=lo_idx, price=float(lo), kind="low", confirmed_idx=n - 1,
                time=times[lo_idx], confirmed_time=times[n - 1], tentative=True,
            ))

    return pivots


def pivots_known_at(pivots: List[Pivot], i: int, allow_tentative: bool = False) -> List[Pivot]:
    """
    Los pivotes que un observador PARADO en la vela i podía conocer.

    Esta función es la defensa contra el look-ahead bias, y tiene que usarse
    en cualquier backtest de conteo de ondas. Sin ella se estaría contando
    ondas con pivotes que en ese momento todavía no existían — que es
    exactamente por qué Elliott "funciona perfecto" en todo gráfico histórico.
    """
    out = [p for p in pivots if p.confirmed_idx <= i and not p.tentative]
    if allow_tentative:
        out += [p for p in pivots if p.tentative and p.idx <= i]
    return out


def alternating(pivots: List[Pivot]) -> bool:
    """Un zigzag sano alterna high/low. Si esto falla hay un bug en el
    detector, no una peculiaridad del mercado."""
    return all(a.kind != b.kind for a, b in zip(pivots, pivots[1:]))


def fetch_klines(symbol: str = "BTCUSDT", interval: str = "4h", limit: int = 1000) -> pd.DataFrame:
    url = f"{BINANCE_API}/fapi/v1/klines"
    data = requests.get(url, params={"symbol": symbol, "interval": interval, "limit": limit}, timeout=15).json()
    df = pd.DataFrame(data, columns=[
        "timestamp", "open", "high", "low", "close", "volume",
        "close_time", "quote_volume", "trades", "tb", "tbq", "ignore",
    ])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df["close_time"] = pd.to_datetime(df["close_time"], unit="ms", utc=True)
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = df[c].astype(float)
    # La última vela siempre está en formación (misma lección que collector.py)
    df = df[df["close_time"] <= pd.Timestamp.now(tz="UTC")].reset_index(drop=True)
    return df


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--interval", default="4h")
    ap.add_argument("--limit", type=int, default=1000)
    ap.add_argument("--degree", type=float, default=None, help="un k específico en vez de todos los grados")
    ap.add_argument("--show", type=int, default=12, help="cuántos pivotes listar del grado elegido")
    args = ap.parse_args()

    df = fetch_klines(args.symbol, args.interval, args.limit)
    print(f"{args.symbol} {args.interval}: {len(df)} velas cerradas "
          f"({df['timestamp'].iloc[0]:%Y-%m-%d} -> {df['timestamp'].iloc[-1]:%Y-%m-%d})\n")

    degrees = {"custom": args.degree} if args.degree else DEGREES

    print(f"{'grado':<10} {'k×ATR':>6} {'pivotes':>8} {'lag medio':>10} {'ambiguos':>9}  estado")
    print("-" * 68)
    results = {}
    for name, k in degrees.items():
        pv = find_pivots(df, k_atr=k)
        confirmed = [p for p in pv if not p.tentative]
        results[name] = pv
        lags = [p.lag for p in confirmed]
        ambiguous = sum(1 for p in confirmed if p.order_ambiguous)

        if not alternating(confirmed):
            estado = "¡BUG! no alterna high/low"
        elif len(confirmed) < MIN_PIVOTS_FOR_CYCLE:
            estado = f"pocos para contar (<{MIN_PIVOTS_FOR_CYCLE})"
        else:
            estado = "ok"

        print(f"{name:<10} {k:>6.1f} {len(confirmed):>8} "
              f"{np.mean(lags) if lags else 0:>10.1f} {ambiguous:>9}  {estado}")

    # Detalle del grado intermedio, que es el más legible para inspeccionar
    focus = "custom" if args.degree else "medio"
    pv = results[focus]
    print(f"\nÚltimos {args.show} pivotes del grado '{focus}':")
    print(f"{'fecha':<17} {'tipo':<5} {'precio':>10} {'confirmado':<17} {'lag':>4}")
    print("-" * 60)
    for p in pv[-args.show:]:
        if p.tentative:
            tag = "  <- TENTATIVO (todavía puede moverse)"
        elif p.order_ambiguous:
            tag = "  <- misma vela que el anterior: orden desconocido"
        else:
            tag = ""
        print(f"{p.time:%Y-%m-%d %H:%M}  {p.kind:<5} {p.price:>10,.0f} "
              f"{p.confirmed_time:%Y-%m-%d %H:%M}  {p.lag:>4}{tag}")

    confirmed = [p for p in pv if not p.tentative]
    if confirmed:
        lags = [p.lag for p in confirmed]
        print(f"\nEl lag es el costo real de operar esto: el pivote se conoce "
              f"{np.mean(lags):.1f} velas tarde en promedio")
        print(f"(máximo {max(lags)}). Cualquier backtest que entre en el extremo "
              f"exacto está haciendo trampa.")

        amb = [p for p in confirmed if p.order_ambiguous]
        if amb:
            print(f"\n{len(amb)} pivote(s) comparten vela con el anterior. Ahí el orden "
                  f"intra-vela es desconocido con OHLC solo,")
            print("y la onda entre ambos duraría cero. Se resuelve bajando de "
                  "timeframe en esas velas puntuales.")


if __name__ == "__main__":
    main()
