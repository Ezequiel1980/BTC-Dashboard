"""
Los setups: de un nivel de liquidez a una señal ejecutable.

Dos, con lógicas opuestas:

  Setup B — REVERSIÓN. El precio ya barrió un nivel grande y volvió. La tesis
            es que ese barrido era la liquidación forzada y no el comienzo de
            un movimiento. Entrada STOP: se entra cuando el regreso confirma.

  Setup A — CONTINUACIÓN AL IMÁN. Hay un pool grande a distancia operable y
            nada en el medio. La tesis es que el precio tiende a ir a buscar
            esa liquidez. Entrada LÍMITE: se espera un retroceso para entrar
            más barato.

Las dos usan SÓLO niveles medidos (ΔOI real) y confirman el gatillo con velas
de **Bybit**, que es donde se va a operar. Un nivel puede barrerse en Binance
y no en Bybit; operar sobre el barrido del exchange equivocado es operar sobre
algo que no pasó.
"""

from __future__ import annotations

import os

import logging
from typing import Dict, List, Optional

from . import bybit
from .modelo import Signal, calcular_rr

logger = logging.getLogger(__name__)

# Apalancamientos cuyos niveles son operables en scalping: caen a 1-2% del
# precio. x10 queda afuera del gatillo de reversión porque sus niveles están
# demasiado lejos para que el barrido y la entrada ocurran en la misma sesión.
NIVELES_SETUP_B = ("x25", "x50", "x100")

# Percentil de volumen para considerar un nivel "grande". Por debajo, el
# barrido no mueve nada y la reversión es ruido.
PERCENTIL_MINIMO = 80

# Cuánto puede alejarse el precio del nivel barrido y todavía contar como
# "volvió". Más que esto ya no es un regreso: es otro movimiento.
MAX_DISTANCIA_REGRESO = 0.006

# Rango de distancia al imán para el Setup A. Más cerca de MIN no hay recorrido
# que justifique el riesgo; más lejos de MAX el precio tiene tiempo de hacer
# cualquier otra cosa antes de llegar.
SETUP_A_MIN_DIST = 0.012
SETUP_A_MAX_DIST = 0.045

# El objetivo se pone ANTES del nivel, no en el nivel: la liquidez está ahí y
# el precio suele frenar al tocarla. Salir 0,3% antes es cobrar la parte del
# movimiento que sí ocurre.
MARGEN_OBJETIVO = 0.003


def _niveles_vivos(niveles: Dict, lado: str, precio: float,
                   solo_medidos: bool = True) -> List[Dict]:
    """
    Los pools de un lado, ordenados por cercanía al precio EN VIVO.

    POR QUÉ NO SE USA LA DISTANCIA DEL ARCHIVO
    ------------------------------------------
    `distancia_pct` viene calculada contra el precio del momento en que
    `niveles_del_dia.py` escribió el archivo, y ese cron corre cada 30
    minutos mientras el bot decide cada 15. Usarla tal cual significaba
    filtrar por una distancia de hace media hora y después calcular la
    entrada y el stop con el precio de ahora: dos precios distintos en la
    misma señal.

    En un movimiento rápido eso deja pasar pools que ya quedaron fuera del
    rango operable y descarta otros que recién entraron — justo cuando más
    señales habría.

    Y UN POOL DEL LADO EQUIVOCADO NO ES UN POOL DE ESE LADO
    -------------------------------------------------------
    Si el precio ya perforó un nivel que el archivo lista como "abajo", esa
    liquidez se ejecutó o dejó de estar debajo. Se descarta en vez de
    reordenarse, porque el que manda el stop del Setup A es `opuestos[0]`:
    con un pool cruzado, la referencia queda del lado contrario y la entrada
    límite sale por encima del precio en un long. Eso ya estaba pasando —
    cinco rechazos por "compra límite por encima del precio" en dos días.
    """
    if not precio or precio <= 0:
        return []

    out = []
    for p in (niveles.get("pools") or {}).get(lado, []):
        if solo_medidos and p.get("medido") is False:
            continue
        if p.get("nivel") not in NIVELES_SETUP_B and p.get("nivel") != "x10":
            continue
        precio_pool = p.get("precio")
        if not precio_pool:
            continue
        if lado == "arriba" and precio_pool <= precio:
            continue
        if lado == "abajo" and precio_pool >= precio:
            continue
        # Mismo signo que traía el archivo: arriba positivo, abajo negativo.
        out.append({**p, "distancia_pct": round(
            100 * (precio_pool - precio) / precio, 3)})

    out.sort(key=lambda p: abs(p["distancia_pct"]))
    return out


