#!/usr/bin/env python3
"""
check_streams.py - ¿Qué streams de Binance Futures entregan datos acá?

Por qué existe: algunos streams abren la conexión, aceptan el SUBSCRIBE con
un OK, y después no mandan nada. Ni error, ni cierre. Sólo silencio. El
síntoma parece "mercado tranquilo" pero es el stream que no entrega, y puede
depender de la red desde donde te conectás.

Esto importa para liq_listener.py: si btcusdt@forceOrder está mudo en la VM,
el daemon corre feliz para siempre sin capturar una sola liquidación.

La referencia clave es markPrice@1s: emite exactamente un mensaje por segundo
por diseño. Si ese da 0, no hay excusa de mercado quieto — el stream no llega.

Uso:
    python3 check_streams.py            # 20 segundos
    python3 check_streams.py 60         # 60 segundos
"""

import json
import sys
import threading
import time
from collections import Counter

from websocket import WebSocketApp

WS_BASE = "wss://fstream.binance.com/ws/"

STREAMS = [
    ("btcusdt@trade", "trades: el precio en vivo"),
    ("btcusdt@markPrice@1s", "REFERENCIA: debe dar ~1 por segundo"),
    ("btcusdt@depth5@100ms", "order book"),
    ("btcusdt@aggTrade", "trades agregados"),
    ("btcusdt@kline_1m", "velas de 1m"),
    ("btcusdt@forceOrder", "liquidaciones de BTCUSDT"),
    ("!forceOrder@arr", "liquidaciones de TODO el mercado"),
]


def probe(stream: str, seconds: int, counts: Counter, opened: set):
    def on_open(ws):
        opened.add(stream)

    def on_message(ws, _msg):
        counts[stream] += 1

    ws = WebSocketApp(
        WS_BASE + stream,
        on_open=on_open,
        on_message=on_message,
    )
    t = threading.Thread(target=ws.run_forever, daemon=True)
    t.start()
    return ws


def main():
    seconds = int(sys.argv[1]) if len(sys.argv) > 1 else 20

    print(f"Escuchando {len(STREAMS)} streams durante {seconds}s...\n")

    counts = Counter()
    opened = set()
    sockets = [probe(s, seconds, counts, opened) for s, _ in STREAMS]

    time.sleep(seconds)
    for ws in sockets:
        try:
            ws.close()
        except Exception:
            pass

    width = max(len(s) for s, _ in STREAMS)
    print(f"{'stream'.ljust(width)}  {'msgs':>6}  estado")
    print("-" * (width + 40))

    for stream, note in STREAMS:
        n = counts[stream]
        if not n:
            estado = "MUDO" if stream in opened else "NO CONECTÓ"
        else:
            estado = "ok"
        print(f"{stream.ljust(width)}  {n:>6}  {estado:<11} {note}")

    print()
    reference = counts["btcusdt@markPrice@1s"]
    force = counts["btcusdt@forceOrder"] + counts["!forceOrder@arr"]

    if reference == 0:
        print("markPrice@1s dio 0: esta red NO entrega todos los streams de Binance.")
        print("No confíes en el silencio de forceOrder como si fuera un mercado quieto.")
    elif force == 0:
        print("markPrice@1s entrega, así que la red está bien.")
        print(f"forceOrder dio 0 en {seconds}s: puede ser un rato sin liquidaciones.")
        print("Probá de nuevo con más tiempo (ej. 120) antes de sacar conclusiones.")
    else:
        print(f"forceOrder entregó {force} eventos: liq_listener.py va a capturar bien.")


if __name__ == "__main__":
    main()
