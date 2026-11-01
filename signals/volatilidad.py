"""
Volatilidad: ATR de 15m y correlación contra BTC.

Dos cosas que el motor necesita saber del mercado más allá de los niveles.

EL STOP MÍNIMO
--------------
Un stop a 0,2% en un activo cuyo ATR de 15m es 0,5% no es un stop ajustado:
es una garantía de que el ruido normal lo va a tocar. El nivel barrido dice
*dónde* poner el stop; el ATR dice *cuán cerca* se puede poner sin que el
movimiento habitual de una vela lo ejecute.

Cuando el stop natural queda más cerca que 1 ATR, se aleja hasta ese mínimo —
y eso **empeora el R:R**, porque el riesgo crece sin que el objetivo se mueva.
Por eso se recalcula y se vuelve a exigir R:R ≥ 3: un stop honesto puede
convertir una señal linda en una que no vale la pena, y es mejor saberlo
antes de entrar.

LA CORRELACIÓN
--------------
"Todo cripto se mueve con BTC" es verdad casi siempre, y por eso el default
es contar todo como correlacionado. Pero *casi* siempre no es siempre: si un
activo mostró correlación menor a 0,5 en 30 días, tratarlo como un clon de
BTC desperdicia diversificación real. Se mide en vez de suponerlo.
"""

from __future__ import annotations

import logging
import math
import os
import time
from typing import Dict, List, Optional

import requests


import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# Las requests a Binance pasan por el cliente único: lee
# X-MBX-USED-WEIGHT-1M, frena al 70% del límite y respeta Retry-After. Acá
# el navegador, la VM y el desarrollo comparten IP, así que el límite es uno
# solo y cada proceso cuidándose por su cuenta no alcanza. Las URLs que no
# son de Binance pasan derecho.
from binance_cliente import get as _bget

logger = logging.getLogger(__name__)

BINANCE_REST = "https://fapi.binance.com"

# Períodos del ATR. 14 velas de 15m son tres horas y media: suficiente para
# capturar el ruido del tramo en el que se opera, sin arrastrar la sesión
# anterior.
ATR_PERIODOS = 14

# Cuántos ATR como mínimo tiene que estar el stop de la entrada.
MIN_ATR_STOP = float(os.environ.get("BOT_MIN_ATR_STOP", "1.0"))

# Piso del stop como PORCENTAJE del precio de entrada, en puntos porcentuales.
#
# El costo de operar es fijo en puntos básicos del nocional: medido el
# 2026-11-01 sobre los trades reales, ~7,5 pb en casi todos (una pata maker de
# 0,02% más una taker de 0,055%). En R eso vale `7,5 pb / distancia al stop`: un
# stop a 0,28% cuesta 0,27R y uno a 0,73% cuesta 0,10R (correlación -0,82 entre
# el costo en R y la distancia del stop en los siete trades con dólares).
#
# 0,375% es donde el costo llega a 0,20R. Repetido sobre las 1.758 señales
# históricas que pasan la regla de R:R, alejar los stops hasta ese piso saca el
# 7% de las señales (las que quedan con R:R < 3) y baja el costo medio de
# 0,181R a 0,159R. Un piso de 0,6% ahorraría 0,069R pero descartaría el 57%.
# 0 lo desactiva.
MIN_STOP_PCT = float(os.environ.get("BOT_MIN_STOP_PCT", "0.375"))

# Buffer extra más allá del nivel barrido, como fracción del ATR. El stop va
# del otro lado del nivel y además un poco más: justo en el nivel es donde se
# concentran las mechas.
BUFFER_ATR = float(os.environ.get("BOT_BUFFER_ATR", "0.25"))

# Por debajo de esta correlación a 30 días, un activo deja de contar como
# "lo mismo que BTC" para el límite de posiciones correlacionadas.
CORRELACION_UMBRAL = float(os.environ.get("BOT_CORRELACION_UMBRAL", "0.5"))

