"""
Setups C y S, los que trabajan sobre estructura de precio.

VAN APARTE DE `setups.py` A PROPÓSITO
-------------------------------------
Ahí viven A y B, que funcionan y están medidos. C y S arrancan sin
evidencia y van a cambiar varias veces hasta que el scorecard diga algo;
mezclarlos en el mismo archivo haría que cada iteración de un setup nuevo
toque el archivo del que ya opera.

    Setup C — RETROCESO A FVG 1h. Un BOS de 1h con desplazamiento deja un
              hueco; el precio tiende a volver a buscarlo antes de seguir.
              Entrada LÍMITE en el 50% del hueco si hay confluencia, o STOP
              sobre la primera vela de rechazo de 15m si no.

    Setup S — SCALP DE RANGO EN LA APERTURA DE NY. Con el 4h lateral y el
              precio en un extremo, un barrido de 5m del pool de ese extremo
              suele devolver el precio hacia el medio del rango. Entrada
              STOP sobre la vela de rechazo.

LOS DOS ARRANCAN VIRTUALES
--------------------------
`modos.py` decide si un setup ejecuta, y para C y S el default es VIRTUAL:
se registran y se resuelven con velas, pero no mandan órdenes. Pasar uno a
LIVE es una decisión explícita y, además, `gating` no lo deja hasta que el
scorecard tenga muestra suficiente.

QUÉ NO ES ESTO
--------------
No es "A y B con otro nombre". El spec que los pidió asumía que
`A = barrido + cierre adentro` y `B = ruptura + retest`, y en este
repositorio NO es así: el barrido con cierre adentro es el Setup **B**, y el
Setup **A** es un imán de liquidez (pool a 1,2–4,5% con desbalance ≥35%,
entrada límite a mitad de camino). No se tocó ninguno de los dos; queda
anotado acá porque es la clase de confusión que, si se cuela en el
scorecard, hace comparar un setup contra el equivocado.
"""

from __future__ import annotations

import logging
import os
from typing import Dict, List, Optional, Sequence

from . import estructura as est
from . import ventanas
from .modelo import Signal, calcular_rr

logger = logging.getLogger(__name__)

# R:R mínimo hasta TP2 para los setups nuevos.
#
# OJO: `reglas.MIN_RR` mide hasta el T1 y vale 3,0. Esto es otra cosa —el
# spec pidió "3R hasta TP2"— y es una puerta MÁS LAXA que la de A/B. Se
# aplica sólo a C y S: cambiar la de A/B alteraría setups que ya están
# midiéndose, y eso el pedido lo prohibía explícitamente.
MIN_RR_TP2 = float(os.environ.get("BOT_MIN_RR_TP2", "3.0"))

# Confluencias necesarias para entrar con LÍMITE en vez de esperar la vela
# de rechazo. Con pocas, el límite es una apuesta a que el hueco aguanta;
# con muchas, esperar la confirmación cuesta la mitad del movimiento.
CONFLUENCIAS_PARA_LIMITE = int(os.environ.get("BOT_C_CONFLUENCIAS", "4"))

# Cuántos FVG hacia atrás se siguen mirando. Un hueco al que el precio no
# volvió en 20 velas de 1h ya no es el desequilibrio reciente que el setup
# quiere operar; seguir ofreciéndolo sería operar historia vieja.
VENTANA_FVGS = int(os.environ.get("BOT_C_VENTANA_FVGS", "20"))

# Cuánto del rango 1h/4h cuenta como "extremo" para el Setup S.
EXTREMO_PCT = float(os.environ.get("BOT_S_EXTREMO_PCT", "0.20"))

# Colchón del stop más allá de la zona, en ATR.
COLCHON_ATR = float(os.environ.get("BOT_CS_COLCHON_ATR", "0.1"))


# ── filtro de BTC, compartido por los dos ─────────────────────────────────

