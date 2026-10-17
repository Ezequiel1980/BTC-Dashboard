#!/usr/bin/env python3
"""
Guarda en disco la última copia buena de las velas de Binance.

POR QUÉ
-------
El front pide las velas directo a fapi.binance.com desde el browser. El
argumento era bueno —Binance manda `access-control-allow-origin: *`, así que
no hacía falta intermediario— y funcionó hasta que Binance dejó de
responder: el 2026-10-16 devolvió 418 durante horas, y no sólo a la VM,
también a una IP residencial sin tráfico previo.

Sin velas no hay serie de precios; sin serie, `priceToCoordinate` no devuelve
coordenadas y el heatmap no se dibuja. O sea que un bloqueo del lado de
Binance no dejaba la página sin precio: la dejaba sin NADA, incluido el mapa
de liquidaciones, que es dato nuestro y no suyo.

Este script corre en la VM y deja un JSON por símbolo y timeframe. El front
lo usa sólo cuando su propia request falla, así que en el camino normal no
cambia nada.

QUÉ NO HACE
-----------
No reintenta contra un bloqueo. Si Binance devuelve 418/429/451 corta el
ciclo entero: el ban escala con la reincidencia y el cron vuelve a pasar en
minutos. Mejor una copia de hace diez minutos que un castigo de tres días.

    python3 cache_velas.py [--symbols BTCUSDT,ETHUSDT] [--limit 1000]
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

import requests

BINANCE_REST = "https://fapi.binance.com"
DATA_DIR = Path(os.path.expanduser(
    os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))

# Los mismos cuatro del selector del front. 1d y 1w salieron hace tiempo.
INTERVALOS = ["5m", "15m", "1h", "4h"]

# Códigos con los que Binance dice "pará": 429 avisa, 418 es la IP ya
# baneada, 451 es bloqueo por región.
HTTP_PARAR = (418, 429, 451)

# 1000 velas por timeframe. No son las 1500 que pide el front para cubrir 250
# días: el fallback existe para que se vea el mapa, y el mapa vive en las
# últimas horas o días. En 4h son 166 días y en 5m tres días y medio, de
# sobra para encuadrar los pools. Pedir el máximo cuesta el doble de peso de
# rate limit (10 contra 5) para historia que el fallback no necesita.
LIMIT = int(os.environ.get("LIQ_VELAS_LIMIT", "1000"))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger("cache_velas")


def _simbolos_por_defecto() -> List[str]:
    """Los del heatmap denso: son los que el selector del front ofrece."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from liq_heatmap import SYMBOLS  # noqa: PLC0415
        return list(SYMBOLS)
    except Exception:  # noqa: BLE001
        return ["BTCUSDT", "ETHUSDT", "SOLUSDT"]


class Bloqueado(Exception):
    """Binance bloqueó la IP: se corta el ciclo, no se reintenta."""


def bajar(symbol: str, intervalo: str) -> Optional[list]:
    try:
        r = requests.get(
            f"{BINANCE_REST}/fapi/v1/klines",
            params={"symbol": symbol, "interval": intervalo,
                    "limit": str(LIMIT)},
            timeout=20,
        )
    except requests.RequestException as e:
        logger.warning(f"{symbol} {intervalo}: {e}")
        return None

    if r.status_code in HTTP_PARAR:
        espera = r.headers.get("Retry-After", "?")
        raise Bloqueado(f"HTTP {r.status_code} (retry-after: {espera}s)")
    if r.status_code != 200:
        logger.warning(f"{symbol} {intervalo}: HTTP {r.status_code}")
        return None

    datos = r.json()
    return datos if isinstance(datos, list) and datos else None


def guardar(symbol: str, intervalo: str, velas: list) -> None:
    # Se escribe aparte y se renombra: un lector que llegue en el medio
    # recibe el archivo viejo entero y no uno a mitad de escribir.
    destino = DATA_DIR / f"velas_cache_{symbol}_{intervalo}.json"
    tmp = destino.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(velas, separators=(",", ":")), encoding="utf-8")
    tmp.replace(destino)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=None)
    ap.add_argument("--intervalos", default=",".join(INTERVALOS))
    args = ap.parse_args()

    simbolos = ([s.strip().upper() for s in args.symbols.split(",") if s.strip()]
                if args.symbols else _simbolos_por_defecto())
    intervalos = [i.strip() for i in args.intervalos.split(",") if i.strip()]

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    ok = fallos = 0

    for symbol in simbolos:
        for intervalo in intervalos:
            try:
                velas = bajar(symbol, intervalo)
            except Bloqueado as e:
                logger.warning(
                    f"Binance bloqueó la IP: {e}. Se corta el ciclo con "
                    f"{ok} archivos actualizados; quedan los de la corrida "
                    f"anterior, que es justamente para lo que están.")
                return 0
            if velas:
                guardar(symbol, intervalo, velas)
                ok += 1
            else:
                fallos += 1
            # Un respiro entre requests: el peso por minuto alcanza de sobra,
            # pero las ráfagas son lo que dispara los 429.
            time.sleep(0.15)

    logger.info(f"{ok} archivos de velas actualizados"
                + (f", {fallos} fallaron" if fallos else "")
                + f" en {time.time() - t0:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
