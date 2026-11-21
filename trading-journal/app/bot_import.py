"""
Los trades del LIQ-Bot en el Journal, como referencia para revisarlos.

QUÉ ES Y QUÉ NO
---------------
El bot no se toca: este módulo sólo LEE un archivo de intercambio
(`bot_trades_feed.json`) que un cron del host genera a partir de `bot_trades.json`
y que el contenedor monta de sólo lectura. Nada de lo que pasa acá puede mover al
bot, al motor ni a las sombras.

DOS CUENTAS SEPARADAS
---------------------
  * "LIQ-Bot (Bybit demo)": los trades LIVE, ejecutados de verdad en la cuenta demo
    de Bybit. Su PnL es el del exchange.
  * "LIQ-Bot (simulado)": los VIRTUAL y PAPER, que nunca tocaron un exchange. Su PnL
    es R neto x riesgo planeado. Mezclarlos con los reales mentiría sobre qué pasó
    de verdad, por eso nunca comparten cuenta.

R PROPIO, NO EL DEL PLAN MANUAL
-------------------------------
El Journal mide la disciplina de OPERAR A MANO con un R fijo (1R = 200 USDT) y
umbrales del usuario (1,2R de pérdida máxima, R:R 3, 2 h). Nada de eso aplica al
bot: su R es el riesgo de cada trade (varía) y una pérdida de -1,28R por comisiones
es normal, no "un stop no respetado". Por eso los trades del bot usan su propio R
neto y NO pasan por la evaluación de disciplina (ver plan.evaluar).

TELEGRAM NO SE TOCA
-------------------
Este módulo no importa ni llama a alertas.py. Además, cada trade importado queda
registrado como "ya avisado": aunque algún día cambiara la evaluación, el Journal
no tiene por dónde mandar un mensaje por un trade del bot.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .config import settings
from .db import Database
from .plan import EXCHANGE_BOT, STOP_NO_RESPETADO

logger = logging.getLogger(__name__)

CUENTA_REAL = "LIQ-Bot (Bybit demo)"
CUENTA_SIMULADA = "LIQ-Bot (simulado)"
MODOS_REALES = {"LIVE"}
FORMATO = 1
# El cron del host genera el feed cada 5 minutos. Si pasa de esto, algo dejó de correr y la pantalla de Cuentas lo dice.
FEED_VENCIDO_MIN = 30


def _num(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def _dt(valor) -> Optional[datetime]:
    """'2026-11-20T15:10:14Z' -> datetime UTC (naive). None si no se puede leer."""
    if not valor:
        return None
    try:
        return datetime.strptime(valor, "%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return None


def es_real(trade: dict) -> bool:
    return trade.get("modo") in MODOS_REALES


def normalizar(t: dict, account_id: int) -> Optional[dict]:
    """
    Un trade cerrado del bot -> una fila de journal_trades. None si no se puede
    representar con honestidad (no se inventan datos: se omite y se cuenta).
    """
    if t.get("estado") != "cerrado":
        return None
    enlace = t.get("order_link_id")
    lado = {"long": "LONG", "short": "SHORT"}.get(str(t.get("side") or "").lower())
    abierto = _dt(t.get("llenado_at")) or _dt(t.get("abierto_at"))
    cerrado = _dt(t.get("cerrado_at"))
    if not enlace or not t.get("symbol") or not lado or not abierto or not cerrado:
        return None

    riesgo = _num(t.get("riesgo_usd"))
    r = _num(t.get("r_multiple"))
    if es_real(t):
        neto = _num(t.get("pnl_usd"))          # el PnL del exchange, tal cual
    else:
        neto = _num(t.get("pnl_usd"))
        if neto is None and r is not None and riesgo is not None:
            neto = round(r * riesgo, 4)        # simulado: R neto x riesgo planeado
    if neto is None:
        return None

    margen, nocional = _num(t.get("margen_usd")), _num(t.get("notional_usd"))
    apalancamiento = int(round(nocional / margen)) if margen and nocional else None
    objetivos = t.get("targets") or []
    meta = {
        "modo": t.get("modo"), "simulado": not es_real(t), "motivo_cierre": t.get("motivo_cierre"),
        "config_version": t.get("config_version"), "variante": t.get("variante_activa"),
        "entorno": t.get("entorno"), "rr_planeado": _num(t.get("rr_planeado")),
    }
    return {
        "id": f"{EXCHANGE_BOT}:{enlace}",
        "account_id": account_id,
        "exchange": EXCHANGE_BOT,
        "position_id": enlace,
        "symbol": t["symbol"],
        "side": lado,
        "leverage": apalancamiento,
        "margin_mode": None,
        "qty": _num(t.get("qty_cerrada")) or _num(t.get("qty")),
        "entry_price": _num(t.get("entry")),
        "close_price": _num(t.get("salida")),
        # El PnL del bot ya es NETO (comisiones y deslizamiento incluidos): no hay un bruto ni un desglose que inventar.
        "realized_pnl": neto,
        "fee": None, "funding": None, "gross_pnl": None, "fee_maker": None, "fee_taker": None,
        "net_pnl": neto,
        "liq_qty": None,
        "opened_at": abierto.strftime("%Y-%m-%d %H:%M:%S"),
        "closed_at": cerrado.strftime("%Y-%m-%d %H:%M:%S"),
        "duration_sec": max(0, int((cerrado - abierto).total_seconds())),
        "risk_usd": riesgo,
        "r_neto": r,
        "plan_stop": _num(t.get("stop")),
        "plan_target": _num(objetivos[0]) if objetivos else None,
        "bot_setup": t.get("setup"),
        "bot_meta": json.dumps(meta, ensure_ascii=False, sort_keys=True),
    }


def leer_feed(ruta: Path) -> Optional[dict]:
    """El feed ya validado, o None si el archivo no existe. Lanza ValueError si existe pero no sirve."""
    try:
        crudo = Path(ruta).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        feed = json.loads(crudo)
    except ValueError as e:
        raise ValueError(f"feed ilegible: {e}") from e
    if not isinstance(feed, dict) or feed.get("formato") != FORMATO or not isinstance(feed.get("trades"), list):
        raise ValueError(f"feed con formato inesperado (se esperaba formato {FORMATO})")
    return feed


def importar(db: Database, ruta: Optional[str] = None, ahora: Optional[float] = None) -> dict:
    """
    Una pasada: lee el feed y deja los trades del bot en sus dos cuentas. Nunca tira.

    Sin archivo de feed no hace nada y no es un error (el servicio puede correr sin el bot).
    """
    ruta = Path(ruta or settings.bot_feed_path)
    try:
        feed = leer_feed(ruta)
    except (ValueError, OSError) as e:
        logger.warning("feed del bot no se pudo leer: %s", e)
        return {"ok": False, "error": str(e)}
    if feed is None:
        return {"ok": True, "skipped": True, "motivo": "no hay feed del bot"}

    por_cuenta: dict[str, list[dict]] = {CUENTA_REAL: [], CUENTA_SIMULADA: []}
    omitidos = 0
    for t in feed["trades"]:
        if not isinstance(t, dict) or t.get("estado") != "cerrado":
            continue
        por_cuenta[CUENTA_REAL if es_real(t) else CUENTA_SIMULADA].append(t)

    ahora = time.time() if ahora is None else ahora
    generado = _dt(feed.get("generado_at"))
    edad_min = None
    if generado is not None:
        edad_min = (ahora - generado.replace(tzinfo=timezone.utc).timestamp()) / 60
    vencido = edad_min is None or edad_min > FEED_VENCIDO_MIN
    aviso = None
    if vencido:
        aviso = ("el feed del bot no tiene fecha" if edad_min is None
                 else f"el feed del bot está desactualizado ({edad_min:.0f} min): el cron del host dejó de correr")

    resultado = {}
    nuevas_total = 0
    for etiqueta, trades in por_cuenta.items():
        if not trades:
            continue
        cuenta_id = db.ensure_account(EXCHANGE_BOT, etiqueta)
        filas = []
        for t in trades:
            fila = normalizar(t, cuenta_id)
            if fila is None:
                omitidos += 1
            else:
                filas.append(fila)
        nuevas = db.upsert_bot_trades(filas)
        # Candado contra Telegram: un trade del bot nunca figura como "pendiente de avisar".
        db.marcar_avisados([f["id"] for f in filas], STOP_NO_RESPETADO)
        db.mark_sync(cuenta_id, error=aviso)
        resultado[etiqueta] = {"recibidos": len(trades), "importados": len(filas), "nuevos": nuevas}
        nuevas_total += nuevas

    if omitidos:
        logger.warning("trades del bot omitidos por no poder representarse con honestidad: %d", omitidos)
    return {"ok": not vencido, "cuentas": resultado, "nuevos": nuevas_total, "omitidos": omitidos,
            "feed_edad_min": None if edad_min is None else round(edad_min, 1), **({"error": aviso} if aviso else {})}
