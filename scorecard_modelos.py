#!/usr/bin/env python3
"""
¿Los pools predicen algo, o un nivel cerca del precio se toca igual?

LA PREGUNTA, Y POR QUÉ NECESITA UN NULO
---------------------------------------
Un pool de liquidación es una predicción doble: que el precio va a ir hasta
ahí, y que al llegar va a revertir. La primera mitad es casi gratis — un
nivel al 0,5% del precio se toca varias veces por día, haya pool o no — así
que medir "% de pools tocados" sin un nulo mide la volatilidad, no el modelo.

El nulo contesta: de niveles a la MISMA distancia, elegidos sin mirar el
interés abierto, ¿cuántos se tocan y revierten? Si el número es el mismo, el
modelo de pools no aporta nada que no diga la distancia.

CÓMO SE CONSTRUYE EL NULO
-------------------------
La consigna pedía "niveles sintéticos a la misma distancia, del mismo lado y
en el mismo momento". Tomado literalmente eso da el MISMO PRECIO que el pool
real —misma distancia + mismo lado + mismo instante no deja grados de
libertad— y compararía el nivel contra sí mismo.

Lo que se implementa conserva el espíritu: por cada pool real nace un gemelo
sintético en el mismo instante y del mismo lado, con la distancia REMUESTREADA
de la distribución empírica de distancias de ese símbolo y lado. Así la
distribución agregada de distancias es la misma —que es la variable que hay
que neutralizar— pero el precio puntual ya no viene del modelo de OI.

Es la forma estándar de romper una asociación conservando las marginales. Si
los pools reales aciertan más que sus gemelos, la diferencia no se explica
por estar a esa distancia.

LOS DOS MODELOS, SOBRE LOS MISMOS DATOS
---------------------------------------
No se compara el archivo del heatmap contra el del modelo nuevo: tienen
granularidades distintas (4h contra 5m) y ventanas distintas, y la diferencia
saldría de eso. Se corren los dos modelos acá, sobre las mismas velas de 5m y
el mismo interés abierto de 28 días:

    cohortes   los pools nacen y DECAEN con vida media de 7 días. No mueren:
               un nivel barrido sigue pesando, menos.
    eventos    los pools nacen y MUEREN cuando el precio los cruza. Sin decay.

La única diferencia es el modelo. Lo que mide la comparación es el modelo.

QUÉ SE CUENTA COMO ACIERTO
--------------------------
El gatillo del Setup B: la mecha de una vela de 15m cruza el nivel y la vela
CIERRA del lado original. El acierto es que después de eso el precio llegue
al objetivo antes que al stop, con las reglas duras completas aplicadas.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import random
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("scorecard-modelos")

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ))

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))

# Semilla fija: el nulo tiene que ser reproducible. Con una semilla distinta
# en cada corrida, dos ejecuciones darían números distintos y no se podría
# saber si una diferencia es del modelo o del sorteo.
SEMILLA = int(os.environ.get("SCORECARD_SEMILLA", "20261016"))

DECAY_HALF_LIFE_DAYS = 7.0
LEVERAGES: Dict[int, float] = {10: 0.30, 25: 0.30, 50: 0.25, 100: 0.15}
MMR = 0.004

NIVELES_B = ("x25", "x50", "x100")

# Reglas duras del Setup B, los mismos valores que usa el bot.
MIN_RR = 3.0
MIN_ATR_STOP = 1.0
BUFFER_ATR = 0.25
VETO_DESDE, VETO_HASTA = 17, 21          # hora de Argentina
DIST_CANDIDATO = 0.25                    # % de proximidad del nivel
MAX_DISTANCIA_REGRESO = 0.004

# Sesgo: 1,0 ATR para entrar, 0,7 para volver a lateral (v2 aprobada).
SESGO_ENTRADA_ATR = 1.0
SESGO_SALIDA_ATR = 0.7
FUERTE_ENTRADA = 1.0
FUERTE_SALIDA = 0.8
PERIODOS_MEDIA = 50
BARRAS_PENDIENTE = 10


# ════════════════════════════════════════════════════════════════════════════
# Datos
# ════════════════════════════════════════════════════════════════════════════

def cargar_series(symbol: str, dias: int) -> Optional[Dict]:
    """Velas de 5m y 15m, interés abierto y long/short ratio."""
    from liq_pools_eventos import klines_5m, oi_hist, ls_ratio

    desde = datetime.now(timezone.utc) - timedelta(days=dias)
    v5 = klines_5m(symbol, desde)
    oi = oi_hist(symbol, desde)
    if len(v5) < 500 or not oi:
        logger.warning(f"{symbol}: datos insuficientes "
                       f"({len(v5)} velas, {len(oi)} OI)")
        return None

    primer = min(oi)
    v5 = [v for v in v5 if int(v[0]) >= primer]

    # Las de 15m se arman agregando las de 5m: pedirlas aparte traería un
    # recorte distinto y los índices dejarían de corresponder.
    #
    # El arranque se BUSCA, no se asume que sea el índice 0. La primera
    # versión saltaba de 3 en 3 desde el principio y descartaba las que no
    # caían en un múltiplo de 15 minutos: con la serie empezando a :05 —que
    # es lo que devolvió Binance— ningún índice de la forma 0, 3, 6... caía
    # alineado y `v15` quedaba VACÍA. El scorecard reportaba 0 cruzados sobre
    # 31.728 pools sin decir por qué: `medir_reversion` retorna temprano con
    # una lista vacía de velas, y eso se ve igual que "ningún pool se tocó".
    PASO_15M = 15 * 60 * 1000
    inicio = next((i for i, x in enumerate(v5)
                   if int(x[0]) % PASO_15M == 0), None)
    if inicio is None:
        logger.warning(f"{symbol}: ninguna vela de 5m alineada a 15m")
        return None

    v15: List[List] = []
    for i in range(inicio, len(v5) - 2, 3):
        tri = v5[i:i + 3]
        if len(tri) < 3:
            break
        v15.append([
            tri[0][0], tri[0][1],
            max(float(x[2]) for x in tri),
            min(float(x[3]) for x in tri),
            tri[-1][4],
            sum(float(x[5]) for x in tri),
            tri[-1][6],
            sum(float(x[7]) for x in tri),
        ])

    if len(v15) * 3 < len(v5) * 0.9:
        logger.warning(f"{symbol}: sólo {len(v15)} velas de 15m desde "
                       f"{len(v5)} de 5m — revisar la alineación")

    return {"symbol": symbol, "v5": v5, "v15": v15,
            "oi": oi, "ls": ls_ratio(symbol, desde)}


# ════════════════════════════════════════════════════════════════════════════
# Los dos modelos
# ════════════════════════════════════════════════════════════════════════════

def _nacimientos(series: Dict) -> List[Dict]:
    """
    Los pools que nacen, idénticos para los dos modelos.

    El nacimiento es lo que comparten: ΔOI > 0 reparte notional entre
    apalancamientos y lados, y cada combinación produce un nivel de
    liquidación. La diferencia entre cohortes y eventos es qué les pasa
    DESPUÉS, no cómo nacen — así que calcularlo una vez y reusarlo garantiza
    que la comparación aísle el modelo.
    """
    from liq_pools_eventos import precio_liquidacion, _reparto

    oi, ls = series["oi"], series["ls"]
    out: List[Dict] = []
    previo: Optional[float] = None

    for v in series["v5"]:
        try:
            t = int(v[0])
            cierre, volumen, quote = float(v[4]), float(v[5]), float(v[7])
            taker_buy = float(v[10])
        except (IndexError, TypeError, ValueError):
            continue

        actual = oi.get(t)
        if actual is None:
            continue
        if previo is None:
            previo = actual
            continue
        delta = actual - previo
        previo = actual
        if delta <= 0:
            continue

        vwap = (quote / volumen) if volumen > 0 else cierre
        notional = delta * vwap
        frac_long = _reparto(taker_buy - (quote - taker_buy), quote, ls.get(t))

        for lev, peso in LEVERAGES.items():
            for lado, frac in (("long", frac_long), ("short", 1 - frac_long)):
                tam = notional * peso * frac
                if tam <= 0:
                    continue
                out.append({
                    "nace": t,
                    "precio": precio_liquidacion(vwap, lado, lev),
                    "lado": lado,
                    "nivel": f"x{lev}",
                    "notional": tam,
                })
    return out


def pools_del_modelo(series: Dict, modelo: str) -> List[Dict]:
    """
    Los pools de un modelo, cada uno con su primer cruce.

    El cruce se calcula igual en los dos —es un hecho del precio— pero cambia
    lo que significa: en `eventos` el pool muere ahí, y en `cohortes` sigue
    existiendo con menos peso. Para el scorecard lo que importa es el primer
    cruce, que es el momento en que el nivel se puso a prueba, y eso se mide
    igual en los dos.

    En `cohortes` el notional se evalúa en el momento del cruce con el decay
    aplicado: un pool de hace diez días pesa 2^(-10/7) de lo que pesaba. Es la
    única diferencia operativa entre los dos modelos y es la que define en qué
    cuartil de tamaño cae cada pool.
    """
    nacimientos = _nacimientos(series)
    if not nacimientos:
        return []

    v5 = series["v5"]
    tiempos = [int(v[0]) for v in v5]
    altos = [float(v[2]) for v in v5]
    bajos = [float(v[3]) for v in v5]

    # Índice por tiempo, para no buscar linealmente por cada pool.
    idx_de = {t: i for i, t in enumerate(tiempos)}

    out: List[Dict] = []
    for p in nacimientos:
        i0 = idx_de.get(p["nace"])
        if i0 is None:
            continue

        cruce = None
        # El cruce se busca desde la vela SIGUIENTE: el nivel se calcula desde
        # el VWAP de la vela de nacimiento, así que su propio rango no cuenta
        # como haberlo tocado.
        for i in range(i0 + 1, len(v5)):
            if bajos[i] <= p["precio"] <= altos[i]:
                cruce = tiempos[i]
                break

        notional_en_cruce = p["notional"]
        if modelo == "cohortes" and cruce:
            edad_dias = (cruce - p["nace"]) / 86400000
            notional_en_cruce = p["notional"] * (
                0.5 ** (edad_dias / DECAY_HALF_LIFE_DAYS))

        out.append({**p, "cruce": cruce,
                    "notional_efectivo": notional_en_cruce,
                    "modelo": modelo})
    return out


def pools_sinteticos(pools: Sequence[Dict], series: Dict,
                     rng: random.Random) -> List[Dict]:
    """
    El nulo: un gemelo por pool real, con la distancia remuestreada.

    La distancia se toma de la distribución empírica del mismo símbolo y lado,
    así que el nulo tiene exactamente el mismo perfil de distancias que los
    pools reales. Lo que pierde es la asociación entre el precio puntual y el
    interés abierto, que es precisamente lo que se quiere testear.

    El precio de referencia es el cierre de la vela de nacimiento, el mismo
    contra el que se mide la distancia del pool real.
    """
    v5 = series["v5"]
    cierre_de = {int(v[0]): float(v[4]) for v in v5}
    tiempos = [int(v[0]) for v in v5]
    altos = [float(v[2]) for v in v5]
    bajos = [float(v[3]) for v in v5]
    idx_de = {t: i for i, t in enumerate(tiempos)}

    # Distribución de distancias relativas, por lado.
    por_lado: Dict[str, List[float]] = defaultdict(list)
    for p in pools:
        ref = cierre_de.get(p["nace"])
        if not ref:
            continue
        por_lado[p["lado"]].append((p["precio"] - ref) / ref)

    out: List[Dict] = []
    for p in pools:
        ref = cierre_de.get(p["nace"])
        muestras = por_lado.get(p["lado"])
        if not ref or not muestras:
            continue

        d = rng.choice(muestras)
        precio = ref * (1 + d)
        i0 = idx_de.get(p["nace"])
        if i0 is None or precio <= 0:
            continue

        cruce = None
        for i in range(i0 + 1, len(v5)):
            if bajos[i] <= precio <= altos[i]:
                cruce = tiempos[i]
                break

        out.append({
            "nace": p["nace"], "precio": precio, "lado": p["lado"],
            "nivel": p["nivel"], "notional": p["notional"],
            "notional_efectivo": p["notional_efectivo"],
            "cruce": cruce, "modelo": "nulo", "sintetico": True,
        })
    return out


# ════════════════════════════════════════════════════════════════════════════
# Reversión
# ════════════════════════════════════════════════════════════════════════════

def medir_reversion(pools: Sequence[Dict], series: Dict) -> List[Dict]:
    """
    De los pools cruzados, cuántos revirtieron.

    Reversión = la vela de 15m que contiene el cruce cierra del lado original
    del nivel. Es el gatillo del Setup B, no una definición nueva: así lo que
    se mide acá es lo mismo que el bot va a operar.
    """
    v15 = series["v15"]
    if not v15:
        return []

    inicios = [int(v[0]) for v in v15]
    out: List[Dict] = []

    for p in pools:
        if not p.get("cruce"):
            continue

        # La vela de 15m que contiene el instante del cruce.
        t15 = p["cruce"] - (p["cruce"] % (15 * 60 * 1000))
        try:
            i = inicios.index(t15)
        except ValueError:
            continue

        v = v15[i]
        alto, bajo, cierre = float(v[2]), float(v[3]), float(v[4])
        nivel = p["precio"]

        if p["lado"] == "long":
            toco = bajo <= nivel
            revirtio = toco and cierre > nivel
        else:
            toco = alto >= nivel
            revirtio = toco and cierre < nivel

        if not toco:
            continue

        out.append({**p, "revirtio": bool(revirtio), "t15": t15,
                    "cierre_15m": cierre})
    return out


# ════════════════════════════════════════════════════════════════════════════
# Reglas duras y Setup B simulado
# ════════════════════════════════════════════════════════════════════════════

def _atr_series(v: Sequence[Sequence], periodos: int = 14) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(v)
    trs: List[float] = []
    for i in range(1, len(v)):
        alto, bajo = float(v[i][2]), float(v[i][3])
        cp = float(v[i - 1][4])
        trs.append(max(alto - bajo, abs(alto - cp), abs(bajo - cp)))
        if len(trs) > periodos:
            trs.pop(0)
        if len(trs) == periodos:
            out[i] = sum(trs) / periodos
    return out


def _ema(vals: Sequence[float], periodos: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(vals)
    if len(vals) < periodos:
        return out
    k = 2 / (periodos + 1)
    cur = sum(vals[:periodos]) / periodos
    out[periodos - 1] = cur
    for i in range(periodos, len(vals)):
        cur = vals[i] * k + cur * (1 - k)
        out[i] = cur
    return out


def _sesgo_con_histeresis(vals: Sequence[float], atrs: Sequence[Optional[float]],
                          medias: Sequence[Optional[float]]) -> List[str]:
    """El sesgo vela por vela, con la histéresis 1,0 / 0,7 aprobada."""
    estado = "lateral"
    out: List[str] = []
    for i in range(len(vals)):
        m, a = medias[i], atrs[i]
        if not m or not a or a <= 0:
            out.append("desconocido")
            continue
        d = (vals[i] - m) / a
        if estado == "lateral":
            if d >= SESGO_ENTRADA_ATR:
                estado = "alcista"
            elif d <= -SESGO_ENTRADA_ATR:
                estado = "bajista"
        elif estado == "alcista":
            if d <= -SESGO_ENTRADA_ATR:
                estado = "bajista"
            elif d < SESGO_SALIDA_ATR:
                estado = "lateral"
        else:
            if d >= SESGO_ENTRADA_ATR:
                estado = "alcista"
            elif d > -SESGO_SALIDA_ATR:
                estado = "lateral"
        out.append(estado)
    return out


def _fuerte_con_histeresis(medias: Sequence[Optional[float]],
                           atrs: Sequence[Optional[float]]) -> List[bool]:
    fuerte = False
    out: List[bool] = []
    for i in range(len(medias)):
        v = None
        j = i - BARRAS_PENDIENTE
        if j >= 0 and medias[i] and medias[j] and atrs[i]:
            v = abs((medias[i] - medias[j]) / atrs[i])
        if v is None:
            out.append(fuerte)
            continue
        fuerte = (v >= FUERTE_SALIDA) if fuerte else (v >= FUERTE_ENTRADA)
        out.append(fuerte)
    return out


def _hora_ar(ms: int) -> int:
    try:
        from zoneinfo import ZoneInfo
        return datetime.fromtimestamp(
            ms / 1000, tz=ZoneInfo("America/Argentina/Buenos_Aires")).hour
    except Exception:  # noqa: BLE001
        return (datetime.fromtimestamp(ms / 1000, tz=timezone.utc).hour - 3) % 24


def simular_setup_b(cruzados: Sequence[Dict], series: Dict,
                    percentil_min: float,
                    ref_notional: Sequence[float]) -> List[Dict]:
    """
    Setup B con las reglas duras completas, resuelto contra el precio futuro.

    Las reglas aplicadas, en el orden del motor:

        percentil del pool    >= percentil_min sobre 7 días del MISMO modelo
        stop                  >= 1 ATR15m de la entrada
        R:R al T1             >= 3
        sesgo V3              1h a favor y 4h no en tendencia fuerte en contra
        horario               fuera de 17-21 ART

    La liquidez no se puede reconstruir hacia atrás —no hay histórico del
    libro de Bybit— así que se omite y se dice. Es el único filtro del bot que
    falta, y su efecto es rechazar señales, no crearlas: los números de acá
    son una cota SUPERIOR del n y no sesgan el acierto en una dirección
    conocida.
    """
    v15 = series["v15"]
    if len(v15) < PERIODOS_MEDIA + BARRAS_PENDIENTE:
        return []

    cierres15 = [float(v[4]) for v in v15]
    altos15 = [float(v[2]) for v in v15]
    bajos15 = [float(v[3]) for v in v15]
    inicios = [int(v[0]) for v in v15]
    idx15 = {t: i for i, t in enumerate(inicios)}

    atr15 = _atr_series(v15)
    medias15 = _ema(cierres15, PERIODOS_MEDIA)
    sesgo15 = _sesgo_con_histeresis(cierres15, atr15, medias15)
    fuerte15 = _fuerte_con_histeresis(medias15, atr15)

    # El sesgo de 1h y 4h se aproxima agrupando las de 15m: 4 velas por hora,
    # 16 por 4 horas. Es la misma lógica con otra ventana, no un proxy.
    def sesgo_agregado(factor: int) -> Tuple[List[str], List[bool]]:
        cierres = cierres15[::factor]
        v = [[0, 0, max(altos15[i:i + factor]), min(bajos15[i:i + factor]),
              cierres15[min(i + factor - 1, len(cierres15) - 1)]]
             for i in range(0, len(v15), factor)]
        a = _atr_series(v)
        m = _ema(cierres, PERIODOS_MEDIA)
        return _sesgo_con_histeresis(cierres, a, m), _fuerte_con_histeresis(m, a)

    sesgo1h, _ = sesgo_agregado(4)
    sesgo4h, fuerte4h = sesgo_agregado(16)

    orden_ref = sorted(ref_notional)
    n_ref = len(orden_ref)

    def percentil(v: float) -> float:
        if not n_ref:
            return 0.0
        lo, hi = 0, n_ref
        while lo < hi:
            mid = (lo + hi) // 2
            if orden_ref[mid] < v:
                lo = mid + 1
            else:
                hi = mid
        return 100.0 * lo / n_ref

    out: List[Dict] = []
    rechazos: Dict[str, int] = defaultdict(int)

    for p in cruzados:
        if p["nivel"] not in NIVELES_B:
            rechazos["apalancamiento"] += 1
            continue
        if not p.get("revirtio"):
            continue

        if percentil(p["notional_efectivo"]) < percentil_min:
            rechazos["percentil"] += 1
            continue

        i = idx15.get(p["t15"])
        if i is None or i + 1 >= len(v15):
            continue

        if _hora_ar(p["t15"]) in range(VETO_DESDE, VETO_HASTA):
            rechazos["horario"] += 1
            continue

        direccion = "long" if p["lado"] == "long" else "short"

        # V3: 1h a favor y 4h no en tendencia fuerte en contra.
        s1 = sesgo1h[min(i // 4, len(sesgo1h) - 1)]
        s4 = sesgo4h[min(i // 16, len(sesgo4h) - 1)]
        f4 = fuerte4h[min(i // 16, len(fuerte4h) - 1)]
        a_favor = (s1 == "alcista" and direccion == "long") or \
                  (s1 == "bajista" and direccion == "short")
        en_contra4 = (s4 == "bajista" and direccion == "long") or \
                     (s4 == "alcista" and direccion == "short")
        if not a_favor or (f4 and en_contra4):
            rechazos["V3"] += 1
            continue

        a = atr15[i]
        if not a:
            continue

        # Entrada stop del lado del regreso, stop del otro lado del extremo.
        if direccion == "long":
            entrada = altos15[i]
            stop_natural = bajos15[i]
        else:
            entrada = bajos15[i]
            stop_natural = altos15[i]

        # Stop mínimo de 1 ATR, con buffer más allá del nivel.
        if direccion == "long":
            minimo = min(entrada - MIN_ATR_STOP * a, p["precio"] - BUFFER_ATR * a)
            stop = min(stop_natural, minimo)
        else:
            minimo = max(entrada + MIN_ATR_STOP * a, p["precio"] + BUFFER_ATR * a)
            stop = max(stop_natural, minimo)

        riesgo = abs(entrada - stop)
        if riesgo <= 0:
            continue

        # T1 a R:R = 3 exacto. Es la forma honesta de aplicar la regla: usar
        # el nivel opuesto como objetivo haría que el R:R dependa de dónde
        # cayó ese nivel y mezclaría dos efectos.
        objetivo = entrada + MIN_RR * riesgo if direccion == "long" \
            else entrada - MIN_RR * riesgo

        # Resolución contra el futuro: qué toca primero.
        resultado = None
        for j in range(i + 1, min(i + 97, len(v15))):   # 96 velas = 24 h
            if direccion == "long":
                if bajos15[j] <= stop:
                    resultado = -1.0
                    break
                if altos15[j] >= objetivo:
                    resultado = MIN_RR
                    break
            else:
                if altos15[j] >= stop:
                    resultado = -1.0
                    break
                if bajos15[j] <= objetivo:
                    resultado = MIN_RR
                    break

        if resultado is None:
            # Time stop a 24 h, al cierre.
            j = min(i + 96, len(v15) - 1)
            salida = cierres15[j]
            bruto = (salida - entrada) if direccion == "long" else (entrada - salida)
            resultado = bruto / riesgo

        out.append({
            "fecha": datetime.fromtimestamp(p["t15"] / 1000, tz=timezone.utc)
                     .strftime("%Y-%m-%dT%H:%M:%SZ"),
            "direccion": direccion,
            "acierto": resultado > 0,
            "r": round(resultado, 3),
            "nivel": p["nivel"],
            "notional": p["notional_efectivo"],
            "modelo": p["modelo"],
        })

    if rechazos:
        logger.debug(f"{series['symbol']} rechazos: {dict(rechazos)}")
    return out


# ════════════════════════════════════════════════════════════════════════════
# Métricas
# ════════════════════════════════════════════════════════════════════════════

def _cuartiles(valores: Sequence[float]) -> List[float]:
    o = sorted(valores)
    if not o:
        return [0, 0, 0]
    return [o[len(o) // 4], o[len(o) // 2], o[3 * len(o) // 4]]


def _cuartil_de(v: float, cortes: Sequence[float]) -> str:
    if v <= cortes[0]:
        return "Q1"
    if v <= cortes[1]:
        return "Q2"
    if v <= cortes[2]:
        return "Q3"
    return "Q4"


def resumen_reversion(reales: Sequence[Dict], nulos: Sequence[Dict]) -> Dict:
    """% tocado y % revertido, real contra nulo, con el test binomial."""
    from signal_scorecard import test_binomial, n_efectivo

    def tasa(ps):
        n = len(ps)
        rev = sum(1 for p in ps if p.get("revirtio"))
        return n, rev, (100.0 * rev / n if n else None)

    n_r, rev_r, pct_r = tasa(reales)
    n_n, rev_n, pct_n = tasa(nulos)

    p = None
    if n_r and n_n and pct_n is not None:
        p = test_binomial(rev_r, n_r, rev_n / n_n)

    eventos = [{"fecha": datetime.fromtimestamp(x["t15"] / 1000,
                                                tz=timezone.utc).strftime("%Y-%m-%d"),
                "direccion": x["lado"], "acierto": x["revirtio"]}
               for x in reales if x.get("t15")]

    return {
        "n_real": n_r, "revirtio_real": rev_r, "pct_real": round(pct_r, 2) if pct_r else None,
        "n_nulo": n_n, "revirtio_nulo": rev_n, "pct_nulo": round(pct_n, 2) if pct_n else None,
        "diferencia_pp": round(pct_r - pct_n, 2) if (pct_r and pct_n) else None,
        "n_independiente": n_efectivo(eventos),
        "p": round(p, 5) if p is not None else None,
    }


def correr_simbolo(symbol: str, dias: int, percentiles: Sequence[float]) -> Optional[Dict]:
    series = cargar_series(symbol, dias)
    if not series:
        return None

    rng = random.Random(f"{SEMILLA}|{symbol}")
    out: Dict = {"symbol": symbol, "velas_5m": len(series["v5"]),
                 "velas_15m": len(series["v15"]), "modelos": {}}

    corte_7d = int((datetime.now(timezone.utc) - timedelta(days=7)).timestamp() * 1000)

    for modelo in ("cohortes", "eventos"):
        pools = pools_del_modelo(series, modelo)
        if not pools:
            continue

        sint = pools_sinteticos(pools, series, rng)

        cruz_r = medir_reversion(pools, series)
        cruz_n = medir_reversion(sint, series)

        bloque: Dict = {
            "pools": len(pools),
            "cruzados": len(cruz_r),
            "pct_cruzados": round(100 * len(cruz_r) / len(pools), 2),
            "pct_cruzados_nulo": round(100 * len(cruz_n) / max(len(sint), 1), 2),
            "reversion": resumen_reversion(cruz_r, cruz_n),
        }

        # Cortes por cuartil de notional y por apalancamiento.
        cortes = _cuartiles([p["notional_efectivo"] for p in cruz_r])
        por_q: Dict[str, List[Dict]] = defaultdict(list)
        por_q_n: Dict[str, List[Dict]] = defaultdict(list)
        for p in cruz_r:
            por_q[_cuartil_de(p["notional_efectivo"], cortes)].append(p)
        for p in cruz_n:
            por_q_n[_cuartil_de(p["notional_efectivo"], cortes)].append(p)
        bloque["por_cuartil"] = {
            q: resumen_reversion(por_q.get(q, []), por_q_n.get(q, []))
            for q in ("Q1", "Q2", "Q3", "Q4")
        }

        por_lev: Dict[str, List[Dict]] = defaultdict(list)
        por_lev_n: Dict[str, List[Dict]] = defaultdict(list)
        for p in cruz_r:
            por_lev[p["nivel"]].append(p)
        for p in cruz_n:
            por_lev_n[p["nivel"]].append(p)
        bloque["por_apalancamiento"] = {
            lev: resumen_reversion(por_lev.get(lev, []), por_lev_n.get(lev, []))
            for lev in sorted(por_lev)
        }

        # Setup B simulado, por percentil, con la referencia de 7 días del
        # MISMO modelo.
        ref = [p["notional_efectivo"] for p in pools if p["nace"] >= corte_7d]
        if len(ref) < 100:
            ref = [p["notional_efectivo"] for p in pools]

        bloque["setup_b"] = {}
        for pct in percentiles:
            eventos = simular_setup_b(cruz_r, series, pct, ref)
            eventos_n = simular_setup_b(cruz_n, series, pct, ref)
            bloque["setup_b"][f"p{int(pct)}"] = _metricas_b(eventos, eventos_n)

        out["modelos"][modelo] = bloque

    return out


def _metricas_b(eventos: Sequence[Dict], nulos: Sequence[Dict]) -> Dict:
    from signal_scorecard import (expectativa_r, n_efectivo, test_binomial)

    n = len(eventos)
    if not n:
        return {"n": 0, "n_independiente": 0}

    aciertos = sum(1 for e in eventos if e["acierto"])
    rs = [e["r"] for e in eventos]

    base = None
    if nulos:
        base = sum(1 for e in nulos if e["acierto"]) / len(nulos)

    exp = expectativa_r(rs)
    dd = 0.0
    acum = pico = 0.0
    for r in rs:
        acum += r
        pico = max(pico, acum)
        dd = min(dd, acum - pico)

    return {
        "n": n,
        "n_independiente": n_efectivo(eventos),
        "acierto_pct": round(100 * aciertos / n, 2),
        "n_nulo": len(nulos),
        "acierto_nulo_pct": round(100 * base, 2) if base is not None else None,
        "diferencia_pp": round(100 * aciertos / n - 100 * base, 2)
        if base is not None else None,
        "expectativa_r": exp.get("media"),
        "ic95": exp.get("ic95"),
        "p": round(test_binomial(aciertos, n, base), 5)
        if (base is not None and 0 < base < 1) else None,
        "drawdown_r": round(abs(dd), 2),
        "r_total": round(sum(rs), 2),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=None)
    ap.add_argument("--dias", type=int, default=28)
    ap.add_argument("--percentiles", default="70,80,90")
    ap.add_argument("--salida", default=None)
    args = ap.parse_args()

    if args.symbols:
        simbolos = [s.strip().upper() for s in args.symbols.split(",")]
    else:
        from signals.universo import WHITELIST
        simbolos = list(WHITELIST)

    percentiles = [float(x) for x in args.percentiles.split(",")]

    filas = []
    for s in simbolos:
        logger.info(f"procesando {s}...")
        r = correr_simbolo(s, args.dias, percentiles)
        if r:
            filas.append(r)

    salida = {
        "generado_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dias": args.dias,
        "semilla": SEMILLA,
        "percentiles": percentiles,
        "simbolos": filas,
    }

    ruta = Path(args.salida) if args.salida else (DATA_DIR / "scorecard_modelos.json")
    ruta.write_text(json.dumps(salida, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    logger.info(f"{len(filas)} símbolos -> {ruta}")

    _imprimir(filas, percentiles)
    return 0


def _imprimir(filas, percentiles) -> None:
    print()
    print("REVERSIÓN: POOLS REALES vs NULO (mismo perfil de distancias)")
    print()
    print(f"{'simbolo':<10} {'modelo':<9} {'pools':>7} {'cruzados':>9} "
          f"{'%cruz':>6} {'%cruzN':>7} {'%rev':>6} {'%revN':>7} {'dif pp':>7} "
          f"{'n_ind':>6} {'p':>8}")
    for f in filas:
        for modelo, b in f["modelos"].items():
            r = b["reversion"]
            p_txt = f"{r['p']:.4f}" if r['p'] is not None else "-"
            print(f"{f['symbol']:<10} {modelo:<9} {b['pools']:>7} "
                  f"{b['cruzados']:>9} {b['pct_cruzados']:>6.1f} "
                  f"{b['pct_cruzados_nulo']:>7.1f} "
                  f"{(r['pct_real'] or 0):>6.1f} {(r['pct_nulo'] or 0):>7.1f} "
                  f"{(r['diferencia_pp'] or 0):>+7.2f} "
                  f"{r['n_independiente']:>6} {p_txt:>8}")

    print()
    print("REVERSIÓN POR CUARTIL DE NOTIONAL (dif pp sobre el nulo)")
    print()
    print(f"{'simbolo':<10} {'modelo':<9}" + "".join(f"{q:>10}" for q in
                                                      ("Q1", "Q2", "Q3", "Q4")))
    for f in filas:
        for modelo, b in f["modelos"].items():
            linea = f"{f['symbol']:<10} {modelo:<9}"
            for q in ("Q1", "Q2", "Q3", "Q4"):
                d = b["por_cuartil"][q].get("diferencia_pp")
                linea += f"{(f'{d:+.1f}' if d is not None else '-'):>10}"
            print(linea)

    for pct in percentiles:
        k = f"p{int(pct)}"
        print()
        print(f"SETUP B SIMULADO · percentil {int(pct)} · reglas duras completas")
        print()
        print(f"{'simbolo':<10} {'modelo':<9} {'n':>5} {'n_ind':>6} "
              f"{'acierto':>8} {'nulo':>7} {'dif pp':>7} {'exp R':>8} "
              f"{'IC95':>18} {'p':>8} {'DD':>6}")
        for f in filas:
            for modelo, b in f["modelos"].items():
                m = b["setup_b"].get(k) or {}
                if not m.get("n"):
                    print(f"{f['symbol']:<10} {modelo:<9} {0:>5}")
                    continue
                ic = m.get("ic95")
                ic_s = f"[{ic[0]:+.2f},{ic[1]:+.2f}]" if ic else "-"
                p_txt = f"{m['p']:.4f}" if m.get("p") is not None else "-"
                print(f"{f['symbol']:<10} {modelo:<9} {m['n']:>5} "
                      f"{m['n_independiente']:>6} {m['acierto_pct']:>7.1f}% "
                      f"{(m.get('acierto_nulo_pct') or 0):>6.1f}% "
                      f"{(m.get('diferencia_pp') or 0):>+7.2f} "
                      f"{(m.get('expectativa_r') or 0):>+8.3f} {ic_s:>18} "
                      f"{p_txt:>8} {m['drawdown_r']:>6.1f}")


if __name__ == "__main__":
    sys.exit(main())
