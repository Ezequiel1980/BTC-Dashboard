#!/usr/bin/env python3
"""
whale_book.py - Book de órdenes local, reconstruido en vivo (Binance Spot y Futuros).

Por qué existe: un snapshot REST de profundidad, por más niveles que se
pidan, sólo cubre ±0.2-0.4% del precio en BTC — verificado con limit=1000
real. No es un límite de la API: ahí es donde de verdad vive la liquidez
resting. Lo que Coinglass muestra como "órdenes lejanas de varios días" no
son órdenes que estén lejos ahora — son órdenes grandes que se detectaron
CERCA del precio en su momento, y el precio se movió lejos de ellas mientras
seguían sin cancelarse ni ejecutarse. Verlas requiere mantener el book
completo actualizado en todo momento, no pedir una foto de vez en cuando.

Implementa el procedimiento que documenta Binance para mantener un book
local correctamente (distinto entre spot y futuros — futuros tiene el campo
`pu` que permite verificar continuidad evento a evento; spot no, y depende
de que cada evento empalme exacto con el anterior):

    https://binance-docs.github.io/apidocs/spot/en/#how-to-manage-a-local-order-book-correctly
    https://binance-docs.github.io/apidocs/futures/en/#how-to-manage-a-local-order-book-correctly

El patrón (igual en ambos, el detalle de continuidad difiere):
    1. Abrir el stream de diffs y EMPEZAR A BUFFEAR antes de pedir nada más.
    2. Pedir un snapshot REST (que llega con su propio lastUpdateId).
    3. Descartar del buffer los eventos anteriores al snapshot.
    4. Aplicar el resto en orden, verificando continuidad en cada paso.
    5. Si la continuidad se rompe en cualquier momento, el book quedó
       corrupto — no hay forma de "reparar" un book desincronizado, hay que
       tirarlo entero y repetir el proceso desde cero.
"""

import json
import logging
import threading
import time
from collections import deque
from typing import Callable, Optional

import requests
from websocket import WebSocketApp

logger = logging.getLogger(__name__)

REST_URLS = {
    "spot": "https://api.binance.com/api/v3/depth",
    "futures": "https://fapi.binance.com/fapi/v1/depth",
}
WS_URLS = {
    "spot": "wss://stream.binance.com:9443/ws/{symbol}@depth@100ms",
    "futures": "wss://fstream.binance.com/ws/{symbol}@depth@100ms",
}


class LocalOrderBook:
    """
    Un book (bids/asks como {precio: cantidad}) para UN mercado (spot o
    futuros) de UN símbolo. No maneja la conexión — sólo el estado y la
    lógica de sincronización; `BookTracker` de abajo es quien la conecta a
    un WebSocket real.
    """

    def __init__(self, market: str, symbol: str):
        assert market in ("spot", "futures")
        self.market = market
        self.symbol = symbol
        self.bids: dict = {}
        self.asks: dict = {}
        self.last_update_id: Optional[int] = None
        self.synced = False
        self._prev_u: Optional[int] = None  # último `u` aplicado, para el chequeo de continuidad

    def fetch_snapshot(self) -> None:
        r = requests.get(REST_URLS[self.market], params={"symbol": self.symbol, "limit": 1000}, timeout=10)
        r.raise_for_status()
        j = r.json()
        self.bids = {float(p): float(q) for p, q in j["bids"]}
        self.asks = {float(p): float(q) for p, q in j["asks"]}
        self.last_update_id = j["lastUpdateId"]
        self.synced = False  # todavía falta re-aplicar el buffer sobre este snapshot

    def _apply_levels(self, side: dict, levels: list) -> None:
        for p, q in levels:
            p, q = float(p), float(q)
            if q == 0.0:
                side.pop(p, None)
            else:
                side[p] = q

    def try_sync(self, buffered_events: list) -> bool:
        """
        Descarta del buffer lo anterior al snapshot y aplica el resto.
        Devuelve True si el book quedó sincronizado. Procedimiento distinto
        por mercado porque el criterio del PRIMER evento válido difiere
        (documentado así por Binance, no es un detalle que se pueda unificar):
        spot pide u >= lastUpdateId+1, futuros pide u >= lastUpdateId (sin el
        +1) porque futuros además valida con `pu` evento a evento.
        """
        first_valid = None
        for i, ev in enumerate(buffered_events):
            if ev["u"] <= self.last_update_id:
                continue
            bound = self.last_update_id + 1 if self.market == "spot" else self.last_update_id
            if ev["U"] <= bound <= ev["u"]:
                first_valid = i
                break
            # Un evento que ya pasó el snapshot pero no lo "abraza" (U > bound)
            # significa que el snapshot llegó demasiado viejo — hay un hueco
            # que no se puede rellenar. Hay que pedir un snapshot nuevo.
            if ev["U"] > bound:
                return False

        if first_valid is None:
            return False  # el buffer entero es viejo, o no llegó nada útil todavía

        for ev in buffered_events[first_valid:]:
            if self.market == "futures" and self._prev_u is not None and ev["pu"] != self._prev_u:
                return False  # hueco real en la secuencia: no hay forma de reparar esto
            self._apply_levels(self.bids, ev["b"])
            self._apply_levels(self.asks, ev["a"])
            self._prev_u = ev["u"]

        self.synced = True
        return True

    def apply_live(self, ev: dict) -> bool:
        """Un evento nuevo, con el book ya sincronizado. False = se rompió la continuidad."""
        if self.market == "futures":
            if self._prev_u is not None and ev["pu"] != self._prev_u:
                return False
        else:
            if self._prev_u is not None and ev["U"] != self._prev_u + 1:
                return False
        self._apply_levels(self.bids, ev["b"])
        self._apply_levels(self.asks, ev["a"])
        self._prev_u = ev["u"]
        return True

    def whale_levels(self, min_usd: float) -> list:
        """[(side, price, qty, usd), ...] para todo nivel que supere el umbral.
        Usado por whale_calibrate.py para medir la distribución cruda; el
        tracking real usa bucketed_totals (ver abajo) porque por-tick exacto
        confunde "el market maker movió $1 su cotización" con "la ballena se
        fue" — verificado: en futuros, niveles no-redondos como $76.666 o
        $77.036 aparecían y desaparecían en segundos, mientras que $65.000 o
        $73.000 se quedaban quietos. La liquidez que sigue al precio necesita
        agruparse por zona; la que no se mueve, no."""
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

    def bucketed_totals(self, bucket_size: float) -> dict:
        """
        Suma todo el book (bids y asks, TODOS los niveles, no sólo los que ya
        superan un umbral) en buckets de `bucket_size`. Devuelve
        {(side, bucket_price): {"usd": total, "qty": total}}.

        bucket_price es el CENTRO del bucket, no el borde — dos niveles a
        $76.400 y $76.520 con bucket_size=250 caen en el mismo bucket
        centrado en $76.375 (o el que corresponda), y sus tamaños se suman:
        eso es exactamente lo que hace falta para que un market maker
        reposicionando su cotización en $1-2 no aparezca como "otra pared".
        """
        out: dict = {}

        def add(side, items):
            for price, qty in items:
                if qty <= 0:
                    continue
                bucket = round(price / bucket_size) * bucket_size
                key = (side, bucket)
                usd = price * qty
                if key not in out:
                    out[key] = {"usd": 0.0, "qty": 0.0}
                out[key]["usd"] += usd
                out[key]["qty"] += qty

        add("bid", self.bids.items())
        add("ask", self.asks.items())
        return out


