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
import re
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


def select_muestra(
    rows: list[dict],
    n: int,
    excluir: set[str],
    min_account_value_usd: float,
    algo_turnover_threshold: float,
    min_month_volume_usd: float = 0.0,
) -> list[dict]:
    """
    Pura, sin red. La muestra ampliada para el mapa de liquidación real: las `n` cuentas MÁS GRANDES (por accountValue) que operaron perps este mes,
    que no son bots de alta frecuencia y que no están ya en `excluir` (las curadas y las fijas). Se ordena por tamaño y no por desempeño a propósito:
    para saber dónde se liquidaría el dinero importa cuánto hay y a qué precio, no qué tan bien opera quien lo tiene.
    """
    todas = select_top_wallets(rows, 10 ** 9, min_account_value_usd, algo_turnover_threshold, min_month_volume_usd)
    candidatas = [c for c in todas if c["trading_style"] == "normal" and c["address"] not in excluir]
    candidatas.sort(key=lambda c: c["account_value"], reverse=True)
    elegidas = candidatas[: max(0, n)]
    for i, c in enumerate(elegidas):
        c["rank"] = i + 1
    return elegidas


CRITERIOS = ("alltime", "month_pnl", "week_pnl", "month_roi")


def parse_cuotas(texto: str) -> dict[str, int]:
    """"alltime:15,month_pnl:15" -> {"alltime": 15, "month_pnl": 15}. Un criterio desconocido es un error."""
    out: dict[str, int] = {}
    for parte in (texto or "").split(","):
        if not parte.strip():
            continue
        nombre, _, n = parte.partition(":")
        nombre = nombre.strip()
        if nombre not in CRITERIOS:
            raise ValueError(f"criterio de selección desconocido: {nombre!r} (válidos: {', '.join(CRITERIOS)})")
        out[nombre] = int(n)
    return out


def select_by_quotas(
    rows: list[dict],
    cuotas: dict[str, int],
    min_account_value_usd: float,
    algo_turnover_threshold: float,
    min_month_volume_usd: float = 0.0,
) -> list[dict]:
    """
    Pura, sin red. Une varios rankings sin repetir wallets. NINGUNO toma bots de alta frecuencia
    (market makers que ganan por spread, no por dirección: su posición no dice nada de hacia dónde va
    el precio). Los de lo reciente piden además PnL histórico y del período positivos: una racha con
    pérdida acumulada no es la señal que se busca. Una wallet que ya entró por un criterio no ocupa un
    lugar de otro: el siguiente de ese ranking la reemplaza, así la lista final llega a la suma de las
    cuotas. `rank` sigue el orden de la lista (histórico primero) y `fuente` dice por qué entró.
    """
    todas = select_top_wallets(rows, 10 ** 9, min_account_value_usd, algo_turnover_threshold, min_month_volume_usd)
    por_dir = {r["ethAddress"].lower(): r for r in rows if r.get("ethAddress")}
    for c in todas:
        r = por_dir[c["address"]]
        c["month_pnl"] = _perf_value(r, "month", "pnl")
        c["week_pnl"] = _perf_value(r, "week", "pnl")
        c["month_roi"] = _perf_value(r, "month", "roi")

    claves = {
        "alltime": ("pnl_alltime", lambda c: c["trading_style"] == "normal"),
        "month_pnl": ("month_pnl", lambda c: c["trading_style"] == "normal" and c["pnl_alltime"] > 0 and c["month_pnl"] > 0),
        "week_pnl": ("week_pnl", lambda c: c["trading_style"] == "normal" and c["pnl_alltime"] > 0 and c["week_pnl"] > 0),
        "month_roi": ("month_roi", lambda c: c["trading_style"] == "normal" and c["pnl_alltime"] > 0 and c["month_pnl"] > 0),
    }
    elegidas: list[dict] = []
    vistas: set[str] = set()
    for criterio, n in cuotas.items():
        campo, ok = claves[criterio]
        tomadas = 0
        for c in sorted((c for c in todas if ok(c)), key=lambda c: c[campo], reverse=True):
            if tomadas >= n:
                break
            if c["address"] in vistas:
                continue
            vistas.add(c["address"])
            elegidas.append({**c, "fuente": criterio})
            tomadas += 1
    for i, c in enumerate(elegidas):
        c["rank"] = i + 1
    return elegidas


def fetch_leaderboard(client: httpx.Client) -> list[dict]:
    # El payload ronda los 35-40MB — timeout generoso, es una sola descarga
    # cada `leaderboard_refresh_hours`, no algo que corra seguido.
    r = client.get(LEADERBOARD_URL, timeout=90.0)
    r.raise_for_status()
    return r.json().get("leaderboardRows", [])


_DIRECCION = re.compile(r"^0x[0-9a-f]{40}$")


def parse_fijas(texto: str) -> list[str]:
    """`HLWT_FIJAS="0xAbc…,0xDef…"` -> direcciones en minúsculas, sin repetidas. Una entrada que no sea una dirección se
    ignora CON aviso (un error de tipeo no debe tumbar el refresh ni fijar algo inesperado)."""
    out: list[str] = []
    for crudo in (texto or "").split(","):
        d = crudo.strip().lower()
        if not d:
            continue
        if not _DIRECCION.match(d):
            logger.warning("HLWT_FIJAS: %r no es una dirección válida, se ignora", crudo.strip())
            continue
        if d not in out:
            out.append(d)
    return out


def refresh_tracked_wallets(db: Database) -> dict:
    now = datetime.now(timezone.utc).strftime(TS_FORMAT)
    try:
        with httpx.Client() as client:
            rows = fetch_leaderboard(client)
    except Exception as e:  # noqa: BLE001 — nunca tira el scheduler
        logger.exception("no se pudo refrescar el leaderboard")
        db.record_run(now, "leaderboard_refresh", ok=False, detail=None, error=str(e))
        return {"ok": False, "error": str(e)}

    cuotas = parse_cuotas(settings.cuotas)
    if cuotas:
        top = select_by_quotas(
            rows, cuotas, settings.min_account_value_usd,
            settings.algo_turnover_threshold, settings.min_month_volume_usd,
        )
    else:
        top = select_top_wallets(
            rows,
            settings.top_n,
            settings.min_account_value_usd,
            settings.algo_turnover_threshold,
            settings.min_month_volume_usd,
        )
    result = db.sync_tracked_wallets(top, now)
    fijas = parse_fijas(settings.fijas)
    if fijas:
        result["fijas"] = db.set_pinned(fijas, now)
    if settings.muestra_n > 0 or settings.muestra_btc_n > 0:
        # Aparte de todo lo anterior: no cambia a quién se sigue, sólo suma wallets que se miran por sus posiciones.
        muestra = select_muestra(
            rows, settings.muestra_n + settings.muestra_btc_n, {w["address"] for w in top} | set(fijas),
            settings.min_account_value_usd, settings.algo_turnover_threshold, settings.min_month_volume_usd,
        )
        for i, w in enumerate(muestra):          # las primeras `muestra_n` (las más grandes) con todo su libro; las siguientes, sólo BTC
            w["solo_btc"] = i >= settings.muestra_n
        result["muestra"] = db.sync_muestra(muestra, now)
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
