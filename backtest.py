#!/usr/bin/env python3
"""
backtest.py - Event study sobre el histórico real: ¿los barridos de pools
mayores anticipan reversiones, o es sólo una linda historia?

Reconstruye los pools de los últimos 30 días (el máximo que da Binance) con
la MISMA lógica de cohortes que collector.py, detecta cuándo el precio barrió
un nivel mayor (P80+ de volumen) y confirmó el giro (cierre de vuelta), y mide
qué pasó después: retorno medio por horizonte, tasa de acierto, por
apalancamiento y lado.

NO es un simulador de trades con stops/targets reales — eso es un paso
posterior (paper-trader). Esto es la pregunta más simple y más honesta:
¿el precio tiende a girar después de barrer un pool grande, sí o no?

Limitación de fondo, y hay que decirla en voz alta: Binance sólo da 30 días
de histórico de Open Interest. Con velas de 4h eso son ~180 velas, y de esas
sólo una fracción son barridos de niveles "mayores". La muestra es chica.
Este script no reemplaza acumular datos reales con el tiempo — es la primera
mirada, no la palabra final.

Uso:
    python3 backtest.py
    python3 backtest.py --confirm-within 3 --reversal-target 0.005
    python3 backtest.py --major-percentile 80 --csv resultados.csv
"""

import argparse
import os
import sys
from pathlib import Path

# Aísla el backtest del estado del collector en producción: importar
# collector.py corre su setup de logging/directorios, y sin esto usaría
# ~/liq-collector — pisando (o leyendo) el estado real. Tiene que fijarse
# ANTES del import.
os.environ.setdefault("LIQ_DATA_DIR", str(Path(__file__).parent / "backtest_data"))

import numpy as np
import pandas as pd

import collector as C  # reutiliza fetch_*, calculate_liquidation_price, compute_atr, etc.

# Velas mínimas antes de que un percentil calculado con datos crecientes
# signifique algo. Por debajo de esto no se generan cohortes ni eventos.
OI_WARMUP_CANDLES = 30


# ============================================================================
# MODOS DE REPARTO LONG/SHORT
# ============================================================================
#
# De acá sale el sesgo del mapa entero. Cada cohorte reparte su ΔOI entre
# longs y shorts según este número, y de ese reparto salen los pools, la
# "presión" y la dirección de los setups.
#
# La sospecha a verificar: con un reparto de 59-61% largo, TODA vela deja más
# volumen de longs que de shorts; los pools de longs quedan sistemáticamente
# más pesados; están abajo del precio por construcción (un long se liquida
# cayendo); y entonces la presión apunta siempre hacia abajo. Si eso es así,
# el setup A sale short casi siempre, no porque el mercado lo pida sino
# porque el modelo lo impone.
#
#   top      topLongShortPositionRatio — posiciones de las cuentas TOP.
#            Es lo que usa el collector hoy.
#   global   globalLongShortAccountRatio — todas las cuentas, por cantidad
#            de cuentas y no por tamaño de posición.
#   neutral  50/50 fijo. No supone ningún sesgo: cada vela deja el mismo
#            volumen de cada lado y la asimetría sale sólo del precio.

MODOS_LONG_SHARE = ("top", "global", "neutral")


def fetch_long_share_mode(modo: str, limit: int = 500):
    """Serie de long_share por vela según el modo. `neutral` no pide nada."""
    if modo == "neutral":
        return None

    endpoint = {
        "top": "topLongShortPositionRatio",
        "global": "globalLongShortAccountRatio",
    }[modo]

    data = C.fetch_with_retry(
        f"{C.BINANCE_API}/futures/data/{endpoint}",
        {"symbol": C.SYMBOL, "period": C.PERIOD, "limit": limit},
    )
    if not data:
        return None

    df = pd.DataFrame(data)
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df["long_share"] = df["longAccount"].astype(float)
    return df[["timestamp", "long_share"]].sort_values("timestamp")


