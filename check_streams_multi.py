#!/usr/bin/env python3
"""
check_streams_multi.py - ¿Qué exchanges entregan liquidaciones desde esta red?

Complemento de check_streams.py (que ya probó Binance y encontró forceOrder
mudo). Antes de construir un merge de liquidaciones multi-exchange, hay que
saber cuáles de verdad entregan datos desde acá — mismo error que casi
cometimos con Binance: "debería andar" no es lo mismo que "anda".

Cada exchange tiene un protocolo de suscripción distinto, así que no hay un
loop genérico: una función por exchange, cada una imprime cuántos mensajes
totales llegaron y cuántos eran liquidaciones de verdad.

Uso:
    python3 check_streams_multi.py            # 30s
    python3 check_streams_multi.py 60         # 60s
"""

import json
import sys
import threading
import time

from websocket import WebSocketApp


def probe_okx(seconds: int, result: dict):
    def on_open(ws):
        ws.send(json.dumps({
            "op": "subscribe",
            "args": [{"channel": "liquidation-orders", "instType": "SWAP"}],
        }))
        result["opened"] = True

    def on_message(ws, msg):
        result["msgs"] += 1
        try:
            d = json.loads(msg)
            if d.get("arg", {}).get("channel") == "liquidation-orders" and d.get("data"):
                result["liqs"] += sum(len(x.get("details", [])) for x in d["data"])
        except Exception:
            pass

    def on_error(ws, err):
        result["error"] = str(err)

    ws = WebSocketApp(
        "wss://ws.okx.com:8443/ws/v5/public",
        on_open=on_open, on_message=on_message, on_error=on_error,
    )
    threading.Thread(target=ws.run_forever, daemon=True, kwargs={"ping_interval": 15}).start()
    return ws


def probe_bybit(seconds: int, result: dict):
    def on_open(ws):
        ws.send(json.dumps({"op": "subscribe", "args": ["liquidation.BTCUSDT"]}))
        result["opened"] = True

    def on_message(ws, msg):
        result["msgs"] += 1
        try:
            d = json.loads(msg)
            if d.get("topic", "").startswith("liquidation.") and d.get("data"):
                result["liqs"] += 1
        except Exception:
            pass

    def on_error(ws, err):
        result["error"] = str(err)

    ws = WebSocketApp(
        "wss://stream.bybit.com/v5/public/linear",
        on_open=on_open, on_message=on_message, on_error=on_error,
    )
    threading.Thread(target=ws.run_forever, daemon=True, kwargs={"ping_interval": 15}).start()
    return ws


def probe_deribit(seconds: int, result: dict):
    """Deribit no separa liquidaciones en un canal propio: vienen marcadas
    dentro del feed público de trades con liquidation != "none"."""
    def on_open(ws):
        ws.send(json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "public/subscribe",
            "params": {"channels": ["trades.BTC-PERPETUAL.raw"]},
        }))
        result["opened"] = True

    def on_message(ws, msg):
        result["msgs"] += 1
        try:
            d = json.loads(msg)
            trades = d.get("params", {}).get("data", [])
            for t in trades:
                if t.get("liquidation", "none") != "none":
                    result["liqs"] += 1
        except Exception:
            pass

    def on_error(ws, err):
        result["error"] = str(err)

    ws = WebSocketApp(
        "wss://www.deribit.com/ws/api/v2",
        on_open=on_open, on_message=on_message, on_error=on_error,
    )
    threading.Thread(target=ws.run_forever, daemon=True, kwargs={"ping_interval": 15}).start()
    return ws


def main():
    seconds = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    print(f"Escuchando OKX, Bybit y Deribit durante {seconds}s...\n")

    results = {name: {"msgs": 0, "liqs": 0, "opened": False, "error": None} for name in ("okx", "bybit", "deribit")}
    sockets = [
        probe_okx(seconds, results["okx"]),
        probe_bybit(seconds, results["bybit"]),
        probe_deribit(seconds, results["deribit"]),
    ]

    time.sleep(seconds)
    for ws in sockets:
        try:
            ws.close()
        except Exception:
            pass

    print(f"{'exchange':<10} {'msgs':>6} {'liqs':>6}  estado")
    print("-" * 55)
    for name, r in results.items():
        if r["error"]:
            estado = f"ERROR: {r['error']}"
        elif not r["opened"]:
            estado = "NO CONECTÓ"
        elif r["msgs"] == 0:
            estado = "MUDO"
        else:
            estado = "ok (canal entrega mensajes)"
        print(f"{name:<10} {r['msgs']:>6} {r['liqs']:>6}  {estado}")

    print()
    print("liqs=0 con msgs>0 es normal en pocos segundos: liquidaciones de nivel")
    print("mayor no pasan todo el tiempo. Lo que importa es msgs>0 (el canal late).")


if __name__ == "__main__":
    main()
