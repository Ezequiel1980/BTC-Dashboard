"""
Estructura de precio: pools de liquidez, barridos, rupturas y zonas.

POR QUÉ NO SE LLAMA `liquidez.py`
---------------------------------
Ese nombre ya está tomado por otra cosa que también es "liquidez" y no tiene
nada que ver: `liquidez.py` mide el LIBRO (volumen 24h, spread, profundidad)
para decidir si un símbolo se puede operar sin comerse el slippage. Esto mide
la ESTRUCTURA DEL PRECIO: dónde hay stops acumulados y qué les pasó.

Dos preguntas distintas que en la jerga se dicen con la misma palabra. Tener
las dos en un archivo llamado `liquidez` garantizaba que alguien importara la
equivocada.

QUÉ HAY ACÁ
-----------
    pools()       dónde se acumulan stops: máximos/mínimos iguales, PDH/PDL,
                  PWH/PWL, extremos de Asia y Londres, clusters del terminal
    barrido()     mecha más allá del pool y CIERRE de vuelta adentro
    ruptura()     cierre más allá + vela de desplazamiento + FVG nuevo
    fvgs()        huecos de valor justo, y su 50%
    order_blocks()  la vela opuesta al impulso que causó un BOS y dejó FVG
    ote()         zona 62–79% del último impulso
    premium_descuento()  mitad cara o barata del último impulso
    dol()         draw on liquidity: a qué pool apunta el precio

EL BARRIDO YA ESTABA, Y NO SE DUPLICA
-------------------------------------
`setups.detectar_b` ya define un barrido —mecha que toca el nivel y cierre de
vuelta— sobre niveles de liquidación medidos. `barrido()` acá es la misma
idea generalizada a cualquier pool, con la misma regla de confirmación. Si
algún día las dos definiciones se separan, el Setup B y los setups nuevos
estarían midiendo cosas distintas con el mismo nombre, que es exactamente el
problema que este módulo existe para evitar.

TODO SE MIDE SOBRE VELAS YA CERRADAS
------------------------------------
La vela en curso puede darse vuelta: un "cierre de vuelta adentro" calculado
sobre una vela viva es una afirmación sobre algo que todavía no pasó. Las
funciones que reciben una lista de velas asumen que la ÚLTIMA puede estar
viva y por eso no la usan para confirmar nada; quien necesite incluirla tiene
que pasarla explícitamente.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, time, timedelta, timezone
from typing import Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

# Cuánto pueden diferir dos máximos para contar como "el mismo nivel", en
# ATR. 0,1 ATR y no un porcentaje fijo: en un símbolo volátil dos techos
# separados por 0,3% son el mismo techo, y en uno quieto son dos distintos.
TOLERANCIA_ATR = float(os.environ.get("BOT_POOL_TOLERANCIA_ATR", "0.1"))

# Toques mínimos para que un máximo/mínimo igual sea un pool. Con uno solo no
# hay "igual": es un extremo cualquiera, y hay uno por vela.
TOQUES_MINIMOS = int(os.environ.get("BOT_POOL_TOQUES_MIN", "2"))

# Cuerpo mínimo de una vela de desplazamiento, en ATR14. Es lo que separa una
# ruptura real de un cierre apenas del otro lado que vuelve enseguida.
CUERPO_DESPLAZAMIENTO_ATR = float(
    os.environ.get("BOT_DESPLAZAMIENTO_ATR", "1.5"))

# La zona OTE del último impulso.
OTE_MIN, OTE_MAX = 0.62, 0.79

# Sesiones, en UTC. Asia y Londres se usan para sus extremos, que son pools.
SESION_ASIA = (time(0, 0), time(7, 0))
SESION_LONDRES = (time(7, 0), time(13, 30))


# ── utilidades de velas ────────────────────────────────────────────────────
#
# Las velas entran como dicts {t, open, high, low, close} con `t` en ms. Es el
# formato que ya devuelve `bybit.velas`; `desde_klines` convierte el formato
# crudo de Binance (listas) que guarda `cache_velas.py`.

def desde_klines(klines: Sequence) -> List[Dict]:
    """
    Convierte el formato de Binance/Bybit (listas) al dict que usa el módulo.

    El VOLUMEN va incluido aunque casi nada de este archivo lo use: dejarlo
    afuera obligaba a releer y reparsear los mismos archivos para cualquier
    estrategia que lo necesite, y es el índice 5 de la misma lista que ya
    está en la mano.
    """
    out = []
    for k in klines:
        try:
            out.append({"t": int(k[0]), "open": float(k[1]), "high": float(k[2]),
                        "low": float(k[3]), "close": float(k[4]),
                        "vol": float(k[5]) if len(k) > 5 else 0.0})
        except (IndexError, TypeError, ValueError):
            continue
    return out


def atr(velas: Sequence[Dict], periodo: int = 14) -> Optional[float]:
    """
    ATR clásico sobre las velas dadas. None si no alcanzan.

    Vive acá y no en `volatilidad.py` porque aquel pide las velas a la red
    por símbolo; este módulo trabaja sobre velas que ya tiene en la mano, que
    es lo que necesita el backtest para no pegarle a la API 10.000 veces.
    """
    if len(velas) < periodo + 1:
        return None
    rangos = []
    for prev, v in zip(velas[-periodo - 1:-1], velas[-periodo:]):
        rangos.append(max(v["high"] - v["low"],
                          abs(v["high"] - prev["close"]),
                          abs(v["low"] - prev["close"])))
    return sum(rangos) / len(rangos) if rangos else None


def _dia_utc(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


# ── 1. Pools ───────────────────────────────────────────────────────────────

def _iguales(valores: List[Dict], clave: str, tol: float) -> List[Dict]:
    """
    Agrupa extremos que caen dentro de `tol` y devuelve los que tienen
    TOQUES_MINIMOS o más.

    Se agrupa por cercanía y no por igualdad exacta: dos máximos al centavo
    no existen, y exigirlo dejaría la detección en cero.
    """
    if tol <= 0:
        return []
    orden = sorted(valores, key=lambda v: v[clave])
    grupos: List[List[Dict]] = []
    for v in orden:
        if grupos and abs(v[clave] - grupos[-1][-1][clave]) <= tol:
            grupos[-1].append(v)
        else:
            grupos.append([v])

    out = []
    for g in grupos:
        if len(g) < TOQUES_MINIMOS:
            continue
        precios = [x[clave] for x in g]
        out.append({
            "precio": sum(precios) / len(precios),
            "toques": len(g),
            "primer_toque_ms": min(x["t"] for x in g),
            "ultimo_toque_ms": max(x["t"] for x in g),
        })
    return out


def pools(velas: Sequence[Dict], clusters: Optional[List[Dict]] = None,
          atr_valor: Optional[float] = None) -> List[Dict]:
    """
    Dónde hay stops acumulados, con su score y su estado.

    Cinco orígenes, que se acumulan en vez de competir — un nivel que es a la
    vez PDH y triple techo es más fuerte que cualquiera de los dos solo:

        iguales    máximos/mínimos repetidos (≥TOQUES_MINIMOS, ±TOLERANCIA_ATR)
        diario     PDH/PDL, con el día cortado a las 00:00 UTC
        semanal    PWH/PWL
        sesion     extremos de Asia (00–07) y Londres (07–13:30)
        cluster    los del terminal de liquidaciones, si se pasan

    SCORE = toques + tamaño del cluster. Los dos términos miden lo mismo por
    caminos distintos —cuánta gente tiene el stop ahí— y por eso se suman en
    vez de elegir uno: un triple techo sin cluster y un cluster enorme sin
    toques son los dos pools válidos.

    ESTADO: un pool está `tomado` si alguna vela POSTERIOR a su último toque
    lo atravesó con la mecha. Un pool tomado no desaparece —sirve para saber
    de dónde viene el precio— pero no es objetivo: la liquidez que estaba ahí
    ya se la llevaron.
    """
    if len(velas) < 3:
        return []
    atr_valor = atr_valor or atr(velas) or 0.0
    tol = atr_valor * TOLERANCIA_ATR
    out: List[Dict] = []

    # Los extremos se miran sobre velas cerradas: la última puede moverse.
    cerradas = list(velas[:-1]) if len(velas) > 1 else list(velas)

    for lado, clave in (("arriba", "high"), ("abajo", "low")):
        for g in _iguales(cerradas, clave, tol):
            out.append({**g, "lado": lado, "origen": "iguales",
                        "score": float(g["toques"])})

    def _extremos(grupo: List[Dict], etiqueta: str) -> None:
        if not grupo:
            return
        alto = max(grupo, key=lambda v: v["high"])
        bajo = min(grupo, key=lambda v: v["low"])
        out.append({"precio": alto["high"], "lado": "arriba", "toques": 1,
                    "origen": etiqueta, "score": 1.0,
                    "primer_toque_ms": alto["t"], "ultimo_toque_ms": alto["t"]})
        out.append({"precio": bajo["low"], "lado": "abajo", "toques": 1,
                    "origen": etiqueta, "score": 1.0,
                    "primer_toque_ms": bajo["t"], "ultimo_toque_ms": bajo["t"]})

    # PDH/PDL: el día ANTERIOR completo, no el que está corriendo.
    hoy = _dia_utc(cerradas[-1]["t"]).date()
    ayer = hoy - timedelta(days=1)
    _extremos([v for v in cerradas if _dia_utc(v["t"]).date() == ayer], "diario")

    # PWH/PWL: la semana anterior (lunes a domingo).
    inicio_semana = hoy - timedelta(days=hoy.weekday())
    semana_pasada = inicio_semana - timedelta(days=7)
    _extremos([v for v in cerradas
               if semana_pasada <= _dia_utc(v["t"]).date() < inicio_semana],
              "semanal")

    # Extremos de sesión del día en curso.
    for etiqueta, (desde, hasta) in (("asia", SESION_ASIA),
                                     ("londres", SESION_LONDRES)):
        _extremos([v for v in cerradas
                   if _dia_utc(v["t"]).date() == hoy
                   and desde <= _dia_utc(v["t"]).timetz().replace(tzinfo=None) < hasta],
                  etiqueta)

    for c in (clusters or []):
        precio = c.get("precio") or c.get("liq_price")
        if not precio:
            continue
        out.append({
            "precio": float(precio),
            "lado": c.get("lado") or ("arriba" if precio > cerradas[-1]["close"] else "abajo"),
            "toques": 0, "origen": "cluster",
            "score": float(c.get("score") or c.get("volumen_btc") or 1.0),
            "primer_toque_ms": cerradas[-1]["t"], "ultimo_toque_ms": cerradas[-1]["t"],
        })

    # Fusiona los que caen en el mismo nivel: el score se suma, que es la
    # regla de "a la vez PDH y triple techo pesa más".
    fusionados: List[Dict] = []
    for p in sorted(out, key=lambda x: x["precio"]):
        gemelo = next((f for f in fusionados
                       if f["lado"] == p["lado"]
                       and abs(f["precio"] - p["precio"]) <= tol), None)
        if gemelo:
            gemelo["score"] += p["score"]
            gemelo["toques"] += p["toques"]
            gemelo["origen"] = f"{gemelo['origen']}+{p['origen']}"
            gemelo["ultimo_toque_ms"] = max(gemelo["ultimo_toque_ms"],
                                            p["ultimo_toque_ms"])
        else:
            fusionados.append(dict(p))

    for p in fusionados:
        posteriores = [v for v in cerradas if v["t"] > p["ultimo_toque_ms"]]
        if p["lado"] == "arriba":
            p["tomado"] = any(v["high"] > p["precio"] for v in posteriores)
        else:
            p["tomado"] = any(v["low"] < p["precio"] for v in posteriores)

    return sorted(fusionados, key=lambda p: p["score"], reverse=True)


# ── 2. Barrido y ruptura ───────────────────────────────────────────────────

def barrido(vela: Dict, pool: Dict) -> bool:
    """
    ¿Esta vela barrió el pool? Mecha más allá y CIERRE de vuelta adentro.

    El cierre adentro es toda la definición: sin él, cada nivel roto contaría
    como barrido justo cuando el precio se está yendo en contra. Es la misma
    regla que ya usa `setups.detectar_b` sobre niveles de liquidación.
    """
    if pool["lado"] == "arriba":
        return vela["high"] > pool["precio"] and vela["close"] <= pool["precio"]
    return vela["low"] < pool["precio"] and vela["close"] >= pool["precio"]


def ruptura(velas: Sequence[Dict], pool: Dict,
            atr_valor: Optional[float] = None) -> Optional[Dict]:
    """
    Lo contrario del barrido: el precio se fue y se quedó.

    Tres condiciones, y hacen falta las tres:

      1. CIERRE más allá del pool (no la mecha: eso sería un barrido).
      2. Vela de DESPLAZAMIENTO: cuerpo ≥ CUERPO_DESPLAZAMIENTO_ATR × ATR14.
         Un cierre apenas del otro lado con un cuerpo chico es indecisión, y
         la mitad de las veces vuelve.
      3. Dejó un FVG nuevo. Un movimiento que no deja hueco es un movimiento
         que el lado contrario acompañó — no hay desequilibrio que retestear.

    LA VELA DE DESPLAZAMIENTO ES LA DEL MEDIO DE LAS TRES
    -----------------------------------------------------
    Un FVG lo forman tres velas y el hueco lo abre la del medio, que es la
    misma que tiene que traer el cuerpo grande. Mirar el cuerpo de la última
    —la que CONFIRMA el hueco— es mirar la vela equivocada: puede ser
    chiquita y la ruptura seguir siendo válida, o al revés.

    Devuelve el detalle de la ruptura o None. Se devuelve el FVG porque es
    donde van a entrar los setups de retroceso: sin él la ruptura se detecta
    y no se puede operar.
    """
    if len(velas) < 3:
        return None
    atr_valor = atr_valor or atr(velas)
    if not atr_valor:
        return None

    vela = velas[-2]
    cuerpo = abs(vela["close"] - vela["open"])
    if cuerpo < CUERPO_DESPLAZAMIENTO_ATR * atr_valor:
        return None

    if pool["lado"] == "arriba":
        if vela["close"] <= pool["precio"]:
            return None
        direccion = "alcista"
    else:
        if vela["close"] >= pool["precio"]:
            return None
        direccion = "bajista"

    nuevos = [g for g in fvgs(velas[-3:]) if g["direccion"] == direccion]
    if not nuevos:
        return None

    return {"direccion": direccion, "pool": pool, "vela": vela,
            "cuerpo_atr": round(cuerpo / atr_valor, 2), "fvg": nuevos[-1]}


# ── 3. Zonas ───────────────────────────────────────────────────────────────

def fvgs(velas: Sequence[Dict]) -> List[Dict]:
    """
    Huecos de valor justo: tres velas donde la 1 y la 3 no se tocan.

    Alcista: el mínimo de la 3 queda por encima del máximo de la 1 — nadie
    vendió en ese rango. Bajista, al revés.

    `mitad` es el 50%, que es donde entran los setups de retroceso: es el
    punto donde el hueco está medio rellenado, el compromiso entre esperar
    el relleno completo (que muchas veces no llega) y entrar al primer toque.
    """
    out = []
    for a, b, c in zip(velas, velas[1:], velas[2:]):
        if c["low"] > a["high"]:
            out.append({"direccion": "alcista", "desde": a["high"],
                        "hasta": c["low"], "mitad": (a["high"] + c["low"]) / 2,
                        "t": b["t"]})
        elif c["high"] < a["low"]:
            out.append({"direccion": "bajista", "desde": c["high"],
                        "hasta": a["low"], "mitad": (c["high"] + a["low"]) / 2,
                        "t": b["t"]})
    return out


def order_blocks(velas: Sequence[Dict],
                 atr_valor: Optional[float] = None) -> List[Dict]:
    """
    La última vela contraria antes del impulso que rompió estructura.

    Un OB es válido sólo si las tres cosas: causó un BOS (el impulso que le
    siguió superó el extremo anterior), dejó un FVG, y no fue tocado todavía.
    Las tres juntas son lo que distingue un OB de "una vela roja cualquiera
    antes de una subida", que es lo que se dibuja cuando se afloja el
    criterio.
    """
    if len(velas) < 5:
        return []
    atr_valor = atr_valor or atr(velas)
    if not atr_valor:
        return []

    huecos = {g["t"]: g for g in fvgs(velas)}
    out = []
    for i in range(1, len(velas) - 2):
        vela = velas[i]
        impulso = velas[i + 1]
        cuerpo = abs(impulso["close"] - impulso["open"])
        if cuerpo < CUERPO_DESPLAZAMIENTO_ATR * atr_valor:
            continue
        if huecos.get(impulso["t"]) is None:
            continue

        alcista = impulso["close"] > impulso["open"]
        # La vela del OB tiene que ser la CONTRARIA al impulso.
        if alcista and vela["close"] >= vela["open"]:
            continue
        if not alcista and vela["close"] <= vela["open"]:
            continue

        previas = velas[max(0, i - 10):i]
        if not previas:
            continue
        # ¿Rompió estructura? El impulso supera el extremo de lo anterior.
        if alcista and impulso["high"] <= max(v["high"] for v in previas):
            continue
        if not alcista and impulso["low"] >= min(v["low"] for v in previas):
            continue

        techo, piso = max(vela["open"], vela["close"]), min(vela["open"], vela["close"])
        posteriores = velas[i + 2:]
        tocado = any(v["low"] <= techo and v["high"] >= piso for v in posteriores)

        out.append({"direccion": "alcista" if alcista else "bajista",
                    "desde": piso, "hasta": techo,
                    "mitad": (piso + techo) / 2, "t": vela["t"],
                    "tocado": tocado})
    return [o for o in out if not o["tocado"]]


def ifvgs(velas: Sequence[Dict]) -> List[Dict]:
    """
    FVG invertido: un hueco que el precio atravesó y ahora actúa al revés.

    Un FVG alcista que el precio cerró por debajo deja de ser soporte y pasa
    a ser resistencia. Es la misma zona leída desde el otro lado.
    """
    out = []
    for g in fvgs(velas):
        posteriores = [v for v in velas if v["t"] > g["t"]]
        if not posteriores:
            continue
        if g["direccion"] == "alcista" and any(v["close"] < g["desde"] for v in posteriores):
            out.append({**g, "direccion": "bajista", "invertido": True})
        elif g["direccion"] == "bajista" and any(v["close"] > g["hasta"] for v in posteriores):
            out.append({**g, "direccion": "alcista", "invertido": True})
    return out


def breakers(velas: Sequence[Dict],
             atr_valor: Optional[float] = None) -> List[Dict]:
    """
    Un OB que falló: el precio lo atravesó y ahora opera del otro lado.

    Se calcula como los OB pero quedándose con los TOCADOS y atravesados, que
    `order_blocks` descarta. Son la misma estructura con el signo cambiado.
    """
    if len(velas) < 5:
        return []
    atr_valor = atr_valor or atr(velas)
    out = []
    for ob in _order_blocks_crudos(velas, atr_valor):
        posteriores = [v for v in velas if v["t"] > ob["t"]]
        if ob["direccion"] == "alcista" and any(v["close"] < ob["desde"] for v in posteriores):
            out.append({**ob, "direccion": "bajista", "breaker": True})
        elif ob["direccion"] == "bajista" and any(v["close"] > ob["hasta"] for v in posteriores):
            out.append({**ob, "direccion": "alcista", "breaker": True})
    return out


def _order_blocks_crudos(velas: Sequence[Dict],
                         atr_valor: Optional[float]) -> List[Dict]:
    """Los OB sin filtrar por `tocado` — los necesita `breakers`."""
    if not atr_valor:
        return []
    huecos = {g["t"]: g for g in fvgs(velas)}
    out = []
    for i in range(1, len(velas) - 2):
        vela, impulso = velas[i], velas[i + 1]
        cuerpo = abs(impulso["close"] - impulso["open"])
        if cuerpo < CUERPO_DESPLAZAMIENTO_ATR * atr_valor:
            continue
        if huecos.get(impulso["t"]) is None:
            continue
        alcista = impulso["close"] > impulso["open"]
        if alcista and vela["close"] >= vela["open"]:
            continue
        if not alcista and vela["close"] <= vela["open"]:
            continue
        techo, piso = max(vela["open"], vela["close"]), min(vela["open"], vela["close"])
        out.append({"direccion": "alcista" if alcista else "bajista",
                    "desde": piso, "hasta": techo,
                    "mitad": (piso + techo) / 2, "t": vela["t"]})
    return out


def ultimo_impulso(velas: Sequence[Dict], ventana: int = 30) -> Optional[Dict]:
    """El tramo del mínimo al máximo (o al revés) más reciente de la ventana."""
    tramo = list(velas[-ventana:])
    if len(tramo) < 3:
        return None
    alto = max(tramo, key=lambda v: v["high"])
    bajo = min(tramo, key=lambda v: v["low"])
    if alto["t"] == bajo["t"]:
        return None
    alcista = alto["t"] > bajo["t"]
    return {"direccion": "alcista" if alcista else "bajista",
            "desde": bajo["low"] if alcista else alto["high"],
            "hasta": alto["high"] if alcista else bajo["low"]}


def ote(impulso: Dict) -> Optional[Dict]:
    """La zona 62–79% del retroceso del impulso."""
    if not impulso:
        return None
    rango = impulso["hasta"] - impulso["desde"]
    if rango == 0:
        return None
    return {"desde": impulso["hasta"] - rango * OTE_MIN,
            "hasta": impulso["hasta"] - rango * OTE_MAX,
            "direccion": impulso["direccion"]}


def premium_descuento(precio: float, impulso: Dict) -> Optional[str]:
    """
    Si el precio está en la mitad cara o barata del rango del impulso.

    NO depende de la dirección. Premium es la mitad de arriba y descuento la
    de abajo, siempre: son etiquetas de DÓNDE está el precio dentro del
    rango, no de si conviene comprar o vender. Qué mitad conviene sí depende
    de la dirección, pero esa es una decisión del setup, no de esta función.

    La primera versión invertía las etiquetas para los impulsos bajistas y
    daba "premium" para un precio pegado al mínimo de la caída. Con eso, un
    short que pide "entrar en premium" habría entrado abajo de todo, que es
    exactamente el peor lugar.
    """
    if not impulso:
        return None
    medio = (impulso["desde"] + impulso["hasta"]) / 2
    return "premium" if precio >= medio else "descuento"


# ── 4. DOL ─────────────────────────────────────────────────────────────────

def dol(lista_pools: List[Dict], ultimo_barrido: Optional[Dict],
        sesgo_1h: Optional[str]) -> Optional[Dict]:
    """
    Draw on liquidity: a qué pool apunta el precio.

    El pool activo (sin tomar) más grande que cumpla las dos condiciones:
    estar del lado OPUESTO al último barrido —el precio acaba de agarrar la
    liquidez de un lado, va a buscar la del otro— y estar a favor del sesgo
    de 1h.

    Si el sesgo es lateral no filtra por dirección: un rango no tiene un lado
    preferido y exigirle uno devolvería None la mitad de las veces por una
    condición que no aplica.
    """
    candidatos = [p for p in lista_pools if not p.get("tomado")]
    if not candidatos:
        return None

    if ultimo_barrido:
        opuesto = "abajo" if ultimo_barrido.get("lado") == "arriba" else "arriba"
        candidatos = [p for p in candidatos if p["lado"] == opuesto] or candidatos

    if sesgo_1h in ("alcista", "bajista"):
        quiere = "arriba" if sesgo_1h == "alcista" else "abajo"
        candidatos = [p for p in candidatos if p["lado"] == quiere] or candidatos

    return max(candidatos, key=lambda p: p["score"]) if candidatos else None