def fetch_historical_long_share(limit: int = C.OI_RATIO_HISTORY_LIMIT):
    """
    Serie histórica del ratio long/short real (no un único valor "actual"
    como usa el collector en vivo). Alineada por vela, así cada cohorte usa
    el sentimiento real de SU momento, no el de hoy.
    """
    url = f"{C.BINANCE_API}/futures/data/topLongShortPositionRatio"
    data = C.fetch_with_retry(url, {"symbol": C.SYMBOL, "period": C.PERIOD, "limit": limit})
    if not data:
        return None

    df = pd.DataFrame(data)
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df["long_share"] = df["longAccount"].astype(float)
    return df[["timestamp", "long_share"]].sort_values("timestamp")


def build_backtest_cohorts(oi_df, klines_df, ls_df):
    """
    Mismos pasos que collector.build_new_cohorts (merge, ΔOI, percentil de
    significancia, entry price = hlc3), pero con el long_share REAL de cada
    vela en vez de un escalar único — y guardando el ÍNDICE de vela de
    apertura, que acá reemplaza al timestamp como referencia temporal para
    caminar hacia adelante en el array de precios.
    """
    df = pd.merge(oi_df, klines_df, on="timestamp", how="inner")
    df = pd.merge(df, ls_df, on="timestamp", how="left") if ls_df is not None else df.assign(long_share=np.nan)
    # Sin serie (modo neutral, o el endpoint caído) queda 50/50: el reparto
    # deja de inyectar dirección y la asimetría sale sólo del precio.
    df["long_share"] = df["long_share"].ffill().bfill().fillna(0.5)
    df = df.sort_values("timestamp").reset_index(drop=True)

    # La última vela que da /klines sin startTime/endTime es casi siempre la
    # que todavía está en formación (verificado: su close_time cae en el
    # futuro respecto de "ahora"). Incluirla contaminaba dos cosas: eventos
    # que barrían cerca del final medían "retorno hacia adelante" contra una
    # vela con apenas minutos de rango real (retornos ~0, no porque el
    # mercado no se moviera sino porque la vela no tuvo tiempo de moverse), y
    # podía generar cohortes desde ΔOI todavía no definitivo. Se descarta.
    if len(df) > 1:
        df = df.iloc[:-1].reset_index(drop=True)

    df["oi_delta"] = df["open_interest"].diff()
    if (df["oi_delta"] > 0).sum() == 0:
        return [], df

    # Umbral de significancia CAUSAL: percentil sobre las velas vistas hasta
    # ese momento, no sobre la ventana entera. Con un percentil global, la
    # decisión de "esta apertura fue significativa" usaba información de
    # velas posteriores al evento — look-ahead que infla cualquier resultado.
    # min_periods evita juzgar con una muestra ridícula al principio.
    positive = df["oi_delta"].where(df["oi_delta"] > 0)
    df["oi_threshold"] = positive.expanding(min_periods=OI_WARMUP_CANDLES).quantile(
        C.OI_PERCENTILE / 100
    )

    significant_idx = df.index[
        (df["oi_delta"] > 0) & df["oi_threshold"].notna() & (df["oi_delta"] >= df["oi_threshold"])
    ]

    cohorts = []
    for idx in significant_idx:
        row = df.loc[idx]
        entry_price = float(row["hlc3"])
        new_oi = float(row["oi_delta"])
        long_share = float(row["long_share"])

        for leverage, weight in C.LEVERAGE_WEIGHTS.items():
            for is_long, side_share in ((True, long_share), (False, 1 - long_share)):
                volume = new_oi * weight * side_share
                if volume <= 0:
                    continue
                cohorts.append({
                    "opened_idx": int(idx),
                    "opened_at": row["timestamp"],
                    "entry_price": entry_price,
                    "leverage": leverage,
                    "side": "long" if is_long else "short",
                    "liq_price": C.calculate_liquidation_price(entry_price, leverage, is_long),
                    "volume": volume,
                })

    return cohorts, df


