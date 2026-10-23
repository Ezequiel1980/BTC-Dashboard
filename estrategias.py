#!/usr/bin/env python3
"""
Un catálogo de estrategias para medir, no para operar.

CÓMO LEER ESTE ARCHIVO
----------------------
Cada función devuelve una señal o None, usando SÓLO las velas anteriores al
momento que se le pasa. Ninguna mira el futuro, y eso es lo único que hace
que el backtest signifique algo. El que agregue una estrategia acá tiene que
poder responder "¿esta línea usa información que en ese momento no existía?"
para cada línea que escriba.

Las señales son dicts planos y no `Signal`: el contrato de `modelo.Signal`
está hecho para EJECUTAR (lleva model_version, contexto, confluencias,
rechazos) y acá sólo hace falta lo que define una operación. Mantenerlas
separadas evita que una idea a medio probar entre al motor por accidente.

POR QUÉ SON IDEAS DISTINTAS Y NO VARIANTES DE UNA
--------------------------------------------------
Probar veinte combinaciones de parámetros de la misma idea y quedarse con la
mejor es la forma más rápida de encontrar ruido. Estas cinco apuestan a cosas
distintas —reversión, continuación, compresión, barrido, apertura— así que si
una funciona y otra no, la diferencia dice algo. Si fueran la misma idea con
distinto número, no diría nada.

Y está `aleatoria`, que no es una estrategia: es la tasa base. Si una idea no
le gana a entrar al azar con la misma gestión, no hay idea.
"""

from __future__ import annotations

import os
import random
from typing import Dict, List, Optional, Sequence

from signals import estructura as est

# Objetivo y stop se expresan en múltiplos de ATR para que una misma idea
# funcione igual en BTC a 80.000 y en ETH a 2.500.
STOP_ATR = float(os.environ.get("EST_STOP_ATR", "1.0"))
OBJETIVO_ATR = float(os.environ.get("EST_OBJETIVO_ATR", "2.0"))


def _señal(side: str, entry: float, stop: float, objetivo: float,
           tipo: str = "stop", **extra) -> Optional[Dict]:
    """Arma la señal y descarta las imposibles antes de que lleguen al motor."""
    if not entry or not stop or not objetivo:
        return None
    if side == "long" and not (stop < entry < objetivo):
        return None
    if side == "short" and not (objetivo < entry < stop):
        return None
    return {"side": side, "entry": entry, "stop": stop,
            "objetivo": objetivo, "tipo": tipo, **extra}


# ── 1. Reversión en el extremo de un rango ────────────────────────────────

def reversion_rango(velas: Sequence[Dict], ventana: int = 50) -> Optional[Dict]:
    """
    El precio llega al extremo de un rango y lo rechaza.

    Apuesta a que, sin tendencia, los extremos no se sostienen. Pide que la
    última vela cerrada haya ido al 15% extremo del rango y haya cerrado de
    vuelta hacia adentro — un cierre EN el extremo es lo contrario de un
    rechazo, es una ruptura.

    El objetivo es el medio del rango, no un múltiplo de ATR: si la tesis es
    "vuelve al centro", el objetivo tiene que ser el centro.
    """
    if len(velas) < ventana + 2:
        return None
    tramo = velas[-ventana - 1:-1]
    vela = velas[-1]
    atr = est.atr(velas)
    if not atr:
        return None

    alto = max(v["high"] for v in tramo)
    bajo = min(v["low"] for v in tramo)
    ancho = alto - bajo
    if ancho <= atr * 2:          # rango demasiado angosto: es ruido
        return None
    medio = (alto + bajo) / 2

    pos = (vela["close"] - bajo) / ancho
    if vela["low"] <= bajo + ancho * 0.15 and pos > 0.15 and vela["close"] > vela["open"]:
        return _señal("long", vela["high"], vela["low"] - atr * 0.2, medio)
    if vela["high"] >= alto - ancho * 0.15 and pos < 0.85 and vela["close"] < vela["open"]:
        return _señal("short", vela["low"], vela["high"] + atr * 0.2, medio)
    return None


# ── 2. Ruptura después de compresión ──────────────────────────────────────

