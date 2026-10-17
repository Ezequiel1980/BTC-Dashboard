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

# Las requests a Binance pasan por el cliente único: lee
# X-MBX-USED-WEIGHT-1M, frena al 70% del límite y respeta Retry-After. Acá
# el navegador, la VM y el desarrollo comparten IP, así que el límite es uno
# solo y cada proceso cuidándose por su cuenta no alcanza. Las URLs que no
# son de Binance pasan derecho.
from binance_cliente import get as _bget

import websocket
from websocket import WebSocketApp

logger = logging.getLogger(__name__)

# Sin esto, un intento de reconexión que se cuelga en el handshake TCP (visto
# en producción durante inestabilidad de red: reconectando en 8s... y después
# silencio total, sin error ni cierre, durante minutos) bloquea el thread
# para siempre — `ping_interval`/`ping_timeout` sólo vigilan la conexión YA
# abierta, no el intento de abrirla. Este timeout es global (afecta connect Y
# recv de todos los sockets que abra `websocket-client` en este proceso).
#
# Que aplique también a recv es deseable acá: los streams son @depth@100ms,
# o sea ~10 mensajes por segundo. 20 segundos de silencio son 200 mensajes
# perdidos — esa conexión está muerta aunque el socket siga abierto, y
# detectarlo rápido es mejor que esperar al ciclo de ping (180s).
websocket.setdefaulttimeout(20)

