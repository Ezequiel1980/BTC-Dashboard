#!/usr/bin/env python3
"""
Calibración del clasificador de sesgo. SÓLO MIDE — no cambia nada.

LA PREGUNTA
-----------
En 251 de 251 decisiones el sesgo de 4h dio "lateral", así que el filtro de
dirección nunca filtró nada: habilitó los dos lados siempre. O el mercado
estuvo lateral tres días seguidos, o el umbral es tan exigente que casi nada
califica como tendencia.

Este script contesta cuál de las dos, midiendo 90 días en vez de tres.

QUÉ MIDE
--------
1. Distribución alcista/bajista/lateral con la lógica ACTUAL, en 1h y 4h,
   para BTC más ETH y SOL como control.
2. Qué umbral haría que "lateral" caiga al 35-45% del tiempo.
3. Dos definiciones de "tendencia fuerte 4h" —pendiente de la EMA50
   normalizada por ATR, y ADX— con el umbral que deja el 15-25% del tiempo
   en ese estado.
4. Fechas concretas donde la clasificación cambia entre el umbral actual y
   el propuesto.

UNA ADVERTENCIA SOBRE LO QUE ESTO NO ES
---------------------------------------
Calibrar la distribución no es validar el filtro. Que el sesgo pase el 40%
del tiempo en lateral en vez del 100% lo vuelve un filtro que *filtra*, no un
filtro que *funciona*: si las señales que descarta habrían ganado plata,
estar más activo es estar más equivocado más seguido.

Lo único que este script arregla es que el filtro sea medible. Cuál de las
cuatro variantes sirve lo contesta el scorecard con señales resueltas, y para
eso hacen falta ~50 por variante.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

import requests

BINANCE_REST = "https://fapi.binance.com"

# El umbral de hoy: el precio tiene que estar a más de 1% de la media para que
# haya tendencia.
UMBRAL_ACTUAL = 1.0

PERIODOS_MEDIA = 50
PERIODOS_ATR = 14
PERIODOS_ADX = 14

# Cuántas velas atrás se mide la pendiente de la media.
BARRAS_PENDIENTE = 10


def klines(symbol: str, intervalo: str, desde: datetime,
           hasta: Optional[datetime] = None) -> List[List]:
    """Velas desde una fecha, paginando: Binance da 1500 por request."""
    hasta = hasta or datetime.now(timezone.utc)
    out: List[List] = []
    cursor = int(desde.timestamp() * 1000)
    fin = int(hasta.timestamp() * 1000)

    while cursor < fin:
        try:
            r = requests.get(f"{BINANCE_REST}/fapi/v1/klines", params={
                "symbol": symbol, "interval": intervalo,
                "startTime": cursor, "limit": 1500,
            }, timeout=30)
            r.raise_for_status()
            lote = r.json()
        except Exception as e:  # noqa: BLE001
            print(f"  ! klines {symbol} {intervalo}: {e}", file=sys.stderr)
            break

        if not lote:
            break
        out.extend(lote)
        ultimo = int(lote[-1][0])
        if ultimo <= cursor:
            break
        cursor = ultimo + 1
        time.sleep(0.25)

    return out


def sma(valores: List[float], periodos: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(valores)
    acum = 0.0
    for i, v in enumerate(valores):
        acum += v
        if i >= periodos:
            acum -= valores[i - periodos]
        if i >= periodos - 1:
            out[i] = acum / periodos
    return out


def ema(valores: List[float], periodos: int) -> List[Optional[float]]:
    """EMA clásica, sembrada con la SMA de los primeros `periodos`."""
    out: List[Optional[float]] = [None] * len(valores)
    if len(valores) < periodos:
        return out
    k = 2 / (periodos + 1)
    actual = sum(valores[:periodos]) / periodos
    out[periodos - 1] = actual
    for i in range(periodos, len(valores)):
        actual = valores[i] * k + actual * (1 - k)
        out[i] = actual
    return out


def true_range(velas: List[List]) -> List[Optional[float]]:
    out: List[Optional[float]] = [None]
    for i in range(1, len(velas)):
        try:
            alto, bajo = float(velas[i][2]), float(velas[i][3])
            cierre_prev = float(velas[i - 1][4])
        except (IndexError, TypeError, ValueError):
            out.append(None)
            continue
        out.append(max(alto - bajo, abs(alto - cierre_prev), abs(bajo - cierre_prev)))
    return out


def atr(velas: List[List], periodos: int = PERIODOS_ATR) -> List[Optional[float]]:
    tr = true_range(velas)
    out: List[Optional[float]] = [None] * len(velas)
    ventana: List[float] = []
    for i, v in enumerate(tr):
        if v is None:
            continue
        ventana.append(v)
        if len(ventana) > periodos:
            ventana.pop(0)
        if len(ventana) == periodos:
            out[i] = sum(ventana) / periodos
    return out


def adx(velas: List[List], periodos: int = PERIODOS_ADX) -> List[Optional[float]]:
    """
    ADX de Wilder, con suavizado simple en vez del recursivo.

    La diferencia con el ADX del libro es de centésimas y acá lo que importa
    es la DISTRIBUCIÓN, no el valor exacto: si el 20% del tiempo está sobre 25
    o sobre 24,7 no cambia la decisión.
    """
    n = len(velas)
    out: List[Optional[float]] = [None] * n
    if n < periodos * 2 + 2:
        return out

    dm_mas, dm_menos, tr = [], [], []
    for i in range(1, n):
        try:
            alto, bajo = float(velas[i][2]), float(velas[i][3])
            alto_p, bajo_p = float(velas[i - 1][2]), float(velas[i - 1][3])
            cierre_p = float(velas[i - 1][4])
        except (IndexError, TypeError, ValueError):
            dm_mas.append(0.0); dm_menos.append(0.0); tr.append(0.0)
            continue

        subida, bajada = alto - alto_p, bajo_p - bajo
        dm_mas.append(subida if (subida > bajada and subida > 0) else 0.0)
        dm_menos.append(bajada if (bajada > subida and bajada > 0) else 0.0)
        tr.append(max(alto - bajo, abs(alto - cierre_p), abs(bajo - cierre_p)))

    dx: List[Optional[float]] = [None] * len(tr)
    for i in range(periodos - 1, len(tr)):
        suma_tr = sum(tr[i - periodos + 1:i + 1])
        if suma_tr <= 0:
            continue
        di_mas = 100 * sum(dm_mas[i - periodos + 1:i + 1]) / suma_tr
        di_menos = 100 * sum(dm_menos[i - periodos + 1:i + 1]) / suma_tr
        if (di_mas + di_menos) <= 0:
            continue
        dx[i] = 100 * abs(di_mas - di_menos) / (di_mas + di_menos)

    for i in range(periodos * 2 - 2, len(dx)):
        ventana = [v for v in dx[i - periodos + 1:i + 1] if v is not None]
        if len(ventana) == periodos:
            out[i + 1] = sum(ventana) / periodos
    return out


def clasificar(dist_pct: float, umbral: float) -> str:
    if dist_pct > umbral:
        return "alcista"
    if dist_pct < -umbral:
        return "bajista"
    return "lateral"


def analizar(symbol: str, intervalo: str, dias: int = 90,
             usar_ema: bool = False) -> Optional[Dict]:
    """Distancia a la media, vela por vela, más ATR, pendiente y ADX."""
    desde = datetime.now(timezone.utc) - timedelta(days=dias + 20)
    velas = klines(symbol, intervalo, desde)
    if len(velas) < PERIODOS_MEDIA + 30:
        return None

    cierres = []
    for v in velas:
        try:
            cierres.append(float(v[4]))
        except (IndexError, TypeError, ValueError):
            cierres.append(cierres[-1] if cierres else 0.0)

    medias = ema(cierres, PERIODOS_MEDIA) if usar_ema else sma(cierres, PERIODOS_MEDIA)
    atrs = atr(velas)
    adxs = adx(velas)

    corte = datetime.now(timezone.utc) - timedelta(days=dias)
    filas = []
    for i, v in enumerate(velas):
        m = medias[i]
        if m is None or m <= 0:
            continue
        t = datetime.fromtimestamp(int(v[0]) / 1000, tz=timezone.utc)
        if t < corte:
            continue

        dist = 100 * (cierres[i] - m) / m

        # Pendiente de la media en las últimas BARRAS_PENDIENTE velas,
        # normalizada por ATR: cuántos ATR se movió la media. Normalizar es lo
        # que hace comparable a BTC con SOL — y a BTC de hoy con BTC de hace
        # un año a otra volatilidad.
        pendiente_atr = None
        j = i - BARRAS_PENDIENTE
        if j >= 0 and medias[j] and atrs[i]:
            pendiente_atr = (m - medias[j]) / atrs[i]

        filas.append({
            "t": t,
            "cierre": cierres[i],
            "media": m,
            "dist_pct": dist,
            "atr_pct": (100 * atrs[i] / cierres[i]) if atrs[i] else None,
            "pendiente_atr": pendiente_atr,
            "adx": adxs[i],
        })

    return {"symbol": symbol, "intervalo": intervalo, "filas": filas}


def distribucion_atr(filas: List[Dict], multiplo: float) -> Dict[str, float]:
    """
    Distribución usando un umbral de `multiplo` × ATR en vez de un % fijo.

    La ventaja sobre el % fijo es que se ajusta solo: el umbral calibrado de
    cada símbolo resultó estar cerca de 1 ATR de su propio timeframe, así que
    un múltiplo de ATR da la misma distribución en BTC, ETH y SOL con un
    único parámetro. Y sigue dando la misma cuando la volatilidad del mercado
    cambia, que es lo que un % fijo no puede hacer.
    """
    usables = [f for f in filas if f.get("atr_pct")]
    if not usables:
        return {}
    conteo = {"alcista": 0, "bajista": 0, "lateral": 0}
    for f in usables:
        u = multiplo * f["atr_pct"]
        conteo[clasificar(f["dist_pct"], u)] += 1
    n = len(usables)
    return {k: round(100 * v / n, 1) for k, v in conteo.items()}


def con_histeresis(filas: List[Dict], entrada: float = 1.0,
                   salida: float = 0.7) -> Dict:
    """
    Clasifica con histéresis: entra con `entrada` ATR, vuelve con `salida`.

    El problema que resuelve: con un único umbral, una distancia que oscila
    alrededor de 1,0 ATR hace que el sesgo cambie de estado en cada vela. Eso
    no es información, es ruido con nombre — y en un filtro de dirección se
    traduce en señales que se habilitan y se bloquean alternadamente sin que
    el mercado haya hecho nada.

    La histéresis es path-dependent: el estado de esta vela depende del de la
    anterior, así que no se puede calcular con un percentil. Hay que recorrer
    la serie.

    La banda entre 0,7 y 1,0 ATR es "sostener lo que había": no confirma un
    sesgo nuevo ni cancela el viejo.
    """
    usables = [f for f in filas if f.get("atr_pct")]
    if not usables:
        return {}

    estado = "lateral"
    conteo = {"alcista": 0, "bajista": 0, "lateral": 0}
    cambios = 0
    historia = []

    for f in usables:
        atr_pct = f["atr_pct"]
        dist = f["dist_pct"]
        u_entrada, u_salida = entrada * atr_pct, salida * atr_pct

        anterior = estado
        if estado == "lateral":
            if dist >= u_entrada:
                estado = "alcista"
            elif dist <= -u_entrada:
                estado = "bajista"
        elif estado == "alcista":
            # Vuelve a lateral sólo por debajo del umbral de salida. Y puede
            # cruzar directo a bajista si el movimiento es grande: pasar por
            # lateral primero retrasaría el cambio una vela sin motivo.
            if dist <= -u_entrada:
                estado = "bajista"
            elif dist < u_salida:
                estado = "lateral"
        else:  # bajista
            if dist >= u_entrada:
                estado = "alcista"
            elif dist > -u_salida:
                estado = "lateral"

        if estado != anterior:
            cambios += 1
        conteo[estado] += 1
        historia.append({"t": f["t"], "estado": estado, "dist_atr": dist / atr_pct})

    n = len(usables)
    dias = (usables[-1]["t"] - usables[0]["t"]).total_seconds() / 86400
    semanas = max(dias / 7, 0.01)

    return {
        "distribucion": {k: round(100 * v / n, 1) for k, v in conteo.items()},
        "cambios": cambios,
        "cambios_por_semana": round(cambios / semanas, 1),
        "historia": historia,
    }


def sin_histeresis(filas: List[Dict], multiplo: float = 1.0) -> Dict:
    """Lo mismo con un solo umbral, para comparar los cambios de estado."""
    usables = [f for f in filas if f.get("atr_pct")]
    if not usables:
        return {}

    conteo = {"alcista": 0, "bajista": 0, "lateral": 0}
    cambios = 0
    anterior = None

    for f in usables:
        estado = clasificar(f["dist_pct"], multiplo * f["atr_pct"])
        if anterior is not None and estado != anterior:
            cambios += 1
        anterior = estado
        conteo[estado] += 1

    n = len(usables)
    dias = (usables[-1]["t"] - usables[0]["t"]).total_seconds() / 86400
    semanas = max(dias / 7, 0.01)

    return {
        "distribucion": {k: round(100 * v / n, 1) for k, v in conteo.items()},
        "cambios": cambios,
        "cambios_por_semana": round(cambios / semanas, 1),
    }


def fuerte_con_histeresis(filas: List[Dict], entrada: float = 1.0,
                          salida: float = 0.8) -> Dict:
    """Tendencia fuerte con histéresis, sobre la pendiente normalizada."""
    usables = [f for f in filas if f.get("pendiente_atr") is not None]
    if not usables:
        return {}

    fuerte = False
    n_fuerte = 0
    cambios = 0
    for f in usables:
        v = abs(f["pendiente_atr"])
        antes = fuerte
        if fuerte:
            if v < salida:
                fuerte = False
        else:
            if v >= entrada:
                fuerte = True
        if fuerte != antes:
            cambios += 1
        if fuerte:
            n_fuerte += 1

    n = len(usables)
    dias = (usables[-1]["t"] - usables[0]["t"]).total_seconds() / 86400
    semanas = max(dias / 7, 0.01)
    return {
        "pct_tiempo": round(100 * n_fuerte / n, 1),
        "cambios": cambios,
        "cambios_por_semana": round(cambios / semanas, 1),
    }


def fuerte_sin_histeresis(filas: List[Dict], umbral: float = 1.0) -> Dict:
    usables = [f for f in filas if f.get("pendiente_atr") is not None]
    if not usables:
        return {}
    cambios, anterior, n_fuerte = 0, None, 0
    for f in usables:
        est = abs(f["pendiente_atr"]) >= umbral
        if anterior is not None and est != anterior:
            cambios += 1
        anterior = est
        if est:
            n_fuerte += 1
    n = len(usables)
    dias = (usables[-1]["t"] - usables[0]["t"]).total_seconds() / 86400
    semanas = max(dias / 7, 0.01)
    return {
        "pct_tiempo": round(100 * n_fuerte / n, 1),
        "cambios": cambios,
        "cambios_por_semana": round(cambios / semanas, 1),
    }


def distribucion(filas: List[Dict], umbral: float) -> Dict[str, float]:
    n = len(filas)
    if not n:
        return {}
    conteo = {"alcista": 0, "bajista": 0, "lateral": 0}
    for f in filas:
        conteo[clasificar(f["dist_pct"], umbral)] += 1
    return {k: round(100 * v / n, 1) for k, v in conteo.items()}


def umbral_para_lateral(filas: List[Dict], objetivo: float = 40.0) -> Tuple[float, float]:
    """
    El umbral que deja `objetivo`% del tiempo en lateral.

    Se busca sobre el percentil de |dist|, que es exacto: el umbral que deja
    el 40% del tiempo en lateral es el percentil 40 de la distancia absoluta.
    No hace falta iterar.
    """
    distancias = sorted(abs(f["dist_pct"]) for f in filas)
    if not distancias:
        return (UMBRAL_ACTUAL, 0.0)
    idx = min(int(len(distancias) * objetivo / 100), len(distancias) - 1)
    u = distancias[idx]
    return (round(u, 3), distribucion(filas, u)["lateral"])


def pct_sobre(filas: List[Dict], campo: str, umbral: float) -> float:
    vals = [abs(f[campo]) for f in filas if f.get(campo) is not None]
    if not vals:
        return 0.0
    return round(100 * sum(1 for v in vals if v >= umbral) / len(vals), 1)


def umbral_para_pct(filas: List[Dict], campo: str,
                    objetivo: float = 20.0) -> Tuple[float, float]:
    """El umbral de `campo` que deja `objetivo`% del tiempo por encima."""
    vals = sorted((abs(f[campo]) for f in filas if f.get(campo) is not None),
                  reverse=True)
    if not vals:
        return (0.0, 0.0)
    idx = min(int(len(vals) * objetivo / 100), len(vals) - 1)
    u = vals[idx]
    return (round(u, 3), pct_sobre(filas, campo, u))


def ejemplos_que_cambian(filas: List[Dict], actual: float, nuevo: float,
                         cuantos: int = 3) -> List[Dict]:
    """
    Fechas donde la clasificación cambia entre los dos umbrales.

    Se eligen repartidos en el tiempo y no los primeros: tres ejemplos del
    mismo día no muestran nada sobre 90 días.
    """
    cambios = []
    for f in filas:
        a, b = clasificar(f["dist_pct"], actual), clasificar(f["dist_pct"], nuevo)
        if a != b:
            cambios.append({
                "fecha": f["t"].strftime("%Y-%m-%d %H:%M"),
                "cierre": round(f["cierre"], 2),
                "media": round(f["media"], 2),
                "dist_pct": round(f["dist_pct"], 3),
                "antes": a, "despues": b,
            })
    if not cambios:
        return []

    paso = max(1, len(cambios) // cuantos)
    return cambios[::paso][:cuantos]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dias", type=int, default=90)
    ap.add_argument("--objetivo-lateral", type=float, default=40.0)
    ap.add_argument("--objetivo-fuerte", type=float, default=20.0)
    ap.add_argument("--ema", action="store_true",
                    help="usar EMA50 en vez de SMA50")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    simbolos = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
    salida: Dict = {"dias": args.dias, "media": "EMA50" if args.ema else "SMA50",
                    "umbral_actual_pct": UMBRAL_ACTUAL, "resultados": {}}

    print(f"CALIBRACIÓN DEL SESGO · {args.dias} días · "
          f"{'EMA50' if args.ema else 'SMA50'} · umbral actual ±{UMBRAL_ACTUAL}%")
    print()

    for symbol in simbolos:
        for intervalo in ("1h", "4h"):
            d = analizar(symbol, intervalo, args.dias, usar_ema=args.ema)
            if not d or not d["filas"]:
                print(f"{symbol} {intervalo}: sin datos suficientes")
                continue

            filas = d["filas"]
            actual = distribucion(filas, UMBRAL_ACTUAL)
            u_nuevo, lateral_nuevo = umbral_para_lateral(filas, args.objetivo_lateral)
            nuevo = distribucion(filas, u_nuevo)

            clave = f"{symbol} {intervalo}"
            salida["resultados"][clave] = {
                "n_velas": len(filas),
                "umbral_actual": {"umbral_pct": UMBRAL_ACTUAL, **actual},
                "umbral_propuesto": {"umbral_pct": u_nuevo, **nuevo},
                "atr_medio_pct": round(
                    sum(f["atr_pct"] for f in filas if f["atr_pct"]) /
                    max(1, sum(1 for f in filas if f["atr_pct"])), 3),
            }

            print(f"── {clave} · {len(filas)} velas "
                  f"· ATR medio {salida['resultados'][clave]['atr_medio_pct']}%")
            print(f"   umbral ±{UMBRAL_ACTUAL}%  (actual)    "
                  f"alcista {actual['alcista']:>5.1f}%  "
                  f"bajista {actual['bajista']:>5.1f}%  "
                  f"LATERAL {actual['lateral']:>5.1f}%")
            print(f"   umbral ±{u_nuevo}%  (propuesto) "
                  f"alcista {nuevo['alcista']:>5.1f}%  "
                  f"bajista {nuevo['bajista']:>5.1f}%  "
                  f"LATERAL {nuevo['lateral']:>5.1f}%")

            if intervalo == "4h":
                # Tendencia fuerte: las dos definiciones.
                u_pend, pct_pend = umbral_para_pct(
                    filas, "pendiente_atr", args.objetivo_fuerte)
                u_adx, pct_adx = umbral_para_pct(filas, "adx", args.objetivo_fuerte)

                salida["resultados"][clave]["tendencia_fuerte"] = {
                    "pendiente_ema_atr": {
                        "umbral": u_pend, "pct_tiempo": pct_pend,
                        "barras": BARRAS_PENDIENTE,
                        "pct_con_umbral_1_0": pct_sobre(filas, "pendiente_atr", 1.0),
                    },
                    "adx": {
                        "umbral": u_adx, "pct_tiempo": pct_adx,
                        "pct_con_umbral_25": pct_sobre(filas, "adx", 25.0),
                    },
                }
                print(f"   tendencia fuerte 4h:")
                print(f"     pendiente EMA50/{BARRAS_PENDIENTE} barras en ATR "
                      f"≥ {u_pend}  ->  {pct_pend}% del tiempo"
                      f"   (con ≥1.0: {pct_sobre(filas, 'pendiente_atr', 1.0)}%)")
                print(f"     ADX(14) ≥ {u_adx}  ->  {pct_adx}% del tiempo"
                      f"   (con ≥25: {pct_sobre(filas, 'adx', 25.0)}%)")

            # Umbral en múltiplos de ATR: un parámetro para todos.
            por_atr = {m: distribucion_atr(filas, m)
                       for m in (0.8, 1.0, 1.2)}
            salida["resultados"][clave]["por_atr"] = por_atr
            print("   umbral en ATR del propio timeframe:")
            for m, dd in por_atr.items():
                if dd:
                    print(f"     {m}x ATR   alcista {dd['alcista']:>5.1f}%  "
                          f"bajista {dd['bajista']:>5.1f}%  "
                          f"LATERAL {dd['lateral']:>5.1f}%")

            # Histéresis: lo aprobado es 1,0 ATR de entrada y 0,7 de salida.
            sin_h = sin_histeresis(filas, 1.0)
            con_h = con_histeresis(filas, 1.0, 0.7)
            if sin_h and con_h:
                salida["resultados"][clave]["histeresis"] = {
                    "sin": {k: v for k, v in sin_h.items()},
                    "con": {k: v for k, v in con_h.items() if k != "historia"},
                }
                ds, dc = sin_h["distribucion"], con_h["distribucion"]
                print("   histéresis del sesgo (entra 1.0 ATR, vuelve 0.7):")
                print(f"     sin  alcista {ds['alcista']:>5.1f}%  "
                      f"bajista {ds['bajista']:>5.1f}%  "
                      f"LATERAL {ds['lateral']:>5.1f}%   "
                      f"cambios/sem {sin_h['cambios_por_semana']:>5.1f}")
                print(f"     con  alcista {dc['alcista']:>5.1f}%  "
                      f"bajista {dc['bajista']:>5.1f}%  "
                      f"LATERAL {dc['lateral']:>5.1f}%   "
                      f"cambios/sem {con_h['cambios_por_semana']:>5.1f}"
                      f"   (-{100 * (1 - con_h['cambios_por_semana'] / max(sin_h['cambios_por_semana'], 0.01)):.0f}%)")

            if intervalo == "4h":
                fs = fuerte_sin_histeresis(filas, 1.0)
                fc = fuerte_con_histeresis(filas, 1.0, 0.8)
                if fs and fc:
                    salida["resultados"][clave]["histeresis_fuerte"] = {
                        "sin": fs, "con": fc}
                    print("   histéresis de tendencia fuerte "
                          "(entra 1.0, sale 0.8):")
                    print(f"     sin  {fs['pct_tiempo']:>5.1f}% del tiempo   "
                          f"cambios/sem {fs['cambios_por_semana']:>5.1f}")
                    print(f"     con  {fc['pct_tiempo']:>5.1f}% del tiempo   "
                          f"cambios/sem {fc['cambios_por_semana']:>5.1f}"
                          f"   (-{100 * (1 - fc['cambios_por_semana'] / max(fs['cambios_por_semana'], 0.01)):.0f}%)")

            ejemplos = ejemplos_que_cambian(filas, UMBRAL_ACTUAL, u_nuevo)
            if ejemplos:
                salida["resultados"][clave]["ejemplos"] = ejemplos
                print(f"   cambian de clasificación ({len(ejemplos)} de muestra):")
                for e in ejemplos:
                    print(f"     {e['fecha']}  cierre {e['cierre']:>11,.2f}  "
                          f"media {e['media']:>11,.2f}  "
                          f"dist {e['dist_pct']:>+7.3f}%  "
                          f"{e['antes']} -> {e['despues']}")
            print()

    if args.json:
        print(json.dumps(salida, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