class BookTracker:
    """
    Conecta un LocalOrderBook a su WebSocket real: bufferea, sincroniza,
    aplica en vivo, y re-sincroniza sola si la continuidad se rompe. Llama a
    `on_update(book)` después de cada evento aplicado con éxito.
    """

    def __init__(self, market: str, symbol: str, on_update: Optional[Callable] = None):
        self.book = LocalOrderBook(market, symbol)
        self.market = market
        self.symbol = symbol
        self.on_update = on_update
        self._buffer = deque()
        self._buffering = True
        self._lock = threading.Lock()
        self._ws: Optional[WebSocketApp] = None
        self.resyncs = 0
        self.events_applied = 0

    def _on_message(self, ws, message):
        raw = json.loads(message)
        ev = {"U": raw["U"], "u": raw["u"], "b": raw["b"], "a": raw["a"]}
        if self.market == "futures":
            ev["pu"] = raw["pu"]

        with self._lock:
            if self._buffering:
                self._buffer.append(ev)
                return

            ok = self.book.apply_live(ev)
            if not ok:
                logger.warning(f"[{self.market}] hueco de secuencia, resincronizando "
                                f"(iban {self.events_applied} eventos aplicados)")
                self.resyncs += 1
                self._buffer.clear()
                self._buffer.append(ev)
                self._buffering = True
                threading.Thread(target=self._resync, daemon=True).start()
                return

            self.events_applied += 1
            if self.on_update:
                self.on_update(self.book)

    def _resync(self):
        """Pide snapshot y re-drena el buffer. Corre en su propio thread para
        no bloquear el callback de mensajes del WebSocket mientras espera la
        respuesta HTTP."""
        try:
            self.book.fetch_snapshot()
        except Exception as e:
            logger.error(f"[{self.market}] snapshot falló: {e}, reintento en 2s")
            time.sleep(2)
            with self._lock:
                self._buffering = True
            return self._resync()

        with self._lock:
            buffered = list(self._buffer)
            if self.book.try_sync(buffered):
                self._buffer.clear()
                self._buffering = False
                logger.info(f"[{self.market}] sincronizado ({len(self.book.bids)} bids, "
                            f"{len(self.book.asks)} asks, lastUpdateId={self.book.last_update_id})")
            else:
                # El buffer que teníamos ya quedó viejo esperando la respuesta
                # HTTP — normal si el snapshot tardó. Se reintenta desde cero.
                logger.info(f"[{self.market}] buffer insuficiente para sincronizar, reintentando")
                threading.Thread(target=self._resync, daemon=True).start()

    def start(self):
        url = WS_URLS[self.market].format(symbol=self.symbol.lower())

        def on_open(ws):
            logger.info(f"[{self.market}] WebSocket conectado, iniciando sync")
            threading.Thread(target=self._resync, daemon=True).start()

        def on_error(ws, error):
            logger.error(f"[{self.market}] WebSocket error: {error}")

        def on_close(ws, code, msg):
            logger.warning(f"[{self.market}] WebSocket cerrado ({code}): {msg}")

        self._ws = WebSocketApp(url, on_open=on_open, on_message=self._on_message,
                                 on_error=on_error, on_close=on_close)
        threading.Thread(target=lambda: self._ws.run_forever(ping_interval=180, ping_timeout=10),
                          daemon=True).start()

    def stop(self):
        if self._ws:
            self._ws.close()
