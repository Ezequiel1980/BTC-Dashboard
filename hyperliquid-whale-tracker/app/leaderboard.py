"""
Selección de wallets a trackear, vía el leaderboard oficial y gratuito de
Hyperliquid — verificado en vivo (2026-09-09), sin API key:

    GET https://stats-data.hyperliquid.xyz/Mainnet/leaderboard

Devuelve ~45.000 traders con `accountValue` y `windowPerformances` (pnl/roi/
volumen por ventana day/week/month/allTime). No es la misma API que usa
HyperDash (un dashboard de terceros), pero SÍ la misma fuente de datos: se
confirmó que una wallet mostrada en el "Mejores traders" de HyperDash
("Wintermute #1") aparece en este mismo leaderboard, en el mismo puesto por
PnL histórico. `displayName` viene `null` para casi todos — los nombres
bonitos los arma HyperDash con su propia heurística, no la API oficial.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import httpx

from .config import LEADERBOARD_URL, settings
from .db import Database

logger = logging.getLogger(__name__)
TS_FORMAT = "%Y-%m-%d %H:%M:%S"


def _perf_value(row: dict, window: str, field: str) -> float:
    for w, perf in row.get("windowPerformances", []):
        if w == window:
            try:
                return float(perf.get(field, 0))
            except (TypeError, ValueError):
                return 0.0
    return 0.0


def _pnl_alltime(row: dict) -> float:
    return _perf_value(row, "allTime", "pnl")


def classify_trading_style(month_turnover: float, threshold: float) -> str:
    """
    "high_frequency" = probable bot de market-making/HFT, no un trader
    discrecional. Se mide con `volumen del mes / accountValue` (turnover),
    NO con la cantidad de operaciones: el leaderboard no da esa cifra
    directamente, pero sí el volumen, y el turnover ya es la señal que
    importa (un trader discrecional normal no rota 50+ veces su capital en
    un mes; un market maker sí).

    Umbral calibrado con datos reales (2026-09-09), no elegido a dedo: sobre
    las 30 wallets del top de ese momento, sólo 2 superaban 50x de turnover
    mensual (168x y 200x) — un salto claro frente a la siguiente más alta
    (Fasanara Capital, ~33x, que HyperDash mismo etiqueta como discrecional
    con posiciones de días, no de minutos). La gran mayoría del top no
    superaba 1x — están mayormente inactivas en volumen reciente pese al PnL
    histórico alto.
    """
    return "high_frequency" if month_turnover >= threshold else "normal"


def select_top_wallets(
    rows: list[dict],
    top_n: int,
    min_account_value_usd: float,
    algo_turnover_threshold: float,
    min_month_volume_usd: float = 0.0,
) -> list[dict]:
    """
    Pura, sin red — testeable aislado. Ordena por PnL histórico (allTime) y
    aplica dos filtros:

    - Piso de `accountValue`: no confundir una racha corta en una cuenta
      chica con un trader consistente.
    - Piso de volumen del último mes: la wallet tiene que haber OPERADO
      perps recientemente. Sin esto, el ranking por PnL histórico se llena
      de leyendas retiradas — medido en vivo, 21 de 30 no tenían ninguna
      posición abierta (su capital está en spot/staking, que no se ve desde
      `clearinghouseState`). Un radar de "qué están haciendo ahora" con
      mayoría de cuentas planas no sirve para nada.
    """
    candidates = []
    for r in rows:
        addr = r.get("ethAddress")
        if not addr:
            continue
        try:
            account_value = float(r.get("accountValue", 0))
        except (TypeError, ValueError):
            continue
        if account_value < min_account_value_usd:
            continue
        month_vlm = _perf_value(r, "month", "vlm")
        if month_vlm <= min_month_volume_usd:
            continue
        month_turnover = month_vlm / account_value if account_value else 0.0
        candidates.append({
            "address": addr.lower(),
            "pnl_alltime": _pnl_alltime(r),
            "account_value": account_value,
            "month_turnover": month_turnover,
            "trading_style": classify_trading_style(month_turnover, algo_turnover_threshold),
        })
    candidates.sort(key=lambda c: c["pnl_alltime"], reverse=True)
    top = candidates[:top_n]
    for i, c in enumerate(top):
        c["rank"] = i + 1
    return top


def fetch_leaderboard(client: httpx.Client) -> list[dict]:
    # El payload ronda los 35-40MB — timeout generoso, es una sola descarga
    # cada `leaderboard_refresh_hours`, no algo que corra seguido.
    r = client.get(LEADERBOARD_URL, timeout=90.0)
    r.raise_for_status()
    return r.json().get("leaderboardRows", [])


def refresh_tracked_wallets(db: Database) -> dict:
    now = datetime.now(timezone.utc).strftime(TS_FORMAT)
    try:
        with httpx.Client() as client:
            rows = fetch_leaderboard(client)
    except Exception as e:  # noqa: BLE001 — nunca tira el scheduler
        logger.exception("no se pudo refrescar el leaderboard")
        db.record_run(now, "leaderboard_refresh", ok=False, detail=None, error=str(e))
        return {"ok": False, "error": str(e)}

    top = select_top_wallets(
        rows,
        settings.top_n,
        settings.min_account_value_usd,
        settings.algo_turnover_threshold,
        settings.min_month_volume_usd,
    )
    result = db.sync_tracked_wallets(top, now)
    n_hft = sum(1 for w in top if w["trading_style"] == "high_frequency")
    db.record_run(
        now, "leaderboard_refresh", ok=True,
        detail=(
            f"{result['active']} wallets activas ({n_hft} de alta frecuencia, excluidas del polling), "
            f"{result['deactivated']} desactivadas (de {len(rows)} traders en el leaderboard)"
        ),
        error=None,
    )
    logger.info("leaderboard refrescado: %s", result)
    return {"ok": True, **result, "total_leaderboard": len(rows)}
