#!/usr/bin/env python3
"""
oi_archivo.py — Guarda el interés abierto antes de que Binance lo borre.

POR QUÉ EXISTE, Y POR QUÉ ES URGENTE
------------------------------------
`openInterestHist` con `period=5m` **retiene 29 días**. Medido contra la API
el 2026-10-16 y verificado de nuevo el 2026-10-31: un `startTime` de 29 días
atrás responde 200 y uno de 30 devuelve 400 con código -1130.

Eso significa que **el pasado del modelo por eventos no se puede reconstruir**.
`liq_pools_eventos.py` baja 28 días de OI cada cinco minutos y los descarta; lo
que se cae por el borde de la ventana no vuelve nunca. Cualquier medición que
quiera comparar regímenes —y todas las que importan lo quieren— está limitada a
los últimos 28 días, que hoy son todos de un mercado bajista.

No hay forma de recuperar lo viejo. Lo único que se puede hacer es dejar de
perder lo nuevo, y cada día que pasa sin esto es un día que se pierde.

QUÉ GUARDA, Y QUÉ NO
--------------------
Las dos series que el modelo usa y que Binance caduca: el interés abierto y el
long/short ratio de posiciones top. Las velas NO: `historia_velas.py` ya las
guarda y Binance las retiene para siempre.

NO TOCA NADA DEL BOT
--------------------
Escribe en `oi_historico_<SYMBOL>.jsonl`, un espacio de nombres propio que no
lee ningún otro proceso. No modifica, no borra y no compite por ningún archivo
con el collector, el modelo ni el bot.

CÓMO SE USA
-----------
    python3 oi_archivo.py                  # incremental, para el cron diario
    python3 oi_archivo.py --dias 28        # relleno inicial, una sola vez

El incremental pide 2 días y se queda con lo que falta. Pedir de más no cuesta
casi nada y cubre el caso de que el cron no haya corrido por un día.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent))

from binance_cliente import peso_actual  # noqa: E402
from liq_pools_eventos import oi_hist, ls_ratio  # noqa: E402
from simbolos_mapa import simbolos_del_mapa  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("oi_archivo")

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))

# Cuántos días pide la corrida incremental. Dos y no uno: si el cron falla un
# día, al siguiente se recupera solo en vez de dejar un agujero permanente —y
# un agujero en esta serie no se puede rellenar después.
#
# EL COSTO EN PESO IMPORTA, Y HAY PRECEDENTE. Una tanda de símbolos en
# rotación compartiendo cuota con el ciclo del mapa le hizo saltear SEIS
# símbolos el 2026-10-24 (ver simbolos_mapa.py). Por eso el incremental pide
# dos días y no la ventana entera: son ~2 requests por serie y por símbolo,
# unos 48 en total contra un límite de 2400 por minuto. El relleno inicial sí
# es caro y por eso va a mano, una vez, y no por cron.
DIAS_INCREMENTAL = float(os.environ.get("OI_ARCHIVO_DIAS", "2"))


# Techo de peso PROPIO, muy por debajo del freno del modelo.
#
# El 2026-10-31 el relleno inicial de BTC y ETH consumió cuota suficiente para
# que el ciclo del mapa se quedara en 4/12 símbolos durante cuatro corridas
# (23:02 a 23:17). Se recuperó solo en la siguiente, pero es exactamente el
# incidente contra el que advierte simbolos_mapa.py: esto comparte IP y cuota
# con el ciclo que sí importa.
#
# El cliente frena al 70% (1680 de 2400) y para entonces el modelo YA está
# perdiendo símbolos. Este archivo no tiene ninguna urgencia —lo que junta es
# para dentro de meses—, así que cede mucho antes: al 40%. Perder una corrida
# del archivo cuesta un día de muestra; perder símbolos del mapa rompe lo que
# está andando.
TECHO_PESO = float(os.environ.get("OI_ARCHIVO_TECHO", "0.40"))


# Cuánto espera, como máximo, a que el ciclo del mapa suelte la cuota.
ESPERA_MAX_S = float(os.environ.get("OI_ARCHIVO_ESPERA_S", "720"))


def hay_lugar() -> bool:
    """Si el archivo puede pedir sin estorbarle al ciclo del mapa."""
    p = peso_actual()
    if p["bloqueo_restante_s"] > 0:
        return False
    return p["peso"] < p["limite"] * TECHO_PESO


def esperar_lugar() -> bool:
    """
    Espera a que haya cuota, hasta ESPERA_MAX_S. Devuelve si la hubo.

    Antes el guard abortaba a la primera: el ciclo del mapa ocupa unos 200 de
    cada 300 segundos y consume ~1.300 de peso por minuto mientras corre, así
    que un cron que cae adentro del ciclo —el de las 04:50 caía— se iba sin
    archivar nada. Ceder sigue siendo lo correcto, pero hay que ceder ESPERANDO:
    el render del ciclo (~45 s) no pide nada y deja la cuota libre, y el peso
    es por minuto, así que casi siempre se abre una ventana en un par de
    minutos.
    """
    desde = time.time()
    avisado = False
    while time.time() - desde < ESPERA_MAX_S:
        if hay_lugar():
            return True
        if not avisado:
            logger.info("peso alto, el ciclo del mapa está usando la cuota: "
                        "espero mi turno")
            avisado = True
        time.sleep(15)
    p = peso_actual()
    logger.warning(f"sin lugar tras {ESPERA_MAX_S:.0f}s (peso {p['peso']}/"
                   f"{p['limite']}, techo {p['limite'] * TECHO_PESO:.0f})")
    return False


def ruta(symbol: str) -> Path:
    return DATA_DIR / f"oi_historico_{symbol}.jsonl"


def leer_existente(symbol: str) -> Dict[int, Dict]:
    """Lo ya archivado, indexado por timestamp para poder deduplicar."""
    p = ruta(symbol)
    if not p.exists():
        return {}
    out: Dict[int, Dict] = {}
    with p.open(encoding="utf-8") as fh:
        for linea in fh:
            try:
                d = json.loads(linea)
                out[int(d["t"])] = d
            except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                continue
    return out


def guardar(symbol: str, filas: List[Dict]) -> None:
    """
    Reescribe el archivo ordenado por tiempo, vía archivo temporal.

    Se reescribe entero en vez de sólo apendear porque las muestras nuevas
    pueden solaparse con las viejas, y un JSONL con timestamps repetidos
    obliga a deduplicar en cada lectura. El temporal evita dejar el archivo a
    medias si el proceso muere: esta serie no se puede volver a bajar.
    """
    p = ruta(symbol)
    tmp = p.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        for f in sorted(filas, key=lambda x: x["t"]):
            fh.write(json.dumps(f, separators=(",", ":")) + "\n")
    os.replace(tmp, p)


# Ventana completa que se pide cuando un símbolo todavía no tiene archivo.
DIAS_RELLENO = 28


def archivar(symbol: str, dias: float) -> Dict:
    previas = leer_existente(symbol)

    # Un símbolo sin archivo se rellena con la ventana ENTERA, no con los dos
    # días del incremental. Si el techo de peso cortó el relleno inicial a la
    # mitad, el cron del día siguiente retoma por los que faltan y se cura
    # solo: pedir sólo dos días dejaría sin guardar para siempre los que ya
    # estaban por caerse del borde de retención.
    if not previas:
        dias = max(dias, DIAS_RELLENO)

    desde = datetime.now(timezone.utc) - timedelta(days=dias)

    try:
        oi = oi_hist(symbol, desde)
        ls = ls_ratio(symbol, desde)
    except Exception as e:  # noqa: BLE001
        logger.error(f"{symbol}: no se pudo bajar: {e!r}")
        return {"symbol": symbol, "error": str(e)}

    antes = len(previas)

    for t, v in oi.items():
        fila = previas.get(t, {"t": t})
        fila["oi"] = v
        previas[t] = fila
    for t, v in ls.items():
        fila = previas.get(t, {"t": t})
        fila["ls"] = v
        previas[t] = fila

    filas = list(previas.values())
    guardar(symbol, filas)

    ts = sorted(previas)
    cobertura = (ts[-1] - ts[0]) / 86_400_000 if len(ts) > 1 else 0.0
    return {"symbol": symbol, "antes": antes, "ahora": len(filas),
            "nuevas": len(filas) - antes, "dias": round(cobertura, 1),
            "desde": datetime.fromtimestamp(ts[0] / 1000, tz=timezone.utc)
            .strftime("%Y-%m-%d") if ts else None}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dias", type=float, default=DIAS_INCREMENTAL,
                    help="días a pedir (28 para el relleno inicial)")
    ap.add_argument("--symbols", default=",".join(simbolos_del_mapa()))
    a = ap.parse_args()

    symbols = [s.strip().upper() for s in a.symbols.split(",") if s.strip()]
    logger.info(f"archivando OI y long/short de {len(symbols)} símbolos, "
                f"{a.dias} días")

    for s in symbols:
        if not esperar_lugar():
            logger.warning("se corta acá; el cron de mañana retoma")
            break
        r = archivar(s, a.dias)
        if r.get("error"):
            continue
        logger.info(f"  {s:10} +{r['nuevas']:>5} muestras · {r['ahora']:>6} "
                    f"totales · {r['dias']:>5} días desde {r['desde']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
