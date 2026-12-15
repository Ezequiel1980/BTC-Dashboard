"""
Cerrar los trades: sin esto el bot abre dos posiciones y se detiene para
siempre.

El límite de exposición cuenta las posiciones abiertas. Si nada las cierra,
quedan abiertas eternamente y todas las señales posteriores se rechazan con
"ya hay 2 posiciones abiertas". El bot no falla: deja de operar, en silencio,
y el log parece normal.

Además de liberar lugares, el cierre es lo que produce el dato que mide todo:
`r_multiple` y `cerrado_at`. Sin ellos el scorecard no tiene con qué trabajar
y el veredicto se queda en SIN EVIDENCIA para siempre.

CÓMO SE RESUELVE UN TRADE
-------------------------
PAPER   se reconstruye con las velas de 15m desde que se colocó. Primero se
        pregunta si la entrada se habría llenado; si se llenó, qué tocó antes,
        el stop o el objetivo.

LIVE    se le pregunta al exchange. El PnL realizado de Bybit es la verdad:
        incluye comisiones, slippage y fills parciales, que es justamente lo
        que el paper no puede medir.

EL EMPATE DENTRO DE UNA VELA
----------------------------
Si en la misma vela de 15m el precio tocó el stop Y el objetivo, no hay forma
de saber cuál pasó primero sin datos de menor resolución. Se cuenta como
**stop**. No es neutral: sesga el resultado del paper hacia abajo. Es a
propósito — el sesgo opuesto (contar el objetivo) inventa ganancias que
podrían no haber existido, y de los dos errores posibles ése es el que lleva a
operar algo que no funciona.
"""

from __future__ import annotations

import json
import logging
import os
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests


import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from signals import costos_r  # noqa: E402  (la definición única de R)
# Las requests a Binance pasan por el cliente único: lee
# X-MBX-USED-WEIGHT-1M, frena al 70% del límite y respeta Retry-After. Acá
# el navegador, la VM y el desarrollo comparten IP, así que el límite es uno
# solo y cada proceso cuidándose por su cuenta no alcanza. Las URLs que no
# son de Binance pasan derecho.
from binance_cliente import get as _bget

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
TRADES = DATA_DIR / "bot_trades.json"

BINANCE_REST = "https://fapi.binance.com"

# Cuánto tiempo se le da a una entrada límite para llenarse antes de darla por
# vencida. Cuatro horas son 16 velas de 15m: si el precio no volvió al nivel
# en ese tiempo, la condición que generó la señal ya no es la misma.
HORAS_VALIDEZ_ENTRADA = float(os.environ.get("BOT_HORAS_VALIDEZ_ENTRADA", "4"))

# Cuánto puede durar una posición abierta antes de cerrarse por tiempo. El
# plan es intradiario: una posición de dos días dejó de ser el trade que se
# tomó y su resultado ya no mide el setup.
HORAS_MAX_POSICION = float(os.environ.get("BOT_HORAS_MAX_POSICION", "24"))

# Cuánto puede seguir abierto un trade DESPUÉS del cierre por tiempo antes de
# darlo por trabado. El cierre por tiempo es a las HORAS_MAX_POSICION, así que
# algo que sigue vivo al doble no está esperando nada: hay un camino que no lo
# puede cerrar.
HORAS_TRABADO = float(os.environ.get("BOT_HORAS_TRABADO",
                                     str(HORAS_MAX_POSICION * 2)))

# CORTE DE LA REGLA DE SALIDA de los trades VIRTUAL y PAPER (2026-11-17 00:00 UTC).
#
# Hasta el corte, un virtual/paper que seguía abierto se cerraba por tiempo a las HORAS_MAX_POSICION (24 h) al precio de la vela. El camino LIVE no tiene cierre
# por tiempo (la posición vive hasta el stop o el objetivo que están en el exchange), así que esos resultados medían otra cosa. Desde el corte los virtuales y
# el paper se resuelven como LIVE: SIN cierre por tiempo; una posición abierta es pendiente y no cuenta. Se aplica según CUÁNDO SE COLOCÓ la orden: lo ya
# registrado no se reescribe y lo colocado antes del corte se resuelve con la regla de 24 h hasta el final. No cambia lo que el bot opera (los virtuales no
# ocupan lugar) ni la config v8. Ver docs/SIMULADORES.md. Validado contra `bot_sim` con `validar_resolutor_virtual.py`.
CORTE_SIN_TIEMPO = int(datetime(2026, 11, 17, tzinfo=timezone.utc).timestamp())
PAGINAS_VELAS_SIN_TIEMPO = 40          # 40 páginas de 200 velas de 15 m = ~83 días: más que eso se avisa como "trabado"

# Los modos que NO existen en el exchange y se reconstruyen con velas.
# PAPER es la estrategia simulada; VIRTUAL son las señales que la variante
# activa rechazó y se miden igual.
MODOS_SIMULADOS = ("PAPER", "VIRTUAL")

# Setups que cierran la mitad en TP1 y mueven el stop a break-even.
#
# ES OPT-IN POR SETUP, no global. A y B vienen midiéndose hace semanas con
# cierre entero en el objetivo; cambiarles la gestión ahora haría que su
# scorecard mezcle dos estrategias distintas en el mismo promedio y el
# veredicto dejaría de significar lo que dice. C y S nacen con esto.
SETUPS_CON_PARCIAL = tuple(
    s.strip().upper()
    for s in os.environ.get("BOT_SETUPS_PARCIAL", "C,S").split(",") if s.strip())

# Qué fracción se cierra en TP1.
FRACCION_TP1 = float(os.environ.get("BOT_FRACCION_TP1", "0.5"))

