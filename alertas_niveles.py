#!/usr/bin/env python3
"""
alertas_niveles.py — Avisa cuando el precio se acerca a un pool relevante.

Corre al cierre de cada vela de 15m y manda un mensaje sólo si hay algo que
decir. Las reglas de silencio importan tanto como las de disparo: un canal que
avisa de todo deja de leerse.

QUÉ DISPARA
    El precio entra a menos de PROXIMIDAD_PCT de un pool que sigue vivo.

QUÉ NO DISPARA
    - Fuera del horario operativo (por defecto 08:00–17:00 ART).
    - El mismo nivel dos veces en el mismo día: una vez que avisó, avisó.
      Sin esto, el precio oscilando alrededor de un nivel manda diez mensajes.
    - Pools de poco volumen: por debajo del mínimo, no son un nivel, son ruido.

El registro de lo ya avisado vive en disco. El cron arranca un proceso nuevo
cada quince minutos: en memoria no serviría de nada.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import requests


# Las requests a Binance pasan por el cliente único: lee
# X-MBX-USED-WEIGHT-1M, frena al 70% del límite y respeta Retry-After. Acá
# el navegador, la VM y el desarrollo comparten IP, así que el límite es uno
# solo y cada proceso cuidándose por su cuenta no alcanza. Las URLs que no
# son de Binance pasan derecho.
from binance_cliente import get as _bget

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
LOG_PATH = DATA_DIR / "alertas_niveles.log"
ESTADO_PATH = DATA_DIR / "alertas_niveles_estado.json"

TZ = os.environ.get("LIQ_TZ", "America/Argentina/Buenos_Aires")

# Qué tan cerca tiene que estar el precio del nivel para avisar.
PROXIMIDAD_PCT = float(os.environ.get("LIQ_ALERTA_PROXIMIDAD", "0.3"))

# Volumen mínimo del pool, en BTC equivalente. Debajo de esto no es un nivel.
VOLUMEN_MINIMO = float(os.environ.get("LIQ_ALERTA_VOL_MIN", "100"))

# Horario operativo, hora local.
HORA_DESDE = int(os.environ.get("LIQ_ALERTA_DESDE", "8"))
HORA_HASTA = int(os.environ.get("LIQ_ALERTA_HASTA", "17"))

# Símbolos a vigilar. Vacío = los del mapa.
SIMBOLOS_ENV = os.environ.get("LIQ_ALERTA_SYMBOLS", "").strip()

TELEGRAM_TOKEN = os.environ.get("LIQ_TELEGRAM_BOT_TOKEN") or ""
TELEGRAM_CHAT = os.environ.get("LIQ_TELEGRAM_CHAT_ID") or ""

DATA_DIR.mkdir(parents=True, exist_ok=True)

_handlers = [logging.FileHandler(LOG_PATH, encoding="utf-8")]
if sys.stderr.isatty():
    _handlers.append(logging.StreamHandler())
logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s [%(levelname)s] %(message)s",
                    handlers=_handlers)
logger = logging.getLogger(__name__)


def ahora_local() -> datetime:
    if ZoneInfo:
        try:
            return datetime.now(tz=ZoneInfo(TZ))
        except Exception:  # noqa: BLE001
            pass
    return datetime.now(timezone.utc)


def en_horario(ahora: datetime) -> bool:
    return HORA_DESDE <= ahora.hour < HORA_HASTA


# ── Estado de lo ya avisado ────────────────────────────────────────────────

def cargar_estado() -> Dict:
    if ESTADO_PATH.exists():
        try:
            return json.loads(ESTADO_PATH.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    return {}


def guardar_estado(estado: Dict) -> None:
    tmp = ESTADO_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(estado), encoding="utf-8")
    os.replace(tmp, ESTADO_PATH)


def clave(symbol: str, nivel: Dict, dia: str) -> str:
    """Un aviso por nivel y por día. El precio redondeado evita que un nivel
    recalculado con dos centavos de diferencia cuente como otro."""
    return f"{dia}|{symbol}|{nivel['nivel']}|{round(float(nivel['precio']), 2)}"


# ── Telegram ───────────────────────────────────────────────────────────────

def enviar(texto: str) -> bool:
    if not (TELEGRAM_TOKEN and TELEGRAM_CHAT):
        logger.info("sin credenciales de Telegram: no se envía")
        return False
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT, "text": texto,
                  "parse_mode": "HTML", "disable_web_page_preview": True},
            timeout=15,
        )
        if r.status_code != 200:
            logger.warning(f"Telegram respondió {r.status_code}")
            return False
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo avisar: {type(e).__name__}")
        return False


def mensaje(symbol: str, precio: float, nivel: Dict, btc: Optional[Dict]) -> str:
    direccion = "arriba" if nivel["distancia_pct"] > 0 else "abajo"
    lado = "shorts" if nivel["lado"] == "short" else "longs"

    lineas = [
        f"🎯 <b>{symbol}</b> cerca de un pool",
        "",
        f"Precio: <b>{precio:,.4f}</b>".rstrip("0").rstrip("."),
        f"Nivel {nivel['nivel']} de {lado}: <b>{nivel['precio']:,.4f}</b>".rstrip("0").rstrip("."),
        f"Distancia: {abs(nivel['distancia_pct']):.2f}% hacia {direccion}",
        f"Volumen esperando: {nivel['volumen_btc']:,.0f}",
    ]

    if btc and symbol != "BTCUSDT":
        # El plan dice mirar BTC antes de cualquier gatillo en alts: va en el
        # mismo mensaje para no tener que ir a buscarlo.
        lineas += ["", f"BTC: sesgo {btc['sesgo_4h']} ({btc['distancia_pct']:+.1f}% de la media 4h)"]

    return "\n".join(lineas)


# ── Chequeo ────────────────────────────────────────────────────────────────

def simbolos() -> List[str]:
    if SIMBOLOS_ENV:
        return [s.strip().upper() for s in SIMBOLOS_ENV.split(",") if s.strip()]
    idx = DATA_DIR / "niveles_del_dia_index.json"
    if idx.exists():
        try:
            return json.loads(idx.read_text(encoding="utf-8")).get("symbols", [])
        except Exception:  # noqa: BLE001
            pass
    return ["BTCUSDT"]


def precio_actual(symbol: str) -> Optional[float]:
    try:
        r = _bget("https://fapi.binance.com/fapi/v1/ticker/price",
                         params={"symbol": symbol}, timeout=15)
        r.raise_for_status()
        return float(r.json()["price"])
    except Exception:  # noqa: BLE001
        return None


def revisar(symbol: str, estado: Dict, dia: str, btc: Optional[Dict]) -> int:
    ruta = DATA_DIR / f"niveles_del_dia_{symbol}.json"
    if not ruta.exists():
        return 0

    try:
        data = json.loads(ruta.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return 0

    precio = precio_actual(symbol) or data.get("precio")
    if not precio:
        return 0

    enviados = 0
    for lado in ("arriba", "abajo"):
        for nivel in (data.get("pools") or {}).get(lado, []):
            if nivel["volumen_btc"] < VOLUMEN_MINIMO:
                continue

            # La distancia se recalcula con el precio de AHORA: la del archivo
            # es de cuando se generó, hasta una hora atrás.
            dist = abs(100 * (nivel["precio"] - precio) / precio)
            if dist > PROXIMIDAD_PCT:
                continue

            k = clave(symbol, nivel, dia)
            if estado.get(k):
                continue

            nivel = {**nivel, "distancia_pct": 100 * (nivel["precio"] - precio) / precio}
            if enviar(mensaje(symbol, precio, nivel, btc)):
                estado[k] = True
                enviados += 1
                logger.info(f"aviso: {symbol} {nivel['nivel']} @ {nivel['precio']} ({dist:.2f}%)")

    return enviados


def barridos_mayores(estado: Dict, dia: str) -> int:
    """
    Avisa cuando se ejecutó un barrido de nivel mayor.

    Es el otro disparador del plan, y es distinto del de proximidad: ahí el
    precio se ACERCA a un nivel, acá ya lo CRUZÓ y la liquidez se ejecutó.
    Para una estrategia de reversión, ese es el momento.

    Los barridos los publica collector.py en `new_major_sweeps`, que contiene
    sólo los detectados en SU última corrida (cada 15 min), no un histórico.
    El dedupe por clave evita repetir si dos corridas de alertas caen dentro
    del mismo ciclo del collector.
    """
    ruta = DATA_DIR / "liq_levels.json"
    if not ruta.exists():
        return 0

    try:
        data = json.loads(ruta.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return 0

    sweeps = data.get("new_major_sweeps") or []
    if not sweeps:
        return 0

    precio = data.get("price")
    enviados = 0

    for sw in sweeps:
        k = f"{dia}|sweep|{sw.get('side')}|{sw.get('liq_price')}|{sw.get('detected_at', '')[:16]}"
        if estado.get(k):
            continue

        lado = "longs" if sw.get("side") == "long" else "shorts"
        texto = chr(10).join([
            "💥 <b>Barrido de nivel mayor</b>",
            "",
            f"Se ejecutó liquidez de <b>{lado}</b> en {sw.get('liq_price'):,.2f}",
            f"Apalancamiento: {sw.get('leverage')}x",
            f"Volumen: {sw.get('volume'):,.1f} BTC",
            f"Precio ahora: {precio:,.2f}" if precio else "",
            "",
            "El nivel ya se ejecutó: esto es el disparador de reversión, no de proximidad.",
        ])

        if enviar(texto):
            estado[k] = True
            enviados += 1
            logger.info(f"aviso de barrido: {sw.get('side')} @ {sw.get('liq_price')}")

    return enviados


def main() -> int:
    ahora = ahora_local()

    if not en_horario(ahora):
        logger.info(f"fuera de horario ({ahora:%H:%M} {TZ}), no se revisa")
        return 0

    dia = ahora.strftime("%Y-%m-%d")
    estado = cargar_estado()

    # Sólo se conserva lo de hoy: el archivo no crece y un nivel que volvió a
    # importar mañana vuelve a avisar.
    estado = {k: v for k, v in estado.items() if k.startswith(dia)}

    idx = DATA_DIR / "niveles_del_dia_index.json"
    btc = None
    if idx.exists():
        try:
            btc = json.loads(idx.read_text(encoding="utf-8")).get("btc")
        except Exception:  # noqa: BLE001
            pass

    total = sum(revisar(s, estado, dia, btc) for s in simbolos())
    # El barrido mayor es sólo de BTCUSDT: es el único símbolo del que el
    # collector calcula pools con scorecard.
    total += barridos_mayores(estado, dia)
    guardar_estado(estado)

    logger.info(f"revisión {ahora:%H:%M}: {total} aviso(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