_CACHE_ATR: Dict[str, tuple] = {}
_CACHE_CORR: Dict[str, tuple] = {}
_TTL_ATR = 300      # 5 min: el ATR no cambia de vela a vela
_TTL_CORR = 86400   # un día: la correlación de 30d no se mueve en horas


def _klines(symbol: str, intervalo: str, limite: int) -> List[List]:
    try:
        r = _bget(f"{BINANCE_REST}/fapi/v1/klines",
                         params={"symbol": symbol, "interval": intervalo,
                                 "limit": limite},
                         timeout=20)
        r.raise_for_status()
        return r.json()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"klines {symbol} {intervalo}: {e}")
        return []


def atr(symbol: str, intervalo: str = "15m",
        periodos: int = ATR_PERIODOS) -> Optional[float]:
    """
    ATR clásico de Wilder: media del True Range.

    True Range es el mayor de tres distancias: el rango de la vela, y las dos
    que la separan del cierre anterior. Incluir el cierre anterior es lo que
    hace que un hueco cuente como movimiento — y en cripto los huecos de
    liquidez existen aunque el mercado no cierre.
    """
    clave = f"{symbol}|{intervalo}|{periodos}"
    guardado = _CACHE_ATR.get(clave)
    if guardado and (time.time() - guardado[0]) < _TTL_ATR:
        return guardado[1]

    velas = _klines(symbol, intervalo, periodos + 2)
    if len(velas) < periodos + 1:
        return None

    rangos = []
    for i in range(1, len(velas)):
        try:
            alto = float(velas[i][2])
            bajo = float(velas[i][3])
            cierre_previo = float(velas[i - 1][4])
        except (IndexError, TypeError, ValueError):
            continue
        rangos.append(max(
            alto - bajo,
            abs(alto - cierre_previo),
            abs(bajo - cierre_previo),
        ))

    if len(rangos) < periodos:
        return None

    valor = sum(rangos[-periodos:]) / periodos
    _CACHE_ATR[clave] = (time.time(), valor)
    return valor


def stop_minimo(entrada: float, lado: str, atr_valor: float,
                nivel: Optional[float] = None) -> float:
    """
    Dónde tiene que estar el stop como mínimo.

    Tres criterios y gana el más lejano:

      1. A 1 ATR de la entrada — el ruido normal no lo toca.
      2. Más allá del nivel barrido, con un buffer de 0,25 ATR — si el precio
         vuelve a cruzar el nivel en serio, la tesis murió.
      3. A MIN_STOP_PCT% de la entrada — para que el costo fijo de operar no
         pese más de ~0,2R (ver el comentario de MIN_STOP_PCT).

    El segundo sólo aplica si hay nivel; el Setup A no siempre tiene uno.
    """
    por_atr = (entrada - MIN_ATR_STOP * atr_valor if lado == "long"
               else entrada + MIN_ATR_STOP * atr_valor)

    # El piso en porcentaje compite con los otros dos y gana el más lejano.
    por_pct = None
    if MIN_STOP_PCT > 0:
        por_pct = (entrada * (1 - MIN_STOP_PCT / 100) if lado == "long"
                   else entrada * (1 + MIN_STOP_PCT / 100))

    candidatos = [por_atr]
    if por_pct is not None:
        candidatos.append(por_pct)

    if nivel is not None:
        buffer_ = BUFFER_ATR * atr_valor
        candidatos.append(nivel - buffer_ if lado == "long" else nivel + buffer_)

    # El más lejano de la entrada.
    return min(candidatos) if lado == "long" else max(candidatos)