# Comisiones de ida y vuelta, como fracción del precio de entrada. El stop
# de break-even se corre esto para que "BE" sea de verdad cero y no una
# pérdida chica.
#
# 0,075% medido sobre el LTC del 23/10: 0,02% de entrada (límite, maker) y
# 0,055% de salida (stop, taker). Si el stop sale por mercado y la entrada
# también, es más; por eso es configurable y no una constante escondida.
COMISION_IDA_VUELTA = float(os.environ.get("BOT_COMISION_IDA_VUELTA", "0.00075"))


def usa_parcial(trade: Dict) -> bool:
    return (trade.get("setup") or "").upper() in SETUPS_CON_PARCIAL


def stop_a_be(trade: Dict, con_comisiones: bool = True) -> float:
    """
    El precio del stop de break-even.

    CON comisiones es el precio que hay que COLOCAR en el exchange: algo
    arriba de la entrada para un long, de modo que al salir ahí —después de
    pagar las comisiones— el neto sea cero y no una pérdida chica.

    SIN comisiones es el que usa la SIMULACIÓN, y la diferencia importa. El
    resolutor de paper calcula el R con precios puros, sin descontar
    comisiones en ningún lado; si además saliera en entrada+comisiones,
    anotaría un +0,0375R de ganancia que en la realidad se come la comisión
    que no está modelando. Medido: el tramo de BE daba +0,075R en vez de 0.
    Un sesgo chico, pero a favor, y silencioso — la peor combinación.
    """
    entrada = float(trade["entry"])
    if not con_comisiones:
        return entrada
    if trade.get("side") == "long":
        return entrada * (1 + COMISION_IDA_VUELTA)
    return entrada * (1 - COMISION_IDA_VUELTA)


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parsear(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return None


def _leer() -> Dict:
    """Estricto: si el archivo existe y no se lee, levanta TradesIlegibles (ver bloqueo)."""
    from .bloqueo import leer_trades_estricto
    return leer_trades_estricto(TRADES)


def _guardar(d: Dict) -> None:
    d["actualizado_at"] = _ts(_ahora())
    tmp = TRADES.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, TRADES)


def regla_de_salida(trade: Dict) -> str:
    """
    "24h" (cierre por tiempo a las 24 h, regla anterior al corte) o "sin_tiempo" (como LIVE). LIVE siempre es "sin_tiempo". Un VIRTUAL/PAPER ya resuelto con la
    regla de 24 h conserva `regla_salida`; si no la trae, manda cuándo se colocó la orden contra `CORTE_SIN_TIEMPO`.
    """
    if trade.get("modo") not in MODOS_SIMULADOS:
        return "sin_tiempo"
    if trade.get("regla_salida") in ("24h", "sin_tiempo"):
        return trade["regla_salida"]
    colocado = _parsear(trade.get("abierto_at"))
    return "24h" if (colocado is None or colocado.timestamp() < CORTE_SIN_TIEMPO) else "sin_tiempo"


def _velas(symbol: str, desde: datetime, paginas: int = 1) -> List[List]:
    """Velas de 15m desde un momento dado. `paginas` > 1 sigue pidiendo hasta alcanzar el presente (200 velas por página)."""
    out: List[List] = []
    cursor = int(desde.timestamp() * 1000)
    for _ in range(max(1, paginas)):
        try:
            r = _bget(f"{BINANCE_REST}/fapi/v1/klines", params={
                "symbol": symbol, "interval": "15m",
                "startTime": cursor, "limit": 200,
            }, timeout=25)
            r.raise_for_status()
            lote = r.json()
        except Exception as e:  # noqa: BLE001
            logger.warning(f"velas de {symbol}: {e}")
            return out
        out.extend(lote)
        if len(lote) < 200:
            break
        cursor = int(lote[-1][0]) + 1
    return out


def _r_de(trade: Dict, precio_salida: float) -> float:
    """
    Resultado en múltiplos de R.

    R es la distancia entrada-stop, que es lo que se arriesgó. Expresar todo
    en R es lo que permite promediar operaciones de tamaños distintos sin que
    la más grande decida el resultado del conjunto.
    """
    entrada, stop = float(trade["entry"]), float(trade["stop"])
    riesgo = abs(entrada - stop)
    if riesgo <= 0:
        return 0.0
    ganancia = (precio_salida - entrada) if trade["side"] == "long" \
        else (entrada - precio_salida)
    return ganancia / riesgo


def _a_r_neto(trade: Dict, res: Optional[Dict]) -> Optional[Dict]:
    """
    Pasa el R de precios de un trade simulado a R NETO (comisiones y deslizamiento).

    Los trades reales ya miden R neto (PnL del exchange / riesgo planeado); los
    simulados medían sólo precios, y el scorecard mezclaba las dos definiciones.
    Ver signals/costos_r.py. El R de precios queda en `r_bruto`.
    """
    if not res or res.get("estado") != "cerrado" or res.get("r_multiple") is None:
        return res
    # Con TP1 parcial el stop se mueve a break-even: la distancia de riesgo es la original.
    stop = trade.get("stop_inicial", trade.get("stop"))
    try:
        entrada, stop = float(trade["entry"]), float(stop)
    except (KeyError, TypeError, ValueError):
        return res
    motivo = str(res.get("motivo_cierre") or "")
    # Un stop corta todo y paga deslizamiento; el break-even tras TP1 y el resto no.
    fraccion_stop = 1.0 if motivo.startswith("stop") else 0.0
    res.update(costos_r.a_neto(res["r_multiple"], entrada, stop, fraccion_stop))
    return res


def _resolver_paper(trade: Dict) -> Optional[Dict]:
    res = _a_r_neto(trade, _resolver_paper_bruto(trade))
    if res is not None and res.get("estado") == "cerrado":
        res["regla_salida"] = regla_de_salida(trade)            # para separar en el panel lo anterior al corte
    return res


