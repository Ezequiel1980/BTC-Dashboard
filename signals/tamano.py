"""
Tamaño de la posición y distancia a liquidación.

DOS COSAS QUE NO DEPENDEN DEL SALDO DE LA CUENTA
------------------------------------------------
El tamaño se calcula SIEMPRE con `BOT_CAPITAL_USD` y
`BOT_RIESGO_POR_TRADE_USD`, nunca con el equity real. La cuenta demo tiene
184.533 USD: dimensionar con eso daría posiciones cien veces más grandes que
las que se van a operar de verdad, y el paper mediría una estrategia que
nadie va a ejecutar.

Lo mismo al revés el día que la cuenta real tenga más plata: el tamaño sube
cuando se decide que suba, no porque el saldo creció.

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

# Capital con el que se dimensiona, en USD. NO es el saldo de la cuenta.
CAPITAL_USD = float(os.environ.get("BOT_CAPITAL_USD", "200"))

# Cuánto se arriesga por operación, en USD. Es 1R.
RIESGO_POR_TRADE_USD = float(os.environ.get("BOT_RIESGO_POR_TRADE_USD", "2"))

# Apalancamiento objetivo. Define la distancia a liquidación.
APALANCAMIENTO = float(os.environ.get("BOT_APALANCAMIENTO", "3"))

# Cuántas veces más lejos tiene que estar la liquidación que el stop.
MULTIPLO_LIQUIDACION = float(os.environ.get("BOT_MULTIPLO_LIQUIDACION", "3"))

# Margen de mantenimiento aproximado para estimar la liquidación. Mismo valor
# que usa el modelo de niveles; el exacto depende del tier de notional y lo
# devuelve el exchange al abrir la posición.
MMR = float(os.environ.get("BOT_MMR", "0.004"))


def calcular(entrada: float, stop: float, symbol: str,
             riesgo_usd: Optional[float] = None) -> Dict:
    """
    Cuántos contratos comprar para arriesgar exactamente `riesgo_usd`.

    La cuenta es directa: si el stop está a 0,7% y se quieren arriesgar 2 USD,
    el notional es 2 / 0,007 = 285 USD. Lo que complica es el redondeo: el
    exchange sólo acepta múltiplos de `qtyStep` y un mínimo de `minOrderQty`,
    y redondear hacia arriba puede arriesgar más de lo decidido.

    Devuelve `ok: False` con un motivo cuando el tamaño mínimo del exchange
    implica más riesgo que el configurado. Ese caso NO se resuelve recortando
    el stop ni aceptando el riesgo extra: se rechaza la señal.
    """
    riesgo_usd = riesgo_usd if riesgo_usd is not None else RIESGO_POR_TRADE_USD

    distancia = abs(entrada - stop)
    if distancia <= 0 or entrada <= 0:
        return {"ok": False, "motivo": "stop en el precio de entrada"}

    distancia_pct = distancia / entrada

    # Notional que hace que mover `distancia` cueste exactamente `riesgo_usd`.
    notional = riesgo_usd / distancia_pct
    cantidad_teorica = notional / entrada

    info = bybit.instrumentos().get(symbol)
    if not info:
        return {"ok": False, "motivo": f"{symbol} no está en Bybit linear"}

    cantidad = bybit.redondear_cantidad(cantidad_teorica, symbol)

    if cantidad is None:
        # El redondeo hacia abajo dejó la cantidad por debajo del mínimo. La
        # pregunta es cuánto riesgo implica el mínimo del exchange.
        riesgo_minimo = info["min_qty"] * entrada * distancia_pct
        return {
            "ok": False,
            "motivo": (
                f"el mínimo del exchange ({info['min_qty']} {symbol[:-4]}) "
                f"arriesga {riesgo_minimo:.2f} USD y el plan permite "
                f"{riesgo_usd:.2f}"
            ),
            "cantidad_teorica": round(cantidad_teorica, 8),
            "min_qty": info["min_qty"],
            "riesgo_minimo_usd": round(riesgo_minimo, 2),
        }

    # Riesgo real después del redondeo: siempre menor o igual al configurado,
    # porque se redondea hacia abajo.
    riesgo_real = cantidad * entrada * distancia_pct
    notional_real = cantidad * entrada

    return {
        "ok": True,
        "cantidad": cantidad,
        "notional_usd": round(notional_real, 2),
        "riesgo_usd": round(riesgo_real, 2),
        "riesgo_objetivo_usd": riesgo_usd,
        "distancia_stop_pct": round(distancia_pct * 100, 3),
        # Margen que compromete la posición con el apalancamiento objetivo.
        "margen_usd": round(notional_real / APALANCAMIENTO, 2),
        "apalancamiento": APALANCAMIENTO,
        "capital_usd": CAPITAL_USD,
        # Qué fracción del capital configurado se arriesga en esta operación.
        "riesgo_pct_capital": round(100 * riesgo_real / CAPITAL_USD, 3),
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