# Cuánto puede estar una liquidación ejecutada del nivel para contar como
# confirmación. 0,15% es medio paso de la banda de proximidad del barrido:
# más lejos y podría ser una liquidación de otro nivel.
DIST_LIQ_CONFIRMA = float(os.environ.get("BOT_DIST_LIQ_CONFIRMA", "0.0015"))


def _liquidaciones_cerca(niveles: Dict, nivel_precio: float,
                         lado: str) -> Dict:
    """
    Liquidaciones ejecutadas cerca del nivel, del lado que corresponde.

    Es información, no una condición. Un pool de longs se barre con
    liquidaciones de longs: si el feed vio alguna cerca del nivel, el barrido
    quedó confirmado por ejecuciones además de por precio.

    Devuelve `confirmada: False` tanto cuando no hubo liquidaciones como
    cuando el feed no entrega nada para ese símbolo. Los dos casos son
    "sin confirmación", pero se distinguen con `feed_con_datos` — si no, un
    símbolo sin feed parecería un símbolo donde nunca se confirma nada.
    """
    recientes = niveles.get("liquidaciones_recientes") or []
    cerca = []
    for ev in recientes:
        if ev.get("side") != lado:
            continue
        try:
            p = float(ev.get("price") or 0)
        except (TypeError, ValueError):
            continue
        if not p:
            continue
        if abs(p - nivel_precio) / nivel_precio <= DIST_LIQ_CONFIRMA:
            cerca.append(ev)

    notional = sum(float(e.get("notional_usd") or 0) for e in cerca)
    return {
        "confirmada": bool(cerca),
        "n": len(cerca),
        "notional_usd": round(notional, 2),
        "feed_con_datos": bool(recientes),
        "dist_maxima_pct": DIST_LIQ_CONFIRMA * 100,
    }


# ── Setup B · reversión post-barrido ───────────────────────────────────────