def _resolver_paper_bruto(trade: Dict) -> Optional[Dict]:
    """
    Reconstruye qué le pasó a un trade de paper con las velas de 15m (R de precios).

    Devuelve None si todavía no se resolvió — ni llenó, ni cerró, ni venció.
    """
    colocado = _parsear(trade.get("abierto_at"))
    if not colocado:
        return {"estado": "cerrado", "motivo_cierre": "sin fecha de apertura",
                "r_multiple": 0.0}

    try:
        entrada = float(trade["entry"])
        stop = float(trade["stop"])
    except (KeyError, TypeError, ValueError):
        # Sin entrada o sin stop no hay nada que reconstruir, y dejarlo
        # abierto ocuparía un lugar del tope para siempre —el mismo final
        # que tuvieron los VIRTUAL trabados. Se cierra sin r_multiple:
        # esto no es una operación, es un registro roto.
        return {"estado": "cerrado",
                "motivo_cierre": "registro sin entrada o sin stop",
                "r_multiple": None}

    regla = regla_de_salida(trade)
    velas = (_velas(trade["symbol"], colocado) if regla == "24h"
              else _velas(trade["symbol"], colocado, PAGINAS_VELAS_SIN_TIEMPO))
    if not velas:
        return None

    objetivos = [float(o) for o in (trade.get("targets") or []) if o]
    objetivo = objetivos[0] if objetivos else None
    lado = trade["side"]

    # GESTIÓN EN DOS TRAMOS, sólo para los setups que la declaran.
    #
    # Se cierra FRACCION_TP1 en el primer objetivo y el stop se mueve a
    # break-even; el resto corre hasta TP2 o hasta que vuelva al BE. El R
    # final es el promedio ponderado de los dos tramos, así que un trade que
    # tocó TP1 y volvió NO vale 0: vale la mitad de lo que ganó en TP1.
    #
    # Sin esto, medir un setup diseñado para parciales con cierre entero da
    # un número que no es ni el de una estrategia ni el de la otra.
    parcial = usa_parcial(trade) and len(objetivos) >= 2
    tp1 = objetivos[0] if parcial else None
    tp2 = objetivos[-1] if parcial else None
    tomado_tp1 = bool(trade.get("parcial_tp1_at"))
    if parcial:
        objetivo = tp2 if tomado_tp1 else tp1
        if tomado_tp1:
            stop = stop_a_be(trade, con_comisiones=False)

    llenada = trade.get("estado") == "abierto"
    hora_llenado = _parsear(trade.get("llenado_at"))

    for v in velas:
        try:
            apertura_ms = int(v[0])
            alto, bajo = float(v[2]), float(v[3])
        except (IndexError, TypeError, ValueError):
            continue
        cuando = datetime.fromtimestamp(apertura_ms / 1000, tz=timezone.utc)

        if not llenada:
            # ¿El precio tocó la entrada en esta vela?
            toca = bajo <= entrada <= alto
            if toca:
                llenada = True
                hora_llenado = cuando
                # La misma vela puede llenar y cerrar; se sigue evaluando.
            else:
                # Vencimiento de la orden sin llenar.
                horas = (cuando - colocado).total_seconds() / 3600
                if horas > HORAS_VALIDEZ_ENTRADA:
                    return {
                        "estado": "cancelado",
                        "motivo_cierre": (f"la entrada no se llenó en "
                                          f"{HORAS_VALIDEZ_ENTRADA:.0f} h"),
                        "cerrado_at": _ts(cuando),
                        # Una orden que no se llenó NO es una operación: no
                        # entra al scorecard con 0R, porque eso diluiría la
                        # expectativa con trades que nunca existieron.
                        "r_multiple": None,
                    }
                continue

        # Llenada: ¿tocó el stop o el objetivo en esta vela?
        toca_stop = bajo <= stop <= alto
        toca_obj = objetivo is not None and bajo <= objetivo <= alto

        if toca_stop and toca_obj:
            # Empate dentro de la vela: se cuenta como stop. Ver el docstring
            # del módulo — el sesgo es deliberado y va para el lado malo.
            return {
                "estado": "cerrado", "salida": stop,
                "motivo_cierre": "stop (empate con el objetivo en la misma vela)",
                "cerrado_at": _ts(cuando), "r_multiple": round(_r_de(trade, stop), 3),
                "llenado_at": _ts(hora_llenado) if hora_llenado else None,
                "empate_en_vela": True,
            }
        if toca_stop:
            r_final = _r_de(trade, stop)
            motivo = "stop"
            if parcial and tomado_tp1:
                # El resto sale en break-even: el trade no pierde 1R, se
                # queda con la mitad de lo que ganó en TP1.
                r_final = (FRACCION_TP1 * (trade.get("parcial_r") or 0)
                           + (1 - FRACCION_TP1) * r_final)
                motivo = "break-even después de TP1"
            return {"estado": "cerrado", "salida": stop, "motivo_cierre": motivo,
                    "cerrado_at": _ts(cuando),
                    "r_multiple": round(r_final, 3),
                    "llenado_at": _ts(hora_llenado) if hora_llenado else None}
        if toca_obj:
            if parcial and not tomado_tp1:
                # Primer tramo: se cierra la mitad y el stop va a BE. La
                # operación NO termina acá, así que no se devuelve "cerrado":
                # se anota el parcial y el próximo ciclo sigue desde el BE.
                tomado_tp1 = True
                stop = stop_a_be(trade, con_comisiones=False)
                objetivo = tp2
                r_tp1 = _r_de(trade, tp1)
                trade["parcial_tp1_at"] = _ts(cuando)
                trade["parcial_r"] = round(r_tp1, 3)
                # El stop pasa a break-even: se guarda el original para medir el costo en R.
                trade.setdefault("stop_inicial", trade["stop"])
                trade["stop"] = round(stop, 8)
                continue

            r_final = _r_de(trade, objetivo)
            if parcial:
                r_final = (FRACCION_TP1 * (trade.get("parcial_r") or 0)
                           + (1 - FRACCION_TP1) * r_final)
            return {"estado": "cerrado", "salida": objetivo,
                    "motivo_cierre": "objetivo", "cerrado_at": _ts(cuando),
                    "r_multiple": round(r_final, 3),
                    "llenado_at": _ts(hora_llenado) if hora_llenado else None}

        # Cierre por tiempo, al precio de cierre de la vela. SÓLO con la regla de 24 h (lo colocado antes del corte): desde el corte se resuelve como LIVE,
        # sin cierre por tiempo.
        if hora_llenado and regla == "24h":
            horas = (cuando - hora_llenado).total_seconds() / 3600
            if horas > HORAS_MAX_POSICION:
                cierre = float(v[4])
                return {"estado": "cerrado", "salida": cierre,
                        "motivo_cierre": f"tiempo ({HORAS_MAX_POSICION:.0f} h)",
                        "cerrado_at": _ts(cuando),
                        "r_multiple": round(_r_de(trade, cierre), 3),
                        "llenado_at": _ts(hora_llenado)}

    # Sigue vivo. Si se llenó en el camino, se anota.
    if llenada and trade.get("estado") != "abierto":
        return {"estado": "abierto",
                "llenado_at": _ts(hora_llenado) if hora_llenado else None}
    return None


