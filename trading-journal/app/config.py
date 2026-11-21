"""Configuración por variables de entorno, con defaults que ya funcionan."""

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


# Verificado contra la documentación oficial (2026-10-14):
#   GET /api/v1/futures/position/get_history_positions  — 10 req/seg/uid
#   GET /api/v1/futures/trade/get_history_trades        — fills, con fee por rol
BITUNIX_BASE_URL = os.environ.get("JOURNAL_BITUNIX_URL", "https://fapi.bitunix.com")
HISTORY_POSITIONS_PATH = "/api/v1/futures/position/get_history_positions"
HISTORY_TRADES_PATH = "/api/v1/futures/trade/get_history_trades"

# Máximo que acepta el endpoint por página (default 10, tope 100).
PAGE_LIMIT = 100


@dataclass(frozen=True)
class CuentaBitunix:
    """
    Una cuenta de Bitunix, de cualquiera de las dos fuentes.

    `origen` dice cuál, y la UI lo necesita para una cosa concreta: una
    cuenta de entorno no se puede borrar desde la pantalla —habría que
    editar el .env y reiniciar— así que mostrarle un botón de borrar sería
    mentirle al que lo aprieta.
    """

    api_key: str
    secret_key: str
    label: str
    # El sufijo con el que se configuró: "" la primera, "_2" la segunda.
    # Sirve para decir en la UI qué variable hay que tocar. Vacío para las
    # cuentas cargadas desde la UI.
    sufijo: str = ""
    origen: str = "entorno"   # "entorno" | "ui"
    # El id en journal_credenciales, para poder borrarla. None si es de
    # entorno.
    cred_id: int | None = None
    # Los cuatro caracteres de cada punta de la api key.
    mask: str = ""

    @property
    def variable(self) -> str:
        if self.origen != "entorno":
            return ""
        return f"JOURNAL_BITUNIX_API_KEY{self.sufijo}"


# Hasta cuántas cuentas se buscan. No hay motivo para más y poner un tope
# evita recorrer el entorno sin fin.
MAX_CUENTAS = 9


def _cuentas_bitunix() -> tuple[CuentaBitunix, ...]:
    """
    Las cuentas de Bitunix configuradas, en orden.

    La primera va SIN sufijo —`JOURNAL_BITUNIX_API_KEY`— y las siguientes
    con `_2`, `_3`, … Sin sufijo para la primera a propósito: es la que ya
    está en el .env de la VM, y numerarlas todas habría obligado a editar
    ese archivo para no perder la cuenta que ya funciona.

        JOURNAL_BITUNIX_API_KEY_2=...
        JOURNAL_BITUNIX_SECRET_KEY_2=...
        JOURNAL_BITUNIX_LABEL_2=Bitunix scalping

    Se recorren todos los sufijos hasta MAX_CUENTAS y se saltean los huecos
    en vez de cortar en el primero que falta: si alguien define la _3 y se
    olvida la _2, la _3 tiene que aparecer igual. Cortar en el hueco la
    dejaría afuera sin decir nada, que es la forma más cara de equivocarse
    acá — el journal mostraría menos operaciones de las que hay y nada
    indicaría que falta una cuenta.

    Una cuenta a medias —con key y sin secret— se saltea: ver `faltantes()`,
    que es lo que la UI muestra para que se note.
    """
    out: list[CuentaBitunix] = []
    usados: set[str] = set()

    for i in range(1, MAX_CUENTAS + 1):
        sufijo = "" if i == 1 else f"_{i}"
        key = os.environ.get(f"JOURNAL_BITUNIX_API_KEY{sufijo}") or ""
        secret = os.environ.get(f"JOURNAL_BITUNIX_SECRET_KEY{sufijo}") or ""
        if not key or not secret:
            continue

        label = (os.environ.get(f"JOURNAL_BITUNIX_LABEL{sufijo}") or "").strip()
        if not label:
            label = "Bitunix" if i == 1 else f"Bitunix {i}"

        # Dos cuentas con la misma etiqueta serían UNA en la base: la clave
        # de `journal_accounts` es (exchange, label), así que las
        # operaciones de las dos se mezclarían bajo el mismo account_id y no
        # habría forma de separarlas después. Se desambigua acá.
        if label in usados:
            label = f"{label} ({i})"
        usados.add(label)

        out.append(CuentaBitunix(api_key=key, secret_key=secret, label=label,
                                 sufijo=sufijo))

    return tuple(out)


def _cuentas_incompletas() -> tuple[str, ...]:
    """
    Los sufijos que tienen una sola de las dos variables.

    Se reportan en vez de ignorarse: una cuenta con la key y sin el secret
    es casi siempre un .env a medio editar, y el síntoma —"falta una
    cuenta"— no dice dónde mirar.
    """
    out: list[str] = []
    for i in range(1, MAX_CUENTAS + 1):
        sufijo = "" if i == 1 else f"_{i}"
        key = os.environ.get(f"JOURNAL_BITUNIX_API_KEY{sufijo}") or ""
        secret = os.environ.get(f"JOURNAL_BITUNIX_SECRET_KEY{sufijo}") or ""
        if bool(key) != bool(secret):
            out.append(sufijo or "(sin sufijo)")
    return tuple(out)


@dataclass(frozen=True)
class Settings:
    db_path: str = os.environ.get("JOURNAL_DB_PATH", "/data/journal.db")

    # Credenciales de SÓLO LECTURA. Van por entorno (archivo .env del servicio,
    # fuera del repo), nunca en la base ni en el código. Si faltan, el servicio
    # arranca igual y sirve lo que ya tenga sincronizado.
    #
    # Son VARIAS: ver `_cuentas_bitunix`. El secret no sale nunca de acá —no
    # va a la base, no va a /api/health, no va al log— así que lo que la UI
    # muestra de una cuenta es su etiqueta y nada más.
    bitunix_cuentas: tuple[CuentaBitunix, ...] = field(
        default_factory=_cuentas_bitunix)
    cuentas_incompletas: tuple[str, ...] = field(
        default_factory=_cuentas_incompletas)

    sync_minutes: int = _i("JOURNAL_SYNC_MINUTES", 10)
    run_on_start: bool = os.environ.get("JOURNAL_RUN_ON_START", "1") not in ("0", "false", "no")
    backfill_days: int = _i("JOURNAL_BACKFILL_DAYS", 365)

    # Archivo de intercambio con los trades del LIQ-Bot (ver bot_import.py). Lo genera un cron del host y el
    # contenedor lo monta de sólo lectura. Si no existe, el Journal funciona igual.
    bot_feed_path: str = os.environ.get("JOURNAL_BOT_FEED", "/feed/bot_trades_feed.json")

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
        return bool(self.bitunix_cuentas)

    def cuentas_publicas(self) -> list[dict]:
        """
        Lo que la UI puede ver de las cuentas.

        Etiqueta, origen, la máscara de la api key y —si es de entorno— qué
        variable la define. Nunca la clave ni el secret: esta función es el
        único camino por el que una cuenta sale del servidor, así que es el
        lugar donde esa garantía se puede mirar de un vistazo.
        """
        return [{"label": c.label, "variable": c.variable,
                 "origen": c.origen, "cred_id": c.cred_id, "mask": c.mask}
                for c in self.bitunix_cuentas]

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
