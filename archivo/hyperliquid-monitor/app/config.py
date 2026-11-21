"""Configuración por variables de entorno, con defaults que ya funcionan."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _i(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Settings:
    db_path: str = os.environ.get("HLM_DB_PATH", "/data/hyperliquid.db")

    # Piso de volumen para pedir la vela horaria. Es 1 request por activo, así
    # que se limita a los que mueven algo. Medido el 2026-09-03 sobre los 177
    # activos vivos: con $1M/día quedan 64 activos que son el 99,5% del volumen
    # total del exchange. Bajarlo agrega requests y casi nada de volumen real.
    candle_volume_floor_usd: float = _f("HLM_CANDLE_VOLUME_FLOOR_USD", 1_000_000)

    # Pausa entre velas para no golpear la API. 64 activos x 0.15s = ~10s por
    # ciclo, holgadamente dentro del límite de Hyperliquid.
    candle_delay_s: float = _f("HLM_CANDLE_DELAY_S", 0.15)

    poll_minutes: int = _i("HLM_POLL_MINUTES", 60)
    # Correr apenas arranca el contenedor en vez de esperar la primera hora:
    # sin esto un reinicio deja el dashboard vacío hasta 60 minutos.
    run_on_start: bool = os.environ.get("HLM_RUN_ON_START", "1") not in ("0", "false", "no")

    http_timeout_s: float = _f("HLM_HTTP_TIMEOUT_S", 20)
    max_retries: int = _i("HLM_MAX_RETRIES", 3)

    tz: str = os.environ.get("TZ", "UTC")


settings = Settings()