def _reparto_del_cierre(trade: Dict, fila: Dict,
                        hermanos: List[Dict]) -> Optional[Dict]:
    """
    Qué parte de UN cierre del exchange le toca a ESTE trade.

    EL EXCHANGE NO TIENE "DOS TRADES", TIENE UNA POSICIÓN
    -----------------------------------------------------
    En modo one-way, dos órdenes del mismo símbolo y lado se fusionan en una
    sola posición: los tamaños se suman y el precio de entrada se promedia.
    Cuando esa posición cierra hay UN registro en closed-pnl, con el tamaño
    y el PnL de las dos juntas.

    El código anterior no lo contemplaba: filtraba closed-pnl por símbolo,
    lado y fecha, agarraba la primera fila que coincidía y le asignaba el
    PnL COMPLETO. Con dos trades locales abiertos sobre la misma posición,
    los dos encontraban la MISMA fila y los dos se llevaban el total.

    Pasó el 23/10 con dos shorts de LTC: closedPnl -118,94 sobre 467,7 de
    tamaño (la suma exacta de 234,0 + 233,7) quedó anotado entero en cada
    uno, dando -2,541 R y -2,554 R cuando el máximo teórico es -1 R. El
    número no era slippage ni un R mal calculado: era el mismo PnL contado
    dos veces.

    EL REPARTO
    ----------
    Cada trade se lleva su resultado de precio real —su propio entry contra
    la salida común— y la parte de comisiones que le toca por tamaño. La
    suma de las partes da exactamente el closedPnl del exchange, así que no
    se inventa ni se pierde un centavo.

    Que los `entry` locales son los precios de llenado reales se puede
    verificar contra la propia respuesta: el `avgEntryPrice` que informa
    Bybit es el promedio ponderado de los entries locales. Si NO coincide,
    el reparto no es confiable y se devuelve None para que el trade quede
    sin resolver y lo levante el chequeo de trabados — mejor eso que
    escribirle al scorecard un número inventado.
    """
    try:
        closed_size = float(fila.get("closedSize") or 0)
        avg_exit = float(fila.get("avgExitPrice") or 0)
        avg_entry = float(fila.get("avgEntryPrice") or 0)
        fees = float(fila.get("openFee") or 0) + float(fila.get("closeFee") or 0)
        pnl_total = float(fila.get("closedPnl") or 0)
    except (TypeError, ValueError):
        return None
    if closed_size <= 0 or avg_exit <= 0:
        return None

    propios = [trade] + list(hermanos)
    suma_qty = sum(float(t.get("qty") or 0) for t in propios)

    # ¿La fila cubre exactamente a este trade solo? Entonces el closedPnl
    # del exchange es la verdad directa y no hay nada que repartir.
    qty_propia = float(trade.get("qty") or 0)
    if abs(qty_propia - closed_size) < 1e-6:
        return {"pnl": pnl_total, "salida": avg_exit, "qty": closed_size,
                "compartido": False}

    # ¿Cubre a este trade más sus hermanos? Entonces es una posición
    # fusionada y se reparte.
    if abs(suma_qty - closed_size) > 1e-6:
        logger.error(
            f"{trade.get('symbol')}: el cierre del exchange es de "
            f"{closed_size} y los trades locales suman {suma_qty} — no se "
            f"puede repartir sin inventar, queda sin resolver")
        return None

    # Control de que los entries locales son los de verdad.
    entry_reconstruido = (
        sum(float(t.get("entry") or 0) * float(t.get("qty") or 0) for t in propios)
        / closed_size)
    if avg_entry > 0 and abs(entry_reconstruido - avg_entry) > max(avg_entry * 1e-4, 1e-6):
        logger.error(
            f"{trade.get('symbol')}: el entry promedio del exchange "
            f"({avg_entry}) no coincide con el de los trades locales "
            f"({entry_reconstruido:.8f}) — no se reparte")
        return None

    entry = float(trade.get("entry") or 0)
    signo = 1.0 if trade.get("side") == "short" else -1.0
    bruto = (entry - avg_exit) * qty_propia * signo
    parte_fees = fees * (qty_propia / closed_size)
    return {"pnl": bruto - parte_fees, "salida": avg_exit, "qty": qty_propia,
            "compartido": True}


