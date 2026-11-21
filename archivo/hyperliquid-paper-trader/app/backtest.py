"""
Replay de la historia ya guardada, para poder preguntar "¿y si...?" sin
esperar meses.

=== DE DÓNDE SALEN LOS DATOS ===

Sólo de endpoints HTTP que hyperliquid-monitor YA expone
(`/api/snapshots` y `/api/series/{coin}`, que trae `ts`, `mark_px`,
`day_ntl_vlm`, `divergence_score`, `n_samples`, `funding_hourly`). No se monta
su volumen ni se abre su SQLite: el aislamiento entre los dos servicios se
mantiene igual que en el resto del proyecto.

=== MISMAS REGLAS QUE EN VIVO ===

La dirección de entrada sale de `strategy.entry_direction` y el retorno de
`strategy.pnl_pct` — los mismos que usa el motor real. Si el backtest tuviera
su propia copia de las reglas, mediría una estrategia que nadie está
corriendo, que es la forma más común de que un backtest mienta.

=== POR QUÉ ESTO NO ELIGE PARÁMETROS ===

Un barrido devuelve un ranking, y la tentación es tomar el de arriba. No se
hace, por dos razones:

1. **Testeo múltiple.** Probando 30 combinaciones al nivel del 5%, se esperan
   ~1.5 "significativas" aunque no haya absolutamente nada. Por eso la
   respuesta incluye el umbral corregido por Bonferroni y cuántos falsos
   positivos se esperarían por azar: sin ese contexto, el mejor p-valor de una
   grilla no significa lo que parece.
2. **Muestra.** Con pocos días de historia, el máximo de un barrido es casi
   siempre ruido. Adoptarlo sería ajustar a ruido — el error que este proyecto
   viene evitando en todos lados.

El barrido es un **reporte para leer**, no un optimizador. Que no dé nada
significativo es un resultado válido, no una falla.
"""

from __future__ import annotations

import logging
import statistics
from datetime import timedelta

import httpx

from .client import HlmClient
from .config import settings
from .market_relative import MIN_UNIVERSE_FOR_MEDIAN
from .pricing import nearest_price, parse_ts
from .significance import permutation_test
from .strategy import EXIT_HORIZON_H, MIN_SAMPLES, entry_direction, pnl_pct

logger = logging.getLogger(__name__)

TOLERANCE_MIN = 10
SERIES_HOURS = 24 * 90


async def load_history(hours: int = SERIES_HOURS) -> dict[str, list[dict]]:
    """Series de todo el universo vivo, una sola vez."""
    hlm = HlmClient(settings.hlm_base_url, timeout=settings.http_timeout_s)
    async with httpx.AsyncClient() as client:
        assets = await hlm.all_snapshots(client)
        coins = sorted({a["coin"] for a in assets if a.get("coin")})
        return await hlm.bulk_series(client, coins, hours)


def precompute(series: dict[str, list[dict]], horizon_h: int) -> dict[str, list[dict]]:
    """
    Para cada timestamp, todos los activos con su score, volumen y el retorno
    crudo del precio a +horizon_h.

    Se calcula UNA vez y después cada combinación de parámetros filtra sobre
    esto, en vez de recorrer las series de nuevo por combinación.
    """
    by_ts: dict[str, list[dict]] = {}
    for coin, points in series.items():
        for p in points:
            score, px = p.get("divergence_score"), p.get("mark_px")
            if score is None or not px:
                continue
            t0 = parse_ts(p["ts"])
            fut = nearest_price(points, t0 + timedelta(hours=horizon_h), TOLERANCE_MIN)
            if fut is None:
                continue  # horizonte sin resolver todavía, o hueco del colector
            by_ts.setdefault(p["ts"], []).append({
                "coin": coin,
                "score": score,
                "n_samples": p.get("n_samples") or 0,
                "vol": p.get("day_ntl_vlm") or 0,
                "ret_raw": (fut[1] / px - 1) * 100,
            })
    return by_ts


