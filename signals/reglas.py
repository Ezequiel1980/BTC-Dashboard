"""
Las reglas duras del plan. Lo que no las pasa, no se opera.

Son duras en el sentido de que no son preferencias ni puntaje: una señal que
rompe cualquiera de estas queda rechazada, por buena que se vea. Están acá y
no desparramadas en cada setup para que haya un solo lugar donde leer qué se
permite — y para que cambiar una regla sea cambiar una función.

Cada regla devuelve `None` si pasa, o el motivo del rechazo. El motivo es
texto para una persona, no un código: el log de decisiones lo lee alguien a
las ocho de la mañana preguntándose por qué no entró.
"""

from __future__ import annotations

import os
from datetime import datetime, time as hora_de, timezone
from typing import Dict, List, Optional

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore

TZ = os.environ.get("LIQ_TZ", "America/Argentina/Buenos_Aires")

# R:R mínimo al T1. Con el payoff real medido en la cuenta (0,73), tomar
# setups de R:R bajo es perder despacio.
MIN_RR = float(os.environ.get("BOT_MIN_RR", "3.0"))

# Ventana sin entradas nuevas. Entre las 17 y las 21 de Argentina cierra el
# mercado de EE.UU. y la liquidez se parte: los barridos de ese tramo tienen
# más ruido que señal. No cierra posiciones abiertas, sólo prohíbe abrir.
VETO_DESDE = int(os.environ.get("BOT_VETO_DESDE", "17"))
VETO_HASTA = int(os.environ.get("BOT_VETO_HASTA", "21"))

# Máximo de posiciones en la misma dirección entre activos correlacionados.
# Tres longs en alts mayores no son tres apuestas: son la misma apuesta
# apalancada tres veces, y el riesgo real es el triple del calculado.
MAX_CORRELACIONADAS = int(os.environ.get("BOT_MAX_CORRELACIONADAS", "2"))

# Qué se considera correlacionado. Es una simplificación deliberada: en cripto
# casi todo sigue a BTC, así que lo que importa es no acumular el mismo trade
# en activos que se mueven juntos. Los grupos salen de observación, no de una
# matriz de correlación calculada — y se revisan cuando haya datos para eso.
GRUPOS_CORRELACION = {
    "majors": {"BTCUSDT", "ETHUSDT", "BTCUSDC"},
    "l1": {"SOLUSDT", "NEARUSDT", "ADAUSDT", "SUIUSDT", "ALGOUSDT", "HBARUSDT"},
    "defi": {"AAVEUSDT", "UNIUSDT", "RUNEUSDT", "ARBUSDT"},
    "otros": set(),
}


def grupo_de(symbol: str) -> str:
    for nombre, miembros in GRUPOS_CORRELACION.items():
        if symbol in miembros:
            return nombre
    return "otros"


def ahora_local() -> datetime:
    if ZoneInfo:
        try:
            return datetime.now(tz=ZoneInfo(TZ))
        except Exception:  # noqa: BLE001
            pass
    return datetime.now(timezone.utc)


# ── Reglas ─────────────────────────────────────────────────────────────────

def regla_rr(señal) -> Optional[str]:
    """R:R al T1 por encima del mínimo."""
    if señal.rr is None:
        return "sin R:R calculable (stop y target mal puestos)"
    if señal.rr < MIN_RR:
        return f"R:R {señal.rr:.2f} < {MIN_RR} al T1"
    return None


def regla_entrada_colocable(señal) -> Optional[str]:
    """
    La entrada tiene que poder dejarse puesta de antemano.

    No es una formalidad: una entrada "al cierre de la vela siguiente" obliga
    a estar mirando la pantalla, y una estrategia que depende de eso no se
    puede automatizar ni auditar. Límite o stop a precio fijo, las dos se
    dejan cargadas y se ejecutan solas.
    """
    if señal.entry_type not in ("limit", "stop"):
        return f"tipo de entrada '{señal.entry_type}' no es colocable"

    # Coherencia entre el tipo y el lado: una compra límite va DEBAJO del
    # precio, una compra stop ARRIBA. Al revés, el exchange la ejecuta al
    # instante a precio de mercado y el R:R calculado deja de existir.
    precio_actual = (señal.context or {}).get("precio_actual")
    if precio_actual:
        if señal.side == "long":
            if señal.entry_type == "limit" and señal.entry > precio_actual:
                return "compra límite por encima del precio: se ejecutaría al instante"
            if señal.entry_type == "stop" and señal.entry < precio_actual:
                return "compra stop por debajo del precio: se ejecutaría al instante"
        else:
            if señal.entry_type == "limit" and señal.entry < precio_actual:
                return "venta límite por debajo del precio: se ejecutaría al instante"
            if señal.entry_type == "stop" and señal.entry > precio_actual:
                return "venta stop por encima del precio: se ejecutaría al instante"

    return None


