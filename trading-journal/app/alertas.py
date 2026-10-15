"""
Avisos de disciplina por Telegram.

Manda UN mensaje cuando una operación cierra con una pérdida mayor al umbral
del plan. No manda nada más: ni resúmenes diarios, ni operaciones ganadoras, ni
recordatorios. Un canal que avisa de todo deja de leerse, y entonces tampoco
avisa de lo que importa.

Reusa el bot que ya tiene la VM. Sin credenciales, todo esto se saltea en
silencio: no está configurado, no es un error.
"""

from __future__ import annotations

import logging
from typing import Optional

import httpx

from .config import settings

logger = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org"


def _formato_usdt(v: float) -> str:
    return f"{v:+,.2f}".replace(",", "@").replace(".", ",").replace("@", ".")


def mensaje_perdida(trade: dict) -> str:
    """El texto del aviso. Dice qué pasó y cuánto costó, sin adjetivos."""
    r = trade.get("r_real")
    duracion_h = (trade.get("duration_sec") or 0) / 3600

    lineas = [
        "⚠️ <b>Stop no respetado</b>",
        "",
        f"<b>{trade.get('symbol')}</b> {trade.get('side')}"
        + (f" {trade.get('leverage')}x" if trade.get("leverage") else ""),
        f"Resultado: <b>{_formato_usdt(trade.get('net_pnl') or 0)} USDT</b>"
        + (f"  ({r:+.2f}R)" if r is not None else ""),
        f"Duración: {duracion_h:.1f} h",
    ]

    if trade.get("entry_price") and trade.get("close_price"):
        lineas.append(
            f"Entrada {trade['entry_price']:,.4f} → salida {trade['close_price']:,.4f}"
        )

    lineas += [
        "",
        f"El plan permite hasta {settings.max_loss_r}R de pérdida por operación.",
    ]

    otras = [a for a in (trade.get("alertas") or []) if a != "stop_no_respetado"]
    if otras:
        from .plan import ETIQUETAS
        lineas.append("También: " + ", ".join(ETIQUETAS.get(a, a) for a in otras))

    return "\n".join(lineas)


def enviar(texto: str) -> bool:
    """Manda el mensaje. Devuelve si se pudo; nunca tira."""
    if not settings.has_telegram:
        return False

    try:
        with httpx.Client(timeout=15) as client:
            r = client.post(
                f"{TELEGRAM_API}/bot{settings.telegram_bot_token}/sendMessage",
                json={
                    "chat_id": settings.telegram_chat_id,
                    "text": texto,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
            )
        if r.status_code != 200:
            # Sin el cuerpo completo: puede traer de vuelta el token.
            logger.warning("Telegram respondió %s", r.status_code)
            return False
        return True
    except Exception as e:  # noqa: BLE001 — una alerta caída no tumba el sync
        logger.warning("No se pudo avisar por Telegram: %s", type(e).__name__)
        return False


def avisar_perdidas(db, trades: list[dict]) -> int:
    """
    Avisa por las operaciones que rompieron el stop y todavía no se avisaron.

    El registro de "ya avisada" va en la base y no en memoria: el contenedor se
    reinicia, y sin eso cada reinicio volvería a mandar los avisos de todo el
    historial.
    """
    if not settings.has_telegram:
        return 0

    from .plan import STOP_NO_RESPETADO

    enviados = 0
    for t in trades:
        if STOP_NO_RESPETADO not in (t.get("alertas") or []):
            continue
        if db.ya_avisado(t["id"], STOP_NO_RESPETADO):
            continue

        if enviar(mensaje_perdida(t)):
            db.marcar_avisado(t["id"], STOP_NO_RESPETADO)
            enviados += 1

    if enviados:
        logger.info("avisos de disciplina enviados: %d", enviados)
    return enviados