def build_cycles(
    by_ts: dict[str, list[dict]],
    min_volume_usd: float,
    min_samples: int,
    market_relative: bool,
) -> list[list[dict]]:
    """
    Ciclos listos para el test de permutación: cada uno con TODO el universo
    candidato de ese momento (no sólo lo que superó el umbral — el test tiene
    que poder reasignar los scores entre todos, ver significance.py).
    """
    cycles: list[list[dict]] = []
    for rows in by_ts.values():
        universe = [r for r in rows if r["vol"] >= min_volume_usd and r["n_samples"] >= min_samples]
        if not universe:
            continue
        if market_relative:
            if len(universe) < MIN_UNIVERSE_FOR_MEDIAN:
                continue  # sin mercado suficiente contra qué comparar
            mkt = statistics.median(r["ret_raw"] for r in universe)
        else:
            mkt = 0.0
        cycles.append([
            {"score": r["score"], "ret": r["ret_raw"] - mkt, "n_samples": r["n_samples"]}
            for r in universe
        ])
    return cycles


def evaluate(
    by_ts: dict[str, list[dict]],
    threshold: float,
    min_volume_usd: float,
    min_samples: int = MIN_SAMPLES,
    n_permutations: int = 1000,
) -> dict:
    """Una combinación de parámetros, medida en crudo y relativa al mercado."""
    raw_cycles = build_cycles(by_ts, min_volume_usd, min_samples, market_relative=False)
    rel_cycles = build_cycles(by_ts, min_volume_usd, min_samples, market_relative=True)

    raw = permutation_test(raw_cycles, threshold, n_permutations=n_permutations)
    rel = permutation_test(rel_cycles, threshold, n_permutations=n_permutations)

    # Balance long/short: si está casi todo de un lado, el resultado CRUDO mide
    # sobre todo hacia dónde fue el mercado. Es el confound que se encontró en
    # los datos reales, y verlo explícito evita volver a leerlo mal.
    shorts = longs = 0
    for c in raw_cycles:
        for o in c:
            d = entry_direction(o["score"], o["n_samples"], threshold)
            if d == "short":
                shorts += 1
            elif d == "long":
                longs += 1
    n = shorts + longs

    return {
        "threshold": threshold,
        "min_volume_usd": min_volume_usd,
        "n_trades": raw["n_trades"],
        "n_cycles": raw["n_cycles"],
        "pct_short": (100.0 * shorts / n) if n else None,
        "raw": {
            "mean_pct": raw["observed_mean_pct"],
            "p_value": raw["p_value"],
            "verdict": raw["verdict"],
        },
        "market_relative": {
            "mean_pct": rel["observed_mean_pct"],
            "p_value": rel["p_value"],
            "verdict": rel["verdict"],
        },
    }


def sweep(
    by_ts_by_horizon: dict[int, dict[str, list[dict]]],
    thresholds: list[float],
    volumes: list[float],
    n_permutations: int = 1000,
) -> dict:
    """
    Barrido completo. Devuelve los resultados MÁS el contexto necesario para
    no leerlos mal (ver el docstring del módulo).
    """
    results = []
    for horizon, by_ts in by_ts_by_horizon.items():
        for th in thresholds:
            for vol in volumes:
                r = evaluate(by_ts, th, vol, n_permutations=n_permutations)
                r["horizon_h"] = horizon
                results.append(r)

    n_combos = len(results)
    # Bonferroni: para mantener un 5% de error GLOBAL habiendo probado n_combos
    # hipótesis, cada una individual tiene que superar 0.05/n_combos.
    bonferroni = 0.05 / n_combos if n_combos else None
    naive_hits = sum(
        1 for r in results
        if (r["market_relative"]["p_value"] or 1) < 0.05
    )

    results.sort(key=lambda r: (r["market_relative"]["p_value"] or 1))
    return {
        "results": results,
        "n_combos": n_combos,
        "multiple_testing": {
            "bonferroni_threshold": bonferroni,
            "expected_false_positives_at_05": 0.05 * n_combos,
            "observed_below_05": naive_hits,
            "note": (
                f"Se probaron {n_combos} combinaciones. Al 5% se esperarían "
                f"{0.05 * n_combos:.1f} 'significativas' aunque no hubiera "
                f"ninguna señal real, así que un p<0.05 suelto en esta tabla no "
                f"quiere decir nada por sí solo: para afirmar algo hace falta "
                f"p < {bonferroni:.5f} (Bonferroni)." if n_combos else ""
            ),
        },
        "warning": (
            "Este barrido NO elige parámetros. Es un reporte para leer. Adoptar "
            "la combinación de arriba porque quedó arriba es ajustar a ruido — "
            "el criterio de entrada se cambia por mecanismo, no por resultado."
        ),
        "default_params": {
            "threshold": 0.6,
            "min_volume_usd": settings.min_volume_usd,
            "horizon_h": EXIT_HORIZON_H,
        },
    }