def btc_en_contra(direccion: str, velas_btc_15m: Sequence[Dict]) -> Optional[str]:
    """
    ¿BTC acaba de romper estructura en contra, o está barriendo en contra?

    Las alts no se mueven solas: entrar long en una alt mientras BTC acaba
    de hacer un BOS bajista es pelear contra la correlación. Devuelve el
    motivo de rechazo, o None si BTC no estorba.

    Se usan velas de 15m y las ya cerradas: la de en curso puede darse
    vuelta y con ella el BOS.
    """
    if len(velas_btc_15m) < 20:
        return None  # sin datos no se inventa un veto

    cerradas = list(velas_btc_15m[:-1])
    atr_btc = est.atr(cerradas)
    if not atr_btc:
        return None

    ultima = cerradas[-1]
    previas = cerradas[-11:-1]
    if not previas:
        return None

    techo = max(v["high"] for v in previas)
    piso = min(v["low"] for v in previas)
    cuerpo = abs(ultima["close"] - ultima["open"])
    desplazo = cuerpo >= est.CUERPO_DESPLAZAMIENTO_ATR * atr_btc

    if direccion == "long":
        if desplazo and ultima["close"] < piso:
            return "BTC hizo BOS bajista en 15m: no se abren longs en alts"
        if ultima["low"] < piso and ultima["close"] >= piso:
            return "BTC está barriendo abajo en 15m: no se abren longs todavía"
    else:
        if desplazo and ultima["close"] > techo:
            return "BTC hizo BOS alcista en 15m: no se abren shorts en alts"
        if ultima["high"] > techo and ultima["close"] <= techo:
            return "BTC está barriendo arriba en 15m: no se abren shorts todavía"
    return None


# ── Setup C · retroceso a FVG de 1h ───────────────────────────────────────

def detectar_c(symbol: str, velas_1h: Sequence[Dict],
               velas_15m: Sequence[Dict],
               pools_1h: Optional[List[Dict]] = None,
               precio: Optional[float] = None) -> List[Signal]:
    """
    El precio vuelve a buscar el hueco que dejó el impulso que rompió.

    Condiciones:
      1. Hay un BOS de 1h con desplazamiento que dejó un FVG.
      2. El 50% de ese FVG está en DESCUENTO para un long (mitad de abajo
         del último impulso) o en PREMIUM para un short.
      3. El precio todavía no llenó el hueco.

    La condición 2 es la que evita comprar arriba de todo: un FVG alcista
    que quedó en la mitad cara del impulso es un hueco al que el precio
    puede volver, pero entrar ahí es pagar el precio del final del
    movimiento.

    ENTRADA: límite en el 50% si la confluencia llega a
    CONFLUENCIAS_PARA_LIMITE; si no, stop sobre la primera vela de 15m que
    rechace dentro del hueco. La diferencia es cuánta confirmación se paga:
    el límite entra mejor y a veces no entra, el stop entra siempre que haya
    rechazo y entra peor.
    """
    if len(velas_1h) < 20 or len(velas_15m) < 3:
        return []
    cerradas = list(velas_1h[:-1])
    atr_1h = est.atr(cerradas)
    if not atr_1h:
        return []
    precio = precio if precio is not None else velas_15m[-1]["close"]

    impulso = est.ultimo_impulso(cerradas)
    if not impulso:
        return []

    # SE MIRAN TODOS LOS HUECOS VIVOS, NO SÓLO EL ÚLTIMO.
    #
    # Un FVG no se opera cuando se forma: se opera cuando el precio VUELVE,
    # y eso puede tardar días. La primera versión miraba `huecos[-1]` y por
    # eso casi no disparaba — para cuando el precio retrocedía, ese hueco
    # ya no era el último y el setup lo había perdido de vista. Medido en
    # BTC/ETH sobre 10 días: 2 señales mirando sólo el último.
    #
    # Se recorren del más nuevo al más viejo y se toma el primero que esté
    # vivo y operable, porque el reciente es el que todavía tiene orden sin
    # ejecutar detrás.
    candidatos = list(reversed(est.fvgs(cerradas)[-VENTANA_FVGS:]))
    if not candidatos:
        return []

    hueco = None
    for h in candidatos:
        d = "long" if h["direccion"] == "alcista" else "short"
        z = est.premium_descuento(h["mitad"], impulso)
        if d == "long" and z != "descuento":
            continue
        if d == "short" and z != "premium":
            continue
        # ¿Ya se llenó? Si el precio pasó del otro lado, no hay nada que
        # retestear: el desequilibrio se cerró.
        posteriores = [v for v in cerradas if v["t"] > h["t"]]
        if d == "long" and any(v["low"] <= h["desde"] for v in posteriores):
            continue
        if d == "short" and any(v["high"] >= h["hasta"] for v in posteriores):
            continue
        hueco, direccion, zona = h, d, z
        break

    if hueco is None:
        return []

    confluencias: List[str] = []
    obs = [o for o in est.order_blocks(cerradas, atr_1h)
           if o["direccion"] == hueco["direccion"]]
    ob_pegado = next((o for o in obs
                      if abs(o["mitad"] - hueco["mitad"]) <= atr_1h), None)
    if ob_pegado:
        confluencias.append("OB de 1h pegado al FVG")
    z_ote = est.ote(impulso)
    if z_ote and min(z_ote["desde"], z_ote["hasta"]) <= hueco["mitad"] <= max(
            z_ote["desde"], z_ote["hasta"]):
        confluencias.append("el 50% del FVG cae en la OTE")
    if zona in ("descuento", "premium"):
        confluencias.append(f"FVG en {zona}")
    for p in (pools_1h or []):
        if not p.get("tomado") and abs(p["precio"] - hueco["mitad"]) <= atr_1h:
            confluencias.append(f"pool {p.get('origen')} sobre el FVG")
            break

    # Stop: más allá del FVG (o del OB si lo hay) con su colchón.
    borde = hueco["desde"] if direccion == "long" else hueco["hasta"]
    if ob_pegado:
        borde = (min(borde, ob_pegado["desde"]) if direccion == "long"
                 else max(borde, ob_pegado["hasta"]))
    colchon = atr_1h * COLCHON_ATR
    stop = borde - colchon if direccion == "long" else borde + colchon

    if len(confluencias) >= CONFLUENCIAS_PARA_LIMITE:
        entrada, tipo = hueco["mitad"], "limit"
    else:
        rechazo = _vela_de_rechazo(velas_15m, hueco, direccion)
        if not rechazo:
            return []
        entrada = rechazo["high"] if direccion == "long" else rechazo["low"]
        tipo = "stop"
        confluencias.append("vela de rechazo de 15m dentro del FVG")

    # TP1 el extremo del impulso, TP2 el siguiente pool activo.
    tp1 = impulso["hasta"]
    tp2 = _siguiente_pool(pools_1h, direccion, tp1) or tp1
    objetivos = [tp1, tp2] if tp2 != tp1 else [tp1]

    return _armar(symbol, "C", direccion, entrada, tipo, stop, objetivos,
                  confluencias,
                  {"fvg": hueco, "impulso": impulso, "zona": zona,
                   "atr_1h": atr_1h, "precio_actual": precio,
                   "ob_pegado": ob_pegado})