def motivo_de_salida(trade: Dict, salida: float, tipo_exchange: str = "") -> str:
    """
    Por qué cerró un trade, en palabras: "stop loss (SL)" o "objetivo (TP)".

    Antes decía "cerrado en el exchange", que no dice nada: el exchange cierra siempre, lo que importa es QUÉ orden se ejecutó.
    Si Bybit informa el tipo de la orden de cierre (`stopOrderType`) se usa tal cual. Si no, se decide por cercanía: el precio de
    salida queda más cerca del stop o del objetivo del trade. Un stop movido a break-even sigue siendo un stop: se ve por la cercanía
    al stop vigente, no por el signo del resultado.
    """
    if tipo_exchange == "TakeProfit":
        return "objetivo (TP)"
    if tipo_exchange == "StopLoss":
        return "stop loss (SL)"
    try:
        stop = float(trade["stop"])
        objetivos = [float(x) for x in (trade.get("targets") or [])]
        salida = float(salida)
    except (KeyError, TypeError, ValueError):
        return "cerrado en el exchange"
    if not objetivos:
        return "cerrado en el exchange"
    return "stop loss (SL)" if abs(salida - stop) <= min(abs(salida - o) for o in objetivos) else "objetivo (TP)"


def _cierre_por_ordenes(trade: Dict, hermanos: List[Dict]) -> Optional[Dict]:
    """
    Cierre de un trade reconstruido desde el historial de ÓRDENES de Bybit, para cuando `closed-pnl` no tiene la fila.

    Pasó el 20/11/2026: un short de ETH se llenó (13:50) y cerró por objetivo (15:10) y Bybit demo no generó ni la fila de
    closed-pnl ni las ejecuciones, aunque las dos órdenes figuran como Filled en /v5/order/history. Sin la fila el trade
    quedó "abierto" para el bot, la reconciliación lo marcó "fantasma", el bot se bloqueó (puede_operar false) y el
    panel mostró la pérdida de la mañana como el único resultado del día, siendo que la operación ganó +3,8 R.

    Es MENOS confiable que closed-pnl, así que es muy estricta: sólo resuelve si la orden de ENTRADA (por order_link_id)
    está llena por la cantidad completa y las órdenes de salida reduce-only del lado opuesto, llenas y posteriores, suman
    exactamente esa cantidad. Con hermanos (posición fusionada) no se mete: se queda sin resolver como antes.
    El PnL es precio de salida contra precio de entrada menos las comisiones de las órdenes; no incluye funding, que
    cae cada 8 h (00/08/16 UTC) y por eso se anota `pnl_sin_funding`.
    """
    from signals.exchange import bybit_auth

    if hermanos or not trade.get("order_link_id") or not trade.get("qty"):
        return None
    resp = bybit_auth.get("/v5/order/history", {"category": "linear", "symbol": trade["symbol"], "limit": 50})
    if not resp.get("ok"):
        return None
    ordenes = (resp.get("result") or {}).get("list") or []

    qty = float(trade["qty"])
    entrada = next((o for o in ordenes if o.get("orderLinkId") == trade["order_link_id"]), None)
    if not entrada or entrada.get("orderStatus") != "Filled" or abs(float(entrada.get("cumExecQty") or 0) - qty) > 1e-6:
        return None

    t_entrada = int(entrada.get("updatedTime") or 0)
    lado_salida = "Buy" if trade["side"] == "short" else "Sell"
    salidas = [o for o in ordenes
               if o.get("reduceOnly") and o.get("orderStatus") == "Filled" and o.get("side") == lado_salida
               and int(o.get("updatedTime") or 0) >= t_entrada and float(o.get("cumExecQty") or 0) > 0]
    cerrada = sum(float(o["cumExecQty"]) for o in salidas)
    if not salidas or abs(cerrada - qty) > 1e-6:
        return None

    valor_entrada = float(entrada.get("cumExecValue") or 0)
    valor_salida = sum(float(o.get("cumExecValue") or 0) for o in salidas)
    comisiones = float(entrada.get("cumExecFee") or 0) + sum(float(o.get("cumExecFee") or 0) for o in salidas)
    if valor_entrada <= 0 or valor_salida <= 0:
        return None
    bruto = (valor_entrada - valor_salida) if trade["side"] == "short" else (valor_salida - valor_entrada)
    pnl = bruto - comisiones
    riesgo_usd = trade.get("riesgo_usd") or 0
    ultima = max(salidas, key=lambda o: int(o["updatedTime"]))
    cerrado = datetime.fromtimestamp(int(ultima["updatedTime"]) / 1000, tz=timezone.utc)
    logger.warning(f"{trade['symbol']}: cierre reconstruido desde el historial de órdenes (closed-pnl no tiene la fila) · "
                   f"pnl {pnl:+.2f}")
    return {
        "estado": "cerrado",
        "salida": round(valor_salida / cerrada, 8),
        "qty_cerrada": cerrada,
        "pnl_usd": round(pnl, 4),
        "motivo_cierre": motivo_de_salida(trade, valor_salida / cerrada, ultima.get("stopOrderType") or ""),
        "cerrado_at": _ts(cerrado),
        "r_multiple": round(pnl / riesgo_usd, 3) if riesgo_usd else 0.0,
        "cierre_por_ordenes": True,
        "pnl_sin_funding": True,
    }


class ConsultaFallida(Exception):
    """
    No se pudo saber qué pasó con un trade LIVE (el exchange no respondió, o hay un cierre que no se puede repartir).

    No es lo mismo que "sigue abierto": devolver None ahí dejaba al ciclo medir las pérdidas SIN ese cierre, y el tope
    diario miraba un R que no era el real (15/12/2026). `actualizar` la anota en `sin_resolver` y el ciclo pausa mientras
    haya algo sin resolver.
    """