def regla_btc_no_en_contra(señal, sesgo_btc: Optional[str]) -> Optional[str]:
    """
    En alts, BTC no puede estar en contra.

    Es la regla del plan que más veces evita una operación que "se veía bien":
    una alt con un setup impecable y BTC cayendo pierde igual. No aplica a BTC
    mismo ni cuando el sesgo es lateral — ahí la alt tiene margen propio.
    """
    if señal.symbol in ("BTCUSDT", "BTCUSDC"):
        return None
    if not sesgo_btc or sesgo_btc == "lateral":
        return None

    if señal.side == "long" and sesgo_btc == "bajista":
        return "BTC bajista en 4h y la señal es long"
    if señal.side == "short" and sesgo_btc == "alcista":
        return "BTC alcista en 4h y la señal es short"
    return None


def regla_horario(ahora: Optional[datetime] = None) -> Optional[str]:
    """Sin entradas nuevas en la ventana vetada."""
    ahora = ahora or ahora_local()
    if VETO_DESDE <= ahora.hour < VETO_HASTA:
        return (f"fuera de horario: {ahora:%H:%M} está en la ventana "
                f"{VETO_DESDE}:00-{VETO_HASTA}:00 sin entradas nuevas")
    return None


def regla_correlacion(señal, posiciones_abiertas: List[Dict]) -> Optional[str]:
    """
    Máximo de posiciones en la misma dirección dentro de un grupo.

    Cuenta las abiertas del mismo grupo y lado. El grupo "otros" no se limita:
    son símbolos que no agrupamos, y aplicarles un tope sería inventar una
    correlación que no medimos.
    """
    grupo = grupo_de(señal.symbol)
    if grupo == "otros":
        return None

    mismas = [
        p for p in posiciones_abiertas
        if p.get("side") == señal.side and grupo_de(p.get("symbol", "")) == grupo
    ]
    if len(mismas) >= MAX_CORRELACIONADAS:
        simbolos = ", ".join(p.get("symbol", "?") for p in mismas)
        return (f"ya hay {len(mismas)} posiciones {señal.side} en '{grupo}' "
                f"({simbolos}): son la misma apuesta repetida")
    return None


def regla_basis(señal) -> Optional[str]:
    """
    El basis entre Binance y Bybit tiene que ser chico.

    Los niveles se calculan con datos de Binance y se ejecutan en Bybit. Con
    un basis grande, el nivel calculado en uno no corresponde a un nivel real
    en el otro, y el stop queda a una distancia distinta de la pensada.
    """
    basis = (señal.context or {}).get("basis")
    if basis is None:
        return "sin basis calculado contra Bybit"

    from .bybit import BASIS_MAXIMO
    if abs(basis) > BASIS_MAXIMO:
        return (f"basis {basis * 100:+.3f}% entre Binance y Bybit "
                f"supera el máximo de {BASIS_MAXIMO * 100:.2f}%")
    return None


def regla_nivel_medido(señal) -> Optional[str]:
    """
    El nivel tiene que salir de interés abierto medido, no estimado.

    El mapa completa el pasado estimando desde el volumen cuando no hay OI
    (Binance sólo da 30 días). Esa parte sirve para mirar; para poner plata,
    no: es una suposición sobre cuántas posiciones se abrieron.
    """
    if (señal.context or {}).get("nivel_medido") is False:
        return "el nivel viene de la zona estimada por volumen, no de OI medido"
    return None


# ── Evaluación ─────────────────────────────────────────────────────────────

def aplicar_todas(señal, *, sesgo_btc: Optional[str] = None,
                  posiciones_abiertas: Optional[List[Dict]] = None,
                  ahora: Optional[datetime] = None,
                  saltear_horario: bool = False) -> "Signal":
    """
    Corre todas las reglas y acumula los motivos de rechazo.

    Se evalúan TODAS, no se corta en la primera que falla: el log tiene que
    poder decir "esta señal falló por tres motivos", no sólo por el primero
    que apareció. Si no, cada arreglo destapa un rechazo nuevo.
    """
    posiciones_abiertas = posiciones_abiertas or []

    for motivo in (
        regla_rr(señal),
        regla_entrada_colocable(señal),
        regla_basis(señal),
        regla_nivel_medido(señal),
        regla_btc_no_en_contra(señal, sesgo_btc),
        regla_correlacion(señal, posiciones_abiertas),
        None if saltear_horario else regla_horario(ahora),
    ):
        if motivo:
            señal.rechazar(motivo)

    return señal
