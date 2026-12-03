"""
Snapshots de posiciones abiertas por wallet (`clearinghouseState`) y el
consenso agregado por activo.

=== POR QUÉ EL CONSENSO SE PARTE EN DOS GRUPOS ===

Medido en vivo el 2026-09-09 sobre las wallets del top con posiciones
abiertas: las 6 más grandes estaban **100% cortas** en todo su libro, habían
cobrado entre $0.9M y $44.9M de funding acumulado, y estaban PERDIENDO en
precio (una de ellas, -$53.4M de PnL no realizado sobre $599M de notional
corto).

Eso no es una opinión bajista: es **carry de funding** — vender el perpetuo
para cobrar la tasa, típicamente cubierto con spot que desde `clearinghouseState`
no se ve. Sumar ese notional a un "consenso" y mostrar "el 98% del dinero
está corto en BTC" induciría exactamente la lectura equivocada: que el smart
money apuesta a la baja, cuando en realidad está cobrando una tasa y le da
igual la dirección.

Por eso cada libro se clasifica antes de agregar:

- `carry`: casi todo el notional de un solo lado Y muchas posiciones
  distintas (umbrales en config). Se muestra aparte y etiquetado, nunca
  mezclado con lo direccional.
- `directional`: libros mixtos o chicos, donde un corto sí puede ser una
  postura direccional.
- `flat`: sin posiciones abiertas.

Las wallets de alta frecuencia (market makers) no se consultan siquiera: su
libro es inventario, ni carry ni dirección.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from datetime import datetime, timezone

import httpx

from .config import INFO_URL, settings
from .db import Database

logger = logging.getLogger(__name__)
TS_FORMAT = "%Y-%m-%d %H:%M:%S"


# ── Lógica pura (sin red ni DB, testeable aislado) ──────────────────────────

def classify_book(
    long_usd: float,
    short_usd: float,
    n_positions: int,
    one_sided_pct: float,
    min_positions: int,
) -> str:
    """'flat' | 'carry' | 'directional'. Ver el docstring del módulo."""
    total = long_usd + short_usd
    if n_positions == 0 or total <= 0:
        return "flat"
    concentration = max(long_usd, short_usd) / total
    if concentration >= one_sided_pct and n_positions >= min_positions:
        return "carry"
    return "directional"


def summarize_positions(positions: list[dict]) -> dict:
    """
    `positions`: lista de dicts ya normalizados (szi, position_value_usd,
    unrealized_pnl, cum_funding). Devuelve los totales del libro.
    """
    long_usd = sum(p["position_value_usd"] for p in positions if p["szi"] > 0)
    short_usd = sum(p["position_value_usd"] for p in positions if p["szi"] < 0)
    return {
        "long_usd": long_usd,
        "short_usd": short_usd,
        "n_positions": len(positions),
        "unrealized_pnl": sum(p["unrealized_pnl"] or 0 for p in positions),
        # En la API de Hyperliquid, `cumFunding` NEGATIVO significa que la
        # wallet RECIBIÓ funding neto. Se invierte el signo acá para que el
        # campo se lea sin trampa: positivo = cobró.
        "funding_collected": -sum(p["cum_funding"] or 0 for p in positions),
    }


def aggregate_consensus(wallet_books: list[dict]) -> list[dict]:
    """
    `wallet_books`: [{wallet, book_style, positions: [...]}]. Devuelve una
    fila por activo, con los dos grupos (`directional` y `carry`) separados
    y nunca sumados entre sí.

    Se guarda además `top_wallet_share`: qué fracción del notional
    direccional de ese activo viene de UNA sola wallet. Sin eso, "5 ballenas
    cortas en BTC" puede ser en realidad una ballena grande y cuatro
    testimoniales — y se leería como consenso cuando no lo es.
    """
    per_coin: dict[str, dict] = defaultdict(
        lambda: {
            "dir_long_usd": 0.0, "dir_short_usd": 0.0, "dir_n_long": 0, "dir_n_short": 0,
            "carry_short_usd": 0.0, "carry_long_usd": 0.0, "carry_n": 0,
            "_dir_by_wallet": defaultdict(float),
        }
    )

    for book in wallet_books:
        style = book["book_style"]
        for p in book["positions"]:
            coin = p["coin"]
            val = p["position_value_usd"]
            entry = per_coin[coin]
            if style == "carry":
                if p["szi"] > 0:
                    entry["carry_long_usd"] += val
                else:
                    entry["carry_short_usd"] += val
                entry["carry_n"] += 1
            elif style == "directional":
                if p["szi"] > 0:
                    entry["dir_long_usd"] += val
                    entry["dir_n_long"] += 1
                else:
                    entry["dir_short_usd"] += val
                    entry["dir_n_short"] += 1
                entry["_dir_by_wallet"][book["wallet"]] += val

    out = []
    for coin, e in per_coin.items():
        dir_total = e["dir_long_usd"] + e["dir_short_usd"]
        by_wallet = e.pop("_dir_by_wallet")
        top_share = (max(by_wallet.values()) / dir_total) if dir_total > 0 and by_wallet else None
        out.append({
            "coin": coin,
            "dir_long_usd": e["dir_long_usd"],
            "dir_short_usd": e["dir_short_usd"],
            "dir_n_long": e["dir_n_long"],
            "dir_n_short": e["dir_n_short"],
            "dir_total_usd": dir_total,
            "dir_net_usd": e["dir_long_usd"] - e["dir_short_usd"],
            # None (no 0.5) cuando no hay notional direccional: "no hay dato"
            # es distinto de "está equilibrado".
            "dir_pct_short": (e["dir_short_usd"] / dir_total) if dir_total > 0 else None,
            "top_wallet_share": top_share,
            "carry_long_usd": e["carry_long_usd"],
            "carry_short_usd": e["carry_short_usd"],
            "carry_n_positions": e["carry_n"],
        })
    out.sort(key=lambda r: (r["dir_total_usd"], r["carry_short_usd"] + r["carry_long_usd"]), reverse=True)
    return out


# ── Orquestación con I/O ─────────────────────────────────────────────────────

# Entre wallets: con la muestra ampliada son ~200 pedidos por ciclo y comparten el límite por IP con el polling de fills.
PAUSA_ENTRE_WALLETS_S = 0.15
PAUSA_429_S = 3.0


def _normalize(raw: dict) -> dict:
    p = raw["position"]
    return {
        "coin": p["coin"],
        "szi": float(p["szi"]),
        "position_value_usd": float(p.get("positionValue") or 0),
        "entry_px": float(p["entryPx"]) if p.get("entryPx") else None,
        "unrealized_pnl": float(p.get("unrealizedPnl") or 0),
        "leverage": float((p.get("leverage") or {}).get("value") or 0) or None,
        "liquidation_px": float(p["liquidationPx"]) if p.get("liquidationPx") else None,
        "cum_funding": float((p.get("cumFunding") or {}).get("allTime") or 0),
    }


def solo_btc(positions: list[dict]) -> list[dict]:
    """Sólo la posición de BTC (el perpetuo se llama 'BTC' en Hyperliquid)."""
    return [p for p in positions if p["coin"] == "BTC"]


def fetch_positions(client: httpx.Client, wallet: str) -> tuple[float, list[dict]]:
    r = client.post(INFO_URL, json={"type": "clearinghouseState", "user": wallet}, timeout=20.0)
    if r.status_code == 429:
        # El límite de la API es por IP y se comparte con el polling de fills: una espera corta y UN reintento, no un lazo.
        time.sleep(PAUSA_429_S)
        r = client.post(INFO_URL, json={"type": "clearinghouseState", "user": wallet}, timeout=20.0)
    r.raise_for_status()
    d = r.json()
    perps_av = float((d.get("marginSummary") or {}).get("accountValue") or 0)
    return perps_av, [_normalize(ap) for ap in d.get("assetPositions", [])]


def run_positions_cycle(db: Database) -> dict:
    now = datetime.now(timezone.utc).strftime(TS_FORMAT)
    # Mismas wallets que el polling de fills: las de alta frecuencia quedan
    # afuera porque su libro es inventario de market making, ni carry ni
    # dirección — mezclarlo con cualquiera de los dos grupos sería ruido.
    # MÁS la muestra ampliada (sólo posiciones): sólo este ciclo las junta; ni los fills ni las alertas las ven.
    wallets = db.wallets_para_posiciones(settings.btc_revisar_por_ciclo if settings.muestra_btc_n > 0 else None)
    if not wallets:
        db.record_run(now, "positions_poll", ok=True, detail="sin wallets activas todavía", error=None)
        return {"ok": True, "note": "sin wallets activas todavía"}

    n_with_positions = 0
    errors: dict[str, str] = {}
    with httpx.Client() as client:
        for i, w in enumerate(wallets):
            addr = w["address"]
            if i:
                time.sleep(PAUSA_ENTRE_WALLETS_S)
            try:
                perps_av, positions = fetch_positions(client, addr)
                summary = summarize_positions(positions)
                style = classify_book(
                    summary["long_usd"], summary["short_usd"], summary["n_positions"],
                    settings.carry_one_sided_pct, settings.carry_min_positions,
                )
                if w.get("solo_btc"):
                    # Muestra de sólo BTC: el estilo (carry/direccional) sale del libro ENTERO, pero se guarda sólo BTC y los totales de lo guardado.
                    positions = solo_btc(positions)
                    summary = summarize_positions(positions)
                    db.marcar_btc(addr, bool(positions), now)
                    if not positions:
                        continue                  # sin BTC no hay nada que mostrar ni que guardar
                if positions:
                    n_with_positions += 1
                db.save_wallet_positions(
                    snapshot_at=now, wallet=addr, perps_account_value=perps_av,
                    book_style=style, summary=summary, positions=positions,
                )
            except Exception as e:  # noqa: BLE001 — una wallet caída no frena al resto
                logger.exception("snapshot de posiciones de %s falló", addr)
                errors[addr] = str(e)

    deleted = db.prune_old_positions(settings.positions_retention_days, settings.archive_dir)
    ok = not errors
    db.record_run(
        now, "positions_poll", ok=ok,
        detail=f"{n_with_positions} de {len(wallets)} wallets con posiciones abiertas"
               + (f" ({deleted} filas viejas archivadas y purgadas)" if deleted else ""),
        error=str(errors) if errors else None,
    )
    return {
        "ok": ok, "wallets_polled": len(wallets),
        "with_positions": n_with_positions, "errors": errors,
    }
