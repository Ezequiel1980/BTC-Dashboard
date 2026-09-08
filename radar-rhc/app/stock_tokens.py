"""
Registro de Stock Tokens (los quote assets), contra la API oficial y gratuita
de Robinhood — verificado en vivo, sin API key:

    GET https://api.robinhood.com/rhj/assets

Devuelve símbolo, nombre, dirección por chain y decimales de 194 activos
(2026-09-08). Se cachea en memoria con un TTL — no tiene sentido pedirla en
cada ciclo de descubrimiento (cada 5 min): la lista de acciones tokenizadas
cambia rarísima vez comparado con cuántos tokens nuevos aparecen.

Nota para Fase 4 (no aplica todavía): los Stock Tokens implementan ERC-8056
("Scaled UI Amount Extension") y traen un `currentMultiplier` — hoy en 1.0
para todos, pero un split corporativo lo cambiaría. Si en algún momento se
necesita el valor en USD de la liquidez (no sólo la cantidad nativa del
quote asset), hay que aplicar ese multiplicador, no asumirlo fijo.
"""

from __future__ import annotations

import logging
import time
from typing import Optional

import httpx

from .config import CHAIN_ID, STOCK_ASSETS_API_URL, STOCK_ASSETS_CACHE_TTL_MIN

logger = logging.getLogger(__name__)


class StockTokenRegistry:
    def __init__(self):
        self._by_address: dict[str, dict] = {}
        self._fetched_at: float = 0.0

    def _stale(self) -> bool:
        return (time.time() - self._fetched_at) > STOCK_ASSETS_CACHE_TTL_MIN * 60

    def refresh(self, client: httpx.Client, force: bool = False) -> bool:
        """True si refrescó de verdad. Si falla, deja el cache viejo tal
        cual — un registro desactualizado por unas horas es preferible a
        tirar abajo el descubrimiento porque la API de Robinhood tuvo un
        mal momento."""
        if not force and self._by_address and not self._stale():
            return False
        try:
            r = client.get(STOCK_ASSETS_API_URL, timeout=15.0)
            r.raise_for_status()
            assets = r.json().get("assets", [])
        except Exception as e:  # noqa: BLE001
            logger.warning("no se pudo refrescar el registro de Stock Tokens: %s", e)
            return False

        by_address: dict[str, dict] = {}
        for a in assets:
            for dep in a.get("deployments", []):
                if dep.get("chainId") != CHAIN_ID:
                    continue
                addr = dep["contractAddress"].lower()
                by_address[addr] = {
                    "symbol": a.get("tokenSymbol"),
                    "name": a.get("tokenName"),
                    "decimals": a.get("tokenDecimals"),
                    "multiplier": a.get("currentMultiplier"),
                    "status": a.get("status"),
                }
        if by_address:
            self._by_address = by_address
            self._fetched_at = time.time()
            logger.info("registro de Stock Tokens actualizado: %d activos en chain %d", len(by_address), CHAIN_ID)
            return True
        return False

    def lookup(self, address: str | None) -> Optional[dict]:
        if not address:
            return None
        return self._by_address.get(address.lower())

    def is_stock_token(self, address: str | None) -> bool:
        return self.lookup(address) is not None


registry = StockTokenRegistry()
