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
        event = {
            "price": float(order.get("ap") or order["p"]),
            "quantity": float(order.get("z") or order["q"]),
            "timestamp": datetime.fromtimestamp(data["E"] / 1000, timezone.utc)
                                 .strftime("%Y-%m-%dT%H:%M:%SZ"),
            "side": order["S"],  # BUY o SELL
        }
        global _events_seen
        _events_seen += 1
        append_event(event)
        logger.info(f"Liquidación: {event['side']} {event['quantity']} BTC @ {event['price']}")
    except Exception as e:
        logger.error(f"Error parseando mensaje: {e}")


def on_error(ws, error):
    logger.error(f"WebSocket error: {error}")


def on_close(ws, close_status_code, close_msg):
    logger.warning(f"WebSocket cerrado ({close_status_code}): {close_msg}")


def on_open(ws):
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

    while True:
        time.sleep(SILENCE_WARN_S)

        if _events_seen == 0:
            logger.warning(
                f"Sin liquidaciones en {SILENCE_WARN_S // 60} min. Puede ser un "
                f"mercado tranquilo, o que el stream forceOrder no entregue desde "
                f"esta red. Verificalo con: python3 check_streams.py 60"
            )
        _events_seen = 0

        if time.time() - last_trim >= TRIM_EVERY_S:
            trim_old_events()
            last_trim = time.time()


def run_forever_with_reconnect():
    """Reconecta con backoff si la conexión se cae."""
    backoff = 5
    threading.Thread(target=housekeeping_loop, daemon=True).start()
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
