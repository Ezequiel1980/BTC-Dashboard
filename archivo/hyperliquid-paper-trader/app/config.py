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

    # ── Filtros de entrada (v2) ──────────────────────────────────────────────
    # Los dos valores de abajo NO salieron de buscar qué maximiza el PnL: cada
    # uno ataca una patología estructural medida en los datos. Ver README,
    # "Filtros: mecanismo, no ajuste".

    # En un libro fino el funding no está arbitrado y su z-score mide ruido, no
    # posicionamiento. Medido sobre 4.5 días reales: el 79% de las entradas de
    # la v1 venían de activos bajo este piso, y su retorno era indistinguible
    # del azar (t = -0.67 y -0.47 en los buckets <$1M y $1-10M).
    min_volume_usd: float = _f("HLPT_MIN_VOLUME_USD", 10_000_000)

    # Guard contra el denominador ~0 del z-score (limitación #4 del README de
    # hyperliquid-monitor). El piso de volumen NO alcanza para esto: XRP tiene
    # 0.05% de desvío anualizado en su funding, DOGE 0.57%, ETH 0.60% — los más
    # líquidos son los peores. Con un desvío así, cualquier movimiento trivial
    # da z-score enorme. Este filtro exige que el funding esté ECONÓMICAMENTE
    # caro, no sólo estadísticamente raro.
    min_funding_dev_ann_pct: float = _f("HLPT_MIN_FUNDING_DEV_ANN", 10.0)

    poll_minutes: int = _i("HLPT_POLL_MINUTES", 60)
    # Correr apenas arranca el contenedor: sin esto un reinicio deja el
    # dashboard vacío hasta 60 minutos.
    run_on_start: bool = os.environ.get("HLPT_RUN_ON_START", "1") not in ("0", "false", "no")

    http_timeout_s: float = _f("HLPT_HTTP_TIMEOUT_S", 10)

    tz: str = os.environ.get("TZ", "UTC")


settings = Settings()