def ruptura_compresion(velas: Sequence[Dict], ventana: int = 50) -> Optional[Dict]:
    """
    La volatilidad se achica y después se expande.

    Pide dos cosas: que el rango de las últimas 10 velas esté en el decil
    más bajo de la ventana (compresión real, no una pausa cualquiera) y que
    la última vela rompa ese rango con cuerpo de desplazamiento.

    Lo que la distingue de "comprar máximos" es la compresión previa: sin
    ella, cualquier vela grande en cualquier momento sería señal.
    """
    if len(velas) < ventana + 12:
        return None
    atr = est.atr(velas)
    if not atr:
        return None

    vela = velas[-1]
    caja = velas[-11:-1]
    techo = max(v["high"] for v in caja)
    piso = min(v["low"] for v in caja)
    rango_caja = techo - piso
    if rango_caja <= 0:
        return None

    # ¿Está comprimido respecto de lo habitual?
    rangos = []
    for i in range(ventana):
        t = velas[-11 - i - 10:-11 - i] if i else caja
        if len(t) < 10:
            break
        rangos.append(max(v["high"] for v in t) - min(v["low"] for v in t))
    if len(rangos) < 10:
        return None
    rangos.sort()
    umbral = rangos[max(0, int(len(rangos) * 0.25))]
    if rango_caja > umbral:
        return None

    cuerpo = abs(vela["close"] - vela["open"])
    if cuerpo < atr * 1.0:
        return None

    if vela["close"] > techo:
        return _señal("long", vela["close"], piso, vela["close"] + rango_caja * 2,
                      tipo="market")
    if vela["close"] < piso:
        return _señal("short", vela["close"], techo, vela["close"] - rango_caja * 2,
                      tipo="market")
    return None


# ── 3. Barrido de un pool y vuelta ────────────────────────────────────────

def barrido_pool(velas: Sequence[Dict], ventana: int = 80) -> Optional[Dict]:
    """
    La misma idea del Setup B, pero sobre pools de estructura.

    Reusa `estructura.pools` y `estructura.barrido` en vez de reimplementar
    la definición: si alguna vez cambia lo que cuenta como barrido, tiene
    que cambiar para todos a la vez.

    El objetivo es el pool contrario, que es a dónde va el precio cuando se
    da vuelta: ir a buscar la liquidez del otro lado.
    """
    if len(velas) < ventana + 5:
        return None
    tramo = list(velas[-ventana:])
    atr = est.atr(tramo)
    if not atr:
        return None

    ps = est.pools(tramo, atr_valor=atr)
    if not ps:
        return None
    vela = tramo[-1]

    for p in ps[:6]:              # los de mayor score
        if p.get("tomado") or not est.barrido(vela, p):
            continue
        if p["lado"] == "abajo":
            contrarios = [q for q in ps if q["lado"] == "arriba"
                          and not q.get("tomado") and q["precio"] > vela["high"]]
            if not contrarios:
                continue
            objetivo = min(contrarios, key=lambda q: q["precio"])["precio"]
            return _señal("long", vela["high"], vela["low"] - atr * 0.2, objetivo,
                          pool=p["precio"], origen=p["origen"])
        else:
            contrarios = [q for q in ps if q["lado"] == "abajo"
                          and not q.get("tomado") and q["precio"] < vela["low"]]
            if not contrarios:
                continue
            objetivo = max(contrarios, key=lambda q: q["precio"])["precio"]
            return _señal("short", vela["low"], vela["high"] + atr * 0.2, objetivo,
                          pool=p["precio"], origen=p["origen"])
    return None


# ── 4. Continuación tras desplazamiento ───────────────────────────────────