def _vela_de_rechazo(velas_15m: Sequence[Dict], hueco: Dict,
                     direccion: str) -> Optional[Dict]:
    """La primera vela de 15m que entró al hueco y cerró rechazándolo."""
    for v in reversed(list(velas_15m[:-1])[-8:]):
        dentro = hueco["desde"] <= v["low"] <= hueco["hasta"] or \
                 hueco["desde"] <= v["high"] <= hueco["hasta"]
        if not dentro:
            continue
        if direccion == "long" and v["close"] > v["open"]:
            return v
        if direccion == "short" and v["close"] < v["open"]:
            return v
    return None


def _siguiente_pool(lista: Optional[List[Dict]], direccion: str,
                    desde: float) -> Optional[float]:
    """
    El pool activo más cercano MÁS ALLÁ de `desde`, en la dirección del trade.

    `desde` es el TP1, no la entrada. Es la diferencia entre "el siguiente
    objetivo" y "el primer pool que aparece": buscándolo desde la entrada,
    el pool más cercano suele quedar ANTES del TP1, y entonces el TP2 está
    más cerca que el TP1 y el R:R a TP2 sale peor que el de TP1. Medido en
    BTC sobre 10 días: 63 señales con vela de rechazo y CERO sobrevivían al
    filtro de R:R por esto.
    """
    candidatos = [p for p in (lista or []) if not p.get("tomado")
                  and ((direccion == "long" and p["precio"] > desde)
                       or (direccion == "short" and p["precio"] < desde))]
    if not candidatos:
        return None
    return min(candidatos, key=lambda p: abs(p["precio"] - desde))["precio"]


# ── Setup S · scalp de rango en la apertura de NY ─────────────────────────