def ajustar_stop(señal, atr_valor: Optional[float] = None) -> Dict:
    """
    Corrige el stop si quedó más cerca que el mínimo, y recalcula el R:R.

    Devuelve qué pasó, para poder registrarlo: una señal cuyo stop se alejó no
    es la misma señal, y el R:R con el que se la juzga tiene que ser el
    corregido.
    """
    from .modelo import calcular_rr

    atr_valor = atr_valor if atr_valor is not None else atr(señal.symbol)
    if not atr_valor:
        return {"ok": False, "motivo": "sin ATR de 15m para validar el stop"}

    nivel = (señal.context or {}).get("nivel_barrido")
    minimo = stop_minimo(señal.entry, señal.side, atr_valor, nivel)

    dist_original = abs(señal.entry - señal.stop)
    dist_minima = abs(señal.entry - minimo)
    atr_del_stop = dist_original / atr_valor if atr_valor else 0
    stop_pct = 100 * dist_original / señal.entry if señal.entry else 0

    resultado = {
        "ok": True,
        "atr": round(atr_valor, 8),
        "atr_pct": round(100 * atr_valor / señal.entry, 3),
        "stop_original": señal.stop,
        "stop_en_atr": round(atr_del_stop, 2),
        "ajustado": False,
    }

    if dist_original >= dist_minima:
        # El stop natural ya estaba lo bastante lejos.
        resultado["rr_final"] = señal.rr
        return resultado

    # Se aleja el stop y se recalcula el R:R con el riesgo nuevo.
    señal.stop = round(minimo, 10)
    nuevo_rr = calcular_rr(señal.entry, señal.stop,
                           señal.targets[0] if señal.targets else None)

    resultado.update({
        "ajustado": True,
        "stop_corregido": señal.stop,
        "stop_en_atr": round(abs(señal.entry - señal.stop) / atr_valor, 2),
        "rr_original": round(señal.rr, 2),
        "rr_final": round(nuevo_rr, 2) if nuevo_rr else None,
        "motivo_ajuste": (
            f"el stop estaba a {atr_del_stop:.2f} ATR y {stop_pct:.3f}% del precio; "
            f"los mínimos son {MIN_ATR_STOP} ATR y {MIN_STOP_PCT}%"
        ),
        "piso_pct_aplicado": bool(
            MIN_STOP_PCT > 0 and dist_minima <= señal.entry * MIN_STOP_PCT / 100 * (1 + 1e-9)
            and dist_minima > MIN_ATR_STOP * atr_valor),
    })

    señal.rr = nuevo_rr or 0.0
    return resultado


def correlacion_con_btc(symbol: str, dias: int = 30) -> Optional[float]:
    """
    Correlación de Pearson de los retornos diarios contra BTCUSDT.

    Se mide sobre retornos y no sobre precios: dos series de precios que
    suben dan correlación altísima aunque se muevan por motivos distintos.
    Lo que importa para el riesgo es si se mueven JUNTAS día a día.
    """
    if symbol in ("BTCUSDT", "BTCUSDC"):
        return 1.0

    guardado = _CACHE_CORR.get(symbol)
    if guardado and (time.time() - guardado[0]) < _TTL_CORR:
        return guardado[1]

    velas_sym = _klines(symbol, "1d", dias + 1)
    velas_btc = _klines("BTCUSDT", "1d", dias + 1)
    if len(velas_sym) < 10 or len(velas_btc) < 10:
        return None

    def retornos(velas):
        out = []
        for i in range(1, len(velas)):
            try:
                previo, actual = float(velas[i - 1][4]), float(velas[i][4])
                if previo > 0:
                    out.append((actual - previo) / previo)
            except (IndexError, TypeError, ValueError):
                continue
        return out

    a, b = retornos(velas_sym), retornos(velas_btc)
    n = min(len(a), len(b))
    if n < 10:
        return None
    a, b = a[-n:], b[-n:]

    media_a, media_b = sum(a) / n, sum(b) / n
    cov = sum((x - media_a) * (y - media_b) for x, y in zip(a, b))
    var_a = sum((x - media_a) ** 2 for x in a)
    var_b = sum((y - media_b) ** 2 for y in b)

    if var_a <= 0 or var_b <= 0:
        return None

    r = cov / math.sqrt(var_a * var_b)
    _CACHE_CORR[symbol] = (time.time(), r)
    return r


