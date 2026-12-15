"""
Salud del bot: ¿se puede operar ahora mismo?

La VM sale por una IP residencial dinámica de Telecentro. Bybit exige
whitelist de IP para las API keys, así que un reinicio del router puede dejar
al bot con las credenciales vivas y la IP rechazada — y el síntoma es un 401
genérico que parece un problema de credenciales.

Este módulo contesta cuatro preguntas, cada 60 segundos:

    1. ¿La IP pública sigue siendo la de la whitelist?
    2. ¿Bybit acepta las credenciales (GET autenticado real)?
    3. ¿Cuánto tarda en responder?
    4. ¿Los feeds que alimentan las señales están frescos?

QUÉ PASA CUANDO ALGO FALLA
--------------------------
Se pausan las ENTRADAS nuevas y se avisa. Las posiciones abiertas **no se
tocan**: tienen SL y TP nativos en el exchange, así que siguen protegidas sin
que el bot intervenga. Cerrar posiciones porque se cayó un feed sería
convertir un problema de conectividad en una pérdida realizada.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

import requests

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
ESTADO_PATH = DATA_DIR / "bot_salud.json"

# Entorno de EJECUCIÓN. Ver signals/bybit.py para la diferencia entre demo y
# testnet, que no es menor: demo usa el libro real.
BYBIT_ENV = os.environ.get("BYBIT_ENV", "demo").lower()
BASE = {
    "mainnet": "https://api.bybit.com",
    "demo": "https://api-demo.bybit.com",
    "testnet": "https://api-testnet.bybit.com",
}.get(BYBIT_ENV, "https://api-demo.bybit.com")

API_KEY = os.environ.get("BYBIT_API_KEY") or ""
API_SECRET = os.environ.get("BYBIT_API_SECRET") or ""

# La IP que se cargó en la whitelist de Bybit. Si la real difiere, el bot se
# pausa antes de que el exchange empiece a rechazar órdenes.
IP_WHITELIST = os.environ.get("BYBIT_IP_WHITELIST", "")

# Edad máxima de cada feed. Más que esto y las señales se calcularían con
# niveles viejos, que es peor que no calcularlas.
FRESCURA_MAX_MIN = {
    "liq_heatmap_index.json": 15,
    "niveles_del_dia_index.json": 45,
    "liq_levels.json": 30,
}

LATENCIA_ALTA_MS = 2000


def ip_publica() -> Optional[str]:
    for url in ("https://api.ipify.org", "https://ifconfig.me/ip"):
        try:
            r = requests.get(url, timeout=10)
            if r.ok:
                return r.text.strip()
        except Exception:  # noqa: BLE001
            continue
    return None


def _firmar(params: str, timestamp: str, recv: str = "20000") -> str:
    """Firma V5 de Bybit: HMAC-SHA256 sobre timestamp + key + recv + query."""
    crudo = f"{timestamp}{API_KEY}{recv}{params}"
    return hmac.new(API_SECRET.encode(), crudo.encode(), hashlib.sha256).hexdigest()


def probar_auth() -> Dict:
    """
    GET autenticado real contra Bybit.

    Se usa `wallet-balance` porque es de sólo lectura y existe siempre: no
    depende de que haya posiciones ni órdenes. Un 401 acá es la señal
    temprana de que la IP cambió.
    """
    from . import exchange
    if exchange.es_bitunix():
        # Con Bitunix no hay claves de Bybit: el GET autenticado de sólo lectura es el saldo de Bitunix.
        from . import bitunix_como_bybit
        r = bitunix_como_bybit.saldo()
        if r.get("ok"):
            return {"ok": True, "código": 0, "latencia_ms": r.get("latencia_ms")}
        return {"ok": False, "código": r.get("código"), "http": r.get("http"), "motivo": r.get("motivo"), "latencia_ms": None}

    if not (API_KEY and API_SECRET):
        return {"ok": False, "motivo": "sin credenciales configuradas", "código": None}

    params = "accountType=UNIFIED"
    ts = str(int(time.time() * 1000))
    cabeceras = {
        "X-BAPI-API-KEY": API_KEY,
        "X-BAPI-TIMESTAMP": ts,
        "X-BAPI-RECV-WINDOW": "20000",
        "X-BAPI-SIGN": _firmar(params, ts),
    }

    t0 = time.time()
    try:
        r = requests.get(f"{BASE}/v5/account/wallet-balance?{params}",
                         headers=cabeceras, timeout=15)
        latencia = int((time.time() - t0) * 1000)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "motivo": f"sin respuesta: {type(e).__name__}",
                "código": None, "latencia_ms": None}

    try:
        cuerpo = r.json()
    except ValueError:
        cuerpo = {}

    ret = cuerpo.get("retCode")
    if r.status_code == 200 and ret == 0:
        return {"ok": True, "código": ret, "latencia_ms": latencia}

    # retCode 10010 es "IP no permitida"; 10003/10004, credenciales o firma.
    motivos = {
        10010: "la IP no está en la whitelist de la API key",
        10003: "API key inválida",
        10004: "firma inválida",
        10005: "permisos insuficientes para esta operación",
    }
    return {
        "ok": False,
        "código": ret,
        "http": r.status_code,
        "motivo": motivos.get(ret, cuerpo.get("retMsg") or f"HTTP {r.status_code}"),
        "latencia_ms": latencia,
    }


def frescura_feeds() -> Dict:
    """Edad de cada archivo que alimenta las señales."""
    out = {}
    ahora = time.time()
    for nombre, maximo in FRESCURA_MAX_MIN.items():
        ruta = DATA_DIR / nombre
        if not ruta.exists():
            out[nombre] = {"existe": False, "fresco": False}
            continue
        edad_min = (ahora - ruta.stat().st_mtime) / 60
        out[nombre] = {
            "existe": True,
            "edad_min": round(edad_min, 1),
            "maximo_min": maximo,
            "fresco": edad_min <= maximo,
        }
    return out


def revisar() -> Dict:
    """
    Una pasada completa. Devuelve el estado y lo deja en disco.

    `puede_operar` es la única conclusión que importa, y es conservadora: con
    cualquier duda, False. Las posiciones abiertas no dependen de esto.
    """
    ip = ip_publica()
    auth = probar_auth()
    feeds = frescura_feeds()

    ip_cambio = bool(IP_WHITELIST and ip and ip != IP_WHITELIST)
    feeds_viejos = [n for n, f in feeds.items() if not f.get("fresco")]
    latencia = auth.get("latencia_ms")

    problemas = []
    if ip_cambio:
        problemas.append(f"la IP cambió: whitelist {IP_WHITELIST}, actual {ip}")
    if not auth["ok"]:
        problemas.append(f"auth de Bybit: {auth.get('motivo')}")
    if feeds_viejos:
        problemas.append(f"feeds desactualizados: {', '.join(feeds_viejos)}")
    if latencia and latencia > LATENCIA_ALTA_MS:
        problemas.append(f"latencia alta: {latencia} ms")

    estado = {
        "revisado_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "entorno": BYBIT_ENV,
        "ip_actual": ip,
        "ip_whitelist": IP_WHITELIST or None,
        "ip_cambio": ip_cambio,
        "auth": auth,
        "latencia_ms": latencia,
        "feeds": feeds,
        "problemas": problemas,
        # Pausa las ENTRADAS nuevas. Lo abierto sigue con su SL/TP nativo.
        "puede_operar": not problemas,
    }

    try:
        tmp = ESTADO_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(estado, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, ESTADO_PATH)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo guardar el estado de salud: {e}")

    if problemas:
        logger.warning("bot EN PAUSA: " + " | ".join(problemas))
    else:
        logger.info(f"salud OK · IP {ip} · latencia {latencia} ms")

    return estado


def mensaje_alerta(estado: Dict) -> str:
    """El texto para Telegram cuando el bot se pausa."""
    lineas = ["⛔ <b>Bot en pausa</b>", ""]
    lineas += [f"• {p}" for p in estado.get("problemas", [])]

    if estado.get("ip_cambio"):
        lineas += [
            "",
            f"<b>IP nueva: <code>{estado.get('ip_actual')}</code></b>",
            "Hay que cargarla en la whitelist de la API key de Bybit.",
        ]

    lineas += [
        "",
        "No se abren entradas nuevas. Las posiciones abiertas siguen con su "
        "SL y TP nativos en el exchange: no se tocan.",
    ]
    return "\n".join(lineas)