def find_sweep_events(cohorts, df, major_percentile: float):
    """
    De todas las cohortes, sólo interesan las "mayores" (P{major_percentile}+
    de volumen — mismo criterio que la estrategia). Para cada una, camina
    hacia adelante hasta encontrar la vela donde el precio cruzó su nivel de
    liquidación (idéntico al loop de collector.build_heatmap).

    Nota honesta: la clasificación de "mayor" acá usa el volumen CRUDO de la
    cohorte, sin el decay que aplica el collector en vivo. Es una
    simplificación deliberada — para un event study sobre eventos ya
    ocurridos, decay no aporta (decay existe para "olvidar" cohortes viejas
    en el mapa EN VIVO, no para juzgar si un barrido histórico fue relevante).

    El umbral de "mayor", en cambio, sí es CAUSAL: para cada cohorte se
    calcula el percentil sobre las cohortes abiertas hasta ese momento. Con
    un percentil global, la etiqueta "este nivel era mayor" dependía de
    volúmenes que todavía no existían cuando el precio lo barrió.
    """
    if not cohorts:
        return []

    lows = df["low"].to_numpy()
    highs = df["high"].to_numpy()
    n = len(df)

    ordered = sorted(cohorts, key=lambda c: c["opened_idx"])

    events = []
    seen_volumes: list = []
    for c in ordered:
        # El umbral se evalúa ANTES de sumar esta cohorte: el percentil
        # describe la población previa, no una que ya se incluye a sí misma.
        if len(seen_volumes) < OI_WARMUP_CANDLES:
            seen_volumes.append(c["volume"])
            continue
        major_threshold = float(np.quantile(seen_volumes, major_percentile / 100))
        seen_volumes.append(c["volume"])

        if c["volume"] < major_threshold:
            continue

        i = c["opened_idx"]
        is_long = c["side"] == "long"
        liq = c["liq_price"]

        run_low, run_high = np.inf, -np.inf
        cross_idx = None
        for j in range(i, n):
            run_low = min(run_low, lows[j])
            run_high = max(run_high, highs[j])
            if (is_long and run_low <= liq) or (not is_long and run_high >= liq):
                cross_idx = j
                break

        if cross_idx is None:
            continue  # nunca se cruzó dentro de la ventana disponible

        events.append({**c, "cross_idx": cross_idx, "major_threshold": major_threshold})

    return events


HORIZONS = (1, 2, 3, 6, 12)


def race_from(closes, highs, lows, start: int, horizon: int, is_long: bool,
              target: float) -> bool:
    """
    ¿La excursión favorable de `target` llegó antes que la adversa, dentro de
    `horizon` velas desde `start`? Misma definición que
    collector.reversal_race — tienen que coincidir o el backtest y el
    scorecard en vivo estarían midiendo cosas distintas y comparándolas igual.

    Empate en la misma vela = fallo (no se puede saber el orden con velas de
    4h, y el pesimismo es el único sesgo que no infla el resultado).
    """
    ref = closes[start]
    up_t = ref * (1 + target)
    dn_t = ref * (1 - target)
    end = min(start + horizon, len(closes) - 1)

    for k in range(start + 1, end + 1):
        up_hit = highs[k] >= up_t
        dn_hit = lows[k] <= dn_t
        fav = up_hit if is_long else dn_hit
        adv = dn_hit if is_long else up_hit
        if adv:
            return False
        if fav:
            return True
    return False


def unconditional_base_rate(df, horizon: int, target: float) -> dict:
    """
    Tasa base: si NO hubiera ninguna señal, ¿con qué frecuencia gana la
    carrera cada lado? Es el número contra el que hay que comparar el hit
    rate de los eventos — sin esto no se sabe si 57% es bueno, malo o
    exactamente lo que da tirar una moneda.
    """
    closes = df["close"].to_numpy()
    highs = df["high"].to_numpy()
    lows = df["low"].to_numpy()
    out = {}
    for label, is_long in (("long", True), ("short", False)):
        wins = tot = 0
        for i in range(len(closes) - horizon - 1):
            wins += race_from(closes, highs, lows, i, horizon, is_long, target)
            tot += 1
        out[label] = wins / tot if tot else None
    return out