def _resolver_live(trade: Dict, hermanos: Optional[List[Dict]] = None) -> Optional[Dict]:
    """
    Le pregunta al exchange qué pasó con un trade real.

    El PnL realizado de Bybit es la verdad: trae comisiones y slippage
    incluidos. Reconstruirlo desde los precios teóricos daría un número más
    lindo y menos cierto.

    `hermanos` son los otros trades locales vivos del mismo símbolo y lado.
    El exchange los fusiona en una sola posición, así que hacen falta para
    repartir el cierre — ver `_reparto_del_cierre`.
    """
    from signals.exchange import bybit_auth

    hermanos = hermanos or []

    resp = bybit_auth.get("/v5/position/closed-pnl", {
        "category": "linear", "symbol": trade["symbol"], "limit": 50,
    })
    if not resp.get("ok"):
        logger.warning(f"closed-pnl de {trade['symbol']}: {resp.get('motivo')}")
        raise ConsultaFallida(f"closed-pnl de {trade['symbol']}: {resp.get('motivo')}")

    colocado = _parsear(trade.get("abierto_at"))
    for fila in (resp.get("result") or {}).get("list") or []:
        try:
            cerrado_ms = int(fila.get("updatedTime") or 0)
        except (TypeError, ValueError):
            continue
        cerrado = datetime.fromtimestamp(cerrado_ms / 1000, tz=timezone.utc)
        if colocado and cerrado < colocado:
            continue

        lado_bybit = "long" if fila.get("side") == "Sell" else "short"
        # En closed-pnl, `side` es el lado del CIERRE: una posición long se
        # cierra vendiendo. Confundirlo asigna el resultado al trade opuesto.
        if lado_bybit != trade["side"]:
            continue

        parte = _reparto_del_cierre(trade, fila, hermanos)
        if parte is None:
            # Una orden que todavía NO se llenó (pendiente/colocada) puede toparse con la fila de OTRO trade del mismo símbolo
            # y lado (cantidad distinta): no es "un cierre mío que no puedo medir", y pausar por eso sería para siempre.
            # Queda como estaba: None, y lo vigila `trabados`. Sólo un trade ya llenado con un cierre imposible de repartir
            # deja pérdidas sin medir: ahí sí se avisa al ciclo.
            if trade.get("estado") == "abierto":
                raise ConsultaFallida(f"{trade['symbol']}: hay un cierre en el exchange que no se pudo repartir entre los trades")
            return None

        riesgo_usd = trade.get("riesgo_usd") or 0
        r = (parte["pnl"] / riesgo_usd) if riesgo_usd else 0.0

        salida = {
            "estado": "cerrado",
            "salida": parte["salida"],
            "qty_cerrada": parte["qty"],
            "pnl_usd": round(parte["pnl"], 4),
            "motivo_cierre": motivo_de_salida(trade, parte["salida"]),
            "cerrado_at": _ts(cerrado),
            # El R sale del PnL real contra el riesgo planeado, no de los
            # precios teóricos: así incluye comisiones y slippage.
            "r_multiple": round(r, 3),
        }
        if parte["compartido"]:
            # Queda anotado en el trade: sin esto, un -1,4 R que en realidad
            # es la parte de una posición compartida se lee después como un
            # trade normal que salió mal.
            salida["cierre_compartido"] = {
                "closed_size": float(fila.get("closedSize") or 0),
                "pnl_total_posicion": float(fila.get("closedPnl") or 0),
                "order_id_cierre": fila.get("orderId"),
            }
        return salida

    # closed-pnl no trae la fila. Antes de decir "sigue abierta", se mira el historial de ÓRDENES del exchange.
    por_ordenes = _cierre_por_ordenes(trade, hermanos)
    if por_ordenes is not None:
        return por_ordenes

    # No apareció cerrada: ¿sigue abierta?
    pos = bybit_auth.posiciones(trade["symbol"])
    if pos.get("ok"):
        abiertas = [p for p in (pos.get("result") or {}).get("list") or []
                    if float(p.get("size") or 0) > 0]
        if abiertas and trade.get("estado") in ("pendiente", "colocada"):
            return {"estado": "abierto", "llenado_at": _ts(_ahora())}

    # Ni cerrada ni abierta: la orden puede seguir pendiente. Vence igual.
    colocado = _parsear(trade.get("abierto_at"))
    if colocado and trade.get("estado") in ("pendiente", "colocada"):
        horas = (_ahora() - colocado).total_seconds() / 3600
        if horas > HORAS_VALIDEZ_ENTRADA:
            _cancelar_orden(trade)
            return {"estado": "cancelado", "cerrado_at": _ts(_ahora()),
                    "motivo_cierre": (f"la entrada no se llenó en "
                                      f"{HORAS_VALIDEZ_ENTRADA:.0f} h"),
                    "r_multiple": None}
    return None


def _cancelar_orden(trade: Dict) -> bool:
    """Cancela en el exchange una orden que venció sin llenarse. True si Bybit confirmó la cancelación."""
    from signals.exchange import bybit_auth
    resp = bybit_auth.post("/v5/order/cancel", {
        "category": "linear", "symbol": trade["symbol"],
        "orderLinkId": trade.get("order_link_id"),
    })
    if resp.get("ok"):
        logger.info(f"orden vencida cancelada · {trade['symbol']}")
        return True
    # Que no se pueda cancelar casi siempre significa que ya no existe.
    logger.info(f"no se canceló {trade['symbol']}: {resp.get('motivo')}")
    return False


