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
        event = {
            "price": float(order["p"]),
            "quantity": float(order["q"]),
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


def warn_if_silent():
    """
    Avisa si el socket está conectado pero no llega nada.

    Existe porque hay un modo de falla silencioso: algunos streams de Binance
    aceptan la conexión, responden OK al SUBSCRIBE, y después no mandan nunca
    un solo mensaje. Sin este aviso el daemon corre durante semanas y el
    dashboard muestra "0 liquidaciones" como si el mercado estuviera calmo.

    Si esto se dispara, correr: python3 check_streams.py 60
    """
    while True:
        time.sleep(SILENCE_WARN_S)
        if _events_seen == 0:
            logger.warning(
                f"Sin liquidaciones en {SILENCE_WARN_S // 60} min. Puede ser un "
                f"mercado tranquilo, o que el stream forceOrder no entregue desde "
                f"esta red. Verificalo con: python3 check_streams.py 60"
            )


def run_forever_with_reconnect():
    """Reconecta con backoff si la conexión se cae."""
    backoff = 5
    last_trim = 0.0
    threading.Thread(target=warn_if_silent, daemon=True).start()
    while True:
        ws = WebSocketApp(
            BINANCE_WS,
            on_message=on_message,
            on_error=on_error,
            on_close=on_close,
            on_open=on_open,
        )
        try:
            ws.run_forever(ping_interval=60, ping_timeout=10)
        except Exception as e:
            logger.error(f"run_forever excepción: {e}")

        if time.time() - last_trim > TRIM_EVERY_S:
            trim_old_events()
            last_trim = time.time()

        logger.info(f"Reconectando en {backoff}s...")
        time.sleep(backoff)
        backoff = min(backoff * 2, 60)


if __name__ == "__main__":
    logger.info("Iniciando liq_listener")
    run_forever_with_reconnect()