def evaluate_events(events, df, confirm_within: int, reversal_target: float):
    """
    Para cada barrido:
      - ¿confirmó? (cierre de vuelta del lado original dentro de N velas)
      - retorno hacia la reversión en cada horizonte (+1..+12 velas)
      - ¿ganó la carrera favorable-vs-adversa en 6 velas? Esta es la
        definición exacta del scorecard en vivo (collector.reversal_race).

    Por qué una carrera y no "¿tocó +0.5% alguna vez?": ese criterio, medido
    sobre ventanas al azar, da ~76% de acierto sin ninguna señal de por
    medio. Medía la volatilidad de BTC, no el valor predictivo del mapa.

    El retorno se mide desde el CIERRE DE LA VELA DE CONFIRMACIÓN, no desde
    la vela que cruzó el nivel — son la misma vela cuando el precio barre y
    cierra de vuelta de una (mecha larga, confirmed_within=0), y en ese caso
    anclar en la vela de cruce subestima todo: gran parte del movimiento ya
    pasó DENTRO de esa vela, antes del punto en que la estrategia dice que
    hay que entrar. La vela de confirmación es, literalmente, la entrada del
    setup B — es el ancla económicamente correcta, no un detalle cosmético.

    Sin confirmación no hay entrada, así que no hay "retorno": se registra
    como evento fallido, no se inventa un número.
    """
    closes = df["close"].to_numpy()
    highs = df["high"].to_numpy()
    lows = df["low"].to_numpy()
    n = len(df)

    rows = []
    for e in events:
        j = e["cross_idx"]
        liq = e["liq_price"]
        is_long = e["side"] == "long"

        confirmed_at = None
        for k in range(j, min(j + confirm_within + 1, n)):
            if (is_long and closes[k] > liq) or (not is_long and closes[k] < liq):
                confirmed_at = k
                break

        row = {
            "opened_at": e["opened_at"],
            "cross_at": df.iloc[j]["timestamp"],
            "leverage": e["leverage"],
            "side": e["side"],
            "volume_btc": round(e["volume"], 3),
            "confirmed": confirmed_at is not None,
            "confirmed_within_candles": (confirmed_at - j) if confirmed_at is not None else None,
        }

        if confirmed_at is None:
            for h in HORIZONS:
                row[f"ret_{h}c"] = None
            row["race_won_6c"] = False
            rows.append(row)
            continue

        entry_close = closes[confirmed_at]
        row["race_won_6c"] = race_from(
            closes, highs, lows, confirmed_at, 6, is_long, reversal_target
        )
        for h in HORIZONS:
            end = confirmed_at + h
            if end >= n:
                row[f"ret_{h}c"] = None
                continue
            if is_long:
                fwd_extreme = highs[confirmed_at + 1:end + 1].max()
                row[f"ret_{h}c"] = (fwd_extreme - entry_close) / entry_close
            else:
                fwd_extreme = lows[confirmed_at + 1:end + 1].min()
                row[f"ret_{h}c"] = (entry_close - fwd_extreme) / entry_close

        rows.append(row)

    return pd.DataFrame(rows)


