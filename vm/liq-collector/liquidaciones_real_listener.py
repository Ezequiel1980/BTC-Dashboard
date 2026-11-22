#!/usr/bin/env python3
"""
liquidaciones_real_listener.py — archiva las liquidaciones REALES que publican OKX y Bybit (el stream forceOrder de Binance está mudo desde esta red).

Para qué: el mapa de liquidaciones es un MODELO (se infiere del interés abierto). Las liquidaciones que de verdad ocurrieron son lo único con lo que se puede
contrastar si los pools que el mapa muestra se cumplen. Ese historial NO se puede pedir después (el REST de OKX contesta 403 desde la VM y Bybit no tiene
historial público), así que hay que guardarlo a medida que pasa.

Qué guarda: cada evento TAL CUAL llega (sin interpretarlo ni filtrarlo) más la hora de recepción, en
    ~/liq-archivo/liquidaciones/<exchange>/AAAA-MM-DD.jsonl[.gz]       una línea por evento: {"r": <recibido ms>, "e": <evento crudo>}
El día es el de la hora del EVENTO (UTC). OKX REENVÍA la última liquidación al suscribirse (visto: una de hace 14 horas): un evento anterior a la conexión se escribe sólo
si no está ya en el archivo de su día; los eventos en vivo se escriben siempre (dos liquidaciones idénticas en el mismo milisegundo son posibles y no se pierden). Los días cerrados se comprimen solos (verificado antes de borrar el original); un evento tardío de un día ya
comprimido se FUSIONA con lo que había, no lo pisa.
  * OKX: canal `liquidation-orders` de todos los swaps (~5 por minuto), en el puerto 443 (el 8443 se retira).
  * Bybit: `allLiquidation.<símbolo>` de los símbolos del mapa.

Es un daemon (systemd --user, como liq_listener y whale_listener). Sólo lee feeds públicos; no manda órdenes ni mensajes (nada de Telegram) y no toca el
modelo, el bot ni sus archivos. Escribe un resumen de su estado en liquidaciones_real_estado.json.
"""
from __future__ import annotations

import gzip
import json
import logging
import os
import signal
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

OKX_URL = "wss://ws.okx.com/ws/v5/public"
BYBIT_URL = "wss://stream.bybit.com/v5/public/linear"
ARCHIVO_DIR = Path(os.path.expanduser(os.environ.get("LIQ_LIQUIDACIONES_DIR", "~/liq-archivo/liquidaciones")))
DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
ESTADO_RUTA = DATA_DIR / "liquidaciones_real_estado.json"
SIMBOLOS_POR_DEFECTO = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "BNBUSDT", "HYPEUSDT", "AAVEUSDT", "ARBUSDT", "NEARUSDT", "RUNEUSDT", "ZECUSDT", "XAUTUSDT"]
LATIDO_S = 20                  # ping de aplicación (los dos exchanges lo piden)
SILENCIO_MAX_S = 75            # sin NINGÚN mensaje (ni pong) tanto tiempo: la conexión está muerta
ESPERA_MAX_S = 60
BYBIT_ARGS_POR_MENSAJE = 10    # Bybit limita los argumentos por suscripción

logger = logging.getLogger("liquidaciones_real")


# ───────────────────────────── puros (con tests) ─────────────────────────────

def eventos_okx(msg: dict) -> List[dict]:
    """Los eventos de un mensaje del canal `liquidation-orders`; cada uno trae su instId. Cualquier otra cosa (suscripción, avisos) devuelve []."""
    if not isinstance(msg, dict) or (msg.get("arg") or {}).get("channel") != "liquidation-orders":
        return []
    out = []
    for grupo in msg.get("data") or []:
        for d in (grupo or {}).get("details") or []:
            out.append({"instId": grupo.get("instId"), "instFamily": grupo.get("instFamily"), **d})
    return out


def eventos_bybit(msg: dict) -> List[dict]:
    """Los eventos de un mensaje `allLiquidation.<símbolo>` (cada uno: T=hora, s=símbolo, S=lado, v=tamaño, p=precio)."""
    if not isinstance(msg, dict) or not str(msg.get("topic", "")).startswith("allLiquidation."):
        return []
    return [dict(d) for d in (msg.get("data") or []) if isinstance(d, dict)]


def ts_evento(exchange: str, ev: dict) -> Optional[int]:
    """La hora del evento en ms; None si no se puede leer (entonces el día es el de recepción)."""
    try:
        v = int(ev["ts"] if exchange == "okx" else ev["T"])
        return v if v > 10 ** 12 else None              # un ts en segundos o basura no sirve para fechar
    except (KeyError, TypeError, ValueError):
        return None


def es_reenvio(exchange: str, ev: dict, abierto_ms: int, margen_s: float = 5.0) -> bool:
    """Un evento con hora anterior al momento en que se abrió la conexión (con margen) no es en vivo: es lo que el exchange reenvía al suscribirse."""
    t = ts_evento(exchange, ev)
    return t is not None and t < abierto_ms - margen_s * 1000


