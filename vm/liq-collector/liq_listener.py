#!/usr/bin/env python3
"""
Liquidation Listener - Binance BTC/USDT forceOrder WebSocket

Proceso de larga duración (systemd), separado de collector.py.
collector.py corre por cron cada 15 min y no puede mantener una conexión
WebSocket abierta entre ejecuciones; este daemon sí, y va apendeando cada
liquidación ejecutada a un archivo JSONL que collector.py lee al armar
el output.
"""

import json
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from websocket import WebSocketApp

BINANCE_WS = "wss://fstream.binance.com/ws/btcusdt@forceOrder"

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
EVENTS_PATH = DATA_DIR / "liq_events.jsonl"
LOG_PATH = DATA_DIR / "liq_listener.log"
DATA_DIR.mkdir(parents=True, exist_ok=True)

RETENTION_HOURS = 24  # cuánto histórico se conserva en el archivo
TRIM_EVERY_S = 3600   # cada cuánto se poda el archivo
SILENCE_WARN_S = 1800 # avisar si no llegó ninguna liquidación en 30 min

# Cuenta de eventos recibidos, para detectar el modo "conectado pero mudo"
_events_seen = 0

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(LOG_PATH, encoding="utf-8"), logging.StreamHandler()],
)
logger = logging.getLogger(__name__)


def append_event(event: dict):
    try:
        with open(EVENTS_PATH, "a") as f:
            f.write(json.dumps(event) + "\n")
        global _events_total
        _events_total += 1
    except Exception as e:
        logger.error(f"Error escribiendo evento: {e}")


def trim_old_events():
    """Borra del archivo eventos más viejos que RETENTION_HOURS."""
    if not EVENTS_PATH.exists():
        return
    cutoff = datetime.now(timezone.utc) - timedelta(hours=RETENTION_HOURS)
    kept = []
    try:
        with open(EVENTS_PATH) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                    ts = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
                    if ts >= cutoff:
                        kept.append(line)
                except Exception:
                    continue
        with open(EVENTS_PATH, "w") as f:
            f.write("\n".join(kept) + ("\n" if kept else ""))
        logger.info(f"Trim de eventos: {len(kept)} eventos retenidos")
    except Exception as e:
        logger.error(f"Error podando eventos: {e}")


def on_message(ws, message):
    try:
        data = json.loads(message)
        order = data.get("o")
        if not order:
            return
        # ap = precio promedio de EJECUCIÓN, z = cantidad efectivamente
        # llenada. El browser (binanceSocket.js) usa esos mismos campos; con
        # p/q acá, el mismo evento llegaba con números distintos por cada vía
        # y el dedup del frontend nunca lo reconocía como duplicado.
        precio = float(order.get("ap") or order["p"])
        cantidad = float(order.get("z") or order["q"])
        event = {
            "price": precio,
            "quantity": cantidad,
            "notional_usd": round(precio * cantidad, 2),
            "timestamp": datetime.fromtimestamp(data["E"] / 1000, timezone.utc)
                                 .strftime("%Y-%m-%dT%H:%M:%SZ"),
            # Binance manda BUY/SELL: una orden de VENTA forzada liquida a un
            # LARGO. Se normaliza al mismo vocabulario que OKX para que los
            # consumidores no tengan que saber de qué exchange vino.
            "side": "long" if order["S"] == "SELL" else "short",
            "exchange": "BINANCE",
            # El símbolo viaja SIEMPRE, también en BTC: sin él, el JSON de un
            # símbolo terminaba mostrando liquidaciones de otros.
            "symbol": order.get("s", "BTCUSDT"),
        }
        append_event(event)
        _registrar("binance", event)
        logger.info(
            f"liquidación Binance {event['symbol']}: {event['side']} "
            f"{event['quantity']} @ {event['price']}"
        )
    except Exception as e:
        logger.error(f"Error parseando mensaje: {e}")


def on_error(ws, error):
    logger.error(f"WebSocket error: {error}")


def on_close(ws, close_status_code, close_msg):
    logger.warning(f"WebSocket cerrado ({close_status_code}): {close_msg}")


def on_open(ws):
    _fuentes["binance"]["conectado"] = True
    logger.info("WebSocket conectado a forceOrder stream")