# Cuánto tiene que durar una conexión para considerarla "sana" y resetear el
# backoff. Más que el ciclo de ping (180s) sería demasiado exigente; menos de
# un minuto contaría como sana una conexión que en realidad viene rebotando.
STABLE_CONNECTION_S = 120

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
        r = _bget(REST_URLS[self.market], params={"symbol": self.symbol, "limit": 1000}, timeout=10)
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

    def try_sync(self, buffered_events: list) -> str:
        """
        Descarta del buffer lo anterior al snapshot y aplica el resto.
        Procedimiento distinto por mercado porque el criterio del PRIMER
        evento válido difiere (documentado así por Binance, no es un detalle
        que se pueda unificar): spot pide u >= lastUpdateId+1, futuros pide
        u >= lastUpdateId (sin el +1) porque futuros además valida con `pu`
        evento a evento.

        Devuelve un string, no bool, porque el llamador necesita distinguir
        DOS fallas muy distintas y antes no podía: "needs_more_buffer" (el
        snapshot sigue sirviendo, sólo falta que lleguen más eventos por
        WebSocket) de "needs_snapshot" (el snapshot quedó desalineado, hace
        falta pedir uno nuevo por REST). Tratarlas igual —lo que hacía el
        bool— significaba pedir un snapshot nuevo en el primer caso también,
        que es innecesario: si eso se reintenta sin espera en cada corte de
        WebSocket, termina en 429 Too Many Requests (visto en pruebas).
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
                return "needs_snapshot"

        if first_valid is None:
            return "needs_more_buffer"  # el buffer entero es viejo, o no llegó nada útil todavía

        for ev in buffered_events[first_valid:]:
            if self.market == "futures" and self._prev_u is not None and ev["pu"] != self._prev_u:
                return "needs_snapshot"  # hueco real en la secuencia: no hay forma de reparar esto
            self._apply_levels(self.bids, ev["b"])
            self._apply_levels(self.asks, ev["a"])
            self._prev_u = ev["u"]

        self.synced = True
        return "ok"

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

    # Tope de reintentos de resync ANTES de tirar la conexión entera y volver
    # a conectar de cero. Visto en producción: durante inestabilidad de red
    # sostenida, "needs_snapshot" puede repetirse indefinidamente dentro de
    # la MISMA conexión (el buffer sigue creciendo sin límite mientras tanto,
    # y cada intento pide un snapshot REST nuevo) — más de un minuto seguido
    # martillando /depth sin converger nunca. Después de este tope, mejor
    # asumir que esta conexión particular está en mal estado y arrancar de
    # cero (buffer limpio, snapshot limpio) que seguir insistiendo.
    MAX_RESYNC_ATTEMPTS = 15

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
        self._stopped = False
        self._resync_attempts = 0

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
        """
        Pide snapshot (sólo cuando hace falta — ver `try_sync`) y re-drena
        el buffer. Corre en su propio thread para no bloquear el callback de
        mensajes del WebSocket mientras espera la respuesta HTTP.
        """
        if self.book.last_update_id is None:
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
            result = self.book.try_sync(buffered)

            if result == "ok":
                self._buffer.clear()
                self._buffering = False
                self._resync_attempts = 0
                logger.info(f"[{self.market}] sincronizado ({len(self.book.bids)} bids, "
                            f"{len(self.book.asks)} asks, lastUpdateId={self.book.last_update_id})")
                return

            if result == "needs_snapshot":
                logger.info(f"[{self.market}] snapshot desalineado, se pide uno nuevo")
                self.book.last_update_id = None
            # "needs_more_buffer": el snapshot sigue sirviendo, no hace falta
            # pedir otro — sólo esperar a que lleguen más eventos.

        self._resync_attempts += 1
        if self._resync_attempts >= self.MAX_RESYNC_ATTEMPTS:
            # Visto en producción: "needs_snapshot" repitiéndose sin converger
            # nunca dentro de la MISMA conexión, más de un minuto seguido
            # martillando /depth. Tirar la conexión entera (dispara on_close
            # -> reconexión con backoff, buffer limpio) en vez de seguir
            # insistiendo con la misma conexión en mal estado.
            logger.warning(f"[{self.market}] {self._resync_attempts} intentos de resync sin éxito, "
                            f"se fuerza una reconexión completa")
            if self._ws:
                self._ws.close()
            return

        # Medio segundo de espera siempre, sea cual sea el motivo: sin esto,
        # un book que tarda en juntar buffer reintentaba en loop cerrado
        # (visto en pruebas: cientos de intentos por segundo).
        time.sleep(0.5)
        threading.Thread(target=self._resync, daemon=True).start()

    def start(self):
        """
        `WebSocketApp.run_forever()` sin `reconnect=` corre UNA sesión y
        vuelve al cerrarse — no reintenta solo. Antes esto se lanzaba una
        sola vez en un thread y listo: cualquier corte de red (visto en
        producción: "Connection reset by peer") dejaba el book congelado
        para siempre, con el proceso vivo y `synced=True` sirviendo el
        último precio bueno como si fuera en vivo — el peor tipo de falla,
        silenciosa. El loop de abajo reconecta con backoff hasta `stop()`.
        """
        url = WS_URLS[self.market].format(symbol=self.symbol.lower())

        def on_open(ws):
            logger.info(f"[{self.market}] WebSocket conectado, iniciando sync")
            with self._lock:
                self._buffer.clear()
                self._buffering = True
                # OJO acá: es self.book._prev_u, no self._prev_u — `_prev_u`
                # vive en LocalOrderBook (lo leen try_sync/apply_live), no en
                # BookTracker. Escribir self._prev_u por error dejaba el valor
                # viejo pegado en self.book._prev_u entre reconexiones: en
                # futuros (que valida continuidad con `pu` evento a evento,
                # spot no) el primer evento de CADA resync comparaba contra un
                # `pu` de la sesión anterior, nunca calzaba, y el resync
                # fallaba con "needs_snapshot" para siempre — la causa real
                # del loop infinito visto en producción, no sólo falta de
                # tope de reintentos.
                self.book._prev_u = None
                self.book.synced = False
                self.book.last_update_id = None  # el snapshot de antes del corte ya no sirve
                self._resync_attempts = 0
            threading.Thread(target=self._resync, daemon=True).start()

        def on_error(ws, error):
            logger.error(f"[{self.market}] WebSocket error: {error}")

        def on_close(ws, code, msg):
            logger.warning(f"[{self.market}] WebSocket cerrado ({code}): {msg}")
            # Marcar no-sincronizado ACÁ, no sólo al reconectar: mientras no
            # hay conexión, servir el book congelado como si fuera vivo es
            # peor que mostrar "no sincronizado" un rato.
            self.book.synced = False

        def _run():
            backoff = 2
            while not self._stopped:
                started = time.time()
                self._ws = WebSocketApp(url, on_open=on_open, on_message=self._on_message,
                                         on_error=on_error, on_close=on_close)
                self._ws.run_forever(ping_interval=180, ping_timeout=10)
                if self._stopped:
                    break

                # El backoff tiene que VOLVER a 2s cuando una conexión duró lo
                # suficiente como para considerarla sana. Sin esto crece hasta
                # el tope y se queda ahí para siempre: después de una racha
                # mala, un corte aislado de la semana que viene esperaría 30s
                # aunque la conexión anterior hubiera durado horas. El backoff
                # debe castigar fallas ENCADENADAS, no acumular historia.
                if time.time() - started >= STABLE_CONNECTION_S:
                    backoff = 2

                logger.warning(f"[{self.market}] WebSocket terminó, reconectando en {backoff}s")
                time.sleep(backoff)
                backoff = min(backoff * 2, 30)

        threading.Thread(target=_run, daemon=True).start()

    def stop(self):
        self._stopped = True
        if self._ws:
            self._ws.close()