def topics_bybit(simbolos: List[str]) -> List[List[str]]:
    """Los tópicos agrupados en mensajes de a lo sumo BYBIT_ARGS_POR_MENSAJE."""
    t = [f"allLiquidation.{s}" for s in simbolos]
    return [t[i:i + BYBIT_ARGS_POR_MENSAJE] for i in range(0, len(t), BYBIT_ARGS_POR_MENSAJE)]


def debe_reconectar(ultimo_msg_ms: Optional[int], ahora_ms: int, limite_s: float = SILENCIO_MAX_S) -> bool:
    """Si pasó más del límite sin recibir NADA (los pong cuentan), la conexión está muerta aunque el socket diga lo contrario."""
    return ultimo_msg_ms is not None and (ahora_ms - ultimo_msg_ms) > limite_s * 1000


def dia_de(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d")


class Escritor:
    """Una línea por evento en ARCHIVO/<exchange>/<día>.jsonl. Abre y cierra en cada escritura: son pocos por minuto y así nada queda en un búfer si el proceso muere."""

    def __init__(self, base: Path):
        self.base = Path(base)
        self._lock = threading.Lock()

    def escribir(self, exchange: str, ev: dict, recibido_ms: int) -> Path:
        t = ts_evento(exchange, ev) or recibido_ms
        carpeta = self.base / exchange
        carpeta.mkdir(parents=True, exist_ok=True)
        ruta = carpeta / f"{dia_de(t)}.jsonl"
        linea = json.dumps({"r": recibido_ms, "e": ev}, separators=(",", ":"), ensure_ascii=False) + "\n"
        with self._lock, ruta.open("a", encoding="utf-8") as f:
            f.write(linea)
        return ruta

    def ya_esta(self, exchange: str, ev: dict) -> bool:
        """¿Ese evento (idéntico) ya está archivado en el archivo de SU día, comprimido o no? Se usa sólo para los reenvíos de la suscripción."""
        t = ts_evento(exchange, ev)
        if t is None:
            return False
        carpeta = self.base / exchange
        dia = dia_de(t)
        with self._lock:
            for ruta, abrir in ((carpeta / f"{dia}.jsonl", lambda p: p.read_text(encoding="utf-8")),
                                (carpeta / f"{dia}.jsonl.gz", lambda p: gzip.decompress(p.read_bytes()).decode("utf-8"))):
                if not ruta.exists():
                    continue
                for linea in abrir(ruta).splitlines():
                    try:
                        if json.loads(linea).get("e") == ev:
                            return True
                    except ValueError:
                        continue
        return False

    def comprimir_cerrados(self, hoy: str) -> int:
        """
        Comprime los días ANTERIORES a `hoy`. Si ya había un .gz de ese día (llegó un evento tardío después de comprimir), se FUSIONA: contenido del .gz + lo nuevo.
        Se verifica releyendo antes de borrar el .jsonl. Devuelve cuántos días se comprimieron.
        """
        hechos = 0
        for plano in sorted(self.base.glob("*/*.jsonl")):
            if plano.stem >= hoy:
                continue
            gz = plano.with_name(plano.name + ".gz")
            with self._lock:
                nuevo = plano.read_bytes()
                previo = gzip.decompress(gz.read_bytes()) if gz.exists() else b""
                total = previo + nuevo
                tmp = gz.with_name(gz.name + ".tmp")
                tmp.write_bytes(gzip.compress(total, 6, mtime=0))
                if gzip.decompress(tmp.read_bytes()) != total:
                    tmp.unlink()
                    raise RuntimeError(f"{plano}: la copia comprimida no coincide")
                os.replace(tmp, gz)
                plano.unlink()
            hechos += 1
        return hechos


# ───────────────────────────── red ─────────────────────────────

class Fuente(threading.Thread):
    """Una conexión WebSocket con reconexión (espera creciente), latido y detección de silencio."""

    def __init__(self, nombre: str, url: str, suscripciones: List[dict], latido, interpretar, escritor: Escritor, parar: threading.Event):
        super().__init__(name=nombre, daemon=True)
        self.nombre, self.url, self.suscripciones, self._latido, self._interpretar = nombre, url, suscripciones, latido, interpretar
        self.escritor, self.parar = escritor, parar
        self.conectado = False
        self.ultimo_msg_ms: Optional[int] = None
        self.ultimo_evento_ms: Optional[int] = None
        self.abierto_ms = 0                  # cuándo se abrió ESTA conexión: lo anterior que llegue es un reenvío de la suscripción
        self.eventos = 0
        self.reenvios_omitidos = 0
        self.reconexiones = 0
        self._ws = None

    def _on_open(self, ws):
        self.conectado = True
        self.ultimo_msg_ms = self.abierto_ms = int(time.time() * 1000)
        for s in self.suscripciones:
            ws.send(json.dumps(s))
        logger.info("%s: conectado, %d suscripción(es)", self.nombre, len(self.suscripciones))

    def _on_message(self, ws, texto):
        ahora = int(time.time() * 1000)
        self.ultimo_msg_ms = ahora
        if texto == "pong":
            return
        try:
            msg = json.loads(texto)
        except ValueError:
            return
        if isinstance(msg, dict) and (msg.get("success") is False or msg.get("event") == "error"):
            logger.warning("%s: el servidor rechazó algo: %s", self.nombre, str(msg)[:200])
        for ev in self._interpretar(msg):
            try:
                if es_reenvio(self.nombre, ev, self.abierto_ms) and self.escritor.ya_esta(self.nombre, ev):
                    self.reenvios_omitidos += 1
                    continue
                self.escritor.escribir(self.nombre, ev, ahora)
                self.eventos += 1
                self.ultimo_evento_ms = ahora
            except OSError as e:
                logger.error("%s: no se pudo escribir un evento: %s", self.nombre, e)

    def _vigilar(self):
        """Latido y detección de silencio, aparte del hilo del socket."""
        while not self.parar.is_set() and self._ws is not None and self.conectado:
            if self.parar.wait(LATIDO_S):
                return
            ws = self._ws
            if ws is None or not self.conectado:
                return
            if debe_reconectar(self.ultimo_msg_ms, int(time.time() * 1000)):
                logger.warning("%s: %d s sin recibir nada; se reconecta", self.nombre, SILENCIO_MAX_S)
                ws.close()
                return
            try:
                ws.send(self._latido())
            except Exception:                           # noqa: BLE001  el cierre lo maneja el bucle principal
                return

    def run(self):
        import websocket
        espera = 1.0
        while not self.parar.is_set():
            inicio = time.time()
            self._ws = websocket.WebSocketApp(
                self.url, on_open=self._on_open, on_message=self._on_message,
                on_error=lambda ws, e: logger.warning("%s: error de conexión: %s", self.nombre, str(e)[:150]),
                on_close=lambda ws, c, m: None)
            hilo = threading.Thread(target=lambda: (self.parar.wait(2), self._vigilar()), daemon=True)
            hilo.start()
            try:
                self._ws.run_forever()
            except Exception as e:                      # noqa: BLE001
                logger.warning("%s: cayó la conexión: %s", self.nombre, str(e)[:150])
            self.conectado = False
            if self.parar.is_set():
                break
            self.reconexiones += 1
            espera = 1.0 if (time.time() - inicio) > 120 else min(ESPERA_MAX_S, espera * 2)     # una conexión que duró no cuenta como falla
            logger.info("%s: desconectado, se reintenta en %.0f s (reconexión %d)", self.nombre, espera, self.reconexiones)
            self.parar.wait(espera)

    def estado(self) -> dict:
        return {"conectado": self.conectado, "ultimo_mensaje_ms": self.ultimo_msg_ms, "ultimo_evento_ms": self.ultimo_evento_ms,
                "eventos": self.eventos, "reconexiones": self.reconexiones, "reenvios_omitidos": self.reenvios_omitidos}


def _simbolos_del_mapa() -> List[str]:
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from simbolos_mapa import simbolos_del_mapa
        return list(simbolos_del_mapa())
    except Exception:                                   # noqa: BLE001
        return list(SIMBOLOS_POR_DEFECTO)


def escribir_estado(fuentes: Dict[str, Fuente], inicio_ms: int, ruta: Path = ESTADO_RUTA) -> None:
    datos = {"iniciado_ms": inicio_ms, "actualizado_ms": int(time.time() * 1000), **{n: f.estado() for n, f in fuentes.items()}}
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_text(json.dumps(datos, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, ruta)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s", stream=sys.stdout)
    parar = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: parar.set())
    escritor = Escritor(ARCHIVO_DIR)
    simbolos = _simbolos_del_mapa()
    fuentes = {
        "okx": Fuente("okx", OKX_URL, [{"op": "subscribe", "args": [{"channel": "liquidation-orders", "instType": "SWAP"}]}], lambda: "ping", eventos_okx, escritor, parar),
        "bybit": Fuente("bybit", BYBIT_URL, [{"op": "subscribe", "args": a} for a in topics_bybit(simbolos)], lambda: json.dumps({"op": "ping"}), eventos_bybit, escritor, parar),
    }
    logger.info("arranca: OKX (todos los swaps) y Bybit (%d símbolos) -> %s", len(simbolos), ARCHIVO_DIR)
    inicio = int(time.time() * 1000)
    for f in fuentes.values():
        f.start()
    ultimo_dia = None
    while not parar.is_set():
        hoy = dia_de(int(time.time() * 1000))
        if hoy != ultimo_dia:                           # al arrancar y cada vez que cambia el día UTC
            try:
                n = escritor.comprimir_cerrados(hoy)
                if n:
                    logger.info("comprimidos %d día(s) cerrados", n)
            except Exception as e:                      # noqa: BLE001
                logger.error("no se pudieron comprimir los días cerrados: %s", e)
            ultimo_dia = hoy
        try:
            escribir_estado(fuentes, inicio)
        except OSError as e:
            logger.warning("no se pudo escribir el estado: %s", e)
        parar.wait(60)
    logger.info("detenido")
    return 0


if __name__ == "__main__":
    sys.exit(main())