def housekeeping_loop():
    """
    Poda periódica + watchdog de silencio, en un thread propio.

    El trim vivía en el loop de reconexión, o sea que sólo corría cuando el
    socket se caía. Con una conexión estable de semanas el archivo crecía sin
    límite, y collector.py lo lee ENTERO cada 15 min. Acá corre siempre,
    dependa o no de que algo falle.

    El watchdog existe porque hay un modo de falla silencioso: algunos streams
    de Binance aceptan la conexión, responden OK al SUBSCRIBE, y después no
    mandan nunca un solo mensaje. Se cuenta por VENTANA y no desde el arranque
    del proceso: con un contador acumulado, el primer evento de la historia
    apagaba el aviso para siempre y el caso "andaba y se calló" —el que más
    importa— quedaba sin cubrir.

    Si el aviso se dispara, correr: python3 check_streams.py 60
    """
    global _events_seen
    last_trim = time.time()

    escribir_estado(conectado=True, eventos_ventana=None)

    # El estado se refresca cada ESTADO_CADA_S y el aviso de silencio sigue
    # siendo cada SILENCE_WARN_S. Antes compartían el mismo ciclo de 30
    # minutos y el panel mostraba ceros durante media hora después de cada
    # reinicio — justo cuando uno mira si el listener arrancó bien.
    ultimo_aviso = time.time()

    while True:
        time.sleep(ESTADO_CADA_S)
        escribir_estado(conectado=True, eventos_ventana=_events_seen)

        if time.time() - ultimo_aviso < SILENCE_WARN_S:
            continue
        ultimo_aviso = time.time()

        if _events_seen == 0:
            logger.warning(
                f"Sin liquidaciones en {SILENCE_WARN_S // 60} min. Puede ser un "
                f"mercado tranquilo, o que el stream forceOrder no entregue desde "
                f"esta red. Verificalo con: python3 check_streams.py 60"
            )
        _events_seen = 0
        for f in _fuentes.values():
            f["eventos_ventana"] = 0

        if time.time() - last_trim >= TRIM_EVERY_S:
            trim_old_events()
            last_trim = time.time()


STATUS_PATH = DATA_DIR / "liq_listener_status.json"

# ── Fuentes de liquidaciones ──────────────────────────────────────────────
#
# Binance NO sirve este stream a esta red. Medido el 2026-10-15: ni
# `btcusdt@forceOrder` ni `!forceOrder@arr` (el agregado de TODO el mercado)
# entregaron un solo mensaje en 70 segundos. El agregado del mercado entero en
# silencio no es un mercado tranquilo.
#
# Probadas las alternativas el mismo día, en la misma ventana:
#
#   OKX    liquidation-orders (SWAP)    8 eventos en 65 s   ✓
#   Bybit  allLiquidation.BTCUSDT       0 eventos en 65 s
#
# OKX pasa a ser la fuente. Binance se mantiene conectado por si vuelve a
# entregar: cada evento guarda de qué exchange vino, así que si algún día
# aparecen los dos, la diferencia se ve en el dato y no hay que adivinar.
# Cada cuánto se reescribe el archivo de estado. Es barato (un JSON chico) y
# es lo que hace que el panel diga la verdad al minuto de un reinicio.
ESTADO_CADA_S = int(os.environ.get("LIQ_ESTADO_CADA_S", "60"))

# ── Bybit ─────────────────────────────────────────────────────────────────
#
# SÍ ENTREGA. Las dos primeras pruebas (65 s y 90 s) dieron cero y la
# conclusión fue que el stream estaba mudo: estaban demasiado cortas. Con 10
# minutos llegaron 14 eventos (9 BTCUSDT, 4 ETHUSDT, 1 SOLUSDT), o sea
# aproximadamente uno por minuto en BTC — una ventana de un minuto podía caer
# perfectamente en un hueco.
#
# Payload de suscripción y respuesta, documentados porque costó llegar acá:
#
#   -> {"op":"subscribe","args":["allLiquidation.BTCUSDT", ...]}
#   <- {"success":true,"ret_msg":"","conn_id":"db293t...","op":"subscribe"}
#   <- evento: {"T":1792087834746,"s":"BTCUSDT","S":"Buy","v":"0.056",
#               "p":"81935.70"}
#
# `S` es la dirección de la POSICIÓN liquidada, no la de la orden: "Buy"
# significa que se liquidó un largo. Se verifica con los datos: los eventos
# llegaron con el precio cayendo (81.935 -> 81.921) y todos marcados "Buy",
# que es lo que pasa cuando una caída barre longs.
#
# Requiere ping cada 20 s o el servidor corta la conexión.
BYBIT_WS = "wss://stream.bybit.com/v5/public/linear"
BYBIT_PING_S = 20

OKX_WS = "wss://ws.okx.com:8443/ws/v5/public"