def detectar_b(symbol: str, niveles: Dict, basis: Dict, barridos: List[Dict],
               testnet: bool = False) -> List[Signal]:
    """
    Reversión después de barrer un nivel grande.

    Condiciones, todas sobre velas de BYBIT:

      1. Hubo un barrido de un nivel medido x25/x50/x100 del percentil 80+.
      2. La vela de 15m que lo barrió CERRÓ de vuelta del lado original: tocó
         el nivel con la mecha pero no se quedó del otro lado.
      3. El precio sigue cerca del nivel (si ya se fue, la entrada quedó atrás).

    La condición 2 es la que separa un barrido de una ruptura. Sin ella, cada
    nivel roto generaría una señal de reversión justo cuando el precio se está
    yendo en contra.

    EL BARRIDO ES UN HECHO DEL PRECIO, NO DEL FEED
    ---------------------------------------------
    Ninguna de las tres condiciones mira liquidaciones ejecutadas. Se definen
    con la mecha y el cierre de la vela de Bybit, que es donde se opera. Un
    símbolo del que el feed no entrega liquidaciones es igual de operable.

    Las liquidaciones observadas se registran como `liq_confirmada`: es una
    confluencia, no un requisito. Sirve para poder preguntar después si los
    barridos confirmados por ejecuciones reales funcionaron mejor que los que
    sólo se vieron en el precio — y para eso hay que registrar los dos casos,
    no filtrar por uno.
    """
    señales: List[Signal] = []
    if not barridos:
        return señales

    velas = bybit.velas(symbol, "15", 6, testnet)
    if len(velas) < 2:
        logger.info(f"{symbol}: sin velas de Bybit para confirmar el gatillo")
        return señales

    # La última CERRADA: la actual todavía se puede dar vuelta.
    vela = velas[-2]
    precio_actual = velas[-1]["close"]

    for b in barridos:
        nivel_precio = b.get("precio") or b.get("liq_price")
        lado = b.get("lado") or b.get("side")
        if not nivel_precio or lado not in ("long", "short"):
            continue
        if b.get("medido") is False:
            continue
        if (b.get("percentil") or 100) < PERCENTIL_MINIMO:
            continue

        # Un pool de LONGS se barre cayendo; la reversión esperada es al alza.
        direccion = "long" if lado == "long" else "short"

        if direccion == "long":
            toco = vela["low"] <= nivel_precio
            volvio = vela["close"] > nivel_precio
        else:
            toco = vela["high"] >= nivel_precio
            volvio = vela["close"] < nivel_precio

        if not (toco and volvio):
            continue

        lejos = abs(precio_actual - nivel_precio) / nivel_precio
        if lejos > MAX_DISTANCIA_REGRESO:
            continue

        # ¿Hubo liquidaciones ejecutadas cerca de este nivel? Confluencia,
        # no requisito: se anota y se sigue en los dos casos.
        liq = _liquidaciones_cerca(niveles, nivel_precio, lado)

        # Entrada STOP del lado del regreso: se entra cuando el movimiento
        # confirma, no antes. El stop va del otro lado del extremo de la vela
        # que barrió — si el precio vuelve a pasar por ahí, la tesis murió.
        if direccion == "long":
            entrada = bybit.convertir(vela["high"], basis, symbol, testnet)
            stop = bybit.convertir(vela["low"] * 0.999, basis, symbol, testnet)
        else:
            entrada = bybit.convertir(vela["low"], basis, symbol, testnet)
            stop = bybit.convertir(vela["high"] * 1.001, basis, symbol, testnet)

        if not entrada or not stop:
            continue

        objetivos = _objetivos_opuestos(niveles, direccion, entrada, basis, symbol, testnet)
        if not objetivos:
            continue

        rr = calcular_rr(entrada, stop, objetivos[0])
        señales.append(Signal(
            symbol=symbol, setup="B", side=direccion,
            entry=entrada, entry_type="stop", stop=stop,
            targets=objetivos, rr=rr or 0.0,
            context={
                "nivel_barrido": nivel_precio,
                "liq_confirmada": liq["confirmada"],
                "liq_detalle": liq,
                "nivel_apalancamiento": b.get("nivel"),
                "nivel_medido": b.get("medido", True),
                "percentil": b.get("percentil"),
                "vela_bybit": {k: vela[k] for k in ("open", "high", "low", "close")},
                "precio_actual": precio_actual,
                "basis": basis["basis"],
                "basis_pct": basis["basis_pct"],
                "precio_binance": basis["precio_binance"],
                "precio_bybit": basis["precio_bybit"],
                "distancia_al_nivel_pct": round(lejos * 100, 3),
            },
        ))

    return señales


# ── Setup A · deriva al imán ───────────────────────────────────────────────

