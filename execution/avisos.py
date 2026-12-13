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

LA EXCEPCIÓN: la PAUSA por pérdida (`pausa_por_perdida_una_vez`). El ciclo corre cada
15 minutos y mientras la pausa dura (todo el día, o la semana) el bot la
re-detecta en cada pasada: mandar el aviso cada vez eran ~96 mensajes iguales por día, que no
informan nada (2026-11-19). Se avisa UNA vez por episodio: si cambia QUÉ la
causa (otro motivo) vuelve a avisar; si la pausa se levanta y llega otra, también.
Los números que cambian en cada ciclo (R, capital) no cuentan como un episodio nuevo.
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
from pathlib import Path
from typing import Callable, Dict, List, Optional

import requests

logger = logging.getLogger(__name__)

TOKEN = os.environ.get("LIQ_TELEGRAM_BOT_TOKEN") or ""
CHAT = os.environ.get("LIQ_TELEGRAM_CHAT_ID") or ""
NOMBRE_INSTANCIA = (os.environ.get("BOT_NOMBRE") or "").strip()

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
    # La instancia paralela del bot real (BOT_NOMBRE=REAL) marca sus mensajes para no confundirlos con los del bot demo.
    if NOMBRE_INSTANCIA:
        texto = f"[{NOMBRE_INSTANCIA}] {texto}"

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


def _fila(titulo: str, valor: str) -> str:
    """Una fila del recuadro: el título ocupa 10 columnas y el valor queda alineado."""
    return f"{titulo:<10}{valor}"


def _caja(filas) -> str:
    """El recuadro de Telegram: un bloque <pre> (monoespaciado, con fondo propio). El contenido se escapa."""
    return "<pre>" + html.escape("\n".join(filas)) + "</pre>"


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

    # Plantilla en recuadro: el encabezado en negrita y las cifras alineadas en un bloque monoespaciado.
    caja = [
        _fila("Entrada", f"{señal.get('entry')} ({señal.get('entry_type')})"),
        _fila("Stop", f"{señal.get('stop')}" + (f"  (-{tam.get('distancia_stop_pct')}%)" if tam.get("distancia_stop_pct") is not None else "")),
        _fila("Objetivo", f"{(señal.get('targets') or [None])[0]}  R:R {señal.get('rr')}"),
    ]
    if tam:
        caja.append(_fila("Riesgo", f"{tam.get('riesgo_usd')} USD ({tam.get('riesgo_pct_capital')}%)"))
        caja.append(_fila("Tamaño", f"{tam.get('cantidad')} · {tam.get('notional_usd')} USD"))
        caja.append(_fila("Margen", f"{tam.get('margen_usd')} USD ({tam.get('margen_pct_capital')}%)"))
    if vol.get("atr_pct") is not None:
        ajuste = " ajustado" if vol.get("ajustado") else ""
        caja.append(_fila("ATR 15m", f"{vol['atr_pct']}% · stop {vol.get('stop_en_atr')} ATR{ajuste}"))

    lineas = [f"<b>{etiqueta}</b> · <b>{señal.get('symbol')}</b> {_lado(señal.get('side', ''))} · Setup {señal.get('setup')}",
              _caja(caja)]

    sc = ctx.get("scorecard") or {}
    if sc.get("veredicto"):
        lineas.append(f"scorecard {señal.get('setup')}: {sc['veredicto']} (n efectivo {sc.get('n_efectivo')})")
    conf = señal.get("confluences") or []
    if conf:
        lineas.append("confluencias: " + html.escape(", ".join(
            f"{c.get('nombre')}{'' if c.get('suma') else ' [no suma]'}" if isinstance(c, dict) else str(c) for c in conf)))
    if resultado.get("degradado"):
        lineas.append(f"⚠️ bajó a PAPER: {html.escape(str(resultado.get('motivo')))}")
    if resultado.get("orden_id"):
        lineas.append(f"<code>{html.escape(str(resultado['orden_id']))}</code>")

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
    pnl = cambio.get("pnl_usd")
    monto = f"{pnl:+,.2f} USD  ({r:+.2f}R)" if isinstance(pnl, (int, float)) else f"{r:+.2f}R"
    caja = [_fila("Resultado", monto)]
    if cambio.get("entry") is not None and cambio.get("salida") is not None:
        caja.append(_fila("Entrada", f"{cambio['entry']}"))
        caja.append(_fila("Salida", f"{cambio['salida']}"))
    caja.append(_fila("Motivo", str(motivo)))
    return _mandar(f"{icono} <b>{simbolo}</b> {_lado(cambio.get('side', ''))} · Setup {setup}\n{_caja(caja)}")


_NUMEROS = re.compile(r"[-+]?\d+(?:[.,]\d+)?")


def _unicos_path() -> Path:
    """Dónde se recuerda lo ya avisado. Se lee LIQ_DATA_DIR en cada uso (los tests lo cambian)."""
    return Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector"))) / "bot_avisos_unicos.json"


def _leer_unicos() -> Dict:
    try:
        d = json.loads(_unicos_path().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001  (no existe o está dañado: se parte de cero y, como mucho, se avisa una vez de más)
        return {}


def _guardar_unicos(d: Dict) -> None:
    ruta = _unicos_path()
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, ruta)                     # atómico: un corte a mitad no deja el archivo a medias


def avisar_una_vez(clave: str, huella: str, enviar: Callable[[], bool]) -> bool:
    """
    Manda `enviar()` sólo si la huella de `clave` cambió desde la última vez que se avisó con éxito.
    Si el envío falla (Telegram caído, sin configurar) NO se recuerda: se reintenta en el próximo ciclo,
    así un corte de red no hace perder el aviso.
    """
    estado = _leer_unicos()
    if estado.get(clave) == huella:
        return False
    if not enviar():
        return False
    estado[clave] = huella
    _guardar_unicos(estado)
    return True


def olvidar_aviso(clave: str) -> None:
    """La condición terminó: el próximo episodio vuelve a avisar."""
    estado = _leer_unicos()
    if clave in estado:
        del estado[clave]
        _guardar_unicos(estado)


def huella_pausa(estado: Dict) -> str:
    """Qué pausa es, sin los números: 'pérdida diaria -6.20R (tope -3.0R)' y '... -6.80R ...' son el mismo episodio."""
    motivos = estado.get("motivos") or ["sin motivo"]
    return " | ".join(sorted(_NUMEROS.sub("#", m) for m in motivos))


def pausa_por_perdida_una_vez(estado: Dict) -> bool:
    """El aviso de pausa, una vez por episodio (ver el docstring del módulo)."""
    return avisar_una_vez("pausa", huella_pausa(estado), lambda: pausa_por_perdida(estado))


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
