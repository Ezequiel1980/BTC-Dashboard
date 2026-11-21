"""
Retornos forward: ¿el score predijo movimiento de precio?

Esta es la pieza que convierte el servicio de "recolector" en algo que se
puede evaluar. Todavía NO es el backtest — no compara contra la tasa base ni
mide significancia. Es la materia prima: para cada snapshot con score, qué
hizo el precio 1, 4 y 24 horas después.

=== LOS TRES ESTADOS, Y POR QUÉ NO SON DOS ===

Una celda vacía puede significar cosas muy distintas, y colapsarlas es el
error que este módulo existe para evitar:

    ok        hay precio en el horizonte -> se calcula el retorno.

    pending   el horizonte TODAVÍA NO transcurrió en tiempo real. Un snapshot
              de hace 2 horas no puede tener su +24h. Se va a resolver solo.

    missing   el horizonte YA transcurrió pero no hay snapshot dentro de la
              tolerancia: el colector estuvo caído esa hora. NUNCA se va a
              resolver.

Mostrar `missing` como `pending` deja al usuario esperando para siempre un
dato que no va a llegar. Mostrar cualquiera de los dos como 0 es peor: 0 es
un retorno válido, y afirmaría "el precio no se movió" cuando en realidad no
sabemos qué hizo. Con esto ni se puede promediar por accidente.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

#: Horizontes en horas. Los pide el spec; cambiarlos acá los propaga a la API
#: y al dashboard sin tocar nada más.
HORIZONS_H = (1, 4, 24)

#: Cuánto puede desviarse un snapshot del horizonte exacto para contar.
#: El colector corre cada hora, así que ±10 min tolera la deriva normal del
#: scheduler (un ciclo tarda ~30 s) sin llegar a agarrar la hora de al lado.
TOLERANCE_MIN = 10

#: Mínimo de muestras para que un score se considere evaluable. Coincide con
#: MIN_SAMPLES_FOR_SCORE del scoring: por debajo el score es NULL igual, pero
#: dejarlo explícito acá permite subirlo para evaluar sólo scores maduros.
MIN_SAMPLES = 24


def _parse_ts(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


def _nearest(candidates: list[tuple[datetime, float]], target: datetime, tolerance_min: int):
    """
    El snapshot más cercano al horizonte, dentro de la tolerancia.

    Esto se hace en Python y no en SQL por una limitación concreta de SQLite:
    NO admite referencias correlacionadas al query externo dentro del ORDER BY
    de un subquery. Verificado en SQLite 3.46.1:

        SELECT s.coin, (SELECT f.mark_px FROM snapshots f
                         WHERE f.coin = s.coin
                         ORDER BY ABS(... s.ts ...)   -- no such column: s.ts
                         LIMIT 1)
          FROM snapshots s

    Las alternativas en SQL puro (window functions con CTE por horizonte)
    quedan bastante más difíciles de leer que esto, y el volumen acá está
    acotado por el LIMIT de la consulta base, así que no hay ventaja real.

    Importa que sea el MÁS CERCANO y no "cualquiera de la ventana": si alguien
    dispara un /api/collect manual cerca de la corrida horaria, puede haber dos
    snapshots dentro de los ±10 min, y la selección tiene que ser determinista.
    """
    best = None
    best_delta = None
    for ts, px in candidates:
        delta = abs((ts - target).total_seconds())
        if delta > tolerance_min * 60:
            continue
        if best_delta is None or delta < best_delta:
            best, best_delta = (ts, px), delta
    return best


def classify(
    base_ts: str,
    base_px: float | None,
    horizon_h: int,
    future_px: float | None,
    now: datetime,
    tolerance_min: int = TOLERANCE_MIN,
) -> dict:
    """
    Decide entre ok / pending / missing para UNA celda.

    Aislado y sin SQL a propósito: es la regla que da sentido a toda la tabla,
    y tiene que poder testearse con relojes falsos sin montar una base.
    """
    if base_px is None:
        # Sin precio base no hay retorno posible, y no es cuestión de esperar.
        return {"state": "missing", "reason": "sin precio base", "pct": None}

    if future_px is not None:
        return {"state": "ok", "reason": None, "pct": (future_px / base_px - 1) * 100}

    # El límite es el horizonte MÁS la tolerancia: hasta que no pase la ventana
    # entera, todavía puede aparecer un snapshot que la complete. Cortar en el
    # horizonte exacto marcaría `missing` a filas que 10 minutos después se
    # resuelven solas.
    deadline = _parse_ts(base_ts) + timedelta(hours=horizon_h, minutes=tolerance_min)
    if now < deadline:
        return {"state": "pending", "reason": "el horizonte todavía no transcurrió", "pct": None}

    return {"state": "missing", "reason": f"sin snapshot ±{tolerance_min}min (colector caído)", "pct": None}


def forward_returns(
    db,
    coin: str | None = None,
    hours: int = 168,
    limit: int = 200,
    min_samples: int = MIN_SAMPLES,
    horizons: tuple[int, ...] = HORIZONS_H,
    now: datetime | None = None,
) -> dict:
    """
    Snapshots con score, ordenados por |score| descendente, con su retorno
    forward en cada horizonte.

    `now` es inyectable para poder testear el corte pending/missing con un
    reloj controlado en vez de esperar 24 horas reales.
    """
    now = now or datetime.now(timezone.utc)

    where = ["s.divergence_score IS NOT NULL", "s.n_samples >= ?"]
    params: list = [min_samples]
    if coin:
        where.append("s.coin = ?")
        params.append(coin.upper())
    if hours:
        where.append("s.ts >= datetime('now', ?)")
        params.append(f"-{int(hours)} hours")

    # Query 1: las filas base, ya filtradas y ordenadas. El LIMIT acota todo
    # lo que viene después.
    #
    # `day_ntl_vlm` viaja en la respuesta para que el consumidor pueda filtrar
    # por liquidez: en activos ilíquidos el z-score del funding mide ruido (su
    # desvío de referencia es diminuto), así que un score extremo ahí no
    # significa lo mismo que en BTC. Se devuelve el dato en vez de filtrar acá
    # a propósito — este endpoint muestra lo que el colector recolectó, y
    # esconder filas en silencio ocultaría justamente dónde está el ruido.
    sql = f"""
        SELECT s.coin, s.ts, s.divergence_score, s.n_samples, s.day_ntl_vlm,
               COALESCE(s.mark_px, s.mid_px, s.oracle_px) AS base_px
          FROM snapshots s
         WHERE {' AND '.join(where)}
         ORDER BY ABS(s.divergence_score) DESC, s.ts DESC
         LIMIT ?
    """
    params.append(limit)

    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()

        if not rows:
            return {
                "count": 0, "horizons": list(horizons), "tolerance_min": TOLERANCE_MIN,
                "min_samples": min_samples, "now": now.strftime("%Y-%m-%d %H:%M:%S"),
                "tally": {f"h{h}": {"ok": 0, "pending": 0, "missing": 0} for h in horizons},
                "rows": [],
            }

        # Query 2: los precios futuros de esos mismos activos, en una sola
        # pasada. Se acota al rango [primer base, último base + horizonte
        # máximo + tolerancia] para no traer historia que nadie va a mirar.
        coins = sorted({r["coin"] for r in rows})
        first_ts = min(_parse_ts(r["ts"]) for r in rows)
        last_ts = max(_parse_ts(r["ts"]) for r in rows)
        upper = last_ts + timedelta(hours=max(horizons), minutes=TOLERANCE_MIN)

        placeholders = ",".join("?" * len(coins))
        px_rows = conn.execute(
            f"""SELECT coin, ts, COALESCE(mark_px, mid_px, oracle_px) AS px
                  FROM snapshots
                 WHERE coin IN ({placeholders})
                   AND ts >= ? AND ts <= ?
                   AND COALESCE(mark_px, mid_px, oracle_px) IS NOT NULL""",
            [*coins, first_ts.strftime("%Y-%m-%d %H:%M:%S"), upper.strftime("%Y-%m-%d %H:%M:%S")],
        ).fetchall()

    # Descarta cualquier snapshot POSTERIOR a `now`. En producción no cambia
    # nada (los datos sólo existen a medida que pasa el tiempo), pero `now` es
    # inyectable, y este módulo es el insumo del backtest: si alguien lo usa
    # para reconstruir "qué se veía en el momento X", tomar un precio fechado
    # después de X sería look-ahead bias — el error que invalida un backtest
    # entero y que no da ningún síntoma visible.
    by_coin: dict[str, list[tuple[datetime, float]]] = {}
    for p in px_rows:
        ts = _parse_ts(p["ts"])
        if ts > now:
            continue
        by_coin.setdefault(p["coin"], []).append((ts, p["px"]))

    out = []
    tally = {h: {"ok": 0, "pending": 0, "missing": 0} for h in horizons}

    for r in rows:
        base_px = r["base_px"]
        base_dt = _parse_ts(r["ts"])
        candidates = by_coin.get(r["coin"], [])
        cell = {}
        for h in horizons:
            hit = _nearest(candidates, base_dt + timedelta(hours=h), TOLERANCE_MIN)
            c = classify(r["ts"], base_px, h, hit[1] if hit else None, now)
            c["at"] = hit[0].strftime("%Y-%m-%d %H:%M:%S") if hit else None
            cell[f"h{h}"] = c
            tally[h][c["state"]] += 1

        out.append(
            {
                "coin": r["coin"],
                "ts": r["ts"],
                "score": r["divergence_score"],
                "n_samples": r["n_samples"],
                "day_ntl_vlm": r["day_ntl_vlm"],
                "base_px": base_px,
                "returns": cell,
            }
        )

    return {
        "count": len(out),
        "horizons": list(horizons),
        "tolerance_min": TOLERANCE_MIN,
        "min_samples": min_samples,
        "now": now.strftime("%Y-%m-%d %H:%M:%S"),
        "tally": {f"h{h}": tally[h] for h in horizons},
        "rows": out,
    }
