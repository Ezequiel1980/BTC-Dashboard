"""
Cliente RPC contra Robinhood Chain, con backoff exponencial.

Verificado en vivo (2026-09-08, ver docs/radar_rhc_discovery.md): el RPC
público devuelve 429 bajo ráfaga sin ningún delay entre calls. No es un caso
raro a contemplar "por las dudas" — pasó en la primera prueba real. El spec
además pide explícito: si el RPC falla, el ciclo tiene que fallar en
silencio y loguear, nunca tirar abajo el scheduler.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from .config import settings

logger = logging.getLogger(__name__)


class RpcError(RuntimeError):
    pass


class RhcRpcClient:
    def __init__(self, url: str | None = None):
        self.url = url or settings.rpc_url

    def _call(self, client: httpx.Client, method: str, params: list) -> Any:
        last: Exception | None = None
        for attempt in range(settings.rpc_max_retries):
            try:
                r = client.post(
                    self.url,
                    json={"jsonrpc": "2.0", "method": method, "params": params, "id": 1},
                    timeout=20.0,
                )
                # Un 429 de HTTP nunca debería pasar contra un RPC bien
                # comportado (debería venir como error JSON-RPC), pero se
                # cubre igual: verificado que este RPC en particular lo
                # manda como error JSON-RPC 429 con status HTTP 200.
                r.raise_for_status()
                body = r.json()
                if "error" in body:
                    code = body["error"].get("code")
                    if code == 429 or code == -32005:  # -32005: límite estándar "too many requests"
                        raise RpcError(f"rate limited: {body['error']}")
                    raise RpcError(f"{method} error: {body['error']}")
                return body["result"]
            except (httpx.HTTPError, RpcError) as e:
                last = e
                if attempt < settings.rpc_max_retries - 1:
                    delay = min(settings.rpc_backoff_base_s * (2**attempt), settings.rpc_backoff_max_s)
                    logger.warning("%s falló (intento %d): %s. Reintentando en %.1fs...", method, attempt + 1, e, delay)
                    time.sleep(delay)
        raise RpcError(f"{method} falló tras {settings.rpc_max_retries} intentos: {last}")

    def block_number(self, client: httpx.Client) -> int:
        return int(self._call(client, "eth_blockNumber", []), 16)

    def get_logs(
        self,
        client: httpx.Client,
        address: str,
        topics: list[str | None],
        from_block: int,
        to_block: int,
    ) -> list[dict]:
        return self._call(
            client,
            "eth_getLogs",
            [{
                "address": address,
                "topics": topics,
                "fromBlock": hex(from_block),
                "toBlock": hex(to_block),
            }],
        )

    def get_block_timestamp(self, client: httpx.Client, block_number: int) -> int:
        block = self._call(client, "eth_getBlockByNumber", [hex(block_number), False])
        return int(block["timestamp"], 16)

    def eth_call_batch(
        self, client: httpx.Client, calls: list[tuple[str, str]], batch_size: int = 75
    ) -> dict[int, str | None]:
        """
        `calls` es una lista de (address, calldata). Devuelve {índice: hex del
        resultado crudo, o None si ese call individual falló} — el índice es
        la posición en `calls`, para que el que llama pueda emparejar cada
        resultado con el pedido que lo originó.

        Mismo patrón de batching y mismo backoff que
        `get_block_timestamps_batch` — ver ese docstring para por qué NO se
        reduce el tamaño del batch ante un 429 (el límite parece ser por
        cantidad de sub-llamadas en una ventana de tiempo, no por tamaño de
        payload; reintentar el mismo batch con backoff funcionó, partirlo no).
        """
        out: dict[int, str | None] = {}
        for i in range(0, len(calls), batch_size):
            chunk = list(enumerate(calls))[i : i + batch_size]
            payload = [
                {
                    "jsonrpc": "2.0",
                    "method": "eth_call",
                    "params": [{"to": addr, "data": data}, "latest"],
                    "id": idx,
                }
                for idx, (addr, data) in chunk
            ]
            last: Exception | None = None
            for attempt in range(settings.rpc_max_retries):
                try:
                    r = client.post(self.url, json=payload, timeout=30.0)
                    r.raise_for_status()
                    for item in r.json():
                        out[item["id"]] = item.get("result")
                    break
                except (httpx.HTTPError, ValueError) as e:
                    last = e
                    if attempt < settings.rpc_max_retries - 1:
                        delay = min(settings.rpc_backoff_base_s * (2**attempt), settings.rpc_backoff_max_s)
                        logger.warning(
                            "batch eth_call falló (intento %d, %d calls): %s. Reintentando en %.1fs...",
                            attempt + 1, len(chunk), e, delay,
                        )
                        time.sleep(delay)
            else:
                logger.error("batch eth_call de %d calls falló tras %d intentos: %s", len(chunk), settings.rpc_max_retries, last)
        return out

    def get_block_timestamps_batch(
        self, client: httpx.Client, block_numbers: list[int], batch_size: int = 75
    ) -> dict[int, int]:
        """
        Timestamps de varios bloques en pocos round-trips en vez de uno por
        bloque. Hace falta de verdad: se midió en vivo que un solo ciclo de
        descubrimiento de Pons puede traer más de 1500 logs en 30 minutos —
        pedir el timestamp uno por uno (una llamada HTTP secuencial cada uno,
        ~300-500ms medidos) hubiera tardado varios MINUTOS, con un ciclo
        programado cada 5. El RPC soporta batching JSON-RPC estándar
        (verificado en vivo: un POST con un array de requests devuelve un
        array de respuestas).

        Sobre el rate limit de los batches: se probó (2026-09-08) reducir el
        batch a la mitad ante un 429 en vez de reintentar el mismo tamaño con
        backoff normal, pensando que el límite era por TAMAÑO de batch. No lo
        es: con el backoff acortado para poder iterar más rápido, batches de
        cualquier tamaño (100, 50, 25) fallaron todos sus intentos seguidos,
        mientras que con el backoff normal (1s/2s/4s/8s/16s) un batch de 100
        SÍ pasaba, típicamente al segundo o tercer intento. Eso apunta a un
        límite por CANTIDAD DE SUB-LLAMADAS EN UNA VENTANA DE TIEMPO (cada
        item de un batch probablemente cuenta contra la misma cuota que una
        llamada individual), no por tamaño del payload — partir el batch más
        chico dispara MÁS llamadas más rápido, que es lo contrario de lo que
        hace falta. La solución correcta es la aburrida: reintentar el MISMO
        batch con el backoff exponencial completo, dejando que la ventana de
        cuota se libere sola.
        """
        unique = sorted(set(block_numbers))
        out: dict[int, int] = {}

        for i in range(0, len(unique), batch_size):
            chunk = unique[i : i + batch_size]
            payload = [
                {"jsonrpc": "2.0", "method": "eth_getBlockByNumber", "params": [hex(b), False], "id": b}
                for b in chunk
            ]
            last: Exception | None = None
            for attempt in range(settings.rpc_max_retries):
                try:
                    r = client.post(self.url, json=payload, timeout=30.0)
                    r.raise_for_status()
                    for item in r.json():
                        if item.get("result"):
                            out[item["id"]] = int(item["result"]["timestamp"], 16)
                    break
                except (httpx.HTTPError, ValueError) as e:
                    last = e
                    if attempt < settings.rpc_max_retries - 1:
                        delay = min(settings.rpc_backoff_base_s * (2**attempt), settings.rpc_backoff_max_s)
                        logger.warning(
                            "batch eth_getBlockByNumber falló (intento %d, %d bloques): %s. Reintentando en %.1fs...",
                            attempt + 1, len(chunk), e, delay,
                        )
                        time.sleep(delay)
            else:
                logger.error("batch de %d bloques falló tras %d intentos: %s", len(chunk), settings.rpc_max_retries, last)

        return out