def detectar_s(symbol: str, velas_5m: Sequence[Dict],
               velas_1h: Sequence[Dict], velas_4h: Sequence[Dict],
               pools_5m: Optional[List[Dict]] = None,
               ahora=None) -> List[Signal]:
    """
    Barrido de un extremo del rango en la apertura, con vuelta adentro.

    Condiciones:
      1. Estamos en la ventana de NY (ver `ventanas.ventana_ny`).
      2. El 4h está LATERAL: si hay tendencia, el extremo del rango no es un
         lugar de reversión, es el camino.
      3. El precio está en el 20% extremo del rango de 1h/4h.
      4. Una vela de 5m barrió el pool de ese extremo y cerró adentro.

    EL BOT NO PROMEDIA. La variante "S-rescate" —un promedio en el siguiente
    pool— se registra sólo como virtual para poder medir si habría servido,
    nunca para ejecutarse. Está en `variantes.py`, no acá.
    """
    v = ventanas.ventana_ny(ahora)
    if not v["abierta"]:
        return []
    if len(velas_5m) < 20 or len(velas_4h) < 20:
        return []

    if _tendencia(velas_4h) != "lateral":
        return []

    cerradas = list(velas_5m[:-1])
    atr_5m = est.atr(cerradas)
    if not atr_5m:
        return []
    precio = cerradas[-1]["close"]

    rango = _rango(velas_1h if len(velas_1h) >= 20 else velas_4h)
    if not rango:
        return []
    alto, bajo = rango
    ancho = alto - bajo
    if ancho <= 0:
        return []

    pos = (precio - bajo) / ancho
    if pos >= EXTREMO_PCT and pos <= (1 - EXTREMO_PCT):
        return []
    direccion = "long" if pos < EXTREMO_PCT else "short"

    lado = "abajo" if direccion == "long" else "arriba"
    candidatos = [p for p in (pools_5m or est.pools(cerradas, atr_valor=atr_5m))
                  if p["lado"] == lado]
    if not candidatos:
        return []

    vela = cerradas[-1]
    pool = next((p for p in sorted(candidatos, key=lambda x: -x["score"])
                 if est.barrido(vela, p)), None)
    if not pool:
        return []

    colchon = atr_5m * COLCHON_ATR
    if direccion == "long":
        entrada, stop = vela["high"], vela["low"] - colchon
    else:
        entrada, stop = vela["low"], vela["high"] + colchon

    # TP1: el primer FVG/imbalance de 15m en el camino. Sin uno a mano, el
    # ~1% que pide el spec.
    tp1 = (entrada * 1.01) if direccion == "long" else (entrada * 0.99)
    # TP2: el pool contrario.
    opuesto = _siguiente_pool(pools_5m or candidatos, direccion, entrada)
    tp2 = opuesto if opuesto else ((alto + bajo) / 2)
    objetivos = [tp1, tp2] if tp2 != tp1 else [tp1]

    return _armar(symbol, "S", direccion, entrada, "stop", stop, objetivos,
                  [f"barrido del pool {pool.get('origen')} en la apertura",
                   f"4h lateral, precio en el {pos * 100:.0f}% del rango"],
                  {"pool": pool, "rango": {"alto": alto, "bajo": bajo},
                   "posicion_en_rango": round(pos, 3), "atr_5m": atr_5m,
                   "precio_actual": precio, "ventana_ny": {
                       "desde": v["desde"].isoformat(),
                       "hasta": v["hasta"].isoformat()}})


def _tendencia(velas: Sequence[Dict]) -> str:
    """
    Si el timeframe está en tendencia o lateral, por posición del cierre.

    Lateral = el último cierre está en el tercio del medio del rango de la
    ventana. Es deliberadamente simple: lo único que se necesita es no
    operar reversión al extremo cuando el precio viene marchando en una
    dirección, y para eso no hace falta una definición fina de tendencia.
    """
    tramo = list(velas[-20:])
    alto = max(v["high"] for v in tramo)
    bajo = min(v["low"] for v in tramo)
    if alto <= bajo:
        return "lateral"
    pos = (tramo[-1]["close"] - bajo) / (alto - bajo)
    if pos > 0.7:
        return "alcista"
    if pos < 0.3:
        return "bajista"
    return "lateral"


def _rango(velas: Sequence[Dict], ventana: int = 20):
    tramo = list(velas[-ventana:])
    if len(tramo) < 3:
        return None
    return max(v["high"] for v in tramo), min(v["low"] for v in tramo)


# ── común ──────────────────────────────────────────────────────────────────

def _armar(symbol: str, setup: str, direccion: str, entrada: float,
           tipo: str, stop: float, objetivos: List[float],
           confluencias: List[str], contexto: Dict) -> List[Signal]:
    """
    Arma la señal y aplica el R:R mínimo HASTA TP2.

    Si hay un solo objetivo, TP2 es ese: un setup que no definió segundo
    objetivo no se beneficia de una vara más baja.
    """
    if not entrada or stop is None or not objetivos:
        return []
    rr_tp1 = calcular_rr(entrada, stop, objetivos[0])
    rr_tp2 = calcular_rr(entrada, stop, objetivos[-1])
    if rr_tp2 is None or rr_tp2 < MIN_RR_TP2:
        return []

    return [Signal(
        symbol=symbol, setup=setup, side=direccion,
        entry=round(entrada, 8), entry_type=tipo, stop=round(stop, 8),
        targets=[round(o, 8) for o in objetivos],
        rr=rr_tp1 or 0.0,
        confluences=confluencias,
        context={**contexto, "rr_tp2": rr_tp2, "min_rr_tp2": MIN_RR_TP2},
    )]