# El canal manda las liquidaciones de TODOS los swaps. Se capturan las de los
# símbolos del mapa y no sólo BTC: en una ventana de 60 s aparecieron NEAR,
# ZEC, SOL y ETH, que son activos que se operan. Guardar sólo BTC sería tirar
# datos que ya están llegando por la misma conexión.
OKX_INST_PRINCIPAL = os.environ.get("LIQ_OKX_INST", "BTC-USDT-SWAP")

# Tamaño de contrato por instrumento. OKX informa `sz` en CONTRATOS, no en la
# moneda base: sin convertir, los volúmenes saldrían cien veces más grandes
# que los de Binance y los dos no se podrían comparar.
OKX_CONTRATO = {"BTC-USDT-SWAP": 0.01, "ETH-USDT-SWAP": 0.1}
OKX_CONTRATO_DEFECTO = float(os.environ.get("LIQ_OKX_CONTRATO", "1"))


def _simbolos_del_mapa() -> set:
    """Los instrumentos a capturar, derivados del índice del mapa denso.

    Se lee del índice y no de una lista fija para que agregar una moneda al
    mapa la agregue también acá, sin tocar este archivo."""
    indice = DATA_DIR / "liq_heatmap_index.json"
    try:
        if indice.exists():
            datos = json.loads(indice.read_text(encoding="utf-8"))
            instrumentos = set()
            for s in datos.get("symbols", []):
                sym = s.get("symbol", "")
                if sym.endswith("USDT"):
                    instrumentos.add(f"{sym[:-4]}-USDT-SWAP")
            if instrumentos:
                return instrumentos
    except Exception as e:  # noqa: BLE001
        logger.debug(f"índice del mapa ilegible: {e}")
    return {OKX_INST_PRINCIPAL}

# Contador acumulado desde que arrancó el proceso, para el panel.
_events_total = 0
_started_at = time.time()

# Estado POR FUENTE. Con un solo contador global no se podía contestar la
# pregunta que importa —¿quién está entregando datos?— y un feed caído se
# confundía con un mercado tranquilo mientras el otro seguía andando.
_fuentes = {
    "binance": {"conectado": False, "eventos_total": 0, "eventos_ventana": 0, "ultimo": None},
    "okx": {"conectado": False, "eventos_total": 0, "eventos_ventana": 0, "ultimo": None},
    "bybit": {"conectado": False, "eventos_total": 0, "eventos_ventana": 0, "ultimo": None},
}


def _registrar(fuente: str, evento: dict) -> None:
    """Contabiliza un evento en su fuente y en el total."""
    global _events_seen, _events_total
    f = _fuentes.setdefault(
        fuente, {"conectado": True, "eventos_total": 0, "eventos_ventana": 0, "ultimo": None}
    )
    f["eventos_total"] += 1
    f["eventos_ventana"] += 1
    f["ultimo"] = evento.get("timestamp")
    _events_seen += 1
    _events_total += 1


def escribir_estado(conectado: bool, eventos_ventana: Optional[int] = None) -> None:
    """
    Deja en disco qué está haciendo el listener, para que el dashboard pueda
    decirlo en vez de mostrar una lista vacía sin explicación.

    Importa la distinción entre "no hay liquidaciones" y "el stream no
    entrega": lo primero es información de mercado, lo segundo es una falla.
    Un panel que las muestra igual hace que una falla se lea como calma.

    Medido el 2026-10-15: ni `btcusdt@forceOrder` ni `!forceOrder@arr` (el
    agregado de TODO el mercado) entregaron un solo mensaje en 70 segundos.
    El agregado del mercado entero en silencio no es un mercado tranquilo: es
    que Binance no sirve ese stream a esta red.
    """
    try:
        fuentes = {}
        for nombre, f in _fuentes.items():
            fuentes[nombre] = {
                "conectado": f["conectado"],
                "eventos_total": f["eventos_total"],
                "eventos_ultima_ventana": f["eventos_ventana"],
                "ultimo_evento": f["ultimo"],
                # Conectado y sin recibir nada en toda su vida. Es el estado
                # de Binance desde siempre en esta red, y el que no hay que
                # confundir con un mercado tranquilo.
                "mudo": bool(f["conectado"] and f["eventos_total"] == 0
                             and (time.time() - _started_at) > SILENCE_WARN_S),
            }

        entregando = [n for n, f in fuentes.items() if f["eventos_total"] > 0]

        estado = {
            "actualizado": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "conectado": conectado,
            "eventos_total": _events_total,
            "eventos_ultima_ventana": eventos_ventana,
            "ventana_min": SILENCE_WARN_S // 60,
            "corriendo_desde_min": int((time.time() - _started_at) / 60),
            "fuentes": fuentes,
            # Quién está entregando datos de verdad. Es lo primero que hay que
            # poder contestar cuando la lista aparece vacía.
            "entregando": entregando,
            "mudo": bool(conectado and _events_total == 0
                         and (time.time() - _started_at) > SILENCE_WARN_S),
        }
        tmp = STATUS_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(estado), encoding="utf-8")
        os.replace(tmp, STATUS_PATH)
    except Exception as e:  # noqa: BLE001 — el estado nunca tumba el listener
        logger.debug(f"no se pudo escribir el estado: {e}")


