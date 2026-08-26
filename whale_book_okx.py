#!/usr/bin/env python3
"""
whale_book_okx.py - Book local para OKX (spot y swap/futuros), vía WebSocket
público, sin API key.

NO ESTÁ CONECTADO a whale_listener.py (2026-08-26, decisión del usuario tras
ver el hallazgo). El código funciona y está verificado — 0 desincronizaciones
en 90s de corrida real, spot y futuros — pero el canal público `books` de
OKX está limitado a 400 niveles que cubren apenas ±0.07-0.08% del precio,
más angosto todavía que el snapshot básico de Binance (±0.17-0.37%). No es
un problema de calibración: es que el feed gratuito de OKX estructuralmente
no puede mostrar paredes lejanas como las que sí aparecen en Binance
(órdenes reales detectadas a -36% del precio, ver whale_book.py) — cualquier
"ballena" que se armara con esto sería la misma clase de ruido de
market-making cercano al precio que ya se filtra en Binance, con la
etiqueta OKX y nada de señal real atrás.

Se conserva el archivo por si en el futuro aparece una vía con más alcance
(otro canal, otro tier) — no hay que rehacer la parte de sincronización,
que ya está resuelta y probada.

Protocolo, para cuando se retome: distinto al de Binance (whale_book.py) —
más simple en un sentido clave, OKX manda el snapshot completo como el
PRIMER mensaje del propio WebSocket (action="snapshot"), no hace falta pedir
un REST aparte ni bufferear mientras se espera esa respuesta. Después llegan
mensajes action="update" con los cambios; un nivel con size="0" se borra,
igual convención que Binance. Continuidad: cada update trae `seqId` y
`prevSeqId` — `prevSeqId` del mensaje actual tiene que ser igual al `seqId`
del anterior; si no, hay un hueco y hay que re-suscribirse para que OKX
mande un snapshot nuevo.
"""

import json
import logging
import threading
from typing import Callable, Optional

from websocket import WebSocketApp

logger = logging.getLogger(__name__)

WS_URL = "wss://ws.okx.com:8443/ws/v5/public"

INST_IDS = {
    "spot": "BTC-USDT",
    "futures": "BTC-USDT-SWAP",
}


class OkxLocalOrderBook:
    def __init__(self, market: str):
        self.market = market
        self.bids: dict = {}
        self.asks: dict = {}
        self.synced = False
        self._last_seq: Optional[int] = None

    def _apply_levels(self, side: dict, levels: list) -> None:
        for level in levels:
            price, size = float(level[0]), float(level[1])
            if size == 0.0:
                side.pop(price, None)
            else:
                side[price] = size

    def apply_snapshot(self, data: dict) -> None:
        self.bids = {}
        self.asks = {}
        self._apply_levels(self.bids, data.get("bids", []))
        self._apply_levels(self.asks, data.get("asks", []))
        self._last_seq = data.get("seqId")
        self.synced = True

    def apply_update(self, data: dict) -> bool:
        """False = hueco de secuencia, el book quedó corrupto."""
        if self._last_seq is not None and data.get("prevSeqId") != self._last_seq:
            return False
        self._apply_levels(self.bids, data.get("bids", []))
        self._apply_levels(self.asks, data.get("asks", []))
        self._last_seq = data.get("seqId")
        return True

    def whale_levels(self, min_usd: float) -> list:
        out = []
        for price, qty in self.bids.items():
            usd = price * qty
            if usd >= min_usd:
                out.append(("bid", price, qty, usd))
        for price, qty in self.asks.items():
            usd = price * qty
            if usd >= min_usd:
                out.append(("ask", price, qty, usd))
        return out


class OkxBookTracker:
    """Misma interfaz externa que BookTracker (whale_book.py): .book,
    .resyncs, .start() — para que whale_listener.py trate ambos exchanges
    de forma uniforme sin `if exchange == ...` desperdigados por el código."""

    def __init__(self, market: str, on_update: Optional[Callable] = None):
        assert market in INST_IDS
        self.market = market
        self.inst_id = INST_IDS[market]
        self.book = OkxLocalOrderBook(market)
        self.on_update = on_update
        self.resyncs = 0
        self.events_applied = 0
        self._ws: Optional[WebSocketApp] = None

    def _subscribe(self, ws):
        ws.send(json.dumps({"op": "subscribe", "args": [{"channel": "books", "instId": self.inst_id}]}))

    def _on_message(self, ws, message):
        try:
            msg = json.loads(message)
        except Exception:
            return
        if "data" not in msg:
            return  # ack de suscripción u otro mensaje de control

        for entry in msg["data"]:
            action = msg.get("action")
            if action == "snapshot":
                self.book.apply_snapshot(entry)
                logger.info(f"[okx-{self.market}] sincronizado ({len(self.book.bids)} bids, "
                            f"{len(self.book.asks)} asks, seqId={entry.get('seqId')})")
            elif action == "update":
                if not self.book.synced:
                    continue  # update antes del snapshot inicial, se descarta
                if not self.book.apply_update(entry):
                    logger.warning(f"[okx-{self.market}] hueco de secuencia, resincronizando "
                                    f"(iban {self.events_applied} eventos aplicados)")
                    self.resyncs += 1
                    self.book.synced = False
                    self._subscribe(ws)  # OKX manda un snapshot nuevo al re-suscribir
                    continue
                self.events_applied += 1
                if self.on_update:
                    self.on_update(self.book)

    def start(self):
        def on_open(ws):
            logger.info(f"[okx-{self.market}] WebSocket conectado, suscribiendo")
            self._subscribe(ws)

        def on_error(ws, error):
            logger.error(f"[okx-{self.market}] WebSocket error: {error}")

        def on_close(ws, code, msg):
            logger.warning(f"[okx-{self.market}] WebSocket cerrado ({code}): {msg}")
            self.book.synced = False

        self._ws = WebSocketApp(WS_URL, on_open=on_open, on_message=self._on_message,
                                 on_error=on_error, on_close=on_close)
        threading.Thread(target=lambda: self._ws.run_forever(ping_interval=25, ping_timeout=10),
                          daemon=True).start()

    def stop(self):
        if self._ws:
            self._ws.close()
