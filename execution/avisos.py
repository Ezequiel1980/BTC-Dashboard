"""
Avisos a Telegram. Tres tipos, con criterios distintos de cuándo mandar.

    SEÑAL      una señal pasó las reglas y se colocó (o se simuló).
    ALARMA     el kill switch disparó, o un setup bajó de LIVE a PAPER.
    RESUMEN    una vez al día: qué pasó, qué se midió, qué sigue sin evidencia.

LO QUE NO SE AVISA
------------------
Las señales rechazadas no generan aviso. Son ~20 símbolos cada 15 minutos; si
cada rechazo mandara un mensaje, serían cientos por día y en una semana nadie
los leería — incluido el aviso que importaba. Los rechazos quedan en
`bot_decisiones.jsonl` y en el resumen diario, que es donde se los revisa.

Las alarmas se mandan SIEMPRE, incluso repetidas. Un kill switch que disparó
dos veces es información; agruparlo para no molestar es cómo se pierde el
segundo aviso.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Dict, List, Optional

import requests

logger = logging.getLogger(__name__)

TOKEN = os.environ.get("LIQ_TELEGRAM_BOT_TOKEN") or ""
CHAT = os.environ.get("LIQ_TELEGRAM_CHAT_ID") or ""

TELEGRAM_API = "https://api.telegram.org"


_TOKEN_EN_URL = re.compile(r"bot\d{6,}:[A-Za-z0-9_-]{20,}")


def sin_token(texto) -> str:
    """El texto sin el token del bot: `requests` mete la URL completa (`/bot<token>/sendMessage`) en sus errores."""
    t = _TOKEN_EN_URL.sub("bot<oculto>", str(texto))
    return t.replace(TOKEN, "<oculto>") if TOKEN else t


def _mandar(texto: str) -> bool:
    """
    Manda un mensaje. Un fallo se registra pero no interrumpe nada.

    Que Telegram esté caído no es razón para no operar ni para frenar el bot:
    el aviso es para la persona, la decisión ya la tomó el código.
    """
    if not (TOKEN and CHAT):
        logger.info(f"[sin Telegram configurado] {texto[:200]}")
        return False

    try:
        r = requests.post(
            f"{TELEGRAM_API}/bot{TOKEN}/sendMessage",
            json={"chat_id": CHAT, "text": texto,
                  "parse_mode": "HTML", "disable_web_page_preview": True},
            timeout=20,
        )
        if r.status_code != 200:
            logger.warning(f"Telegram devolvió {r.status_code}: {r.text[:200]}")
            return False
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo avisar por Telegram: {sin_token(e)}")
        return False


def _lado(side: str) -> str:
    return "LONG" if side == "long" else "SHORT"


def señal_colocada(señal: Dict, resultado: Dict) -> bool:
    """
    Aviso de una señal que se ejecutó o se simuló.

    Incluye el modo bien visible: un mensaje de PAPER que se lee como LIVE es
    exactamente el malentendido que hay que evitar cuando alguien mira el
    teléfono a las tres de la mañana.
    """
    modo = resultado.get("modo", "?")
    etiqueta = {
        "LIVE": "🔴 LIVE",
        "PAPER": "📄 PAPER",
        "OFF": "⚪ OFF",
    }.get(modo, modo)

    entorno = resultado.get("entorno") or os.environ.get("BYBIT_ENV", "demo")
    if modo == "LIVE" and entorno != "mainnet":
        etiqueta = f"🟡 DEMO ({entorno})"

    ctx = señal.get("context") or {}
    tam = ctx.get("tamaño") or {}
    vol = ctx.get("volatilidad") or {}

    lineas = [
        f"<b>{etiqueta}</b> · {señal.get('symbol')} · Setup {señal.get('setup')}",
        f"{_lado(señal.get('side', ''))} · entrada {señal.get('entry')} "
        f"({señal.get('entry_type')})",
        f"stop {señal.get('stop')} · T1 {(señal.get('targets') or [None])[0]} "
        f"· R:R {señal.get('rr')}",
    ]

    if tam:
        lineas.append(f"cantidad {tam.get('cantidad')} · nocional "
                      f"{tam.get('notional_usd')} USD · margen "
                      f"{tam.get('margen_usd')} USD "
                      f"({tam.get('margen_pct_capital')}% del capital)")
        # El riesgo en USD va en cada aviso porque con margen fijo cambia de
        # trade en trade: 1R no vale lo mismo en dos operaciones distintas.
        lineas.append(f"1R = {tam.get('riesgo_usd')} USD "
                      f"({tam.get('riesgo_pct_capital')}% del capital) · "
                      f"stop a {tam.get('distancia_stop_pct')}%")

    if vol.get("atr_pct") is not None:
        ajuste = " (stop ajustado por ATR)" if vol.get("ajustado") else ""
        lineas.append(f"ATR 15m {vol['atr_pct']}% · stop a "
                      f"{vol.get('stop_en_atr')} ATR{ajuste}")

    # El estado del scorecard va en cada aviso a propósito: recuerda, en el
    # momento de mirar la operación, que el setup todavía no probó nada.
    sc = ctx.get("scorecard") or {}
    if sc.get("veredicto"):
        lineas.append(f"scorecard {señal.get('setup')}: {sc['veredicto']} "
                      f"(n efectivo {sc.get('n_efectivo')})")

    conf = señal.get("confluences") or []
    if conf:
        texto_conf = ", ".join(
            f"{c.get('nombre')}{'' if c.get('suma') else ' [no suma]'}"
            if isinstance(c, dict) else str(c)
            for c in conf
        )
        lineas.append(f"confluencias: {texto_conf}")

    if resultado.get("degradado"):
        lineas.append(f"⚠️ bajó a PAPER: {resultado.get('motivo')}")

    if resultado.get("orden_id"):
        lineas.append(f"orden {resultado['orden_id']}")

    return _mandar("\n".join(lineas))


def trade_cerrado(cambio: Dict) -> bool:
    """
    Aviso de un trade que terminó.

    Incluye el R y el motivo. Una orden que venció sin llenarse avisa igual,
    pero sin R: no fue una operación, y meterle 0R diluiría la expectativa con
    trades que nunca existieron.
    """
    r = cambio.get("r_multiple")
    simbolo = cambio.get("symbol")
    setup = cambio.get("setup")
    motivo = cambio.get("motivo") or cambio.get("a")

    if cambio.get("a") == "cancelado" or r is None:
        return _mandar(f"⚪ <b>{simbolo}</b> · Setup {setup} · {motivo} "
                       f"(no cuenta como operación)")

    icono = "🟢" if r > 0 else "🔴" if r < 0 else "⚪"
    return _mandar(f"{icono} <b>{simbolo}</b> · Setup {setup} · "
                   f"{_lado(cambio.get('side', ''))} cerrado por {motivo} · "
                   f"<b>{r:+.2f}R</b>")


def pausa_por_perdida(estado: Dict) -> bool:
    """
    Aviso de entradas pausadas por pérdida o drawdown.

    Dice explícitamente que se levanta sola, para que nadie vaya a la VM a
    buscar un freno que no hay que levantar. Confundirla con el kill switch es
    el malentendido más probable de los dos mecanismos.
    """
    cuerpo = [
        " · ".join(estado.get("motivos") or ["sin motivo"]),
        "",
        f"capital del bot: {estado.get('capital_bot')} USD "
        f"(máximo {estado.get('maximo_capital')})",
        f"día {estado.get('pnl_dia_pct')}% · semana "
        f"{estado.get('pnl_semana_pct')}% · drawdown "
        f"{estado.get('drawdown_pct')}%",
        "",
        "Las entradas nuevas quedan bloqueadas. Las posiciones abiertas siguen "
        "con su stop y su take profit.",
        "Esta pausa SE LEVANTA SOLA cuando la condición deja de cumplirse "
        "— no hay que reanudar nada a mano.",
    ]
    return alarma("Entradas pausadas", "\n".join(cuerpo))


def alarma(titulo: str, cuerpo: str) -> bool:
    lineas = [f"<b>🚨 {titulo}</b>", "", cuerpo]
    return _mandar("\n".join(lineas))


def kill_switch_disparo(estado: Dict) -> bool:
    d = estado.get("detalle") or {}
    cuerpo = [
        estado.get("motivo") or "sin motivo registrado",
        "",
        f"R hoy: {d.get('r_hoy', '?')} · R semana: {d.get('r_semana', '?')}",
    ]
    if d.get("equity_usd") is not None:
        cuerpo.append(f"equity: {d['equity_usd']} USD")
    cuerpo += ["", "El bot NO se reanuda solo. Revisá la cuenta en Bybit y levantalo con el botón "
                    "«Reanudar el bot» del panel (verifica el estado real antes), o a mano con:",
               "<code>python -m execution.cli reanudar</code>"]
    return alarma("KILL SWITCH — bot frenado", "\n".join(cuerpo))


def degradacion(cambios: List[Dict]) -> bool:
    if not cambios:
        return False
    cuerpo = "\n".join(f"• Setup {c['setup']}: {c['motivo']}" for c in cambios)
    return alarma("Setups bajados a PAPER",
                  cuerpo + "\n\nPerdieron el veredicto EDGE PROBABLE.")


def sesgo_direccional(detalle: Dict) -> bool:
    """
    Aviso de que todas las señales de la semana van para el mismo lado.

    No es un error del bot: puede ser un mercado en tendencia. Pero también es
    la firma de un filtro sesgado — el barrido por percentil de long_share ya
    produjo 16 longs y 0 shorts una vez, y nadie lo notó hasta que se buscó.
    Avisar es más barato que descubrirlo tres semanas después.
    """
    return alarma(
        "Todas las señales van al mismo lado",
        f"En los últimos {detalle.get('dias')} días: "
        f"{detalle.get('n')} señales, {detalle.get('pct')}% "
        f"{_lado(detalle.get('lado', ''))}.\n\n"
        f"Puede ser tendencia real o un filtro sesgado. Conviene revisar "
        f"si alguna regla está descartando un lado sistemáticamente."
    )


def resumen_diario(texto: str) -> bool:
    return _mandar(texto)


def configurado() -> bool:
    return bool(TOKEN and CHAT)