def correlacionado_con_btc(symbol: str) -> bool:
    """
    Si cuenta como "lo mismo que BTC" para el límite de posiciones.

    El default ante la duda es **sí**: si no se pudo medir la correlación, se
    asume correlacionado. Equivocarse hacia el lado conservador cuesta una
    operación que no se tomó; equivocarse al revés cuesta tres posiciones que
    resultan ser la misma.
    """
    r = correlacion_con_btc(symbol)
    if r is None:
        return True
    return r >= CORRELACION_UMBRAL


def correlacion_con(symbol: str, referencia: str, dias: int = 30) -> Optional[float]:
    """Correlación de Pearson de los retornos diarios contra otro símbolo."""
    if symbol == referencia:
        return 1.0

    clave = f"{symbol}|{referencia}"
    guardado = _CACHE_CORR.get(clave)
    if guardado and (time.time() - guardado[0]) < _TTL_CORR:
        return guardado[1]

    velas_sym = _klines(symbol, "1d", dias + 1)
    velas_ref = _klines(referencia, "1d", dias + 1)
    if len(velas_sym) < 10 or len(velas_ref) < 10:
        return None

    def retornos(velas):
        out = []
        for i in range(1, len(velas)):
            try:
                previo, actual = float(velas[i - 1][4]), float(velas[i][4])
                if previo > 0:
                    out.append((actual - previo) / previo)
            except (IndexError, TypeError, ValueError):
                continue
        return out

    a, b = retornos(velas_sym), retornos(velas_ref)
    n = min(len(a), len(b))
    if n < 10:
        return None
    a, b = a[-n:], b[-n:]

    media_a, media_b = sum(a) / n, sum(b) / n
    cov = sum((x - media_a) * (y - media_b) for x, y in zip(a, b))
    var_a = sum((x - media_a) ** 2 for x in a)
    var_b = sum((y - media_b) ** 2 for y in b)
    if var_a <= 0 or var_b <= 0:
        return None

    r = cov / math.sqrt(var_a * var_b)
    _CACHE_CORR[clave] = (time.time(), r)
    return r


# Las referencias contra las que se mide la correlación. BTC y ETH cuentan
# como correlacionados con todas las alts: una alt que se mueve con ETH pero
# no con BTC no es diversificación.
MAJORS = ("BTCUSDT", "ETHUSDT")


def correlacion_maxima(symbol: str) -> Optional[Dict]:
    """
    La correlación más alta del símbolo contra BTC y contra ETH.

    Se devuelve la máxima y no el promedio: lo que importa para el riesgo es
    si se mueve junto a ALGUNO de los dos. Promediar dejaría pasar un activo
    con 0,9 contra ETH y 0,0 contra BTC como si estuviera descorrelacionado.
    """
    valores = {}
    for ref in MAJORS:
        r = correlacion_con(symbol, ref)
        if r is not None:
            valores[ref] = round(r, 3)

    if not valores:
        return None

    ref_max = max(valores, key=lambda k: valores[k])
    return {"por_referencia": valores, "maxima": valores[ref_max],
            "referencia": ref_max}


def correlacionado_con_majors(symbol: str) -> bool:
    """
    Si cuenta como "lo mismo que los majors" para el límite de posiciones.

    BTC y ETH son majors por definición: no hace falta medirlos contra sí
    mismos para saber que una posición en BTC y otra en ETH son la misma
    apuesta direccional.
    """
    if symbol in MAJORS or symbol in ("BTCUSDC", "ETHUSDC"):
        return True

    c = correlacion_maxima(symbol)
    if c is None:
        return True   # ante la duda, correlacionado
    return c["maxima"] >= CORRELACION_UMBRAL
