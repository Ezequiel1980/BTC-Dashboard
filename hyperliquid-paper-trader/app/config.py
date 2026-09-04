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
    db_path: str = os.environ.get("HLPT_DB_PATH", "/data/paper_trades.db")

    # hyperliquid-monitor publica su puerto como 127.0.0.1:8088 en el HOST, a
    # propósito, para no exponerlo en la LAN (ver su README). Un contenedor en
    # red bridge normal llegaría por la IP del gateway de Docker, no por
    # 127.0.0.1, y ese bind específico lo rechaza. Por eso este servicio corre
    # con network_mode: host (ver docker-compose.yml) en vez de compartir una
    # red de Docker con el colector — así 127.0.0.1 acá adentro es el mismo
    # 127.0.0.1 del host, sin tocar ni un byte de la config de hyperliquid-monitor.
    hlm_base_url: str = os.environ.get("HLPT_HLM_URL", "http://127.0.0.1:8088")

    # Notional fijo por posición simulada. Es contabilidad de simulación, no
    # una decisión de riesgo real — ejecución real (si alguna vez se hace) es
    # una fase aparte con su propio dimensionamiento. Ver README.
    notional_usd: float = _f("HLPT_NOTIONAL_USD", 100.0)

    poll_minutes: int = _i("HLPT_POLL_MINUTES", 60)
    # Correr apenas arranca el contenedor: sin esto un reinicio deja el
    # dashboard vacío hasta 60 minutos.
    run_on_start: bool = os.environ.get("HLPT_RUN_ON_START", "1") not in ("0", "false", "no")

    http_timeout_s: float = _f("HLPT_HTTP_TIMEOUT_S", 10)

    tz: str = os.environ.get("TZ", "UTC")


settings = Settings()
