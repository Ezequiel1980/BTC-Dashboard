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


# Verificados en vivo (2026-09-09), gratis y sin API key:
LEADERBOARD_URL = "https://stats-data.hyperliquid.xyz/Mainnet/leaderboard"
INFO_URL = "https://api.hyperliquid.xyz/info"
EXPLORER_ADDRESS_URL_BASE = "https://app.hyperliquid.xyz/explorer/address/"


@dataclass(frozen=True)
class Settings:
    db_path: str = os.environ.get("HLWT_DB_PATH", "/data/whale_tracker.db")

    # Selección de wallets a trackear, vía el leaderboard oficial. El piso de
    # accountValue evita confundir una racha corta en una cuenta chica con un
    # trader consistente — mismo criterio de "tasa base" que el resto del repo.
    top_n: int = _i("HLWT_TOP_N", 30)
    min_account_value_usd: float = _f("HLWT_MIN_ACCOUNT_VALUE_USD", 1_000_000)
    # MUESTRA AMPLIADA, sólo posiciones: cuántas wallets grandes MÁS (por tamaño de cuenta, no por desempeño) se sondean únicamente para el
    # mapa de liquidación real. No generan alertas, no entran al ranking ni al consenso y no se les piden fills. 0 = apagada (comportamiento
    # de siempre). Se usa el mismo piso de cuenta y de volumen del mes que el resto, y se excluyen los bots de alta frecuencia.
    muestra_n: int = _i("HLWT_MUESTRA_N", 0)
    # MUESTRA DE SÓLO BTC: cuántas cuentas MÁS (siguientes en tamaño a las anteriores) se miran sólo por su posición de BTC; del resto de su libro no
    # se guarda nada. De ellas, las que tienen BTC se miran en cada ciclo y de las demás se revisan hasta `btc_revisar_por_ciclo` por turno.
    muestra_btc_n: int = _i("HLWT_MUESTRA_BTC_N", 0)
    btc_revisar_por_ciclo: int = _i("HLWT_BTC_REVISAR_POR_CICLO", 400)
    # RETENCIÓN de fills: cuántos días de fills CRUDOS dejar en la base; lo anterior pasa a agregados (el ranking sale igual) + archivo comprimido. 0 = apagada.
    fills_retention_days: int = _i("HLWT_FILLS_RETENCION_DIAS", 0)
    leaderboard_refresh_hours: int = _i("HLWT_LEADERBOARD_REFRESH_HOURS", 6)

    # Cuotas de selección: "criterio:cantidad,..." con criterios alltime, month_pnl, week_pnl y month_roi.
    # Rankear sólo por PnL histórico daba SIEMPRE las mismas 30 wallets (ese número casi no se mueve):
    # medido en vivo (2026-11-13), el PnL del mes repite sólo 6 de esas 30 y el ROI del mes ninguna. El
    # núcleo histórico se mantiene y el resto rota con quién está ganando AHORA. Vacío = el criterio
    # anterior (top_n por PnL histórico).
    cuotas: str = os.environ.get("HLWT_CUOTAS", "alltime:15,month_pnl:15,week_pnl:10,month_roi:10")

    # Volumen MÍNIMO de perps en el último mes para entrar al top. Medido en
    # vivo (2026-09-09): rankeando sólo por PnL histórico, 21 de las 30
    # wallets elegidas NO tenían ninguna posición abierta — son leyendas
    # retiradas o con el capital en spot/staking, inútiles para un radar de
    # "qué están haciendo AHORA". Exigiendo que hayan operado perps este mes,
    # la muestra útil pasó de 9 a 19 wallets con posiciones abiertas.
    min_month_volume_usd: float = _f("HLWT_MIN_MONTH_VOLUME_USD", 0.0)

    # Turnover mensual (volumen del mes / accountValue) por encima del cual
    # se clasifica una wallet como "high_frequency" (probable market
    # maker/bot algorítmico) y se la excluye del polling de fills — sus
    # miles de fills chicos de spread no son la señal que interesa seguir.
    # Calibrado con datos reales del leaderboard (ver leaderboard.py,
    # classify_trading_style): sólo 2 de 30 wallets del top superaban 50x,
    # con un salto claro frente al resto.
    algo_turnover_threshold: float = _f("HLWT_ALGO_TURNOVER_THRESHOLD", 50.0)

    # ── Snapshots de posiciones y clasificación del libro ────────────────────
    positions_poll_minutes: int = _i("HLWT_POSITIONS_POLL_MINUTES", 15)
    positions_retention_days: int = _i("HLWT_POSITIONS_RETENTION_DAYS", 7)
    # Direcciones a mantener SIEMPRE trackeadas (separadas por coma), además de las que el leaderboard elija. Se aplican en cada
    # refresh. Las que ya están en la base se fijan con `python -m app.fijar` (ver fijar.py).
    fijas: str = os.environ.get("HLWT_FIJAS", "")
    # Dónde se archivan (comprimidas) las posiciones antes de purgarlas. Dentro del volumen de datos. Vacío = purga sin archivar.
    archive_dir: str = os.environ.get("HLWT_ARCHIVE_DIR", "/data/archivo")

    # Un libro con casi todo el notional de UN SOLO LADO y muchas posiciones
    # distintas no está expresando N opiniones direccionales independientes:
    # está corriendo carry de funding (corto en perp, cobrando funding,
    # típicamente cubierto con spot que desde acá no se ve).
    #
    # Verificado en vivo (2026-09-09) sobre las wallets con posiciones: las 6
    # más grandes estaban 100% cortas, habían cobrado entre $0.9M y $44.9M de
    # funding acumulado, y estaban PERDIENDO en precio (una, -$53.4M de PnL no
    # realizado). Contar eso como "consenso bajista" sería leer una señal
    # direccional donde sólo hay una operación de tasa.
    carry_one_sided_pct: float = _f("HLWT_CARRY_ONE_SIDED_PCT", 0.90)
    carry_min_positions: int = _i("HLWT_CARRY_MIN_POSITIONS", 5)

    # Polling de fills por wallet vía `userFillsByTime` (no WebSocket — se
    # verificó en vivo que Hyperliquid no identifica de qué wallet viene cada
    # fill cuando hay varias suscriptas al mismo socket userEvents, así que
    # "un solo WS para todas las wallets" no es viable sin ambigüedad; una
    # conexión por wallet sí lo sería, pero el límite documentado es ~10
    # conexiones WS por IP, insuficiente para el top_n por default).
    fills_poll_minutes: int = _i("HLWT_FILLS_POLL_MINUTES", 2)

    # Umbrales de alerta — cualquiera de los dos dispara (ver detector.py).
    min_notional_usd: float = _f("HLWT_MIN_NOTIONAL_USD", 500_000)
    min_notional_pct_of_account: float = _f("HLWT_MIN_NOTIONAL_PCT_OF_ACCOUNT", 0.05)

    telegram_bot_token: str | None = os.environ.get("HLWT_TELEGRAM_BOT_TOKEN")
    telegram_chat_id: str | None = os.environ.get("HLWT_TELEGRAM_CHAT_ID")

    run_on_start: bool = os.environ.get("HLWT_RUN_ON_START", "1") not in ("0", "false", "no")
    tz: str = os.environ.get("TZ", "UTC")


settings = Settings()