def summarize(results: pd.DataFrame, reversal_target: float, base_rate: dict):
    """
    El benchmark es la TASA BASE medida sobre el mismo histórico, no el
    breakeven de un múltiplo de R inventado.

    La versión anterior comparaba el hit rate contra "breakeven a 2R = 33%" y
    concluía "por ENCIMA del breakeven". Estaba mal por dos motivos: el
    breakeven de 2R supone un trade con stop, y la métrica medida no tenía
    stop (era la excursión favorable máxima). Con la carrera favorable-vs-
    adversa la comparación correcta es contra lo que da el mismo mercado sin
    ninguna señal — que es lo que se imprime acá.
    """
    reversal_col = "race_won_6c"

    if results.empty:
        print("Sin eventos de barrido mayor en la ventana disponible.")
        print("Con sólo 30 días de historial esto puede pasar sin más — no es un error.")
        return

    n = len(results)
    distinct_moments = results["cross_at"].nunique()

    # Tasa base ponderada por la mezcla de lados que tienen los eventos: si
    # todos los barridos son de shorts, comparar contra el promedio de ambos
    # lados sería comparar contra otra cosa.
    side_mix = results["side"].value_counts(normalize=True)
    benchmark = sum(
        share * base_rate[side] for side, share in side_mix.items() if base_rate.get(side)
    )

    print(f"Eventos de barrido (nivel P80+ cruzado): {n}")
    if distinct_moments < n:
        print(
            f"  !! de esos, sólo {distinct_moments} son momentos de mercado DISTINTOS "
            f"({n - distinct_moments} son la misma vela cruzando niveles de "
            f"apalancamientos distintos al mismo tiempo — no son observaciones "
            f"independientes, cuentan el mismo movimiento varias veces)."
        )
    print(
        f"Confirmados (cierre de vuelta): {int(results['confirmed'].sum())} "
        f"({results['confirmed'].mean():.0%})"
    )
    hit_rate = results[reversal_col].mean()
    print(
        f"Reversión de {reversal_target:.1%} ANTES que el movimiento en contra, "
        f"en 6 velas: {int(results[reversal_col].sum())} ({hit_rate:.0%})"
    )
    print(
        f"Tasa base del mismo histórico, sin señal: {benchmark:.0%} "
        f"(long {base_rate['long']:.0%} / short {base_rate['short']:.0%})"
    )
    edge = hit_rate - benchmark
    print(
        f"Edge sobre la tasa base: {edge:+.0%} -> "
        f"{'HAY diferencia a favor' if edge > 0 else 'NO hay edge (igual o peor que el azar)'}"
    )
    print()

    if n < 20:
        print(
            f"** n={n} es una muestra chica. Esto es una PRIMERA MIRADA, no "
            f"evidencia estadística. No arriesgar capital con esto solo. **"
        )
        print()

    print("Por apalancamiento y lado:")
    grp = results.groupby(["leverage", "side"]).agg(
        n=("volume_btc", "size"),
        hit_rate=(reversal_col, "mean"),
        ret_6c_medio=("ret_6c", "mean"),
    )
    grp["hit_rate"] = (grp["hit_rate"] * 100).round(0).astype(int).astype(str) + "%"
    grp["ret_6c_medio"] = (grp["ret_6c_medio"] * 100).round(2).astype(str) + "%"
    print(grp.to_string())
    print()

    # Esto es excursión máxima favorable, NO el retorno de un trade: no
    # descuenta que el stop pudo tocarse antes. Sirve para dimensionar cuánto
    # se mueve el precio, no para estimar rentabilidad.
    print("Excursión máxima favorable, por horizonte (contexto, no rentabilidad):")
    for h in HORIZONS:
        vals = results[f"ret_{h}c"].dropna()
        if vals.empty:
            print(f"  +{h:>2} velas: sin datos (fuera de ventana)")
            continue
        print(
            f"  +{h:>2} velas: media {vals.mean():+.2%}  "
            f"mediana {vals.median():+.2%}  n={len(vals)}"
        )


