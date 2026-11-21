"""
Disciplina: traduce cada operación a R y la compara contra el plan.

Este módulo contesta una sola pregunta por operación: **¿esto fue lo que dije
que iba a hacer?** No mide si ganó o perdió — eso ya lo dice el P&L — sino si
respetó el stop, si tenía sentido entrar por el R:R esperado y si se sostuvo
más de lo que el plan permite.

Está separado de metrics.py a propósito: las métricas describen resultados, esto
juzga comportamiento contra reglas que son del usuario y pueden cambiar sin que
cambie nada de la estadística.

LOS DATOS QUE EL EXCHANGE NO TIENE
----------------------------------
El stop y el target planeados no existen en ninguna API: son lo que había en la
cabeza de quien entró. Se cargan a mano desde la UI. Por eso cada alerta declara
si pudo evaluarse o no, y las operaciones sin plan cargado NO se cuentan como
incumplimiento: se cuentan aparte, como "sin plan".

Confundir "no cumplió" con "no sé si cumplió" convertiría el panel en un
acusador que no distingue entre una mala decisión y un dato que falta.
"""

from __future__ import annotations

from typing import Optional

# Identificadores de las alertas. El texto que ve el usuario vive en el front;
# acá sólo viajan las claves, para no atar el backend a la redacción.
STOP_NO_RESPETADO = "stop_no_respetado"
SIN_STOP = "sin_stop"
FUERA_DE_PLAN = "fuera_de_plan"
AGUANTO_DE_MAS = "aguanto_de_mas"
SIN_CHECKLIST_BTC = "sin_checklist_btc"

# Los trades del LIQ-Bot (ver bot_import.py). El plan de disciplina es el de operar a mano: NO aplica al bot.
EXCHANGE_BOT = "LIQBOT"

ETIQUETAS = {
    STOP_NO_RESPETADO: "STOP NO RESPETADO",
    SIN_STOP: "SIN STOP",
    FUERA_DE_PLAN: "FUERA DE PLAN",
    AGUANTO_DE_MAS: "AGUANTÓ DE MÁS",
    SIN_CHECKLIST_BTC: "SIN CHEQUEAR BTC",
}


def r_real(net_pnl: Optional[float], r_value: float) -> Optional[float]:
    """Resultado en múltiplos de R. Es la única unidad en la que dos
    operaciones de tamaño distinto se pueden comparar."""
    if net_pnl is None or not r_value:
        return None
    return net_pnl / r_value


def rr_planeado(entry: Optional[float], stop: Optional[float],
                target: Optional[float]) -> Optional[float]:
    """
    R:R que se esperaba al entrar: cuántas veces el riesgo valía el objetivo.

    Se calcula con el precio de entrada REAL del exchange, no con uno planeado:
    lo que importa es la relación que efectivamente se tomó, no la que se había
    dibujado antes de entrar.

    Devuelve None si falta algún dato o si el stop está del lado equivocado
    (stop y target para el mismo lado), porque eso no es un R:R malo sino un
    dato mal cargado.
    """
    if entry is None or stop is None or target is None:
        return None

    riesgo = abs(entry - stop)
    recompensa = abs(target - entry)
    if riesgo <= 0 or recompensa <= 0:
        return None

    # Stop y target tienen que estar en lados opuestos de la entrada.
    if (stop < entry) != (target > entry):
        return None

    return recompensa / riesgo


def _evaluar_bot(trade: dict) -> dict:
    """
    Un trade del bot NO se juzga contra el plan manual: sin alertas y sin "cumple el plan".

    Su R es el propio (resultado neto / riesgo planeado de ESE trade), no el de 1R = 200 USDT. Y una pérdida de
    -1,28R por comisiones es normal en el bot: marcarla "stop no respetado" sería falso y, peor, dispararía
    un aviso de Telegram por un trade que no es del usuario.
    """
    r = trade.get("r_neto")
    rr = rr_planeado(trade.get("entry_price"), trade.get("stop_planeado"), trade.get("target_planeado"))
    return {
        "sin_stop": False,
        "r_real": round(r, 3) if r is not None else None,
        "rr_planeado": round(rr, 2) if rr is not None else None,
        "duracion_horas": round((trade.get("duration_sec") or 0) / 3600, 2),
        "alertas": [],
        "cumple_plan": None,
        "es_bot": True,
    }


def evaluar(trade: dict, settings) -> dict:
    """
    Evalúa una operación contra el plan.

    Devuelve las alertas disparadas, el R real, el R:R planeado y si cumplió el
    plan — con `None` en `cumple_plan` cuando no hay datos suficientes para
    decidirlo, que es distinto de `False`.
    """
    if trade.get("exchange") == EXCHANGE_BOT:
        return _evaluar_bot(trade)

    r = r_real(trade.get("net_pnl"), settings.r_value)
    rr = rr_planeado(
        trade.get("entry_price"),
        trade.get("stop_planeado"),
        trade.get("target_planeado"),
    )

    duracion_h = (trade.get("duration_sec") or 0) / 3600
    checklist = trade.get("checklist_btc")
    sin_stop = bool(trade.get("sin_stop"))

    alertas = []

    # 0. Se entró sin stop definido. Es la falla de plan más grave y la más
    #    fácil de confundir con un dato faltante: por eso se marca
    #    explícitamente y no se deduce de que stop_planeado esté vacío.
    if sin_stop:
        alertas.append(SIN_STOP)

    # 1. El stop no se respetó. Se evalúa siempre: sale del P&L del exchange,
    #    no necesita que se haya cargado nada a mano.
    if r is not None and r < -settings.max_loss_r:
        alertas.append(STOP_NO_RESPETADO)

    # 2. Fuera de plan por R:R. Sólo si el plan está cargado.
    if rr is not None and rr < settings.min_rr:
        alertas.append(FUERA_DE_PLAN)

    # 3. Se aguantó de más. También sale sola del dato del exchange.
    if duracion_h > settings.max_duration_hours:
        alertas.append(AGUANTO_DE_MAS)

    # 4. No se revisó BTC antes de entrar. Sólo cuenta cuando está marcado
    #    explícitamente como "no": sin marcar es un dato que falta.
    if checklist is not None and not checklist:
        alertas.append(SIN_CHECKLIST_BTC)

    # ¿Cumplió el plan?
    #
    #   - Entrar sin stop es incumplir, y eso se sabe sin ningún otro dato.
    #   - Con el R:R cargado, cumple si no disparó ninguna alerta.
    #   - Sin stop cargado y sin declarar que no lo había, no se puede decir
    #     nada: no es "incumplió", es "no se sabe".
    if sin_stop:
        cumple = False
    elif rr is None:
        cumple = None
    else:
        cumple = not alertas

    return {
        "sin_stop": sin_stop,
        "r_real": round(r, 3) if r is not None else None,
        "rr_planeado": round(rr, 2) if rr is not None else None,
        "duracion_horas": round(duracion_h, 2),
        "alertas": alertas,
        "cumple_plan": cumple,
    }


def aplicar(trades: list[dict], settings) -> list[dict]:
    """Agrega la evaluación a cada operación, sin pisar nada de lo que vino del
    exchange."""
    for t in trades:
        t.update(evaluar(t, settings))
    return trades