def _bybit_simbolos() -> list:
    """Los del mapa que además existen en Bybit linear. Se suscribe por
    símbolo: el canal agregado de Bybit no existe como en OKX."""
    return [f"allLiquidation.{s}" for s in sorted(_simbolos_mapa_binance())][:20]


def _simbolos_mapa_binance() -> set:
    """Los símbolos del índice del mapa, en formato Binance (BTCUSDT)."""
    indice = DATA_DIR / "liq_heatmap_index.json"
    try:
        if indice.exists():
            datos = json.loads(indice.read_text(encoding="utf-8"))
            return {s["symbol"] for s in datos.get("symbols", []) if s.get("symbol")}
    except Exception as e:  # noqa: BLE001
        logger.debug(f"índice del mapa ilegible: {e}")
    return {"BTCUSDT"}


def _bybit_on_open(ws) -> None:
    topics = _bybit_simbolos()
    ws.send(json.dumps({"op": "subscribe", "args": topics}))
    _fuentes.setdefault("bybit", {"conectado": False, "eventos_total": 0,
                                  "eventos_ventana": 0, "ultimo": None})
    _fuentes["bybit"]["conectado"] = True
    logger.info(f"Bybit: suscripto a {len(topics)} topics de liquidación")


def _bybit_on_message(ws, mensaje: str) -> None:
    """Normaliza un evento de Bybit al formato común."""
    try:
        datos = json.loads(mensaje)
    except (ValueError, TypeError):
        return

    topic = datos.get("topic", "")
    if not topic.startswith("allLiquidation"):
        return

    items = datos.get("data")
    items = items if isinstance(items, list) else [items]

    for it in items:
        if not isinstance(it, dict):
            continue
        try:
            precio = float(it["p"])
            cantidad = float(it["v"])
        except (KeyError, TypeError, ValueError):
            continue
        if precio <= 0 or cantidad <= 0:
            continue

        evento = {
            "timestamp": datetime.fromtimestamp(
                int(it.get("T", 0)) / 1000, tz=timezone.utc
            ).strftime("%Y-%m-%dT%H:%M:%SZ"),
            # "Buy" = se liquidó una posición LARGA.
            "side": "long" if it.get("S") == "Buy" else "short",
            "price": precio,
            "quantity": cantidad,
            "notional_usd": round(precio * cantidad, 2),
            "exchange": "BYBIT",
            "symbol": it.get("s", "?"),
        }

        append_event(evento)
        _registrar("bybit", evento)
        logger.info(
            f"liquidación Bybit {evento['symbol']}: {evento['side']} "
            f"{evento['quantity']} @ {evento['price']}"
        )


def _bybit_forever() -> None:
    """Hilo propio con reconnect y ping. Sin el ping cada 20 s, el servidor
    corta la conexión y el stream queda mudo sin avisar."""
    espera = 5
    while True:
        try:
            WebSocketApp(
                BYBIT_WS,
                on_open=_bybit_on_open,
                on_message=_bybit_on_message,
                on_error=lambda ws, e: logger.warning(f"Bybit: {e}"),
                on_close=lambda ws, *a: (
                    _fuentes.get("bybit", {}).update(conectado=False),
                    logger.info("Bybit: conexión cerrada"),
                ),
            ).run_forever(ping_interval=BYBIT_PING_S, ping_timeout=10)
        except Exception as e:  # noqa: BLE001
            logger.error(f"Bybit run_forever: {e}")
        time.sleep(espera)
        espera = min(espera * 2, 120)


def _okx_on_open(ws) -> None:
    ws.send(json.dumps({
        "op": "subscribe",
        "args": [{"channel": "liquidation-orders", "instType": "SWAP"}],
    }))
    instrumentos = _simbolos_del_mapa()
    _fuentes["okx"]["conectado"] = True
    logger.info(f"OKX: suscripto a liquidation-orders, {len(instrumentos)} instrumentos")


