"""
Con qué exchange habla el bot: Bybit (el de siempre, por defecto) o Bitunix (BOT_EXCHANGE=bitunix).

`bybit_auth` de este módulo es un PROXY: cada vez que se usa, resuelve contra el cliente elegido. Así los módulos del bot
siguen escribiendo `bybit_auth.get(...)`, `.post(...)`, `.posiciones()`... y no saben cuál hay detrás. Con Bybit el proxy
devuelve el módulo `signals.bybit_auth` tal cual, así que nada cambia (y los tests que lo parchean siguen funcionando).

Un valor desconocido en BOT_EXCHANGE levanta ValueError: un error de tipeo no puede mandar órdenes reales a otro lado ni
caer en silencio a Bybit demo.
"""

from __future__ import annotations

import os

VALIDOS = ("bybit", "bitunix")


def nombre() -> str:
    v = os.environ.get("BOT_EXCHANGE", "bybit").strip().lower() or "bybit"
    if v not in VALIDOS:
        raise ValueError(f"BOT_EXCHANGE={v!r} no es válido (use {' o '.join(VALIDOS)})")
    return v


def es_bitunix() -> bool:
    return nombre() == "bitunix"


def cliente():
    if es_bitunix():
        from signals import bitunix_como_bybit
        return bitunix_como_bybit
    from signals import bybit_auth as _bybit_auth
    return _bybit_auth


class _Proxy:
    def __getattr__(self, atributo):
        return getattr(cliente(), atributo)


bybit_auth = _Proxy()
