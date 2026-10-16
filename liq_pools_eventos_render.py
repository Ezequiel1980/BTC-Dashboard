#!/usr/bin/env python3
"""
Convierte los pools del modelo por eventos al formato de segmentos que ya
dibuja el heatmap denso.

POR QUÉ REUSAR EL FORMATO EN VEZ DE HACER OTRO RENDERER
-------------------------------------------------------
El mapa actual dibuja bloques: `heatmapPrimitive.js` ya tiene recorte al
viewport, agregación por pixel, run-length y LUT de color, y es lo que hace
que 1.500 columnas × 200 filas se muevan fluido. Emitir los pools por eventos
en el MISMO formato —`[fila, col_inicio, col_fin, valor]`— hace que el modelo
nuevo se dibuje con bloques sin tocar una línea del renderer.

La alternativa era un primitive nuevo. Eso significaría reimplementar el
recorte y la agregación, y tener dos caminos de dibujo que se desincronizan
en el primer cambio de paleta.

LA DIFERENCIA QUE SÍ IMPORTA: EL SEGMENTO ES LA VIDA DEL POOL
-------------------------------------------------------------
En el mapa de cohortes un segmento es "este nivel pesa esto desde esta
columna", y el peso decae hacia la derecha. Acá un segmento es la VIDA de un
pool: nace en la columna de su vela y termina en la columna donde el precio lo
cruzó. Si nunca lo cruzó, llega al presente.

Por eso el bloque se ve como bloque: un pool que vivió seis horas ocupa 72
columnas de 5m con el mismo valor, en vez de un punto que se desvanece.

CELDAS DE 0,1%, NO DE UN MONTO FIJO
-----------------------------------
El mapa de cohortes usa celdas de precio absoluto (125 USD en BTC). Eso hace
que la misma configuración se vea distinta en BTC y en DOGE, y que en BTC a
80.000 una celda sea 0,16% mientras en BTC a 20.000 sería 0,63%.

Acá la celda es 0,1% del precio, así que una celda significa lo mismo en todos
los símbolos y en cualquier nivel de precio: con BTC a 82.000 son ~82 USD.
Los apalancamientos que caen en la misma celda se SUMAN, que es lo que
convierte cuatro líneas finas en una pared.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("eventos-render")

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ))

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))

MODEL_VERSION = "eventos-render-1"

# Ventana por timeframe, en horas. Son las que pidió Ezequiel: cada una
# muestra el tramo donde los pools de ese timeframe todavía dicen algo.
VENTANAS_H = {"5m": 12, "15m": 36, "1h": 120, "4h": 480}

# Minutos por columna de cada timeframe.
PASO_MIN = {"5m": 5, "15m": 15, "1h": 60, "4h": 240}

# Alto de una celda de precio, como fracción del precio. 0,1% en vez de un
# monto fijo: así una celda significa lo mismo en BTC y en DOGE.
CELDA_PCT = float(os.environ.get("LIQ_EVENTOS_CELDA_PCT", "0.001"))

# Rango vertical del mapa, como fracción del precio.
RANGO_PCT = float(os.environ.get("LIQ_EVENTOS_RANGO_PCT", "0.04"))

# Columnas que se proyecta un pool vivo más allá del presente. Mismo valor
# que el carril de extensión del gráfico.
COLUMNAS_EXTENSION = 6


def _cargar(symbol: str) -> Optional[Dict]:
    ruta = DATA_DIR / f"liq_pools_eventos_{symbol}.json"
    if not ruta.exists():
        logger.warning(f"falta {ruta.name} — corré liq_pools_eventos.py primero")
        return None
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"{ruta.name}: {e}")
        return None


def _ts(s: str) -> int:
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
               .replace(tzinfo=timezone.utc).timestamp() * 1000)


def _pools_con_vida(d: Dict) -> List[Dict]:
    """
    Todos los pools con su ventana de vida: los vivos y los muertos.

    Los dos hacen falta para el render. Un pool que murió hace tres horas
    explica por qué el precio rebotó ahí, y dibujar sólo los vivos deja el
    mapa sin el historial que uno quiere leer.
    """
    out: List[Dict] = []

    for p in d.get("pools") or []:
        out.append({
            "precio": p["precio"], "lado": p["lado"], "nivel": p["nivel"],
            "notional": p["notional_usd"],
            "nace": p.get("nacido_en") or 0,
            "muere": None,
        })

    for p in d.get("barridos") or []:
        muere = _ts(p["t"])
        out.append({
            "precio": p["precio"], "lado": p["lado"], "nivel": p["nivel"],
            "notional": p["notional_usd"],
            "nace": muere - (p.get("velas_vivo") or 0) * 300000,
            "muere": muere,
        })

    return out


def construir(symbol: str, timeframe: str) -> Optional[Dict]:
    """
    El mapa de un timeframe: precios, tiempos y segmentos por lado.

    Los segmentos salen en el formato `[fila, col_inicio, col_fin, valor]`,
    el mismo que lee `denseHeatmap.js`. Un pool produce UN segmento que va de
    su columna de nacimiento a la de su muerte — y los pools que caen en la
    misma fila y se solapan en el tiempo se suman columna por columna, que es
    lo que forma la pared.
    """
    d = _cargar(symbol)
    if not d:
        return None

    precio = d.get("precio")
    if not precio:
        return None

    paso_ms = PASO_MIN[timeframe] * 60 * 1000
    ventana_ms = VENTANAS_H[timeframe] * 3600 * 1000

    ahora = datetime.now(timezone.utc)
    # Las columnas se alinean al paso del timeframe para que coincidan con las
    # velas del gráfico: si no, cada bloque queda medio corrido.
    fin = int(ahora.timestamp() * 1000) // paso_ms * paso_ms
    inicio = fin - ventana_ms
    n_cols = int(ventana_ms // paso_ms) + 1

    # Filas de precio: celdas de CELDA_PCT alrededor del precio actual.
    alto_celda = precio * CELDA_PCT
    piso = precio * (1 - RANGO_PCT)
    techo = precio * (1 + RANGO_PCT)
    n_rows = max(int((techo - piso) / alto_celda) + 1, 2)
    prices = [round(piso + i * alto_celda, 8) for i in range(n_rows)]

    def fila_de(p: float) -> Optional[int]:
        if p < piso or p > techo:
            return None
        return min(int((p - piso) / alto_celda), n_rows - 1)

    def col_de(t: int) -> int:
        return int((t - inicio) // paso_ms)

    # Acumulador por (lado, fila, columna). Un dict y no una matriz densa:
    # con 480 columnas × 80 filas × 2 lados la matriz son 76.800 celdas y la
    # mayoría quedan en cero.
    acum: Dict[Tuple[str, int, int], float] = defaultdict(float)
    dentro = 0
    fuera_rango = 0
    fuera_ventana = 0

    for p in _pools_con_vida(d):
        f = fila_de(p["precio"])
        if f is None:
            fuera_rango += 1
            continue

        nace = p["nace"]
        # Un pool vivo llega al presente más la extensión; uno muerto termina
        # donde murió.
        muere = p["muere"] if p["muere"] else fin + COLUMNAS_EXTENSION * paso_ms

        if muere < inicio or nace > fin + COLUMNAS_EXTENSION * paso_ms:
            fuera_ventana += 1
            continue

        c0 = max(0, col_de(max(nace, inicio)))
        c1 = min(n_cols - 1 + COLUMNAS_EXTENSION, col_de(muere))
        if c1 < c0:
            continue

        for c in range(c0, c1 + 1):
            acum[(p["lado"], f, c)] += p["notional"]
        dentro += 1

    if not acum:
        logger.warning(f"{symbol} {timeframe}: sin pools en la ventana "
                       f"({fuera_rango} fuera de rango, "
                       f"{fuera_ventana} fuera de ventana)")
        return None

    # De celdas a segmentos: se juntan las columnas contiguas con el mismo
    # valor. Es lo que hace que un pool de seis horas sea un segmento y no 72.
    segments: Dict[str, List[List]] = {"long": [], "short": []}
    por_lado_fila: Dict[Tuple[str, int], List[Tuple[int, float]]] = defaultdict(list)
    for (lado, f, c), v in acum.items():
        por_lado_fila[(lado, f)].append((c, v))

    for (lado, f), celdas in por_lado_fila.items():
        celdas.sort()
        c_ini, valor = celdas[0]
        c_prev = c_ini
        for c, v in celdas[1:]:
            if c == c_prev + 1 and abs(v - valor) < valor * 1e-9:
                c_prev = c
                continue
            segments[lado].append([f, c_ini, c_prev, round(valor, 2)])
            c_ini, c_prev, valor = c, c, v
        segments[lado].append([f, c_ini, c_prev, round(valor, 2)])

    times = [
        datetime.fromtimestamp((inicio + i * paso_ms) / 1000, tz=timezone.utc)
        .strftime("%Y-%m-%dT%H:%M:%SZ")
        for i in range(n_cols)
    ]

    valores = [s[3] for lado in segments for s in segments[lado]]
    valores.sort()

    def pct(q: float) -> float:
        if not valores:
            return 0.0
        return valores[min(int(len(valores) * q), len(valores) - 1)]

    return {
        "timeframe": timeframe,
        "times": times,
        "prices": prices,
        "bucket": round(alto_celda, 8),
        "bucket_pct": CELDA_PCT * 100,
        "price": precio,
        "rango_pct": RANGO_PCT * 100,
        "segments": segments,
        "pools_en_ventana": dentro,
        # Los percentiles viajan calculados para que el front tenga un punto
        # de partida sin recorrer todo. Igual los recalcula sobre lo visible
        # al hacer zoom: un pool enorme y lejano no tiene que apagar a los
        # cercanos, y eso sólo se puede decidir mirando el viewport.
        "percentiles": {
            "p50": round(pct(0.50), 2),
            "p75": round(pct(0.75), 2),
            "p90": round(pct(0.90), 2),
            "p97": round(pct(0.97), 2),
            "max": round(valores[-1], 2) if valores else 0,
        },
        # Sin decay: el valor es notional en USD, no una intensidad relativa.
        # El front normaliza por percentil del viewport.
        "decay": False,
        "unidad": "usd",
    }


def correr(symbol: str) -> Optional[Dict]:
    tfs = {}
    for tf in VENTANAS_H:
        try:
            m = construir(symbol, tf)
        except Exception as e:  # noqa: BLE001
            logger.error(f"{symbol} {tf}: {e!r}")
            m = None
        if m:
            tfs[tf] = m

    if not tfs:
        return None

    d = _cargar(symbol) or {}
    salida = {
        "symbol": symbol,
        "model_version": MODEL_VERSION,
        "modelo": "eventos",
        "generado_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "precio": d.get("precio"),
        "ventanas_h": VENTANAS_H,
        "timeframes": tfs,
        "metricas": d.get("metricas"),
    }

    ruta = DATA_DIR / f"liq_eventos_mapa_{symbol}.json"
    try:
        tmp = ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(salida, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, ruta)
        os.chmod(ruta, 0o644)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo guardar {ruta.name}: {e}")

    resumen = " · ".join(
        f"{tf}: {m['pools_en_ventana']} pools, "
        f"{sum(len(v) for v in m['segments'].values())} segmentos"
        for tf, m in tfs.items()
    )
    logger.info(f"{symbol} -> {resumen}")
    return salida


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=None)
    args = ap.parse_args()

    if args.symbols:
        simbolos = [s.strip().upper() for s in args.symbols.split(",")]
    else:
        from signals.universo import WHITELIST
        simbolos = list(WHITELIST)

    t0 = time.time()
    hechos = [s for s in simbolos if correr(s)]

    indice = {
        "generado_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "model_version": MODEL_VERSION,
        "ventanas_h": VENTANAS_H,
        "symbols": [{"symbol": s} for s in hechos],
    }
    try:
        ruta = DATA_DIR / "liq_eventos_mapa_index.json"
        ruta.write_text(json.dumps(indice, ensure_ascii=False, indent=1),
                        encoding="utf-8")
        os.chmod(ruta, 0o644)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"índice: {e}")

    logger.info(f"{len(hechos)}/{len(simbolos)} símbolos en {time.time() - t0:.0f}s")
    return 0 if hechos else 1


if __name__ == "__main__":
    sys.exit(main())
