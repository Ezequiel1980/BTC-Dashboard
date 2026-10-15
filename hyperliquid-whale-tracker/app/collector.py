"""
Polling de fills por wallet vía `userFillsByTime` — verificado en vivo
(2026-09-09) que devuelve sólo los fills desde `startTime`, no el historial
completo (a diferencia de `userFills`, que trae TODO — 740KB para una sola
wallet activa, inviable para pollear decenas cada 2 minutos).

No se usa WebSocket: se verificó en vivo que el canal `userEvents` no incluye
la dirección de wallet en su payload, así que suscribirse a varias wallets en
la MISMA conexión hace imposible saber cuál generó cada fill. Una conexión
por wallet evitaría la ambigüedad, pero el límite documentado de Hyperliquid
es ~10 conexiones WS por IP — insuficiente para el `top_n` por default (30).
REST polling no tiene ese techo y es el mismo patrón que ya usa el resto del
repo (APScheduler + httpx).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Callable

import httpx

from . import detector
from .config import INFO_URL, settings
from .db import Database

logger = logging.getLogger(__name__)
TS_FORMAT = "%Y-%m-%d %H:%M:%S"

# Primera vez que se ve una wallet (sin cursor todavía): no traer el
# historial completo (podría ser años de fills) — sólo una ventana reciente,
# igual de espíritu que `INITIAL_LOOKBACK_BLOCKS` en el radar-rhc ya
# cancelado: este es un tracker de movimientos NUEVOS, no una herramienta de
# backfill histórico.
INITIAL_LOOKBACK_MS = 60 * 60 * 1000  # 1 hora

# Medido en vivo (2026-09-09): `userFillsByTime` trunca SIEMPRE a 2000 fills
# por llamada, sin importar cuántos haya en el rango pedido (se probó pidiendo
# desde startTime=0 sobre una wallet con 180.000+ operaciones históricas y
# devolvió exactamente 2000). Al menos una wallet del top N es un market
# maker algorítmico que genera más de 2000 fills en una ventana de pocos
# minutos — sin paginar, el cursor avanzaría sólo hasta el último fill de
# cada página en vez de "hasta ahora", y el backlog crecería sin límite en
# vez de ponerse al día. `MAX_PAGES_PER_WALLET` es una salvaguarda: si ni
# así alcanza a ponerse al día en un ciclo, se corta, se loguea, y el
# próximo ciclo sigue desde donde quedó — nunca cuelga el resto de las
# wallets del ciclo por una sola que resulte inusualmente activa.
FILLS_PAGE_LIMIT = 2000
MAX_PAGES_PER_WALLET = 10


def fetch_fills_since(client: httpx.Client, wallet: str, start_time_ms: int) -> list[dict]:
    r = client.post(
        INFO_URL,
        json={"type": "userFillsByTime", "user": wallet, "startTime": start_time_ms},
        timeout=20.0,
    )
    r.raise_for_status()
    data = r.json()
    return data if isinstance(data, list) else []


def fetch_all_fills_since(client: httpx.Client, wallet: str, start_time_ms: int) -> list[dict]:
    """Pagina hasta que una página devuelva menos que el tope (= ya no hay
    más fills pendientes en el rango), o hasta `MAX_PAGES_PER_WALLET`."""
    all_fills: list[dict] = []
    cursor = start_time_ms
    for _ in range(MAX_PAGES_PER_WALLET):
        page = fetch_fills_since(client, wallet, cursor)
        if not page:
            break
        all_fills.extend(page)
        if len(page) < FILLS_PAGE_LIMIT:
            break
        cursor = max(int(f["time"]) for f in page) + 1
    else:
        logger.warning(
            "wallet %s: se llegó a %d páginas sin ponerse al día — sigue en el próximo ciclo",
            wallet, MAX_PAGES_PER_WALLET,
        )
    return all_fills


def poll_wallet(db: Database, client: httpx.Client, wallet: dict, on_alert: Callable[[dict, dict, dict], None]) -> int:
    """Devuelve la cantidad de fills NUEVOS (no vistos antes) para esta wallet."""
    addr = wallet["address"]
    start_time_ms = wallet["last_fill_time"] + 1 if wallet.get("last_fill_time") else _now_ms() - INITIAL_LOOKBACK_MS

    fills = fetch_all_fills_since(client, addr, start_time_ms)
    if not fills:
        return 0

    now = datetime.now(timezone.utc).strftime(TS_FORMAT)
    max_fill_time = wallet.get("last_fill_time") or 0
    rows = []
    results_by_key: dict[tuple, tuple[dict, dict]] = {}

    for fill in fills:
        result = detector.classify_fill(
            fill, wallet.get("account_value"), settings.min_notional_usd, settings.min_notional_pct_of_account
        )
        key = (fill["hash"], addr, fill["coin"])
        rows.append({
            "wallet": addr,
            "coin": fill["coin"],
            "side": fill["side"],
            "sz": float(fill["sz"]),
            "px": float(fill["px"]),
            "dir": fill.get("dir"),
            "closed_pnl": float(fill.get("closedPnl") or 0),
            "start_position": float(fill.get("startPosition") or 0),
            "fee": float(fill.get("fee") or 0),
            "fill_time": int(fill["time"]),
            "tx_hash": fill["hash"],
            "is_large": 1 if result["is_large"] else 0,
            "is_bias_flip": 1 if result["is_bias_flip"] else 0,
            "notional_usd": result["notional_usd"],
            "received_at": now,
        })
        results_by_key[key] = (fill, result)
        max_fill_time = max(max_fill_time, int(fill["time"]))

    inserted_keys = db.insert_fills_bulk(rows)
    for key in inserted_keys:
        fill, result = results_by_key[key]
        if result["should_alert"]:
            on_alert(wallet, fill, result)

    if max_fill_time:
        db.set_last_fill_time(addr, max_fill_time)
    return len(inserted_keys)


def _now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def run_poll_cycle(db: Database, on_alert: Callable[[dict, dict, dict], None]) -> dict:
    now = datetime.now(timezone.utc).strftime(TS_FORMAT)
    # Excluye las wallets 'high_frequency' (market makers/bots) — ver
    # db.active_wallets_for_polling y leaderboard.classify_trading_style.
    wallets = db.active_wallets_for_polling()
    if not wallets:
        db.record_run(now, "fills_poll", ok=True, detail="sin wallets activas todavía", error=None)
        return {"ok": True, "note": "sin wallets activas todavía"}

    total_new = 0
    errors: dict[str, str] = {}
    with httpx.Client() as client:
        for wallet in wallets:
            try:
                total_new += poll_wallet(db, client, wallet, on_alert)
            except Exception as e:  # noqa: BLE001 — una wallet caída no frena al resto
                logger.exception("polling de %s falló", wallet["address"])
                errors[wallet["address"]] = str(e)

    ok = not errors
    db.record_run(
        now, "fills_poll", ok=ok,
        detail=f"{total_new} fills nuevos de {len(wallets)} wallets",
        error=str(errors) if errors else None,
    )
    return {"ok": ok, "new_fills": total_new, "wallets_polled": len(wallets), "errors": errors}
