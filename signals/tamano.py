"""
Tamaño de la posición y distancia a liquidación.

EL MARGEN MANDA; EL RIESGO ES CONSECUENCIA
------------------------------------------
    capital del bot  = totalEquity × 50%          (se consulta en cada entrada)
    margen del trade = capital del bot × 5%
    nocional         = margen × apalancamiento
    cantidad         = nocional / entrada, redondeada HACIA ABAJO a qtyStep
    riesgo (1R)      = nocional × distancia al stop

El orden de esas líneas es el modelo entero, y vale entender qué implica.

El modelo anterior fijaba el riesgo (2 USD) y derivaba el tamaño: toda
operación perdedora costaba lo mismo, y sumar R equivalía a sumar plata. Este
fija el margen y deriva el riesgo, así que **cada trade tiene su propio valor
de R en USD**: un stop a 3% arriesga el triple que un stop a 1% con el mismo
margen.

EL TOPE DE RIESGO (2026-10-31)
------------------------------
Con margen fijo, 1R valía entre $38 y $109 según la distancia al stop —2,9
veces— y eso volvía incomparables un +3R en BTC (stop 0,4%, ~$190) y un −1R en
ETH (stop 0,8%, ~$110): el 3:1 planeado ya no se cumplía en dólares entre
operaciones. Medido sobre los trades reales, siete trades daban +0,62R y
−$41,52.

Ahora el nocional es el MENOR entre el que da el margen y el que da
`RIESGO_MAX_USD / distancia_al_stop`. Un stop ancho achica la posición; uno
corto la deja como estaba. Nunca la agranda: el 5% sigue siendo techo duro. La
consecuencia es que con stops por debajo de ~0,4% el margen manda y el 1R
queda por debajo del tope, y por encima el tope manda y el 1R vale RIESGO_MAX_USD.

Medir en R sigue siendo correcto para juzgar el setup —normaliza cada
operación contra lo que se arriesgó en ella— y el tope no cambia ninguna R:
sólo cuánto dinero pesa cada una. Cada trade registra su riesgo en USD y en
porcentaje del capital, y si el tope fue lo que lo limitó.

LA SEGUNDA RED: LA LIQUIDACIÓN
------------------------------
Un stop no sirve de nada si el precio de liquidación está antes. Con 3x de
apalancamiento la liquidación cae a ~33% del precio y cualquier stop entra
cómodo; con 20x cae a ~5% y un stop de 0,7% deja muy poco margen para una
mecha. Por eso se exige que la liquidación esté al menos 3 veces más lejos
que el stop — y si no, la señal se rechaza.
"""

from __future__ import annotations

import logging
import os
from typing import Dict, Optional

from . import bybit

logger = logging.getLogger(__name__)

# El capital y el margen por trade salen de `capital.py`, que los calcula
# contra el equity real de la cuenta en cada entrada. Acá no hay un número
# fijo que puedan contradecir.

# Apalancamiento objetivo. Define la distancia a liquidación.
APALANCAMIENTO = float(os.environ.get("BOT_APALANCAMIENTO", "3"))

# Lo máximo que puede costar 1R en una operación, en USD. 0 desactiva el tope.
# 55 es lo que costaba 1R en BTC con un stop típico (0,4%) y el valor al que
# Ezequiel quiere que se parezca todo trade, sea del símbolo que sea.
RIESGO_MAX_USD = float(os.environ.get("BOT_RIESGO_MAX_USD", "55"))

# Alternativa al tope fijo: el tope de riesgo como % del capital del bot, recalculado en cada entrada.
# Es lo que hace que el tamaño crezca y baje con el capital (interés compuesto) y que el riesgo por
# operación sea el MISMO porcentaje sea cual sea el tamaño de la cuenta, que es lo que ven los
# seguidores de un copy trading. Vacío o 0 = no se usa y manda RIESGO_MAX_USD (el bot demo).
RIESGO_PCT_CAPITAL = float(os.environ.get("BOT_RIESGO_PCT_CAPITAL", "0") or 0)

# Cuántas veces más lejos tiene que estar la liquidación que el stop.
MULTIPLO_LIQUIDACION = float(os.environ.get("BOT_MULTIPLO_LIQUIDACION", "3"))

