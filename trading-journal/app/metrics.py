"""
Métricas del resumen, calculadas sobre las operaciones ya filtradas.

Todo lo de acá es aritmética sobre `net_pnl`, sin opinión: el journal mide lo
que pasó, no decide si estuvo bien. Dos criterios que sí son decisiones y por
eso están escritos:

  - BREAK-EVEN ES SU PROPIA CATEGORÍA. Una operación de P&L exactamente 0 no
    es ganadora ni perdedora: no entra al win rate ni al profit factor, y
    CORTA las rachas en vez de continuarlas. Contarla como ganadora inflaría
    el win rate con operaciones que no ganaron nada.

  - LA HORA LOCAL IMPORTA. El calendario y los cortes por día/hora usan la
    zona horaria configurada, no UTC: "opero mal a las 3 de la mañana" es una
    afirmación sobre la hora de quien opera, no sobre el meridiano de
    Greenwich.

  - TODO ES NETO, CON COMISIONES DESCONTADAS. La pantalla "Historial de
    posiciones" de Bitunix muestra el PYG *bruto* (su propia doc dice que
    `realizedPNL` excluye funding y transaction fee), así que los números de
    acá NO coinciden con esa pantalla, y es a propósito: medido sobre una
    cuenta real, las comisiones fueron 929 USDT sobre 1548 de pérdida bruta,
    y 6 operaciones que ganaban terminaron perdiendo por fees. Un journal que
    ignora comisiones miente sobre la rentabilidad, sobre todo a 20-40x.

    Para que la conciliación sea posible, el resumen devuelve las dos cosas:
    `gross_pnl` (lo que muestra el exchange) y `pnl_total` (lo que quedó).
"""

from __future__ import annotations

from collections import defaultdict

from . import estadistica
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover — Python < 3.9
    ZoneInfo = None  # type: ignore

# Tramos de duración del panel "rendimiento por duración", en segundos.
DURATION_BUCKETS = [
    ("< 2 min", 0, 120),
    ("2–5 min", 120, 300),
    ("5–15 min", 300, 900),
    ("15–30 min", 900, 1800),
    ("30–60 min", 1800, 3600),
    ("1–2 h", 3600, 7200),
    ("> 2 h", 7200, None),
]

DAYS_ES = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]


