"""
Qué símbolos opera el bot, y por qué cada uno está o no está.

La whitelist es explícita y chica. El mapa del terminal sigue mostrando los 22
símbolos de siempre —mirar un activo no cuesta nada— pero el bot sólo opera
los de WHITELIST_DEFECTO: hoy BTC y ETH. Son los que tienen volumen y libro
para que una orden de ~14.000 USD de nocional entre sin mover el precio.

El universo anterior salía del índice del mapa, que incluía XPLUSDT, HYPEUSDT
y ALGOUSDT. Dimensionar contra el 5% de 92.000 USD en un símbolo así es
pedirle al libro algo que no tiene, y el resultado medido sería el del
slippage, no el del setup.

TRES ESTADOS, NO DOS
--------------------
    operable     está en la whitelist, tiene 7+ días de OI medido y pasa
                 liquidez
    calentando   está en la whitelist pero todavía no hay suficiente OI
                 medido para confiar en sus niveles
    sin liquidez pasa lo del OI pero no el volumen, el spread o la
                 profundidad AHORA

El estado "calentando" existe porque el mapa completa el pasado estimando
desde el volumen cuando no hay interés abierto, y esa parte sirve para mirar
pero no para poner plata. Binance retiene 30 días de `openInterestHist`, así
que un símbolo nuevo llega con 30 días de una sola corrida — el estado es
corto, pero no es decorativo: si Binance no tiene historia de ese símbolo, o
el mapa todavía no corrió, el bot no lo opera y se ve por qué.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))

# Los que opera el bot: BTC y ETH, por decisión de Ezequiel el 2026-10-23.
#
# Eran doce. Se achicó a dos después del día en que el bot tomó sus primeras
# operaciones LIVE y cerró -3,7R: de las tres que perdieron, dos fueron LTC
# y una LINK — ninguna fue BTC ni ETH. Con los dos símbolos más líquidos el
# slippage y el spread pesan menos sobre un R que ya se come 0,2 en
# comisiones, y la muestra se concentra en vez de repartirse en doce series
# que nunca juntan n suficiente para decir nada.
#
# El MAPA sigue mostrando los 25 símbolos de siempre: esto es la whitelist
# de lo que el bot OPERA, no la del terminal.
#
# Para volver atrás no hace falta tocar el código: `BOT_SYMBOLS` en el
# entorno pisa esta lista.
WHITELIST_DEFECTO = ["BTCUSDT", "ETHUSDT"]

WHITELIST = [
    s.strip().upper()
    for s in os.environ.get("BOT_SYMBOLS", ",".join(WHITELIST_DEFECTO)).split(",")
    if s.strip()
]

# Días de interés abierto medido que hace falta para operar un símbolo.
DIAS_OI_MINIMOS = float(os.environ.get("BOT_DIAS_OI_MINIMOS", "7"))


def dias_de_oi_medido(symbol: str) -> Optional[float]:
    """
    Cuántos días de interés abierto MEDIDO tiene el mapa de este símbolo.

    Se mide sobre el timeframe de 4h, que es el que cubre la ventana más
    larga. `oi_from_col` marca dónde termina la zona estimada desde volumen y
    empieza la medida; los días son los que van de esa columna al final.

    Devuelve None si no hay mapa todavía — que es distinto de cero días: uno
    es "no sé" y el otro es "sé que no tiene".
    """
    ruta = DATA_DIR / f"liq_heatmap_{symbol}.json"
    if not ruta.exists():
        return None

    try:
        d = json.loads(ruta.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"mapa de {symbol} ilegible: {e}")
        return None

    tf = (d.get("timeframes") or {}).get("4h")
    if not tf:
        return None

    times = tf.get("times") or []
    col = tf.get("oi_from_col")
    if not times or col is None or col >= len(times):
        return 0.0

    def parsear(s):
        try:
            return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=timezone.utc)
        except Exception:  # noqa: BLE001
            return None

    desde, hasta = parsear(times[col]), parsear(times[-1])
    if not (desde and hasta):
        return None

    return round((hasta - desde).total_seconds() / 86400, 2)


def estado_de(symbol: str, nocional_usd: Optional[float] = None,
              con_liquidez: bool = True) -> Dict:
    """
    En qué estado está un símbolo, y por qué.

    `con_liquidez=False` saltea las consultas de mercado: sirve para armar la
    lista del universo sin pegarle al exchange una vez por símbolo antes de
    haber generado una sola señal.
    """
    if symbol not in WHITELIST:
        return {"symbol": symbol, "estado": "fuera_de_whitelist",
                "motivo": "no está en BOT_SYMBOLS"}

    dias = dias_de_oi_medido(symbol)
    if dias is None:
        return {"symbol": symbol, "estado": "calentando", "dias_oi": None,
                "motivo": "el mapa de liquidaciones todavía no corrió para "
                          "este símbolo"}
    if dias < DIAS_OI_MINIMOS:
        return {"symbol": symbol, "estado": "calentando", "dias_oi": dias,
                "motivo": f"{dias:.1f} días de OI medido, hacen falta "
                          f"{DIAS_OI_MINIMOS:.0f}"}

    if not con_liquidez:
        return {"symbol": symbol, "estado": "operable", "dias_oi": dias}

    from . import liquidez
    m = liquidez.medir(symbol, nocional_usd)
    if not m["ok"]:
        return {"symbol": symbol, "estado": "sin_liquidez", "dias_oi": dias,
                "motivo": m["motivo"], "liquidez": m}

    return {"symbol": symbol, "estado": "operable", "dias_oi": dias,
            "liquidez": m}


def operables(con_liquidez: bool = False) -> List[str]:
    """Los símbolos que el bot puede operar ahora."""
    return [s for s in WHITELIST
            if estado_de(s, con_liquidez=con_liquidez)["estado"] == "operable"]


def panel(nocional_usd: Optional[float] = None) -> Dict:
    """
    El estado de la whitelist, para /bot/.

    Incluye los números que llevaron a cada veredicto —días de OI, volumen,
    spread, profundidad— y no sólo la etiqueta: "sin liquidez" sin el número
    no se puede discutir.
    """
    from . import bybit

    filas = []
    for s in WHITELIST:
        e = estado_de(s, nocional_usd, con_liquidez=True)
        liq = e.pop("liquidez", None) or {}
        filas.append({
            "symbol": s,
            "estado": e["estado"],
            "motivo": e.get("motivo"),
            "dias_oi": e.get("dias_oi"),
            "en_bybit": bybit.existe(s),
            "volumen_24h_usd": liq.get("volumen_24h_usd"),
            "spread_pct": liq.get("spread_pct"),
            # Las dos profundidades por separado: el requisito se exige al
            # lado más flaco, así que mostrar sólo el total escondería el
            # motivo del rechazo.
            "profundidad_bids_usd": liq.get("profundidad_bids_usd"),
            "profundidad_asks_usd": liq.get("profundidad_asks_usd"),
            "profundidad_usd": liq.get("profundidad_peor_lado_usd"),
            "profundidad_requerida_usd": liq.get("profundidad_requerida_usd"),
            "sesgo_libro": liq.get("sesgo_libro"),
            "muestras": liq.get("muestras"),
        })

    conteo: Dict[str, int] = {}
    for f in filas:
        conteo[f["estado"]] = conteo.get(f["estado"], 0) + 1

    return {
        "whitelist": WHITELIST,
        "nocional_usado": nocional_usd,
        "dias_oi_minimos": DIAS_OI_MINIMOS,
        "conteo": conteo,
        "simbolos": filas,
        "topes_liquidez": {
            "volumen_min_usd": float(os.environ.get(
                "BOT_VOLUMEN_24H_MIN_USD", "20000000")),
            "spread_max_pct": float(os.environ.get("BOT_SPREAD_MAX", "0.0005")) * 100,
            "multiplo_profundidad": float(os.environ.get(
                "BOT_MULTIPLO_PROFUNDIDAD", "5")),
            "banda_pct": float(os.environ.get("BOT_BANDA_PROFUNDIDAD", "0.005")) * 100,
        },
    }