# Margen de mantenimiento aproximado para estimar la liquidación. Mismo valor
# que usa el modelo de niveles; el exacto depende del tier de notional y lo
# devuelve el exchange al abrir la posición.
MMR = float(os.environ.get("BOT_MMR", "0.004"))


def calcular(entrada: float, stop: float, symbol: str,
             margen_usd: Optional[float] = None,
             capital_bot: Optional[float] = None,
             riesgo_max_usd: Optional[float] = None) -> Dict:
    """
    Cuántos contratos comprar con el 5% del capital del bot como margen.

    El orden del cálculo es margen → nocional → cantidad → riesgo. El riesgo
    sale último porque es una consecuencia, no un objetivo: con margen fijo,
    un stop ancho arriesga más USD que un stop ajustado.

    El redondeo de la cantidad va **hacia abajo** a `qtyStep`. Eso hace que el
    margen real sea algo menor al 5% objetivo, nunca mayor: pasarse del 5%
    para "aprovechar" el step sería operar más grande de lo decidido, y en el
    símbolo más chico del universo la diferencia no es despreciable.

    `margen_usd` y `capital_bot` se pueden pasar para testear sin red. Sin
    ellos se consultan: si la consulta falla, se rechaza la señal en vez de
    dimensionar contra un equity viejo.
    """
    from . import capital as mod_capital

    if capital_bot is None or margen_usd is None:
        cap = mod_capital.resumen()
        if not cap.get("ok"):
            return {"ok": False, "motivo": f"sin capital: {cap.get('motivo')}"}
        capital_bot = cap["capital_bot"]
        margen_usd = cap["margen_por_trade"]

    distancia = abs(entrada - stop)
    if distancia <= 0 or entrada <= 0:
        return {"ok": False, "motivo": "stop en el precio de entrada"}

    distancia_pct = distancia / entrada

    nocional_objetivo = margen_usd * APALANCAMIENTO

    # El tope de riesgo. `None` toma el de entorno y 0 lo desactiva, que es lo
    # que usan los tests que fijan la mecánica pura del margen.
    tope = RIESGO_MAX_USD if riesgo_max_usd is None else riesgo_max_usd
    if riesgo_max_usd is None and RIESGO_PCT_CAPITAL > 0:
        tope = capital_bot * RIESGO_PCT_CAPITAL / 100.0
    tope_aplicado = False
    if tope and tope > 0:
        nocional_por_riesgo = tope / distancia_pct
        if nocional_por_riesgo < nocional_objetivo:
            nocional_objetivo = nocional_por_riesgo
            tope_aplicado = True

    cantidad_teorica = nocional_objetivo / entrada

    info = bybit.instrumentos().get(symbol)
    if not info:
        return {"ok": False, "motivo": f"{symbol} no está en Bybit linear"}

    cantidad = bybit.redondear_cantidad(cantidad_teorica, symbol)

    if cantidad is None:
        # El redondeo hacia abajo quedó por debajo del mínimo del exchange.
        # No se sube al mínimo: eso operaría más grande de lo que el 5%
        # permite, y el límite es el límite.
        nocional_minimo = info["min_qty"] * entrada
        return {
            "ok": False,
            "motivo": (
                f"el mínimo del exchange ({info['min_qty']} {symbol[:-4]} = "
                f"{nocional_minimo:.2f} USD de nocional) supera el nocional "
                f"de {nocional_objetivo:.2f} USD que permite "
                + (f"el tope de riesgo de {tope:g} USD con este stop"
                   if tope_aplicado else "el 5% del capital")
            ),
            "cantidad_teorica": round(cantidad_teorica, 8),
            "min_qty": info["min_qty"],
            "nocional_minimo_usd": round(nocional_minimo, 2),
        }

    nocional_real = cantidad * entrada
    margen_real = nocional_real / APALANCAMIENTO

    # 1R de ESTE trade. Cada operación tiene el suyo, porque depende de su
    # propia distancia al stop.
    riesgo_usd = nocional_real * distancia_pct

    return {
        "ok": True,
        "cantidad": cantidad,
        "notional_usd": round(nocional_real, 2),
        "margen_usd": round(margen_real, 2),
        "margen_objetivo_usd": round(margen_usd, 2),
        "capital_bot_usd": round(capital_bot, 2),
        "margen_pct_capital": round(100 * margen_real / capital_bot, 3),
        # El riesgo en las dos unidades. En USD para saber qué vale 1R en esta
        # operación; en porcentaje para poder comparar entre operaciones
        # tomadas con capitales distintos, que es lo que pasa cuando el
        # capital se recalcula en cada entrada.
        "riesgo_usd": round(riesgo_usd, 2),
        "riesgo_objetivo_usd": tope if tope and tope > 0 else None,
        "tope_riesgo_aplicado": tope_aplicado,
        "riesgo_pct_capital": round(100 * riesgo_usd / capital_bot, 3),
        "distancia_stop_pct": round(distancia_pct * 100, 3),
        "apalancamiento": APALANCAMIENTO,
    }