def continuacion_impulso(velas: Sequence[Dict], ventana: int = 50) -> Optional[Dict]:
    """
    Después de un movimiento fuerte, entrar en el retroceso.

    Pide una vela de desplazamiento reciente (no la última: hace falta que
    el retroceso haya empezado) y entra con LÍMITE en el 50% de su cuerpo.
    El stop va del otro lado de la vela de impulso; el objetivo, una
    proyección del mismo tamaño.

    Es la apuesta opuesta a `reversion_rango`, a propósito: si las dos dan
    positivo sobre la misma muestra, lo más probable es que lo que esté
    midiendo sea la tendencia del período y no las ideas.
    """
    if len(velas) < ventana:
        return None
    atr = est.atr(velas)
    if not atr:
        return None

    # La vela de impulso: entre 2 y 5 velas atrás.
    for atras in range(2, 6):
        imp = velas[-atras]
        cuerpo = abs(imp["close"] - imp["open"])
        if cuerpo < atr * 1.5:
            continue

        alcista = imp["close"] > imp["open"]
        mitad = (imp["open"] + imp["close"]) / 2
        posteriores = velas[-atras + 1:]

        if alcista:
            # El retroceso tiene que haber empezado pero no haberse comido
            # el impulso entero.
            if min(v["low"] for v in posteriores) <= imp["open"]:
                return None
            if velas[-1]["close"] > imp["close"]:
                continue
            return _señal("long", mitad, imp["low"] - atr * 0.2,
                          imp["close"] + cuerpo, tipo="limit")
        else:
            if max(v["high"] for v in posteriores) >= imp["open"]:
                return None
            if velas[-1]["close"] < imp["close"]:
                continue
            return _señal("short", mitad, imp["high"] + atr * 0.2,
                          imp["close"] - cuerpo, tipo="limit")
    return None


# ── 5. Ruptura del rango de apertura ──────────────────────────────────────

def apertura_rango(velas: Sequence[Dict], ventana: int = 50,
                   velas_rango: int = 3) -> Optional[Dict]:
    """
    El rango de los primeros minutos de la apertura de NY, y su ruptura.

    Clásico ORB: se define la caja con las primeras `velas_rango` velas
    desde la apertura y se opera la ruptura. Quien llama decide cuándo
    empieza la ventana, así que esta función sólo necesita que la vela
    `velas_rango` atrás sea la de la apertura.
    """
    if len(velas) < max(ventana, velas_rango + 2):
        return None
    atr = est.atr(velas)
    if not atr:
        return None

    caja = velas[-velas_rango - 1:-1]
    if len(caja) < velas_rango:
        return None
    techo = max(v["high"] for v in caja)
    piso = min(v["low"] for v in caja)
    if techo - piso <= 0:
        return None

    vela = velas[-1]
    alto_caja = techo - piso
    if vela["close"] > techo:
        return _señal("long", techo, piso, techo + alto_caja * 2, tipo="stop")
    if vela["close"] < piso:
        return _señal("short", piso, techo, piso - alto_caja * 2, tipo="stop")
    return None


# ── 6. Spike de volumen ───────────────────────────────────────────────────
#
# Un volumen muy por encima de lo normal dice que pasó algo, pero NO dice
# qué. Hay dos tesis opuestas y las dos son defendibles:
#
#   agotamiento  el spike es el final: entró todo el que faltaba entrar y
#                después no queda nadie. Se opera EN CONTRA de la vela.
#   iniciacion   el spike es el principio: alguien grande empezó a mover y
#                va a seguir. Se opera A FAVOR.
#
# Se miden las dos sobre la misma muestra, a propósito. Si una da positivo
# y la otra negativo, la diferencia es informacion; si las dos dan parecido,
# el volumen no estaba diciendo nada y lo que se midió fue otra cosa.

