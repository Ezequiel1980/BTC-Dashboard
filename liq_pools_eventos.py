#!/usr/bin/env python3
"""
Modelo de pools por EVENTOS: cada pool nace en una vela y muere cuando el
precio lo atraviesa.

EN QUÉ SE DIFERENCIA DEL MODELO ACTUAL
--------------------------------------
El modelo actual ("cohortes") reparte el interés abierto nuevo de cada vela
entre apalancamientos, calcula los niveles de liquidación y después aplica un
decay exponencial por tiempo: un pool de hace tres días pesa menos que uno de
hoy, sin importar qué hizo el precio en el medio.

Este modelo no usa decay. Un pool vale lo mismo el día cinco que el día uno,
y deja de valer de golpe cuando el precio lo toca. La diferencia es
conceptual: el decay dice "las posiciones viejas probablemente se cerraron",
y esto dice "las posiciones siguen ahí hasta que algo las saque".

Las dos son suposiciones. Cuál se parece más a la realidad es exactamente lo
que hay que medir, y para eso están los dos corriendo en paralelo.

CÓMO NACE UN POOL
-----------------
Por vela de 5m y por símbolo:

  1. ΔOI > 0 → se abrieron posiciones. El notional nuevo es ΔOI × VWAP.
  2. Se reparte long/short con dos señales combinadas:
       - el delta taker de la vela (buy − sell), que dice quién fue agresor;
       - el long/short ratio medido de la cuenta, que dice cómo está parado
         el mercado.
  3. Para cada apalancamiento (10/25/50/100) con su peso, se calcula el
     precio de liquidación con el margen de mantenimiento.
  4. Nace un pool por (vela, apalancamiento, lado).

  ΔOI < 0 → se cerraron posiciones. Se reducen los pools vivos
  proporcionalmente a su tamaño, empezando por los más viejos.

CÓMO MUERE
----------
Cuando el high o el low de una vela posterior cruza su nivel. Se marca como
liquidado, se guarda el evento con la vela en que pasó, y deja de dibujarse
desde ahí.

Guardar el evento es lo que hace que este modelo sirva para el scorecard de
barridos: cada muerte es un barrido observado, con su precio, su tamaño y su
momento exacto.

SÓLO DATO MEDIDO
----------------
Se usa únicamente el tramo con interés abierto real de Binance (30 días de
retención). Nada de estimar aperturas desde el volumen: ese relleno existe en
el modelo de cohortes para que el mapa no quede corto, y acá se prefiere un
mapa más corto a un mapa inventado.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("pools-eventos")

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
BINANCE_REST = "https://fapi.binance.com"

MODEL_VERSION = "eventos-1"

# Apalancamientos y su peso en el reparto del OI nuevo. Mismos valores que el
# mapa denso: el retail se concentra en apalancamiento alto.
LEVERAGES: Dict[int, float] = {10: 0.30, 25: 0.30, 50: 0.25, 100: 0.15}

# Margen de mantenimiento. El exacto depende del tier de notional; 0,4% es el
# tier 1 de BTCUSDT y la diferencia con los otros tiers mueve el nivel de
# liquidación menos que el ancho de una celda del mapa.
MMR = float(os.environ.get("LIQ_EVENTOS_MMR", "0.004"))

# Cuántas velas de 5m se piden. 1500 es el máximo de Binance por request y
# son 5,2 días; con paginación se cubre toda la ventana.
LIMITE_KLINES = 1500

# Ventana máxima de `openInterestHist`. Medido contra la API el 2026-10-16:
# con `period=5m`, un startTime de 29 días atrás responde 200 y uno de 30
# días devuelve 400 con código -1130 ("parameter 'startTime' is invalid").
#
# Se clampea a 28 y no a 29 porque el borde se mueve mientras el script corre:
# una corrida de los 12 símbolos tarda minutos, y el límite es relativo al
# momento de cada request. Un día de margen evita que los últimos símbolos
# fallen por haber empezado tarde.
#
# No es lo mismo que el límite de 30 días del heatmap de 4h: ahí la retención
# alcanza justo, y acá la granularidad de 5m la recorta.
DIAS_MAXIMOS = int(os.environ.get("LIQ_EVENTOS_DIAS_MAX", "28"))

# Cuánto peso tiene el delta taker contra el long/short ratio al repartir.
# 0,6 al taker porque es de la vela y el ratio es de la cuenta entera: el
# taker dice qué pasó en estos 5 minutos, el ratio cómo viene el mes.
PESO_TAKER = float(os.environ.get("LIQ_EVENTOS_PESO_TAKER", "0.6"))

# Pools por debajo de esta fracción del mayor se descartan al guardar. Sin
# esto el archivo lleva decenas de miles de pools de 20 USD que no cambian
# ninguna decisión.
MIN_FRACCION = float(os.environ.get("LIQ_EVENTOS_MIN_FRACCION", "0.002"))

HILOS = 4


# ── Datos ──────────────────────────────────────────────────────────────────

def _get(ruta: str, params: Dict, intentos: int = 3) -> Optional[Dict]:
    for i in range(intentos):
        try:
            r = requests.get(f"{BINANCE_REST}{ruta}", params=params, timeout=30)
            if r.status_code == 429:
                time.sleep(2 * (i + 1))
                continue
            r.raise_for_status()
            return r.json()
        except Exception as e:  # noqa: BLE001
            if i == intentos - 1:
                logger.warning(f"{ruta} {params.get('symbol','')}: {e}")
            else:
                time.sleep(1 + i)
    return None


def klines_5m(symbol: str, desde: datetime) -> List[List]:
    """Velas de 5m desde una fecha, paginando."""
    out: List[List] = []
    cursor = int(desde.timestamp() * 1000)
    fin = int(datetime.now(timezone.utc).timestamp() * 1000)

    while cursor < fin:
        lote = _get("/fapi/v1/klines", {
            "symbol": symbol, "interval": "5m",
            "startTime": cursor, "limit": LIMITE_KLINES,
        })
        if not lote:
            break
        out.extend(lote)
        ultimo = int(lote[-1][0])
        if ultimo <= cursor:
            break
        cursor = ultimo + 1
        if len(lote) < LIMITE_KLINES:
            break
        time.sleep(0.2)
    return out


def _serie_hacia_atras(ruta: str, symbol: str, campo: str,
                       desde: datetime, por_pagina: int = 500) -> Dict[int, float]:
    """
    Serie de los endpoints `/futures/data/*`, paginada HACIA ATRÁS.

    Estos endpoints ignoran `startTime` para posicionarse: devuelven las
    últimas `limit` muestras del rango, terminando en ahora. Verificado el
    2026-10-16 con `period=5m`:

        startTime=-28d, limit=500          -> 10-14 11:00 .. 10-16 04:35
        startTime=-28d, endTime=-20d, 500  -> 09-24 11:00 .. 09-26 04:35
        endTime=-20d, limit=500            -> 09-24 11:00 .. 09-26 04:35

    O sea: el que manda es `endTime`. Paginar hacia adelante incrementando
    `startTime` no avanza — devuelve siempre la misma ventana final, y la
    primera versión de esto se quedaba con 500 muestras (41,7 h) creyendo que
    cubría 28 días. Los pools nacían y morían dentro de ese tramo corto, lo
    que explicaba el "100% tocados antes de 24 h": no había pools más viejos
    que pudieran sobrevivir.

    Así que se camina hacia atrás: se pide la ventana que termina en `cursor`,
    se guarda, y `cursor` pasa a ser la muestra más vieja recibida.
    """
    out: Dict[int, float] = {}
    cursor = int(datetime.now(timezone.utc).timestamp() * 1000)
    piso = int(desde.timestamp() * 1000)
    paginas = 0

    while cursor > piso and paginas < 40:
        lote = _get(ruta, {
            "symbol": symbol, "period": "5m",
            "endTime": cursor, "limit": por_pagina,
        })
        paginas += 1
        if not lote:
            break

        mas_viejo = cursor
        nuevos = 0
        for fila in lote:
            try:
                t = int(fila["timestamp"])
                v = float(fila[campo])
            except (KeyError, TypeError, ValueError):
                continue
            if t < piso:
                continue
            if t not in out:
                nuevos += 1
            out[t] = v
            mas_viejo = min(mas_viejo, t)

        # Sin muestras nuevas o sin retroceder: no hay más historia hacia
        # atrás y seguir pidiendo sería un lazo.
        if mas_viejo >= cursor or nuevos == 0:
            break
        cursor = mas_viejo - 1
        time.sleep(0.2)

    return out


def oi_hist(symbol: str, desde: datetime) -> Dict[int, float]:
    """
    Interés abierto por vela de 5m, indexado por timestamp de apertura.

    El campo es `sumOpenInterest` —no `openInterest`, que pertenece a
    /fapi/v1/openInterest y da sólo el valor actual.
    """
    return _serie_hacia_atras("/futures/data/openInterestHist", symbol,
                              "sumOpenInterest", desde)


def ls_ratio(symbol: str, desde: datetime) -> Dict[int, float]:
    """
    Long/short ratio de cuentas top, por vela de 5m.

    El de POSICIONES y no el de cuentas: lo que importa para los pools es
    cuánto notional está de cada lado, no cuántas cuentas.
    """
    return _serie_hacia_atras("/futures/data/topLongShortPositionRatio",
                              symbol, "longShortRatio", desde)


# ── El modelo ──────────────────────────────────────────────────────────────

def precio_liquidacion(entrada: float, lado: str, lev: int) -> float:
    """
    Precio al que se liquida una posición, margen aislado.

        long  = entrada × (1 − 1/lev + MMR)
        short = entrada × (1 + 1/lev − MMR)

    El MMR acerca el nivel a la entrada: la posición se cierra cuando el
    margen restante baja del de mantenimiento, no cuando llega a cero.
    """
    if lado == "long":
        return entrada * (1 - 1 / lev + MMR)
    return entrada * (1 + 1 / lev - MMR)


def _reparto(delta_taker: float, volumen: float, ratio: Optional[float]) -> float:
    """
    Qué fracción del OI nuevo es de LONGS.

    Dos señales que se combinan:

      - El delta taker normalizado por el volumen de la vela. Si el 70% del
        volumen fue compra agresiva, la fracción long tira a 0,7.
      - El long/short ratio de posiciones, convertido a fracción.

    Si falta el ratio se usa sólo el taker; si falta el volumen, 50/50. El
    default de 0,5 es deliberadamente neutro: inventar un sesgo cuando no hay
    datos pondría pools de un lado que nadie observó.
    """
    frac_taker = 0.5
    if volumen > 0:
        # delta_taker va de -volumen a +volumen; se lleva a [0, 1].
        frac_taker = max(0.0, min(1.0, 0.5 + 0.5 * (delta_taker / volumen)))

    if ratio is None or ratio <= 0:
        return frac_taker

    frac_ratio = ratio / (1 + ratio)
    return PESO_TAKER * frac_taker + (1 - PESO_TAKER) * frac_ratio


def construir(symbol: str, dias: int = DIAS_MAXIMOS) -> Optional[Dict]:
    """
    Corre el modelo completo para un símbolo. Devuelve pools y métricas.

    El orden importa: se recorren las velas en orden cronológico, y en cada
    una primero se MATAN los pools que el precio atravesó y después nacen los
    nuevos. Al revés, un pool podría nacer y morir en su propia vela por el
    rango de esa misma vela, que es un artefacto: el nivel se calcula desde el
    VWAP de la vela, así que su propio rango no debería contarlo como tocado.
    """
    if dias > DIAS_MAXIMOS:
        logger.info(f"{symbol}: {dias} días pedidos, se clampea a "
                    f"{DIAS_MAXIMOS} (retención de openInterestHist)")
        dias = DIAS_MAXIMOS

    desde = datetime.now(timezone.utc) - timedelta(days=dias)

    velas = klines_5m(symbol, desde)
    if len(velas) < 50:
        logger.warning(f"{symbol}: sólo {len(velas)} velas de 5m")
        return None

    oi = oi_hist(symbol, desde)
    if not oi:
        logger.warning(f"{symbol}: sin interés abierto medido")
        return None

    ratios = ls_ratio(symbol, desde)

    # Sólo el tramo con OI medido: desde la primera vela que tiene dato.
    primer_oi = min(oi)
    velas = [v for v in velas if int(v[0]) >= primer_oi]
    if len(velas) < 50:
        logger.warning(f"{symbol}: el tramo con OI medido tiene {len(velas)} velas")
        return None

    # Cuánto cubrió de verdad. Se reporta siempre, porque las métricas de
    # vida de los pools dependen enteramente del largo de la ventana: con 42
    # horas, "100% tocados antes de 24 h" es casi tautológico.
    horas = (int(velas[-1][0]) - int(velas[0][0])) / 3600000
    logger.info(f"{symbol}: {len(velas)} velas, {len(oi)} muestras de OI, "
                f"ventana real {horas / 24:.1f} días de {dias} pedidos")

    vivos: List[Dict] = []
    muertos: List[Dict] = []
    oi_previo: Optional[float] = None

    nacidos_por_dia: Dict[str, int] = {}
    muertos_por_dia: Dict[str, int] = {}
    # Pools que desaparecieron por cierres (ΔOI < 0), no por barrido. Se
    # cuentan aparte porque son dos cosas distintas y la contabilidad tiene
    # que cerrar: nacidos = muertos + cerrados + vivos. Sin este contador la
    # primera corrida reportaba 31.520 nacidos contra 6.724 muertos y 588
    # vivos, y los 24.000 restantes no aparecían en ninguna parte.
    cerrados_por_oi = 0
    notional_cerrado = 0.0

    for v in velas:
        try:
            t = int(v[0])
            alto, bajo, cierre = float(v[2]), float(v[3]), float(v[4])
            volumen = float(v[5])
            quote = float(v[7])
            taker_buy_quote = float(v[10])
        except (IndexError, TypeError, ValueError):
            continue

        dia = datetime.fromtimestamp(t / 1000, tz=timezone.utc).strftime("%Y-%m-%d")

        # ── 1. Muertes: el precio atravesó el nivel ──────────────────────
        siguen: List[Dict] = []
        for p in vivos:
            cruzado = (bajo <= p["precio"] <= alto)
            if cruzado:
                p["muerto_en"] = t
                p["velas_vivo"] = (t - p["nacido_en"]) // 300000
                muertos.append(p)
                muertos_por_dia[dia] = muertos_por_dia.get(dia, 0) + 1
            else:
                siguen.append(p)
        vivos = siguen

        # ── 2. ΔOI ───────────────────────────────────────────────────────
        oi_actual = oi.get(t)
        if oi_actual is None:
            oi_previo = oi_previo if oi_previo is not None else None
            continue
        if oi_previo is None:
            oi_previo = oi_actual
            continue

        delta = oi_actual - oi_previo
        # El OI de referencia para la fracción es el ANTERIOR al cambio: es
        # contra ese stock que se mide qué porcentaje se cerró.
        oi_previo_para_fraccion = oi_previo
        oi_previo = oi_actual

        if delta > 0:
            # VWAP de la vela: quote / base. Es el precio al que se abrieron
            # las posiciones de esta vela, mejor que el cierre — una vela de
            # rango grande no abrió todo en su último tick.
            vwap = (quote / volumen) if volumen > 0 else cierre
            notional_nuevo = delta * vwap

            taker_sell_quote = quote - taker_buy_quote
            frac_long = _reparto(taker_buy_quote - taker_sell_quote, quote,
                                 ratios.get(t))

            for lev, peso in LEVERAGES.items():
                for lado, frac in (("long", frac_long), ("short", 1 - frac_long)):
                    tam = notional_nuevo * peso * frac
                    if tam <= 0:
                        continue
                    vivos.append({
                        "nacido_en": t,
                        "precio": round(precio_liquidacion(vwap, lado, lev), 8),
                        "entrada": round(vwap, 8),
                        "lado": lado,
                        "nivel": f"x{lev}",
                        "notional_usd": round(tam, 2),
                    })
                    nacidos_por_dia[dia] = nacidos_por_dia.get(dia, 0) + 1

        elif delta < 0:
            # Cierres: se reduce el libro en la MISMA FRACCIÓN en que cayó el
            # interés abierto.
            #
            # La primera versión calculaba `cerrar = |ΔOI| × vwap` —un
            # notional absoluto— y lo comparaba contra la suma de los pools
            # vivos. Los dos números no son comparables: el libro de pools
            # sólo acumula los INCREMENTOS de OI de la ventana (~2,9 M USD en
            # ETH), mientras que el OI en pie es tres órdenes de magnitud
            # mayor (~5.500 M). Cualquier caída de OI con sentido excedía el
            # libro entero, la fracción se clampeaba a 1,0 y el libro se
            # borraba completo: 24 veces en ETH y 29 en SOL en 7 días.
            #
            # El síntoma era que ETH quedaba con 8 pools vivos y SOL con
            # 1.100 habiendo nacido una cantidad parecida. `vivos` no medía
            # los pools vivos: medía los nacidos desde el último borrado.
            #
            # Dividir por el OI previo es dimensionalmente correcto —fracción
            # contra fracción— y no puede pasar de 1 salvo que el OI se vaya
            # a cero.
            fraccion = min(1.0, abs(delta) / oi_previo_para_fraccion)                 if oi_previo_para_fraccion > 0 else 0.0
            if fraccion > 0 and vivos:
                total_vivo = sum(p["notional_usd"] for p in vivos)
                notional_cerrado += total_vivo * fraccion
                for p in vivos:
                    p["notional_usd"] = round(
                        p["notional_usd"] * (1 - fraccion), 2)
                antes = len(vivos)
                vivos = [p for p in vivos if p["notional_usd"] > 1]
                cerrados_por_oi += antes - len(vivos)

    ultimo_precio = float(velas[-1][4])
    return _resumir(symbol, velas, vivos, muertos, nacidos_por_dia,
                    muertos_por_dia, ultimo_precio, dias,
                    cerrados_por_oi, notional_cerrado)


def _resumir(symbol, velas, vivos, muertos, nacidos_por_dia, muertos_por_dia,
             precio, dias, cerrados_por_oi=0, notional_cerrado=0.0) -> Dict:
    """Agrupa, poda y calcula las métricas del modelo."""
    # Agrupar pools vivos por (precio redondeado, lado, nivel): el modelo
    # genera uno por vela y sin agrupar serían 8.640 por día.
    agrupados: Dict[Tuple, Dict] = {}
    for p in vivos:
        clave = (round(p["precio"], 6), p["lado"], p["nivel"])
        g = agrupados.get(clave)
        if g:
            g["notional_usd"] += p["notional_usd"]
            g["cohortes"] += 1
            g["nacido_en"] = min(g["nacido_en"], p["nacido_en"])
        else:
            agrupados[clave] = {**p, "cohortes": 1}

    lista = sorted(agrupados.values(), key=lambda x: -x["notional_usd"])
    if lista:
        tope = lista[0]["notional_usd"]
        lista = [p for p in lista if p["notional_usd"] >= tope * MIN_FRACCION]

    for p in lista:
        p["distancia_pct"] = round(100 * (p["precio"] - precio) / precio, 4)
        p["medido"] = True

    # ── Métricas ──────────────────────────────────────────────────────────
    n_dias = max(len(set(nacidos_por_dia) | set(muertos_por_dia)), 1)
    vidas = [p["velas_vivo"] for p in muertos if p.get("velas_vivo") is not None]
    vidas.sort()

    # % tocados antes de 24 h: 288 velas de 5m.
    antes_24h = sum(1 for v in vidas if v <= 288)
    total_resueltos = len(vidas)

    distancias = [abs(p["distancia_pct"]) for p in lista]

    return {
        "symbol": symbol,
        "model_version": MODEL_VERSION,
        "generado_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "precio": precio,
        "dias": dias,
        "velas": len(velas),
        "desde": datetime.fromtimestamp(int(velas[0][0]) / 1000,
                                        tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pools": lista[:500],
        "pools_totales": len(agrupados),
        "metricas": {
            "nacidos": sum(nacidos_por_dia.values()),
            "muertos": sum(muertos_por_dia.values()),
            # Cerrados por ΔOI negativo: el precio nunca los tocó, las
            # posiciones se cerraron. No son barridos y no entran al
            # scorecard.
            "cerrados_por_oi": cerrados_por_oi,
            "notional_cerrado_usd": round(notional_cerrado, 2),
            # La contabilidad tiene que cerrar. Si no cierra, algún pool se
            # está perdiendo en el camino.
            "cuadra": (sum(nacidos_por_dia.values())
                       == sum(muertos_por_dia.values()) + cerrados_por_oi
                       + len(vivos)),
            "nacidos_por_dia": round(sum(nacidos_por_dia.values()) / n_dias, 1),
            "muertos_por_dia": round(sum(muertos_por_dia.values()) / n_dias, 1),
            "vivos_ahora": len(vivos),
            "vivos_agrupados": len(agrupados),
            # Vida media en HORAS, que es más legible que en velas de 5m.
            "vida_media_h": round(vidas[len(vidas) // 2] * 5 / 60, 2) if vidas else None,
            "vida_promedio_h": round(sum(vidas) / len(vidas) * 5 / 60, 2) if vidas else None,
            "pct_tocados_antes_24h": round(100 * antes_24h / total_resueltos, 1)
            if total_resueltos else None,
            "distancia_media_pct": round(sum(distancias) / len(distancias), 3)
            if distancias else None,
            "distancia_mediana_pct": round(sorted(distancias)[len(distancias) // 2], 3)
            if distancias else None,
        },
        # Los barridos: cada muerte es un nivel que el precio atravesó, con su
        # tamaño y su momento. Es el insumo del scorecard.
        "barridos": [
            {
                "t": datetime.fromtimestamp(p["muerto_en"] / 1000,
                                            tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "precio": p["precio"],
                "lado": p["lado"],
                "nivel": p["nivel"],
                "notional_usd": p["notional_usd"],
                "velas_vivo": p.get("velas_vivo"),
            }
            for p in sorted(muertos, key=lambda x: -x["notional_usd"])[:2000]
        ],
    }


def correr(symbol: str, dias: int = DIAS_MAXIMOS) -> Optional[Dict]:
    try:
        d = construir(symbol, dias)
    except Exception as e:  # noqa: BLE001
        logger.error(f"{symbol}: {e!r}")
        return None
    if not d:
        return None

    ruta = DATA_DIR / f"liq_pools_eventos_{symbol}.json"
    try:
        tmp = ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, ruta)
        os.chmod(ruta, 0o644)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo guardar {ruta.name}: {e}")

    m = d["metricas"]
    logger.info(
        f"{symbol}: {m['nacidos']} nacidos, {m['muertos']} muertos, "
        f"{m['vivos_agrupados']} vivos agrupados · "
        f"vida media {m['vida_media_h']}h · "
        f"{m['pct_tocados_antes_24h']}% tocados <24h · "
        f"dist mediana {m['distancia_mediana_pct']}%"
    )
    return d


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=None,
                    help="lista separada por comas; por defecto, la whitelist")
    ap.add_argument("--dias", type=int, default=DIAS_MAXIMOS)
    args = ap.parse_args()

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    if args.symbols:
        simbolos = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    else:
        from signals.universo import WHITELIST
        simbolos = list(WHITELIST)

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=HILOS) as pool:
        resultados = list(pool.map(lambda s: correr(s, args.dias), simbolos))

    ok = sum(1 for r in resultados if r)
    indice = {
        "generado_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "model_version": MODEL_VERSION,
        "symbols": [
            {"symbol": r["symbol"], **r["metricas"]}
            for r in resultados if r
        ],
    }
    try:
        (DATA_DIR / "liq_pools_eventos_index.json").write_text(
            json.dumps(indice, ensure_ascii=False, indent=1), encoding="utf-8")
        os.chmod(DATA_DIR / "liq_pools_eventos_index.json", 0o644)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"índice: {e}")

    logger.info(f"{ok}/{len(simbolos)} símbolos en {time.time() - t0:.0f}s")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
