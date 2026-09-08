"""
Configuración central de Radar RHC. Nada de direcciones ni cadencias sueltas
en otros módulos — todo lo que se pueda cambiar vive acá.

Cada dirección de contrato de este archivo está verificada en vivo contra el
RPC real de Robinhood Chain el 2026-09-08 (ver docs/radar_rhc_discovery.md en
la raíz del repo para el detalle de cómo se verificó cada una — no salió de
memoria ni de un placeholder plausible). Si alguna vez hay que agregar un
launchpad nuevo, el mismo documento explica el método: factory/evento
reportado por una fuente -> calcular el topic0 real -> confirmarlo contra
`eth_getLogs` con datos reales antes de confiar en él.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _i(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


# ── Chain ──────────────────────────────────────────────────────────────────
CHAIN_ID = 4663
RPC_URL_DEFAULT = "https://rpc.mainnet.chain.robinhood.com"

# ── Registro oficial de Stock Tokens ─────────────────────────────────────────
# Gratis, sin API key. Devuelve símbolo/dirección/decimales/ISIN de los 194
# activos, con su dirección POR CHAIN (hay que filtrar chainId==4663). Se
# cachea localmente con TTL propio — no tiene sentido pollearla tan seguido
# como el descubrimiento de tokens, la lista de acciones tokenizadas cambia
# rarísima vez comparado con cuántos memecoins se lanzan por hora.
STOCK_ASSETS_API_URL = "https://api.robinhood.com/rhj/assets"
STOCK_ASSETS_CACHE_TTL_MIN = 60 * 12  # 12h: alcanza de sobra, no es urgente

# ── Launchpads soportados en esta fase ───────────────────────────────────────
# Long.xyz y Bankr NO están acá: ver docs/radar_rhc_discovery.md, sección
# "Falta antes de cerrar Fase 0" — no se encontró el factory de Long.xyz, y
# Bankr resultó rutear directo por Uniswap v4 en vez de tener un factory
# propio (falta confirmar el PoolManager de esta chain). Agregarlos es
# extender este diccionario una vez resueltos esos puntos, no tocar el
# collector.
#
# `event_abi` es el fragmento MÍNIMO de ABI necesario para que web3 pueda
# decodificar el log (un solo evento, no hace falta el contrato completo).
# `param_map` documenta a qué campo de `rhc_tokens` va cada parámetro
# decodificado — así el decoder no tiene índices mágicos.
LAUNCHPADS: dict[str, dict] = {
    "pons": {
        "address": "0x7ed598bcef8bd9edd8c97a195c6d13f40801ec7e",
        "event_name": "TokenLaunched",
        # Verificado: eth_getLogs con este ABI sobre logs reales decodificó
        # un pairToken que coincide EXACTO con la dirección oficial de NVDA.
        "event_abi": {
            "anonymous": False,
            "inputs": [
                {"indexed": True, "name": "token", "type": "address"},
                {"indexed": True, "name": "curve", "type": "address"},
                {"indexed": True, "name": "deployer", "type": "address"},
                {"indexed": False, "name": "pairToken", "type": "address"},
                {"indexed": False, "name": "launchConfigId", "type": "uint256"},
                {"indexed": False, "name": "graduationThreshold", "type": "uint256"},
            ],
            "name": "TokenLaunched",
            "type": "event",
        },
        "field_map": {"token": "token_address", "pairToken": "quote_token", "deployer": "deployer"},
    },
    "flap": {
        # Los eventos salen de la dirección del PROXY, no de las
        # "implementaciones" — verificado: eth_getLogs con este topic0 dio
        # resultados reales acá y vacío en las otras dos direcciones
        # reportadas por Bitquery (consistente con un patrón
        # proxy/delegatecall: el emit queda atribuido a quien recibió la
        # llamada externa, no a quien tiene el código).
        "address": "0x26605f322f7ff986f381bb9a6e3f5dab0beaeb09",
        "event_name": "TokenCreated",
        "event_abi": {
            "anonymous": False,
            "inputs": [
                {"indexed": False, "name": "ts", "type": "uint256"},
                {"indexed": False, "name": "creator", "type": "address"},
                {"indexed": False, "name": "nonce", "type": "uint256"},
                {"indexed": False, "name": "token", "type": "address"},
                {"indexed": False, "name": "name", "type": "string"},
                {"indexed": False, "name": "symbol", "type": "string"},
                {"indexed": False, "name": "meta", "type": "string"},
            ],
            "name": "TokenCreated",
            "type": "event",
        },
        "field_map": {"token": "token_address", "creator": "deployer", "name": "name", "symbol": "symbol"},
        # Flap no trae el quote asset en el propio evento de creación (a
        # diferencia de Pons) — el par se define en un segundo paso hacia el
        # pool. Hasta resolver dónde leerlo, queda sin dato (nunca
        # inventado) y el token se guarda igual: no tener el quote asset
        # todavía no debería bloquear el registro del token en sí.
        "quote_token_in_event": False,
    },
}

# ── Evento ERC-20 estándar (universal, no depende de ningún launchpad) ──────
# Con esto se puede seguir holders/tx/compradores únicos de CUALQUIER token
# sin necesitar el ABI de su curva de bonding ni de su pool — ver
# docs/radar_rhc_discovery.md, hallazgo de Fase 0.
ERC20_TRANSFER_EVENT_ABI = {
    "anonymous": False,
    "inputs": [
        {"indexed": True, "name": "from", "type": "address"},
        {"indexed": True, "name": "to", "type": "address"},
        {"indexed": False, "name": "value", "type": "uint256"},
    ],
    "name": "Transfer",
    "type": "event",
}
ZERO_ADDRESS = "0x0000000000000000000000000000000000000000"


@dataclass(frozen=True)
class Settings:
    rpc_url: str = os.environ.get("RHC_RPC_URL", RPC_URL_DEFAULT)
    db_path: str = os.environ.get("RHC_DB_PATH", "/data/radar_rhc.db")

    # Descubrimiento de tokens nuevos: cada 5 min, pide poco rango de bloques
    # cada vez (bloques de ~100ms => ~3000 bloques en 5 min).
    discovery_interval_min: int = _i("RHC_DISCOVERY_INTERVAL_MIN", 5)

    # Snapshots: cadencia diferenciada según la edad del token (spec).
    snapshot_interval_min: int = _i("RHC_SNAPSHOT_INTERVAL_MIN", 15)
    snapshot_young_max_hours: int = _i("RHC_SNAPSHOT_YOUNG_MAX_HOURS", 48)
    snapshot_interval_old_min: int = _i("RHC_SNAPSHOT_INTERVAL_OLD_MIN", 360)  # 6h

    # Retiro del tracking activo. El spec pide "más de 7 días y score bajo
    # sostenido" — el score todavía no existe (llega en Fase 4), así que por
    # ahora sólo se aplica el criterio de edad; queda documentado en el
    # código de retiro que falta sumar la condición de score.
    retire_after_days: int = _i("RHC_RETIRE_AFTER_DAYS", 7)

    # Rango de bloques por página de eth_getLogs. Chico a propósito: bloques
    # de ~100ms hacen que un rango grande devuelva MUCHOS logs de una, y la
    # respuesta se vuelve pesada. Mejor varias páginas chicas con backoff que
    # una sola gigante que se cae.
    blocks_per_page: int = _i("RHC_BLOCKS_PER_PAGE", 5000)

    # Backoff exponencial ante rate limit. Verificado en vivo: el RPC público
    # devuelve 429 bajo ráfaga sin ningún delay — no es un caso raro,
    # hace falta desde el primer despliegue.
    rpc_max_retries: int = _i("RHC_RPC_MAX_RETRIES", 5)
    rpc_backoff_base_s: float = _f("RHC_RPC_BACKOFF_BASE_S", 1.0)
    rpc_backoff_max_s: float = _f("RHC_RPC_BACKOFF_MAX_S", 30.0)

    run_on_start: bool = os.environ.get("RHC_RUN_ON_START", "1") not in ("0", "false", "no")
    tz: str = os.environ.get("TZ", "UTC")


settings = Settings()