def detectar_a(symbol: str, niveles: Dict, basis: Dict,
               testnet: bool = False) -> List[Signal]:
    """
    El precio tiende a buscar la liquidez grande más cercana.

    Condiciones:

      1. Hay un pool medido a distancia operable (entre 1,2% y 4,5%).
      2. Ese lado pesa claramente más que el otro: si hay tanta liquidez
         arriba como abajo, no hay imán, hay equilibrio.
      3. La entrada es un retroceso, no el precio actual: se compra más abajo
         o se vende más arriba, con orden límite.

    La condición 2 es la que este setup tenía mal calibrada con el reparto
    `position_ratio`: con 65% de sesgo largo, el lado de los longs SIEMPRE
    pesaba más y la señal salía short el 100% de las veces. Con reparto
    neutral, el desbalance vuelve a significar algo.
    """
    precio = basis["precio_binance"]
    arriba = _niveles_vivos(niveles, "arriba", precio)
    abajo = _niveles_vivos(niveles, "abajo", precio)
    if not arriba and not abajo:
        return []

    vol_arriba = sum(p.get("volumen_btc", 0) for p in arriba)
    vol_abajo = sum(p.get("volumen_btc", 0) for p in abajo)
    total = vol_arriba + vol_abajo
    if total <= 0:
        return []

    desbalance = (vol_arriba - vol_abajo) / total
    if abs(desbalance) < 0.35:
        return []

    direccion = "long" if desbalance > 0 else "short"
    candidatos = arriba if direccion == "long" else abajo

    # De los pools en la banda operable se apunta al MÁS GRANDE, no al más
    # cercano.
    #
    # `candidatos` viene ordenado por cercanía, y antes se tomaba el primero
    # que cayera en la banda. Medido el 2026-10-29 sobre 28 días de BTC y ETH
    # (`carrera_test.py`): a igual distancia y misma dirección, apuntar a los
    # pools de notional por encima de la mediana en vez de a los de abajo vale
    # entre +0,07R y +0,45R — positivo en las 16 celdas medidas, típicamente
    # +0,2 a +0,4R.
    #
    # Es el único aporte del mapa que sobrevive al régimen. La dirección NO
    # sale de acá: eso lo decide el sesgo, y por eso la diferencia se midió
    # restando grandes menos chicos DENTRO de cada dirección, donde las dos
    # mitades vivieron el mismo mercado.
    en_banda = [p for p in candidatos
                if SETUP_A_MIN_DIST <= abs(p.get("distancia_pct", 0)) / 100
                <= SETUP_A_MAX_DIST]
    if not en_banda:
        return []
    objetivo = max(en_banda, key=lambda p: p.get("volumen_btc", 0) or 0)

    # Entrada LÍMITE: a mitad de camino entre el precio y el nivel opuesto más
    # cercano. Se espera el retroceso en vez de perseguir.
    opuestos = abajo if direccion == "long" else arriba
    if opuestos:
        referencia = opuestos[0]["precio"]
        entrada_binance = (precio + referencia) / 2
        stop_binance = referencia * (0.998 if direccion == "long" else 1.002)
    else:
        # Sin nivel opuesto cercano no hay dónde apoyar el stop.
        return []

    entrada = bybit.convertir(entrada_binance, basis, symbol, testnet)
    stop = bybit.convertir(stop_binance, basis, symbol, testnet)
    margen = objetivo["precio"] * MARGEN_OBJETIVO
    objetivo_precio = objetivo["precio"] - margen if direccion == "long" else objetivo["precio"] + margen
    t1 = bybit.convertir(objetivo_precio, basis, symbol, testnet)

    if not (entrada and stop and t1):
        return []

    rr = calcular_rr(entrada, stop, t1)

    return [Signal(
        symbol=symbol, setup="A", side=direccion,
        entry=entrada, entry_type="limit", stop=stop,
        targets=[t1], rr=rr or 0.0,
        context={
            "desbalance": round(desbalance, 4),
            "volumen_arriba": round(vol_arriba, 2),
            "volumen_abajo": round(vol_abajo, 2),
            "nivel_objetivo": objetivo["precio"],
            "nivel_apalancamiento": objetivo.get("nivel"),
            "nivel_medido": objetivo.get("medido", True),
            "precio_actual": bybit.convertir(precio, basis, symbol, testnet),
            "basis": basis["basis"],
            "basis_pct": basis["basis_pct"],
            "precio_binance": basis["precio_binance"],
            "precio_bybit": basis["precio_bybit"],
        },
    )]


def _objetivos_opuestos(niveles: Dict, direccion: str, entrada: float,
                        basis: Dict, symbol: str, testnet: bool) -> List[float]:
    """
    Objetivos en el siguiente pool del lado hacia el que se va.

    Se devuelven hasta dos: T1 para cerrar parcial y T2 para el resto. Si sólo
    hay uno, se devuelve uno — inventar un T2 proyectando una distancia sería
    poner un objetivo donde no hay nada que lo sostenga.
    """
    lado = "arriba" if direccion == "long" else "abajo"
    candidatos = _niveles_vivos(niveles, lado, basis["precio_binance"])

    out = []
    for p in candidatos[:2]:
        margen = p["precio"] * MARGEN_OBJETIVO
        bruto = p["precio"] - margen if direccion == "long" else p["precio"] + margen
        convertido = bybit.convertir(bruto, basis, symbol, testnet)
        if not convertido:
            continue
        # Un objetivo del lado equivocado de la entrada no es un objetivo.
        if direccion == "long" and convertido <= entrada:
            continue
        if direccion == "short" and convertido >= entrada:
            continue
        out.append(convertido)

    return out