def comparar_modos(args) -> None:
    """
    Corre los tres modos sobre el MISMO histórico y los pone en una tabla.

    Mismo histórico a propósito: si cada modo bajara sus propios datos, las
    diferencias podrían venir de haber descargado en momentos distintos y no
    del reparto, que es lo único que se quiere comparar.
    """
    print("Descargando histórico (una sola vez para los tres modos)...", file=sys.stderr)
    oi_df = C.fetch_open_interest_history()
    klines_df = C.fetch_klines()
    if oi_df is None or klines_df is None:
        print("No se pudo descargar el histórico.", file=sys.stderr)
        sys.exit(1)

    filas = []
    for modo in MODOS_LONG_SHARE:
        ls_df = fetch_long_share_mode(modo)
        cohorts, df = build_backtest_cohorts(oi_df, klines_df, ls_df)
        events = find_sweep_events(cohorts, df, args.major_percentile)
        res = evaluate_events(events, df, args.confirm_within, args.reversal_target)
        base = unconditional_base_rate(df, horizon=6, target=args.reversal_target)

        share_medio = float(df["long_share"].mean()) if len(df) else float("nan")

        if res.empty:
            filas.append({"modo": modo, "share_medio": share_medio, "n": 0})
            continue

        # Sólo cuentan los eventos CONFIRMADOS: sin confirmación no hubo
        # entrada posible, así que no hay nada que acertar o errar.
        conf = res[res["confirmed"]] if "confirmed" in res else res
        n = len(conf)
        aciertos = int(conf["race_won_6c"].sum()) if n and "race_won_6c" in conf else 0
        por_lado = conf["side"].value_counts().to_dict() if n else {}

        # La tasa base viene por lado; se pondera por la mezcla de lados del
        # modo, que es la comparación justa: cada modo se mide contra el azar
        # de los lados que él mismo eligió.
        base_pond = None
        if n and isinstance(base, dict):
            base_pond = sum(
                base.get(lado, 0) * (cant / n) for lado, cant in por_lado.items()
            )

        filas.append({
            "modo": modo,
            "share_medio": share_medio,
            "cohortes": len(cohorts),
            "n": n,
            "acierto": aciertos / n if n else None,
            "tasa_base": base_pond,
            "ventaja": (aciertos / n - base_pond) if n and base_pond else None,
            "long": por_lado.get("long", 0),
            "short": por_lado.get("short", 0),
        })

    print()
    print("=" * 78)
    print("COMPARACIÓN DE MODOS DE REPARTO LONG/SHORT")
    print("=" * 78)
    print(f"{'modo':9} {'share medio':>12} {'cohortes':>9} {'eventos':>8} "
          f"{'acierto':>8} {'base':>7} {'ventaja':>8}  reparto")
    for f in filas:
        if not f.get("n"):
            print(f"{f['modo']:9} {f['share_medio']:>11.1%}  sin eventos")
            continue
        ventaja = f["ventaja"]
        signo = "+" if ventaja and ventaja > 0 else ""
        print(f"{f['modo']:9} {f['share_medio']:>11.1%} {f['cohortes']:>9} {f['n']:>8} "
              f"{f['acierto']:>7.1%} {f['tasa_base']:>6.1%} {signo}{ventaja:>7.1%}"
              f"  {f['long']}L / {f['short']}S")

    print()
    print("Cómo leerlo: 'ventaja' es acierto menos tasa base. Si es negativa, el")
    print("barrido anticipa la reversión PEOR que el azar. 'reparto' es cuántos")
    print("eventos salieron de cada lado — si un modo da 90% de un solo lado, el")
    print("sesgo lo está poniendo el modelo, no el mercado.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--confirm-within", type=int, default=3, help="velas para confirmar el cierre de vuelta (default 3)")
    ap.add_argument("--reversal-target", type=float, default=0.005, help="umbral de reversión, fracción (default 0.005 = 0.5%%)")
    ap.add_argument("--major-percentile", type=float, default=80, help="percentil de volumen para 'nivel mayor' (default 80)")
    ap.add_argument("--csv", type=str, default=None, help="ruta para guardar los eventos en CSV")
    ap.add_argument("--long-share-mode", choices=MODOS_LONG_SHARE, default="top",
                    help="de dónde sale el reparto long/short (default: top, el que usa el collector)")
    ap.add_argument("--comparar-modos", action="store_true",
                    help="corre los tres modos sobre el MISMO histórico y compara")
    args = ap.parse_args()

    if args.comparar_modos:
        comparar_modos(args)
        return

    print("Descargando histórico (OI, klines, ratio long/short)...", file=sys.stderr)
    oi_df = C.fetch_open_interest_history()
    klines_df = C.fetch_klines()
    ls_df = fetch_long_share_mode(args.long_share_mode)

    if oi_df is None or klines_df is None:
        print("No se pudo descargar el histórico necesario.", file=sys.stderr)
        sys.exit(1)
    if ls_df is None:
        print("Aviso: sin histórico de long/short real, usando 50/50 neutral.", file=sys.stderr)

    cohorts, df = build_backtest_cohorts(oi_df, klines_df, ls_df)
    print(f"Cohortes reconstruidas: {len(cohorts)} (sobre {len(df)} velas de 4h)", file=sys.stderr)

    events = find_sweep_events(cohorts, df, args.major_percentile)
    print(f"Niveles mayores (P{args.major_percentile:.0f}+) que fueron barridos: {len(events)}\n", file=sys.stderr)

    results = evaluate_events(events, df, args.confirm_within, args.reversal_target)
    base_rate = unconditional_base_rate(df, horizon=6, target=args.reversal_target)
    summarize(results, args.reversal_target, base_rate)

    if args.csv and not results.empty:
        results.to_csv(args.csv, index=False)
        print(f"\nEventos guardados en {args.csv}", file=sys.stderr)


if __name__ == "__main__":
    main()