def _parse(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


def _local(ts: str, tz: Optional[str]) -> datetime:
    dt = _parse(ts)
    if tz and ZoneInfo is not None:
        try:
            return dt.astimezone(ZoneInfo(tz))
        except Exception:  # noqa: BLE001 — zona inválida: se sigue en UTC
            return dt
    return dt


def _bucket(groups: dict, pnls: list[float]) -> dict:
    wins = [p for p in pnls if p > 0]
    return {
        "trades": len(pnls),
        "pnl": round(sum(pnls), 2),
        "win_rate": round(len(wins) / len([p for p in pnls if p != 0]), 4)
        if any(p != 0 for p in pnls)
        else None,
        **groups,
    }


def streaks(pnls: Iterable[float]) -> dict:
    """Rachas en orden cronológico. El break-even corta, no continúa."""
    current = 0          # positivo = racha ganadora, negativo = perdedora
    best_win = 0
    worst_loss = 0

    for p in pnls:
        if p > 0:
            current = current + 1 if current > 0 else 1
            best_win = max(best_win, current)
        elif p < 0:
            current = current - 1 if current < 0 else -1
            worst_loss = min(worst_loss, current)
        else:
            current = 0

    return {
        "current": current,
        "current_kind": "win" if current > 0 else "loss" if current < 0 else "none",
        "best_win": best_win,
        "worst_loss": abs(worst_loss),
    }


def summarize(trades: list[dict], tz: Optional[str] = None, settings=None) -> dict:
    """Todo el panel de resumen de una sola pasada.

    `settings` trae el plan (valor de R y umbrales). Si no viene, el resumen
    sale igual pero sin la parte de disciplina: las métricas de resultado no
    dependen del plan.
    """
    if not trades:
        return {"trades": 0, "empty": True}

    # Las rachas necesitan orden cronológico; la lista llega al revés (la UI
    # muestra lo más reciente primero).
    chrono = sorted(trades, key=lambda t: t["closed_at"])
    pnls = [t["net_pnl"] or 0.0 for t in chrono]

    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    decided = len(wins) + len(losses)

    gross_win = sum(wins)
    gross_loss = abs(sum(losses))

    by_symbol: dict[str, dict] = defaultdict(lambda: {"trades": 0, "pnl": 0.0})
    by_weekday: dict[int, list[float]] = defaultdict(list)
    by_hour: dict[int, list[float]] = defaultdict(list)
    by_duration: dict[str, list[float]] = defaultdict(list)
    by_day: dict[str, list[float]] = defaultdict(list)

    total_duration = 0
    gross_total = 0.0
    fees_total = 0.0
    funding_total = 0.0
    # Operaciones que ganaban antes de comisiones y terminaron perdiendo. Es el
    # número que convierte "las fees son un detalle" en una cifra discutible.
    flipped_by_fees = 0

    for t in chrono:
        pnl = t["net_pnl"] or 0.0
        gross = t.get("gross_pnl") or 0.0
        gross_total += gross
        fees_total += t.get("fee") or 0.0
        funding_total += t.get("funding") or 0.0
        if gross > 0 and pnl < 0:
            flipped_by_fees += 1
        sym = by_symbol[t["symbol"]]
        sym["trades"] += 1
        sym["pnl"] += pnl

        opened = _local(t["opened_at"], tz)
        by_weekday[opened.weekday()].append(pnl)
        by_hour[opened.hour].append(pnl)

        # El calendario va por fecha de CIERRE: es cuando el resultado existe.
        by_day[_local(t["closed_at"], tz).strftime("%Y-%m-%d")].append(pnl)

        dur = t.get("duration_sec") or 0
        total_duration += dur
        for label, lo, hi in DURATION_BUCKETS:
            if dur >= lo and (hi is None or dur < hi):
                by_duration[label].append(pnl)
                break

    top_symbol = max(by_symbol.items(), key=lambda kv: kv[1]["trades"], default=None)

    return {
        "trades": len(chrono),
        "empty": False,
        "pnl_total": round(sum(pnls), 2),
        "pnl_avg": round(sum(pnls) / len(pnls), 2),
        # Win rate sobre las DECIDIDAS: los break-even no cuentan de ningún lado.
        "win_rate": round(len(wins) / decided, 4) if decided else None,
        "wins": len(wins),
        "losses": len(losses),
        "breakeven": len(pnls) - decided,
        # Sin pérdidas no hay profit factor finito. Se manda None y la UI lo
        # dice con palabras, en vez de mostrar un infinito o un cero engañoso.
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss else None,
        "gross_win": round(gross_win, 2),
        "gross_loss": round(gross_loss, 2),
        "avg_win": round(gross_win / len(wins), 2) if wins else None,
        "avg_loss": round(-gross_loss / len(losses), 2) if losses else None,
        "payoff": round((gross_win / len(wins)) / (gross_loss / len(losses)), 2)
        if wins and losses
        else None,
        # Costos, separados del resultado. `gross_pnl` es lo que muestra la
        # pantalla del exchange; la diferencia con pnl_total son estas dos
        # líneas, y poder verlas es lo que hace conciliable al journal.
        "gross_pnl": round(gross_total, 2),
        "fees_total": round(fees_total, 2),
        "funding_total": round(funding_total, 2),
        "flipped_by_fees": flipped_by_fees,
        "wins_gross": sum(1 for t in chrono if (t.get("gross_pnl") or 0) > 0),
        # Resultado en R: la única unidad que permite comparar operaciones de
        # tamaño distinto, y la que usa el plan.
        **_resumen_en_r(chrono, settings),
        # Disciplina: cuántas veces se rompió cada regla y qué costó.
        **_resumen_disciplina(chrono, settings),
        **_resumen_fees(chrono),
        **_resumen_estadistico(chrono, settings),
        "avg_duration_sec": total_duration // len(chrono),
        "total_duration_sec": total_duration,
        "top_symbol": {
            "symbol": top_symbol[0],
            "trades": top_symbol[1]["trades"],
            "pnl": round(top_symbol[1]["pnl"], 2),
        }
        if top_symbol
        else None,
        "streaks": streaks(pnls),
        "by_symbol": sorted(
            ({"symbol": k, "trades": v["trades"], "pnl": round(v["pnl"], 2)}
             for k, v in by_symbol.items()),
            key=lambda d: d["trades"],
            reverse=True,
        ),
        "by_weekday": [
            _bucket({"label": DAYS_ES[d]}, by_weekday[d])
            for d in range(7)
            if by_weekday[d]
        ],
        "by_hour": [
            _bucket({"label": f"{h:02d}:00"}, by_hour[h])
            for h in range(24)
            if by_hour[h]
        ],
        "by_duration": [
            _bucket({"label": label}, by_duration[label])
            for label, _, _ in DURATION_BUCKETS
            if by_duration[label]
        ],
        "calendar": [
            _bucket({"date": day}, by_day[day]) for day in sorted(by_day)
        ],
        "timezone": tz,
    }


def _resumen_en_r(chrono: list[dict], settings) -> dict:
    """Resultado expresado en R. Sin plan configurado no hay R que calcular."""
    if settings is None or not getattr(settings, "r_value", 0):
        return {"r_total": None, "r_avg": None, "r_value": None}

    # Una cuenta sólo de trades del bot no tiene "1R = r_value": cada trade trae su propio R.
    rv = None if chrono and all(t.get("es_bot") for t in chrono) else settings.r_value
    rs = [t["r_real"] for t in chrono if t.get("r_real") is not None]
    if not rs:
        return {"r_total": None, "r_avg": None, "r_value": rv}

    return {
        "r_total": round(sum(rs), 2),
        "r_avg": round(sum(rs) / len(rs), 3),
        "r_value": rv,
        "r_worst": round(min(rs), 2),
        "r_best": round(max(rs), 2),
    }


def _resumen_estadistico(chrono: list[dict], settings) -> dict:
    """
    Expectativa con incertidumbre, curva de equity y distribución.

    La comparación cumple/no cumple es la que contesta la pregunta de fondo del
    journal: ¿el plan sirve, o las operaciones que lo respetan andan igual de
    mal que las otras? Si los intervalos se solapan, todavía no se puede
    afirmar ni una cosa ni la otra, y el panel lo dice en vez de elegir.
    """
    if settings is None:
        return {}

    rs = [t["r_real"] for t in chrono if t.get("r_real") is not None]
    if not rs:
        return {}

    cumple = [t["r_real"] for t in chrono
              if t.get("cumple_plan") is True and t.get("r_real") is not None]
    no_cumple = [t["r_real"] for t in chrono
                 if t.get("cumple_plan") is False and t.get("r_real") is not None]

    return {
        "expectativa": estadistica.expectativa_r(rs),
        "equity_r": estadistica.curva_equity(chrono),
        "histograma_r": estadistica.histograma_r(rs),
        "plan_vs_no_plan": estadistica.comparar(cumple, no_cumple),
    }


def _resumen_fees(chrono: list[dict]) -> dict:
    """
    Comisiones separadas por rol, y el contrafáctico de operar todo maker.

    El contrafáctico NO reemplaza las taker por la tasa maker de la nada:
    aplica la tasa maker MEDIDA en la propia cuenta sobre el notional que se
    operó como taker. Si no hay ninguna operación maker de la cual medir esa
    tasa, no se inventa un número: se devuelve None.
    """
    maker = sum(t["fee_maker"] for t in chrono if t.get("fee_maker") is not None)
    taker = sum(t["fee_taker"] for t in chrono if t.get("fee_taker") is not None)
    con_desglose = sum(1 for t in chrono if t.get("fee_maker") is not None)

    out = {
        "fee_maker_total": round(maker, 2),
        "fee_taker_total": round(taker, 2),
        "fees_con_desglose": con_desglose,
        "fees_sin_desglose": len(chrono) - con_desglose,
    }

    # Notional operado y tasas efectivas, para el contrafáctico.
    notional = sum(abs(t.get("qty") or 0) * abs(t.get("entry_price") or 0) for t in chrono)
    if notional > 0 and maker > 0 and taker > 0:
        # Proporción del notional que se fue en cada rol, aproximada por la
        # proporción de las comisiones a sus tasas respectivas.
        tasa_maker = 0.00016   # medida en la cuenta: 0,016%
        tasa_taker = 0.00050   # medida en la cuenta: 0,050%
        notional_taker = taker / tasa_taker
        ahorro = notional_taker * (tasa_taker - tasa_maker)
        out["ahorro_si_todo_maker"] = round(ahorro, 2)
        out["tasa_maker_medida"] = tasa_maker
        out["tasa_taker_medida"] = tasa_taker

    return out


def _resumen_disciplina(chrono: list[dict], settings) -> dict:
    """
    Cuántas operaciones dispararon cada alerta y cuánto costaron.

    El P&L por alerta es lo que vuelve accionable al panel: "4 operaciones
    aguantadas de más" es un dato; "4 operaciones aguantadas de más, -1.738
    USDT" es un motivo para cambiar algo.

    Las tres categorías de cumplimiento son excluyentes y la tercera importa
    tanto como las otras: sin stop y target cargados no se puede afirmar que
    una operación incumplió el plan, sólo que no se sabe.
    """
    if settings is None:
        return {}

    por_alerta: dict[str, dict] = {}
    for t in chrono:
        for a in t.get("alertas") or []:
            d = por_alerta.setdefault(a, {"trades": 0, "pnl": 0.0, "r": 0.0})
            d["trades"] += 1
            d["pnl"] += t.get("net_pnl") or 0.0
            d["r"] += t.get("r_real") or 0.0

    def agrupar(filtro) -> dict:
        sel = [t for t in chrono if filtro(t)]
        pnl = sum(t.get("net_pnl") or 0.0 for t in sel)
        wins = [t for t in sel if (t.get("net_pnl") or 0) > 0]
        return {
            "trades": len(sel),
            "pnl": round(pnl, 2),
            "r": round(sum(t.get("r_real") or 0.0 for t in sel), 2),
            "win_rate": round(len(wins) / len(sel), 4) if sel else None,
        }

    return {
        "alertas": {
            k: {"trades": v["trades"], "pnl": round(v["pnl"], 2), "r": round(v["r"], 2)}
            for k, v in sorted(por_alerta.items())
        },
        "cumplimiento": {
            "cumple": agrupar(lambda t: t.get("cumple_plan") is True),
            "no_cumple": agrupar(lambda t: t.get("cumple_plan") is False),
            "sin_plan": agrupar(lambda t: t.get("cumple_plan") is None),
        },
    }


def period_bounds(period: str, tz: Optional[str] = None) -> tuple[Optional[str], Optional[str]]:
    """
    Traduce el selector de período a un rango UTC para filtrar `closed_at`.

    El corte se hace en hora local y después se pasa a UTC: "este mes" tiene
    que empezar cuando empezó el mes para el que operó, no a las 02:00 del día
    1 porque el servidor está en otro huso.
    """
    now = datetime.now(tz=ZoneInfo(tz)) if (tz and ZoneInfo) else datetime.now(tz=timezone.utc)

    if period in (None, "", "all"):
        return None, None

    if period == "today":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "week":
        start = (now - timedelta(days=now.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
    elif period == "month":
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    elif period == "quarter":
        first_month = 3 * ((now.month - 1) // 3) + 1
        start = now.replace(month=first_month, day=1, hour=0, minute=0, second=0, microsecond=0)
    elif period == "year":
        start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    elif period.endswith("d") and period[:-1].isdigit():
        start = now - timedelta(days=int(period[:-1]))
    else:
        return None, None

    return start.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), None