def cancelar_entradas_pendientes(motivo: str, origen: str = "el kill switch") -> List[Dict]:
    """
    Cancela las órdenes de ENTRADA que todavía no se llenaron (modo LIVE). No toca posiciones abiertas: su stop y su
    objetivo siguen en el exchange.

    Existe por lo que pasó el 13/11/2026: el kill switch frenó al bot 15 minutos después de colocar una orden límite
    de ETH, y como el ciclo cortaba en el freno, el vencimiento de 4 h (que hace el seguimiento) nunca corrió: la orden
    siguió viva en Bybit casi 47 horas. Un bot frenado no puede dejar riesgo nuevo esperando llenarse.

    Se marca "cancelado" SÓLO si el exchange confirmó la cancelación Y no quedó una posición abierta en ese símbolo.
    Si no la confirma (por ejemplo porque justo se llenó) no se inventa nada: el seguimiento del próximo ciclo pregunta
    al exchange qué pasó con ese trade. Y si la orden se había llenado a medias, cancelar el resto deja una posición
    real: marcarla "cancelado" la sacaría de la exposición y de las pérdidas medidas, así que se deja como está y el
    seguimiento la pasa a "abierto" (misma cautela que `cancelar_entradas_vencidas`).
    """
    from signals.exchange import bybit_auth

    d = _leer()
    canceladas: List[Dict] = []
    for t in d.get("trades") or []:
        if t.get("modo") != "LIVE" or t.get("estado") not in ("pendiente", "colocada"):
            continue
        try:
            ok = _cancelar_orden(t)
        except Exception as e:  # noqa: BLE001
            logger.error(f"no se pudo cancelar la entrada de {t.get('symbol')}: {e!r}")
            continue
        if not ok:
            logger.warning(f"{origen}: no se confirmó la cancelación de {t.get('symbol')} {t.get('side')}; "
                           f"se reintenta en el próximo ciclo")
            continue
        try:
            pos = bybit_auth.posiciones(t["symbol"])
            hay_posicion = (not pos.get("ok")) or any(
                float(p.get("size") or 0) > 0 for p in (pos.get("result") or {}).get("list") or [])
        except Exception as e:  # noqa: BLE001
            logger.error(f"{origen}: no se pudo consultar la posición de {t.get('symbol')}: {e!r}")
            hay_posicion = True
        if hay_posicion:
            logger.warning(f"{origen}: {t.get('symbol')} cancelada en el exchange pero hay una posición abierta (o no se "
                           f"pudo consultar): no se marca cancelada, la resuelve el seguimiento")
            continue
        t.update({"estado": "cancelado", "cerrado_at": _ts(_ahora()),
                  "motivo_cierre": f"cancelada por {origen}: {motivo}", "r_multiple": None})
        canceladas.append({"symbol": t.get("symbol"), "setup": t.get("setup"), "side": t.get("side"),
                           "de": "colocada", "a": "cancelado", "motivo": t["motivo_cierre"], "r_multiple": None})
        logger.warning(f"{origen} · entrada pendiente cancelada: {t.get('symbol')} {t.get('side')}")
    if canceladas:
        _guardar(d)
    return canceladas


def cancelar_entradas_vencidas() -> List[Dict]:
    """
    Cancela las entradas límite (modo LIVE) que llevan más de `HORAS_VALIDEZ_ENTRADA` horas sin llenarse.

    Es el vencimiento de siempre (`_resolver_live`) pero PARA CORRER SOLO, fuera del ciclo del bot. El 13/11/2026
    el ciclo cortó (freno) y una orden límite de ETH siguió viva casi 47 horas en Bybit: si el ciclo falla, se
    cuelga o no corre, el vencimiento no puede depender de él. Esto no mira el freno ni las pausas, ni genera
    señales ni coloca nada: sólo cancela lo que ya venció.

    Dos cautelas, porque corre sin el resto del ciclo mirando:
      * si hay una posición abierta en ese símbolo la orden pudo llenarse (total o parcialmente): se deja al
        seguimiento del ciclo, que sabe repartir la posición. Cancelar y marcar "cancelado" una orden llenada a
        medias escondería una posición abierta.
      * se marca "cancelado" SÓLO si Bybit confirmó la cancelación (como `cancelar_entradas_pendientes`).
    """
    from signals.exchange import bybit_auth

    d = _leer()
    canceladas: List[Dict] = []
    for t in d.get("trades") or []:
        if t.get("modo") != "LIVE" or t.get("estado") not in ("pendiente", "colocada"):
            continue
        colocado = _parsear(t.get("abierto_at"))
        if not colocado:
            continue
        horas = (_ahora() - colocado).total_seconds() / 3600
        if horas <= HORAS_VALIDEZ_ENTRADA:
            continue
        try:
            pos = bybit_auth.posiciones(t["symbol"])
            if not pos.get("ok"):
                logger.warning(f"vencidas: no se pudo consultar la posición de {t.get('symbol')}; se reintenta")
                continue
            if any(float(p.get("size") or 0) > 0 for p in (pos.get("result") or {}).get("list") or []):
                continue
            if not _cancelar_orden(t):
                continue
        except Exception as e:  # noqa: BLE001
            logger.error(f"vencidas: {t.get('symbol')}: {e!r}")
            continue
        t.update({"estado": "cancelado", "cerrado_at": _ts(_ahora()), "r_multiple": None,
                  "motivo_cierre": (f"la entrada no se llenó en {HORAS_VALIDEZ_ENTRADA:.0f} h "
                                    f"(cancelada por la tarea de vencimiento, tenía {horas:.1f} h)")})
        canceladas.append({"symbol": t.get("symbol"), "setup": t.get("setup"), "side": t.get("side"),
                           "horas": round(horas, 1), "motivo": t["motivo_cierre"]})
        logger.warning(f"vencidas · entrada cancelada: {t.get('symbol')} {t.get('side')} ({horas:.1f} h)")
    if canceladas:
        _guardar(d)
    return canceladas


