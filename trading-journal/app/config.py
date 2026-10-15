"""Configuración por variables de entorno, con defaults que ya funcionan."""

from __future__ import annotations

import os
from dataclasses import dataclass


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


# Verificado contra la documentación oficial (2026-10-14):
#   GET /api/v1/futures/position/get_history_positions  — 10 req/seg/uid
#   GET /api/v1/futures/trade/get_history_trades        — fills, con fee por rol
BITUNIX_BASE_URL = os.environ.get("JOURNAL_BITUNIX_URL", "https://fapi.bitunix.com")
HISTORY_POSITIONS_PATH = "/api/v1/futures/position/get_history_positions"
HISTORY_TRADES_PATH = "/api/v1/futures/trade/get_history_trades"

# Máximo que acepta el endpoint por página (default 10, tope 100).
PAGE_LIMIT = 100


@dataclass(frozen=True)
class Settings:
    db_path: str = os.environ.get("JOURNAL_DB_PATH", "/data/journal.db")

    # Credenciales de SÓLO LECTURA. Van por entorno (archivo .env del servicio,
    # fuera del repo), nunca en la base ni en el código. Si faltan, el servicio
    # arranca igual y sirve lo que ya tenga sincronizado.
    bitunix_api_key: str | None = os.environ.get("JOURNAL_BITUNIX_API_KEY") or None
    bitunix_secret_key: str | None = os.environ.get("JOURNAL_BITUNIX_SECRET_KEY") or None
    bitunix_label: str = os.environ.get("JOURNAL_BITUNIX_LABEL", "Bitunix")

    sync_minutes: int = _i("JOURNAL_SYNC_MINUTES", 10)
    run_on_start: bool = os.environ.get("JOURNAL_RUN_ON_START", "1") not in ("0", "false", "no")
    backfill_days: int = _i("JOURNAL_BACKFILL_DAYS", 365)

    # Zona horaria de las métricas con sentido de calendario. "Opero mal los
    # domingos a la noche" es una afirmación sobre la hora de quien opera: con
    # Europe/Madrid, una operación de las 22:00 de Buenos Aires caía en el día
    # siguiente y el calendario mentía por tres o cuatro horas.
    tz: str = os.environ.get("JOURNAL_TZ", "America/Argentina/Buenos_Aires")

    # ── Plan de trading ────────────────────────────────────────────────────
    # Todo lo que sigue define qué es "cumplir el plan". Son parámetros, no
    # constantes: el día que cambie el tamaño de la cuenta o la regla, se
    # cambian acá y todas las métricas se recalculan solas.

    # Cuánto vale 1R en USDT. Es el riesgo por operación, no el tamaño de la
    # posición: con 1R = 200 y 40x, una pérdida de -2.251 son -11,26R.
    r_value: float = _f("JOURNAL_R_VALUE", 200.0)

    # Pérdida por encima de la cual el stop no se respetó. 1,2R y no 1,0R para
    # dar lugar al slippage y a las comisiones de una salida normal.
    max_loss_r: float = _f("JOURNAL_MAX_LOSS_R", 1.2)

    # R:R mínimo para considerar que la operación estaba dentro del plan.
    min_rr: float = _f("JOURNAL_MIN_RR", 3.0)

    # Horas por encima de las cuales la operación se aguantó de más. El plan es
    # scalping en 15m: a las 2 horas la tesis ya se confirmó o se murió.
    max_duration_hours: float = _f("JOURNAL_MAX_DURATION_HOURS", 2.0)

    # ── Alertas ────────────────────────────────────────────────────────────
    # Se reusan el bot y el chat que ya tiene la VM. Si faltan, las alertas se
    # saltean en silencio: no es un error, es que no están configuradas.
    telegram_bot_token: str | None = os.environ.get("JOURNAL_TELEGRAM_BOT_TOKEN") or None
    telegram_chat_id: str | None = os.environ.get("JOURNAL_TELEGRAM_CHAT_ID") or None
    alerts_enabled: bool = os.environ.get("JOURNAL_ALERTS", "1") not in ("0", "false", "no")

    @property
    def has_bitunix_credentials(self) -> bool:
        return bool(self.bitunix_api_key and self.bitunix_secret_key)

    @property
    def has_telegram(self) -> bool:
        return bool(self.alerts_enabled and self.telegram_bot_token and self.telegram_chat_id)

    def as_plan(self) -> dict:
        """El plan, para que la UI muestre contra qué se está midiendo."""
        return {
            "r_value": self.r_value,
            "max_loss_r": self.max_loss_r,
            "min_rr": self.min_rr,
            "max_duration_hours": self.max_duration_hours,
            "timezone": self.tz,
        }


settings = Settings()