def _okx_on_message(ws, mensaje: str) -> None:
    """
    Normaliza un evento de OKX al mismo formato que el de Binance.

    OKX manda las liquidaciones de TODOS los swaps en un solo canal, así que
    hay que filtrar por instrumento. El campo `posSide` dice qué lado fue
    liquidado, que es exactamente la semántica que usa el resto del proyecto:
    `long` = se liquidaron posiciones largas (el precio cayó hasta ahí).
    """
    global _events_seen, _events_total

    try:
        datos = json.loads(mensaje)
    except (ValueError, TypeError):
        return

    if (datos.get("arg") or {}).get("channel") != "liquidation-orders":
        return

    instrumentos = _simbolos_del_mapa()

    for item in datos.get("data") or []:
        inst = item.get("instId")
        if inst not in instrumentos:
            continue

        for det in item.get("details") or []:
            try:
                precio = float(det["bkPx"])
                cantidad = float(det["sz"])
            except (KeyError, TypeError, ValueError):
                continue
            if precio <= 0 or cantidad <= 0:
                continue

            # OKX da el tamaño en CONTRATOS, no en la moneda base: un contrato
            # de BTC-USDT-SWAP son 0,01 BTC. Sin esta conversión los volúmenes
            # saldrían cien veces más grandes que los de Binance y los dos no
            # se podrían comparar.
            cantidad *= OKX_CONTRATO.get(inst, OKX_CONTRATO_DEFECTO)

            evento = {
                "timestamp": datetime.fromtimestamp(
                    int(det.get("ts", 0)) / 1000, tz=timezone.utc
                ).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "side": "long" if det.get("posSide") == "long" else "short",
                "price": precio,
                "quantity": round(cantidad, 6),
                # En USD, que es la única unidad en la que se pueden comparar
                # una liquidación de BTC con una de NEAR.
                "notional_usd": round(precio * cantidad, 2),
                "exchange": "OKX",
                # El símbolo en el formato del resto del proyecto (BTCUSDT),
                # no en el de OKX.
                "symbol": inst.replace("-USDT-SWAP", "USDT"),
            }

            append_event(evento)
            _registrar("okx", evento)
            logger.info(
                f"liquidación OKX {evento['symbol']}: {evento['side']} "
                f"{evento['quantity']} @ {evento['price']}"
            )


def _okx_forever() -> None:
    """Hilo propio para OKX, con su propio reconnect. Si OKX se cae, Binance
    sigue escuchando y al revés: una fuente caída no silencia a la otra."""
    espera = 5
    while True:
        try:
            WebSocketApp(
                OKX_WS,
                on_open=_okx_on_open,
                on_message=_okx_on_message,
                on_error=lambda ws, e: logger.warning(f"OKX: {e}"),
                on_close=lambda ws, *a: (
                    _fuentes["okx"].update(conectado=False),
                    logger.info("OKX: conexión cerrada"),
                ),
            ).run_forever(ping_interval=25, ping_timeout=10)
        except Exception as e:  # noqa: BLE001
            logger.error(f"OKX run_forever: {e}")
        time.sleep(espera)
        espera = min(espera * 2, 120)


def run_forever_with_reconnect():
    """Reconecta con backoff si la conexión se cae."""
    backoff = 5
    threading.Thread(target=housekeeping_loop, daemon=True).start()
    threading.Thread(target=_okx_forever, daemon=True).start()
    threading.Thread(target=_bybit_forever, daemon=True).start()
    while True:
        ws = WebSocketApp(
            BINANCE_WS,
            on_message=on_message,
            on_error=on_error,
            on_close=on_close,
            on_open=on_open,
        )
        connected_at = time.time()
        try:
            ws.run_forever(ping_interval=60, ping_timeout=10)
        except Exception as e:
            logger.error(f"run_forever excepción: {e}")

        # Una conexión que duró lo suficiente no es parte de una racha de
        # fallos: sin este reset, una caída puntual cada tanto terminaba
        # arrastrando el backoff hasta el tope de 60s para siempre.
        if time.time() - connected_at > 300:
            backoff = 5

        logger.info(f"Reconectando en {backoff}s...")
        time.sleep(backoff)
        backoff = min(backoff * 2, 60)


if __name__ == "__main__":
    logger.info("Iniciando liq_listener")
    run_forever_with_reconnect()
