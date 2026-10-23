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

# Máximo de posiciones simultáneas, correlacionadas o no.
MAX_POSICIONES = int(os.environ.get("BOT_MAX_POSICIONES", "2"))

# El tope de margen total es el capital del bot, que ya no es un número fijo:
# sale de `capital.py` contra el equity real en cada entrada. La regla sigue
# siendo la misma —el bot no puede tener más margen en juego que el capital
# con el que dice operar— pero el límite se mueve con la cuenta.

def grupo_de(symbol: str) -> str:
    """
    A qué bloque de riesgo pertenece un símbolo.

    Un solo bloque para casi todo, y la excepción se MIDE: un activo sale del
    bloque sólo si su correlación a 30 días está por debajo de 0,5 contra BTC
    **y** contra ETH. Se miran los dos porque BTC y ETH cuentan como
    correlacionados con todas las alts: una alt que se mueve con ETH pero no
    con BTC no es diversificación, es la misma apuesta con otro nombre.

    Con la whitelist de doce monedas grandes, esto deja todo en un bloque en
    la práctica. La medición se mantiene igual: el día que entre un activo
    genuinamente descorrelacionado, el límite se ajusta solo en vez de
    depender de que alguien se acuerde.

    Ante la imposibilidad de medir, se asume correlacionado: equivocarse hacia
    el lado conservador cuesta una operación que no se tomó, y al revés cuesta
    tres posiciones que resultan ser la misma.
    """
    try:
        from .volatilidad import correlacionado_con_majors
        return "btc" if correlacionado_con_majors(symbol) else "independiente"
    except Exception:  # noqa: BLE001
        return "btc"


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
    if grupo == "independiente":
        # Correlación medida por debajo del umbral: no suma al bloque de BTC.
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


def regla_simbolo_repetido(señal, posiciones_abiertas: List[Dict]) -> Optional[str]:
    """
    No se vuelve a entrar en un símbolo y lado que ya está abierto.

    Ninguna de las otras reglas lo cubría: `regla_correlacion` mira el
    GRUPO (y recién bloquea la tercera del mismo lado), `regla_max_posiciones`
    cuenta el total sin mirar cuál es cuál. Con el tope en 2 y una sola
    posición abierta, un segundo LTC short pasaba los dos filtros.

    Pasó el 23/10: dos shorts de LTC con 90 minutos de diferencia. El
    problema no es sólo contable —el exchange fusiona las dos en una
    posición y el reparto del PnL se complica, ver `_reparto_del_cierre` en
    seguimiento.py— sino de riesgo: la segunda entrada dimensiona su margen
    como si empezara de cero, así que el símbolo termina con el doble de
    exposición de la que el tamaño por trade quiso darle.

    Promediar o piramidar puede ser una estrategia válida, pero sería UNA
    DECISIÓN, con su propio dimensionamiento y su propia medición. Mientras
    no exista, dos entradas al mismo símbolo son un accidente.
    """
    repetida = [
        p for p in posiciones_abiertas
        if p.get("symbol") == señal.symbol and p.get("side") == señal.side
    ]
    if repetida:
        return (f"ya hay una posición {señal.side} abierta en "
                f"{señal.symbol}: el bot no promedia")
    return None


def regla_max_posiciones(señal, posiciones_abiertas: List[Dict]) -> Optional[str]:
    """Tope duro de posiciones simultáneas, sin importar la dirección."""
    if len(posiciones_abiertas) >= MAX_POSICIONES:
        simbolos = ", ".join(p.get("symbol", "?") for p in posiciones_abiertas)
        return (f"ya hay {len(posiciones_abiertas)} posiciones abiertas "
                f"({simbolos}) y el máximo es {MAX_POSICIONES}")
    return None


def regla_margen_total(señal, posiciones_abiertas: List[Dict]) -> Optional[str]:
    """
    El margen comprometido no puede pasar del capital del bot.

    Se suma el margen de lo abierto más el de esta señal. Una señal que rompe
    el límite se RECHAZA: no se achica para que entre, porque el tamaño ya
    está definido por el 5% y achicarlo cambiaría lo que se está midiendo.

    Con 5% de margen por trade y dos posiciones como máximo, el margen total
    no debería pasar del 10% del capital — esta regla es el respaldo para
    cuando el capital cae entre la apertura de una posición y la siguiente, o
    cuando alguien cambia `BOT_MARGEN_POR_TRADE_PCT` a un valor grande.

    El capital sale del mismo dict de tamaño que ya se calculó, no de una
    consulta nueva: dos lecturas del equity en la misma evaluación podrían dar
    números distintos y la regla compararía contra un límite que el
    dimensionamiento no usó.
    """
    tam = (señal.context or {}).get("tamaño") or {}
    margen_senal = tam.get("margen_usd")
    capital = tam.get("capital_bot_usd")
    if margen_senal is None or capital is None:
        return None  # sin tamaño calculado todavía, lo valida el dimensionado

    usado = sum(p.get("margen_usd", 0) or 0 for p in posiciones_abiertas)
    total = usado + margen_senal

    if total > capital:
        return (f"el margen total quedaría en {total:.2f} USD "
                f"({usado:.2f} usado + {margen_senal:.2f} de esta) y el "
                f"capital del bot es {capital:.2f}")
    return None


def regla_liquidez(señal) -> Optional[str]:
    """
    Volumen, spread y profundidad del libro AHORA.

    Va después del dimensionamiento porque la profundidad se exige contra el
    nocional real de la operación: con el sizing por porcentaje, el mismo
    símbolo puede tener libro suficiente para 5.000 USD y no para 14.000.

    La whitelist no reemplaza a esta regla. BNBUSDT es una moneda grande y a
    las 4 de la mañana su libro puede no tener 70.000 USD dentro de ±0,5%.
    Una es una decisión que se toma una vez; la otra es el estado del mercado
    en este minuto.
    """
    from . import liquidez
    return liquidez.validar(señal)


def regla_whitelist(señal) -> Optional[str]:
    """
    El símbolo tiene que estar en la whitelist y tener OI medido suficiente.

    El motor ya filtra el universo, así que esto es redundante en la corrida
    normal. Existe para el caso de `--symbols`: pedir una señal de un símbolo
    a mano no puede saltear el filtro, o el primer backtest con un símbolo
    suelto mediría algo que el bot no va a operar.
    """
    from . import universo
    e = universo.estado_de(señal.symbol, con_liquidez=False)
    if e["estado"] == "fuera_de_whitelist":
        return f"{señal.symbol} no está en la whitelist del bot"
    if e["estado"] == "calentando":
        return f"{señal.symbol} calentando: {e.get('motivo')}"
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
        regla_whitelist(señal),
        regla_rr(señal),
        regla_entrada_colocable(señal),
        regla_liquidez(señal),
        regla_basis(señal),
        regla_nivel_medido(señal),
        regla_btc_no_en_contra(señal, sesgo_btc),
        regla_simbolo_repetido(señal, posiciones_abiertas),
        regla_correlacion(señal, posiciones_abiertas),
        regla_max_posiciones(señal, posiciones_abiertas),
        regla_margen_total(señal, posiciones_abiertas),
        None if saltear_horario else regla_horario(ahora),
    ):
        if motivo:
            señal.rechazar(motivo)

    return señal