def _spike(velas: Sequence[Dict], ventana: int, umbral: float):
    """La última vela y cuánto se pasa del volumen habitual, o None."""
    if len(velas) < ventana + 2:
        return None
    vela = velas[-1]
    previas = velas[-ventana - 1:-1]
    vols = sorted(v.get("vol", 0.0) for v in previas)
    if not vols:
        return None
    mediana = vols[len(vols) // 2]
    if mediana <= 0 or vela.get("vol", 0.0) < mediana * umbral:
        return None
    atr = est.atr(velas)
    if not atr:
        return None
    return vela, atr, vela["vol"] / mediana


def spike_agotamiento(velas: Sequence[Dict], ventana: int = 50,
                      umbral: float = 4.0) -> Optional[Dict]:
    """
    Volumen enorme con cierre que RECHAZA el extremo: se opera en contra.

    No alcanza con el volumen: se pide además que la vela cierre en el
    tercio opuesto a su propio recorrido. Un spike que cierra en su máximo
    es iniciación, no agotamiento, y mezclarlos haría que la estrategia
    opere las dos tesis a la vez y mida el promedio de las dos.

    Entrada LÍMITE a mitad de la vela: además de entrar mejor, paga comisión
    de maker en vez de taker, que a stops angostos es la diferencia entre
    perder y empatar.
    """
    r = _spike(velas, ventana, umbral)
    if not r:
        return None
    vela, atr, ratio = r
    rango = vela["high"] - vela["low"]
    if rango <= 0:
        return None
    pos = (vela["close"] - vela["low"]) / rango
    medio = (vela["high"] + vela["low"]) / 2

    if pos < 0.33:      # cerró abajo tras caer: agotamiento de vendedores
        return _señal("long", medio, vela["low"] - atr * 0.3,
                      medio + rango * 1.5, tipo="limit", ratio=round(ratio, 1))
    if pos > 0.67:
        return _señal("short", medio, vela["high"] + atr * 0.3,
                      medio - rango * 1.5, tipo="limit", ratio=round(ratio, 1))
    return None


def spike_iniciacion(velas: Sequence[Dict], ventana: int = 50,
                     umbral: float = 4.0) -> Optional[Dict]:
    """
    Volumen enorme con cierre A FAVOR del recorrido: se opera a favor.

    La tesis opuesta a `spike_agotamiento`, sobre el mismo filtro de
    volumen. Entrada límite en el retroceso al 50% de la vela, que es lo
    que la hace colocable y barata: perseguir el cierre pagaría taker y
    entraría en el peor precio del movimiento.
    """
    r = _spike(velas, ventana, umbral)
    if not r:
        return None
    vela, atr, ratio = r
    rango = vela["high"] - vela["low"]
    if rango <= 0:
        return None
    pos = (vela["close"] - vela["low"]) / rango
    medio = (vela["high"] + vela["low"]) / 2

    if pos > 0.67:      # cerró arriba con volumen: alguien está comprando
        return _señal("long", medio, vela["low"] - atr * 0.3,
                      vela["high"] + rango * 1.5, tipo="limit",
                      ratio=round(ratio, 1))
    if pos < 0.33:
        return _señal("short", medio, vela["high"] + atr * 0.3,
                      vela["low"] - rango * 1.5, tipo="limit",
                      ratio=round(ratio, 1))
    return None


# ── 0. La tasa base: entrar al azar ───────────────────────────────────────

def aleatoria(velas: Sequence[Dict], ventana: int = 50,
              prob: float = 0.02, rng: Optional[random.Random] = None) -> Optional[Dict]:
    """
    Entra al azar con la MISMA gestión que las demás. No es una estrategia.

    Es la vara contra la que se comparan: con stop a 1 ATR y objetivo a 2,
    entrar al azar ya tiene una expectativa definida (negativa después de
    comisiones), y cualquier idea que no la supere no está aportando nada
    más que ese esqueleto.

    Sin esto, un +0,1R parece bueno. Con esto se ve si es mejor o peor que
    tirar una moneda.
    """
    rng = rng or random
    if len(velas) < ventana or rng.random() > prob:
        return None
    atr = est.atr(velas)
    if not atr:
        return None
    precio = velas[-1]["close"]
    if rng.random() < 0.5:
        return _señal("long", precio, precio - atr * STOP_ATR,
                      precio + atr * OBJETIVO_ATR, tipo="market")
    return _señal("short", precio, precio + atr * STOP_ATR,
                  precio - atr * OBJETIVO_ATR, tipo="market")


CATALOGO = {
    "reversion_rango": reversion_rango,
    "ruptura_compresion": ruptura_compresion,
    "barrido_pool": barrido_pool,
    "continuacion_impulso": continuacion_impulso,
    "apertura_rango": apertura_rango,
    "spike_agotamiento": spike_agotamiento,
    "spike_iniciacion": spike_iniciacion,
    "aleatoria": aleatoria,
}
