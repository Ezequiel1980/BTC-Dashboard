"""
Alertas por Telegram Bot API — mismo patrón ya usado en este repo: reusa el
bot de OpenClaw (credenciales copiadas a mano a un `.env` PROPIO de este
servicio, nunca se monta ni se lee `~/.openclaw/openclaw.json` desde el
contenedor — aislamiento entre stacks).

Dedup real: `collector.py` sólo llama a `send_alert` sobre un fill RECIÉN
insertado (nunca sobre uno ya visto, gracias al `UNIQUE(tx_hash, wallet,
coin)` de `rhwt_fills`) — un mismo fill nunca alerta dos veces, sin necesitar
un cooldown aparte.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import httpx

from .config import EXPLORER_ADDRESS_URL_BASE, settings
from .db import Database

logger = logging.getLogger(__name__)
TS_FORMAT = "%Y-%m-%d %H:%M:%S"


def _short_addr(addr: str) -> str:
    return f"{addr[:6]}…{addr[-4:]}"


def _reason_label(result: dict) -> str:
    if result["is_large"] and result["is_bias_flip"]:
        return "movimiento grande + cambio de sesgo"
    if result["is_bias_flip"]:
        return "cambio de sesgo"
    return "movimiento grande"


def _format_message(wallet: dict, fill: dict, result: dict) -> str:
    addr = wallet["address"]
    side_label = "compra" if fill["side"] == "B" else "venta"
    pnl = float(fill.get("closedPnl") or 0)
    pnl_line = f"PnL cerrado: {'+' if pnl >= 0 else ''}${pnl:,.2f}\n" if pnl else ""
    account_value = wallet.get("account_value")
    pct_line = (
        f" ({result['notional_usd'] / account_value * 100:.1f}% de su cuenta)"
        if account_value else ""
    )

    return (
        f"🐋 Whale Tracker — {_reason_label(result)}\n"
        f"Wallet: {_short_addr(addr)} (rank #{wallet.get('rank')} por PnL histórico)\n"
        f"{fill['coin']}: {fill.get('dir') or side_label} — ${result['notional_usd']:,.0f}{pct_line}\n"
        f"{pnl_line}"
        f"{EXPLORER_ADDRESS_URL_BASE}{addr}\n\n"
        f"Candidato de research, no una recomendación de trading."
    )


def send_alert(db: Database, wallet: dict, fill: dict, result: dict) -> bool:
    text = _format_message(wallet, fill, result)
    ok = _send_telegram(text)
    db.insert_alert(
        wallet=wallet["address"],
        coin=fill["coin"],
        tx_hash=fill["hash"],
        reason=_reason_label(result),
        notional_usd=result["notional_usd"],
        sent_ok=1 if ok else 0,
        sent_at=datetime.now(timezone.utc).strftime(TS_FORMAT),
    )
    return ok


def _send_telegram(text: str) -> bool:
    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        logger.warning("Sin HLWT_TELEGRAM_BOT_TOKEN/HLWT_TELEGRAM_CHAT_ID configurados — no se pudo avisar")
        return False
    try:
        r = httpx.post(
            f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage",
            json={"chat_id": settings.telegram_chat_id, "text": text},
            timeout=10.0,
        )
        r.raise_for_status()
        return True
    except Exception as e:  # noqa: BLE001 — un fallo de Telegram nunca tira el ciclo
        # Sin traceback ni mensaje: el de httpx (raise_for_status) trae la URL completa, con el token del bot.
        logger.warning("falló el envío a Telegram (%s)", type(e).__name__)
        return False