def precio_liquidacion(entrada: float, lado: str,
                       apalancamiento: Optional[float] = None) -> float:
    """
    Precio de liquidación estimado, margen aislado.

        long  = entrada × (1 − 1/apalancamiento + MMR)
        short = entrada × (1 + 1/apalancamiento − MMR)

    Es una ESTIMACIÓN: el margen de mantenimiento real depende del tier de
    notional del símbolo, y el exchange informa el valor exacto recién al
    abrir la posición. Para decidir si un stop entra cómodo, la estimación
    alcanza y sobra — la diferencia entre 0,4% y 0,5% de MMR mueve la
    liquidación menos de un décimo de lo que la mueve el apalancamiento.
    """
    lev = apalancamiento or APALANCAMIENTO
    if lev <= 0:
        return 0.0
    if lado == "long":
        return entrada * (1 - 1 / lev + MMR)
    return entrada * (1 + 1 / lev - MMR)


def validar_liquidacion(entrada: float, stop: float, lado: str,
                        apalancamiento: Optional[float] = None) -> Dict:
    """
    ¿El stop se ejecuta mucho antes que la liquidación?

    Si la liquidación está cerca del stop, una mecha puede liquidar la
    posición antes de que el stop actúe — y una liquidación cuesta la posición
    entera, no 1R. Se exige un múltiplo de margen, no apenas "más lejos".
    """
    lev = apalancamiento or APALANCAMIENTO
    liq = precio_liquidacion(entrada, lado, lev)

    dist_stop = abs(entrada - stop)
    dist_liq = abs(entrada - liq)

    if dist_stop <= 0:
        return {"ok": False, "motivo": "stop en el precio de entrada"}

    multiplo = dist_liq / dist_stop
    ok = multiplo >= MULTIPLO_LIQUIDACION

    return {
        "ok": ok,
        "precio_liquidacion": round(liq, 6),
        "distancia_stop_pct": round(100 * dist_stop / entrada, 3),
        "distancia_liquidacion_pct": round(100 * dist_liq / entrada, 3),
        "multiplo": round(multiplo, 2),
        "multiplo_minimo": MULTIPLO_LIQUIDACION,
        "apalancamiento": lev,
        "motivo": None if ok else (
            f"la liquidación estimada ({liq:,.2f}) está a "
            f"{100 * dist_liq / entrada:.2f}% y el stop a "
            f"{100 * dist_stop / entrada:.2f}%: sólo {multiplo:.1f}x de margen, "
            f"se pide {MULTIPLO_LIQUIDACION}x"
        ),
    }


def dimensionar(señal) -> Dict:
    """
    Tamaño y validación de liquidación para una señal. Agrega todo al
    contexto y devuelve el resultado.

    Si algo falla, la señal queda rechazada con el motivo — que es más útil
    que un tamaño que el exchange va a rechazar o un riesgo distinto del
    decidido.
    """
    tam = calcular(señal.entry, señal.stop, señal.symbol)
    señal.context["tamaño"] = tam

    if not tam["ok"]:
        señal.rechazar(f"tamaño: {tam['motivo']}")
        return tam

    liq = validar_liquidacion(señal.entry, señal.stop, señal.side)
    señal.context["liquidacion"] = liq

    if not liq["ok"]:
        señal.rechazar(liq["motivo"])

    return tam
