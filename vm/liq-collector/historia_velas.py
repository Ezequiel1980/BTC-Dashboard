#!/usr/bin/env python3
"""
Historia profunda de velas, para el backtest. NO toca el caché del mapa.

POR QUÉ UN ARCHIVO APARTE Y NO SUBIRLE EL LÍMITE A `cache_velas.py`
-------------------------------------------------------------------
Ese caché existe para que el mapa se vea cuando el listener falla, y el mapa
vive en las últimas horas. Sus 1000 velas por timeframe son una decisión
tomada: pedir el máximo cuesta el doble de peso de rate limit para historia
que el fallback no necesita, y esa IP la comparten el navegador, la VM y el
desarrollo. Subirle el límite para el backtest le cobraría el costo a un
cron que corre cada cinco minutos, todo el día, para siempre.

Esto baja mucha más historia, de pocos símbolos, una sola vez, y la guarda
en archivos con otro nombre. Si algo sale mal acá, el mapa no se entera.

ES INCREMENTAL
--------------
Si el archivo ya existe, sólo pide lo que falta desde la última vela
guardada. Correrlo dos veces seguidas no vuelve a bajar nada; correrlo una
vez por semana mantiene la historia al día con una fracción del costo.

CUÁNTA HISTORIA HACE FALTA
--------------------------
El portón de LIVE pide 50 operaciones resueltas. Medido el 23/10 con el
caché viejo, el Setup S producía 1 señal cada 3,5 días sobre dos símbolos:
a ese ritmo, 50 operaciones son casi un año. Seis meses es el compromiso
—suficiente para que C junte muestra y para ver si S dispara más de lo que
parecía— sabiendo que para S puede no alcanzar. El script dice cuántos días
dejó, así que eso se puede verificar en vez de suponerlo.

Uso:
    python3 historia_velas.py                       BTC y ETH, 180 días
    python3 historia_velas.py --dias 365
    python3 historia_velas.py --symbols BTCUSDT --intervalos 5m
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from binance_cliente import get as _bget  # noqa: E402

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("historia_velas")

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
BINANCE = "https://fapi.binance.com"

# Binance devuelve como mucho 1500 por request; 1000 es el tramo de peso
# barato (5 contra 10). Con paginado, pedir de a 1000 sale más barato en
# peso total que pedir de a 1500.
POR_PAGINA = 1000

MS = {"5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}


def ruta_de(symbol: str, intervalo: str) -> Path:
    return DATA_DIR / f"historia_velas_{symbol}_{intervalo}.json"


def leer(symbol: str, intervalo: str) -> List[list]:
    p = ruta_de(symbol, intervalo)
    if not p.exists():
        return []
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, list) else []
    except Exception as e:  # noqa: BLE001
        logger.warning(f"{p.name} ilegible, se rehace: {e}")
        return []


def guardar(symbol: str, intervalo: str, velas: List[list]) -> None:
    destino = ruta_de(symbol, intervalo)
    tmp = destino.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(velas, separators=(",", ":")), encoding="utf-8")
    tmp.replace(destino)


def bajar_tramo(symbol: str, intervalo: str, desde_ms: int) -> List[list]:
    r = _bget(f"{BINANCE}/fapi/v1/klines",
              params={"symbol": symbol, "interval": intervalo,
                      "startTime": desde_ms, "limit": POR_PAGINA},
              proceso="historia_velas", timeout=30)
    r.raise_for_status()
    d = r.json()
    return d if isinstance(d, list) else []


def bajar(symbol: str, intervalo: str, dias: int) -> int:
    """Completa la historia del símbolo. Devuelve cuántas velas agregó."""
    paso = MS.get(intervalo)
    if not paso:
        logger.warning(f"intervalo desconocido: {intervalo}")
        return 0

    existentes = leer(symbol, intervalo)
    ahora_ms = int(time.time() * 1000)
    inicio_objetivo = ahora_ms - dias * 86_400_000

    conocidas = {int(v[0]) for v in existentes}
    agregadas = 0

    # HACIA ATRÁS PRIMERO, si se pide más historia de la que hay.
    #
    # La primera versión sólo extendía hacia adelante: pedirle 400 días a un
    # archivo que ya tenía 180 devolvía "+1 nueva" y seguía con 180. El
    # incremental funcionaba y el script mentía por omisión — decía que
    # estaba al día sin decir que le faltaba la mitad de lo pedido.
    if existentes and int(existentes[0][0]) > inicio_objetivo + paso:
        cursor_atras = int(existentes[0][0])
        while cursor_atras > inicio_objetivo:
            desde = max(inicio_objetivo, cursor_atras - POR_PAGINA * paso)
            try:
                tramo = bajar_tramo(symbol, intervalo, desde)
            except Exception as e:  # noqa: BLE001
                logger.warning(f"{symbol} {intervalo} (atrás): {e}")
                break
            nuevas = [v for v in tramo if int(v[0]) not in conocidas
                      and int(v[0]) < cursor_atras]
            if not nuevas:
                break
            for v in nuevas:
                conocidas.add(int(v[0]))
            existentes += nuevas
            agregadas += len(nuevas)
            cursor_atras = min(int(v[0]) for v in nuevas)
            if desde <= inicio_objetivo:
                break

    if existentes:
        # Desde la última guardada; se vuelve a pedir esa misma vela porque
        # pudo haber cerrado después de la corrida anterior.
        cursor = max(int(v[0]) for v in existentes)
    else:
        cursor = inicio_objetivo

    while cursor < ahora_ms:
        try:
            tramo = bajar_tramo(symbol, intervalo, cursor)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"{symbol} {intervalo}: {e}")
            break
        if not tramo:
            break

        nuevas = [v for v in tramo if int(v[0]) not in conocidas]
        for v in nuevas:
            conocidas.add(int(v[0]))
        existentes += nuevas
        agregadas += len(nuevas)

        ultimo = int(tramo[-1][0])
        if ultimo <= cursor:        # sin avance: no hay más
            break
        cursor = ultimo + paso

    if agregadas:
        existentes.sort(key=lambda v: int(v[0]))
        guardar(symbol, intervalo, existentes)
    return agregadas


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="BTCUSDT,ETHUSDT")
    ap.add_argument("--intervalos", default="5m,15m,1h")
    ap.add_argument("--dias", type=int, default=180)
    a = ap.parse_args()

    symbols = [s.strip().upper() for s in a.symbols.split(",") if s.strip()]
    intervalos = [i.strip() for i in a.intervalos.split(",") if i.strip()]

    print(f"\nHISTORIA DE VELAS · {', '.join(symbols)} · {a.dias} días\n")
    for sym in symbols:
        for iv in intervalos:
            n = bajar(sym, iv, a.dias)
            velas = leer(sym, iv)
            if velas:
                cubre = (int(velas[-1][0]) - int(velas[0][0])) / 86_400_000
                print(f"  {sym:9} {iv:4}  +{n:6d} nuevas · "
                      f"{len(velas):6d} velas · {cubre:.1f} días")
            else:
                print(f"  {sym:9} {iv:4}  sin datos")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
