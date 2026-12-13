"""
Cliente autenticado de Bybit V5.

Separado de `bybit.py` a propósito: ese módulo sólo lee datos públicos y no
toca credenciales. Acá viven las llamadas firmadas, y todo lo que pueda mover
plata va a pasar por este archivo — que es el que hay que leer con lupa.

FIRMA V5
--------
    sign = HMAC_SHA256(timestamp + api_key + recv_window + payload, secret)

donde `payload` es la query string en GET y el cuerpo JSON crudo en POST. El
orden importa y no es el mismo que en otras versiones de la API: firmar con el
cuerpo serializado distinto al que se envía da 10004 sin explicar nada.

NINGUNA FUNCIÓN DE ACÁ MANDA ÓRDENES. En Fase 2 sólo se consulta. Las órdenes
llegan en Fase 4 y van a estar en `execution/`, con su propio juego de tests.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
from typing import Dict, Optional

import requests

logger = logging.getLogger(__name__)

BYBIT_ENV = os.environ.get("BYBIT_ENV", "demo").lower()

BASES = {
    "mainnet": "https://api.bybit.com",
    "demo": "https://api-demo.bybit.com",
    "testnet": "https://api-testnet.bybit.com",
}

RECV_WINDOW = "20000"   # tolera ~5 s de atraso del reloj de la VM (13/12/2026: 5,4 s frenaron el bot)


def base() -> str:
    return BASES.get(BYBIT_ENV, BASES["demo"])


def _credenciales() -> tuple:
    return os.environ.get("BYBIT_API_KEY", ""), os.environ.get("BYBIT_API_SECRET", "")


def _firmar(payload: str, timestamp: str, api_key: str, secret: str) -> str:
    crudo = f"{timestamp}{api_key}{RECV_WINDOW}{payload}"
    return hmac.new(secret.encode(), crudo.encode(), hashlib.sha256).hexdigest()


def _cabeceras(payload: str) -> Optional[Dict[str, str]]:
    api_key, secret = _credenciales()
    if not (api_key and secret):
        return None
    ts = str(int(time.time() * 1000))
    return {
        "X-BAPI-API-KEY": api_key,
        "X-BAPI-TIMESTAMP": ts,
        "X-BAPI-RECV-WINDOW": RECV_WINDOW,
        "X-BAPI-SIGN": _firmar(payload, ts, api_key, secret),
        "Content-Type": "application/json",
    }


# Qué significa cada retCode, para no tener que buscarlo en la doc a las tres
# de la mañana. El 10010 es el que importa con IP dinámica.
MOTIVOS = {
    10003: "API key inválida",
    10004: "firma inválida (revisar el orden del payload al firmar)",
    10005: "permisos insuficientes para esta operación",
    10010: "la IP no está en la whitelist de la API key",
    10016: "servicio no disponible en este entorno",
    110001: "la orden no existe",
    170131: "saldo insuficiente",
}


def get(ruta: str, params: Optional[Dict] = None) -> Dict:
    """
    GET firmado. Devuelve siempre un dict con `ok`, nunca tira.

    La query se arma ordenada por clave: la firma se calcula sobre ese texto
    exacto, y si el orden al firmar difiere del orden al enviar, el servidor
    responde 10004 sin decir por qué.
    """
    params = params or {}
    query = "&".join(f"{k}={params[k]}" for k in sorted(params))

    cab = _cabeceras(query)
    if cab is None:
        return {"ok": False, "motivo": "sin credenciales (BYBIT_API_KEY/SECRET)"}

    url = f"{base()}{ruta}" + (f"?{query}" if query else "")
    t0 = time.time()
    try:
        r = requests.get(url, headers=cab, timeout=20)
        latencia = int((time.time() - t0) * 1000)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "motivo": f"sin respuesta: {type(e).__name__}"}

    return _interpretar(r, latencia)


def post(ruta: str, cuerpo: Optional[Dict] = None) -> Dict:
    """
    POST firmado.

    El cuerpo se serializa UNA sola vez y ese mismo texto es el que se firma y
    el que se envía. Volver a serializar antes de mandar puede cambiar
    espacios u orden y romper la firma.
    """
    payload = json.dumps(cuerpo or {}, separators=(",", ":"))

    cab = _cabeceras(payload)
    if cab is None:
        return {"ok": False, "motivo": "sin credenciales (BYBIT_API_KEY/SECRET)"}

    t0 = time.time()
    try:
        r = requests.post(f"{base()}{ruta}", data=payload, headers=cab, timeout=20)
        latencia = int((time.time() - t0) * 1000)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "motivo": f"sin respuesta: {type(e).__name__}"}

    return _interpretar(r, latencia)


def _interpretar(r, latencia: int) -> Dict:
    try:
        cuerpo = r.json()
    except ValueError:
        return {"ok": False, "http": r.status_code, "motivo": "respuesta no es JSON",
                "latencia_ms": latencia}

    ret = cuerpo.get("retCode")
    if r.status_code == 200 and ret == 0:
        return {"ok": True, "result": cuerpo.get("result") or {},
                "latencia_ms": latencia}

    return {
        "ok": False,
        "http": r.status_code,
        "código": ret,
        "motivo": MOTIVOS.get(ret, cuerpo.get("retMsg") or f"HTTP {r.status_code}"),
        "latencia_ms": latencia,
    }


# ── Consultas ──────────────────────────────────────────────────────────────

def saldo(moneda: str = "USDT") -> Dict:
    """Saldo de la Unified Trading Account."""
    resp = get("/v5/account/wallet-balance", {"accountType": "UNIFIED"})
    if not resp["ok"]:
        return resp

    cuentas = (resp["result"] or {}).get("list") or []
    if not cuentas:
        return {"ok": True, "disponible": 0.0, "total": 0.0, "monedas": {}}

    cuenta = cuentas[0]
    monedas = {}
    for c in cuenta.get("coin") or []:
        try:
            monedas[c["coin"]] = {
                "saldo": float(c.get("walletBalance") or 0),
                "disponible": float(c.get("availableToWithdraw") or c.get("walletBalance") or 0),
                "equity": float(c.get("equity") or 0),
                "usd": float(c.get("usdValue") or 0),
            }
        except (TypeError, ValueError):
            continue

    objetivo = monedas.get(moneda, {})
    return {
        "ok": True,
        "entorno": BYBIT_ENV,
        "moneda": moneda,
        "saldo": objetivo.get("saldo", 0.0),
        "disponible": objetivo.get("disponible", 0.0),
        "equity_total": float(cuenta.get("totalEquity") or 0),
        "monedas": monedas,
        "latencia_ms": resp.get("latencia_ms"),
    }


def pedir_fondos_demo(monto: str = "1000", moneda: str = "USDT") -> Dict:
    """
    Fondos ficticios para la cuenta demo.

    Sólo existe en demo trading: en mainnet no hay endpoint equivalente (por
    razones evidentes) y en testnet se piden desde la web.
    """
    if BYBIT_ENV != "demo":
        return {"ok": False, "motivo": f"demo-apply-money no existe en {BYBIT_ENV}"}

    return post("/v5/account/demo-apply-money", {
        "adjustType": 0,
        "utaDemoApplyMoney": [{"coin": moneda, "amountStr": str(monto)}],
    })


def posiciones(symbol: Optional[str] = None) -> Dict:
    """Posiciones abiertas. Es la base de la reconciliación al arrancar."""
    params = {"category": "linear"}
    params["symbol" if symbol else "settleCoin"] = symbol or "USDT"
    return get("/v5/position/list", params)


def ordenes_abiertas(symbol: Optional[str] = None) -> Dict:
    params = {"category": "linear", "openOnly": 0}
    if symbol:
        params["symbol"] = symbol
    else:
        params["settleCoin"] = "USDT"
    return get("/v5/order/realtime", params)


def info_cuenta() -> Dict:
    """Modo de margen y tipo de cuenta: hace falta para saber si el margen
    aislado y el apalancamiento por símbolo están disponibles."""
    return get("/v5/account/info")