def actualizar() -> Dict:
    """
    Revisa todos los trades abiertos y cierra los que correspondan.

    Se corre al principio de cada ciclo, antes de generar señales: los lugares
    que se liberan tienen que estar libres para la corrida de este ciclo, no
    del siguiente.
    """
    d = _leer()
    trades = d.get("trades") or []
    cambios = []
    sin_resolver: List[Dict] = []     # LIVE cuyo estado real no se pudo averiguar este ciclo: el ciclo pausa mientras haya alguno

    # Los LIVE vivos, agrupados por símbolo y lado: el exchange los fusiona
    # en una sola posición, así que para resolver uno hay que saber con
    # quién la comparte. Ver `_reparto_del_cierre`.
    vivos = ("pendiente", "colocada", "abierto", "abierto_paper")
    por_posicion: Dict[Tuple[str, str], List[Dict]] = defaultdict(list)
    for t in trades:
        if t.get("modo") == "LIVE" and t.get("estado") in vivos:
            por_posicion[(t.get("symbol"), t.get("side"))].append(t)

    for t in trades:
        if t.get("estado") not in vivos:
            continue

        # QUÉ RESUELVE CADA TRADE LO DICE EL MODO, QUE NO CAMBIA NUNCA.
        #
        # Antes lo decidía el estado, y el estado sí cambia: `_resolver_paper`
        # pasa un trade de "abierto_paper" a "abierto" en cuanto la entrada
        # simulada se llena. Desde ese momento un VIRTUAL dejaba de parecer
        # paper y caía en `_resolver_live`, que le pregunta al exchange por
        # una orden que nunca se colocó. No cierra, no falla y no loguea
        # nada: el trade se queda abierto para siempre ocupando un lugar del
        # tope de exposición.
        #
        # Pasó. Dos VIRTUAL del 16/10 dejaron al bot seis días sin tomar una
        # sola operación, con 382 señales rechazadas sólo por el tope.
        modo = t.get("modo")
        try:
            if modo == "LIVE":
                comparten = por_posicion.get((t.get("symbol"), t.get("side"))) or []
                r = _resolver_live(t, [o for o in comparten if o is not t])
            elif modo in MODOS_SIMULADOS:
                r = _resolver_paper(t)
            else:
                # Un modo desconocido no se resuelve por el camino que
                # sobre: reconstruir con velas algo que existe de verdad en
                # el exchange inventaría un resultado. Se avisa en cada
                # ciclo, que es lo que hace que alguien lo vea.
                logger.error(f"{t.get('symbol')}: modo {modo!r} desconocido, "
                             f"no se puede resolver — queda abierto")
                continue
        except Exception as e:  # noqa: BLE001
            logger.error(f"seguimiento de {t.get('symbol')}: {e!r}")
            if modo == "LIVE":
                sin_resolver.append({"symbol": t.get("symbol"), "side": t.get("side"), "estado": t.get("estado"),
                                     "motivo": str(e)[:200]})
            continue

        if not r:
            continue

        antes = t.get("estado")
        t.update(r)
        if r.get("estado") != antes:
            cambios.append({
                "symbol": t.get("symbol"), "setup": t.get("setup"),
                "side": t.get("side"), "de": antes, "a": r.get("estado"),
                "r_multiple": r.get("r_multiple"), "pnl_usd": r.get("pnl_usd"),
                "entry": t.get("entry"), "salida": r.get("salida"),
                "motivo": r.get("motivo_cierre"),
            })
            logger.info(f"seguimiento · {t.get('symbol')} {antes} → "
                        f"{r.get('estado')} "
                        f"({r.get('motivo_cierre') or ''} "
                        f"{r.get('r_multiple') if r.get('r_multiple') is not None else ''})")

    if cambios:
        _guardar(d)

    return {"revisado": len(trades), "cambios": cambios, "sin_resolver": sin_resolver}


def trabados() -> List[Dict]:
    """
    Los trades que siguen abiertos más allá de lo que las reglas permiten.

    Existe por lo que pasó el 16/10. Dos VIRTUAL que ningún camino podía
    cerrar ocuparon el tope de exposición durante seis días: 382 señales
    rechazadas sólo por eso, ni un error en el log, ni una alerta. El bot no
    se cayó —dejó de operar, y todos los ciclos se veían normales.

    SE DETECTA POR TIEMPO, NO POR CAUSA, a propósito. Las causas son muchas y
    cada una se arregla distinto (un despacho equivocado, un registro sin
    entrada, un symbol que Binance ya no lista, una llamada que falla
    siempre). El síntoma es el mismo en todas: un trade que lleva más
    abierto que el máximo y nadie lo cierra. Un chequeo por síntoma también
    agarra las causas que todavía no pasaron.

    NO cierra nada. Avisa. Cerrar por tiempo ya lo hace `_resolver_paper` con
    el precio de la vela; si llegó acá es porque no se sabe qué pasó con este
    trade, y escribirle un resultado inventado al scorecard es peor que
    dejarlo abierto y que una persona lo mire.

    El aviso se marca en el propio registro para no repetirlo cada quince
    minutos.
    """
    d = _leer()
    ahora = _ahora()
    out, nuevos = [], False

    for t in d.get("trades") or []:
        if t.get("estado") not in ("pendiente", "colocada", "abierto",
                                   "abierto_paper"):
            continue
        desde = _parsear(t.get("llenado_at")) or _parsear(t.get("abierto_at"))
        if not desde:
            continue
        horas = (ahora - desde).total_seconds() / 3600
        if horas < HORAS_TRABADO:
            continue

        out.append({
            "symbol": t.get("symbol"), "setup": t.get("setup"),
            "side": t.get("side"), "modo": t.get("modo"),
            "estado": t.get("estado"), "horas": round(horas, 1),
            "order_link_id": t.get("order_link_id"),
            # Para no mandar el mismo aviso en cada ciclo, pero sí volver a
            # contarlo en la salida: el ciclo lo necesita para el informe,
            # el usuario sólo la primera vez.
            "ya_avisado": bool(t.get("aviso_trabado_at")),
        })
        if not t.get("aviso_trabado_at"):
            t["aviso_trabado_at"] = _ts(ahora)
            nuevos = True

    if nuevos:
        _guardar(d)
    return out


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    print(json.dumps({"actualizar": actualizar(), "trabados": trabados()},
                     ensure_ascii=False, indent=2))

