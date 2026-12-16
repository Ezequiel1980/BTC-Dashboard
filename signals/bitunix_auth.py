"""
Cliente de Bitunix (futuros) de SOLO LECTURA para el bot.

ESTE MÓDULO NO PUEDE OPERAR
---------------------------
Es la primera etapa de un posible adaptador de ejecución: antes de que el bot pueda mandar una sola orden a
Bitunix hay que comprobar, sin riesgo, que la clave funciona, que la firma es correcta, que la IP está permitida
y que las lecturas (saldo, posiciones, órdenes, instrumentos) devuelven lo que el resto del bot espera.

Por eso acá no hay `post`: la única función que habla con la red es `_get`, y los tests comprueban que el módulo no
tiene ninguna ruta de escritura (ni funciones de orden, ni un método distinto de GET). Pasar a operar va a ser un
módulo aparte y una decisión explícita, no un agregado a éste.

Las credenciales se leen de BITUNIX_API_KEY / BITUNIX_API_SECRET (no las JOURNAL_*, que son del diario y de solo
lectura). Nunca se loguean ni se devuelven: lo máximo que sale es la clave enmascarada.

FIRMA (documentación oficial, openapidoc.bitunix.com, leída el 2026-12-14)
--------------------------------------------------------------------------
    digest = SHA256(nonce + timestamp + api_key + query_params + body)
    sign   = SHA256(digest + secret_key)

`query_params` son los pares clave+valor concatenados, ordenados por clave ascendente, sin `=` ni `&`. En un GET el
cuerpo va vacío. El timestamp (ms) tiene que estar a menos de 60 s del reloj del servidor, y la clave puede tener una
lista blanca de IP (error 10004).
"""

from __future__ import annotations

import hashlib
import os
import secrets
import time
from typing import Any, Dict, Optional

import requests

BASE_URL = os.environ.get("BITUNIX_BASE_URL", "https://fapi.bitunix.com").rstrip("/")
TIMEOUT = 20

# Rutas de LECTURA. Si alguna vez se agrega una de escritura, tiene que ir a otro módulo.
RUTA_CUENTA = "/api/v1/futures/account"
RUTA_POSICIONES = "/api/v1/futures/position/get_pending_positions"
RUTA_ORDENES = "/api/v1/futures/trade/get_pending_orders"
RUTA_PARES = "/api/v1/futures/market/trading_pairs"
RUTA_HIST_POSICIONES = "/api/v1/futures/position/get_history_positions"
RUTA_HIST_ORDENES = "/api/v1/futures/trade/get_history_orders"
RUTA_TPSL_PENDIENTES = "/api/v1/futures/tpsl/get_pending_orders"
RUTA_TPSL_HISTORIAL = "/api/v1/futures/tpsl/get_history_orders"

# Códigos de error de negocio (HTTP 200 con code != 0) que conviene explicar en castellano.
MOTIVOS = {
    403: "la clave no tiene permiso para esta operación",
    10003: "falta la clave API",
    10004: "la IP desde donde se consulta no está en la lista blanca de la clave",
    10005: "demasiadas consultas, esperar",
    10006: "consultas demasiado seguidas, esperar",
    10007: "firma inválida (clave o secret mal copiados, o firma mal armada)",
    10011: "el reloj de esta máquina difiere más de 60 s del servidor",
    20011: "la cuenta no puede operar",
}


def _credenciales() -> tuple:
    return os.environ.get("BITUNIX_API_KEY", ""), os.environ.get("BITUNIX_API_SECRET", "")


def enmascarar(clave: str) -> str:
    """Para mostrar que clave se está usando sin exponerla."""
    if not clave:
        return "(vacía)"
    return f"{clave[:4]}…{clave[-4:]}" if len(clave) > 10 else "…"


def _sha256(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def firmar(api_key: str, secret: str, nonce: str, timestamp: str,
           params: Optional[Dict[str, str]] = None, body: str = "") -> str:
    """Firma de un request. Aparte para poder probarla sin red."""
    query = "".join(f"{k}{params[k]}" for k in sorted(params or {}))
    digest = _sha256(f"{nonce}{timestamp}{api_key}{query}{body}")
    return _sha256(f"{digest}{secret}")


def _cabeceras(params: Dict[str, str]) -> Optional[Dict[str, str]]:
    api_key, secret = _credenciales()
    if not api_key or not secret:
        return None
    nonce = secrets.token_hex(16)
    timestamp = str(int(time.time() * 1000))
    return {
        "api-key": api_key,
        "nonce": nonce,
        "timestamp": timestamp,
        "sign": firmar(api_key, secret, nonce, timestamp, params),
        "language": "en-US",
        "Content-Type": "application/json",
    }


def _get(ruta: str, params: Optional[Dict[str, Any]] = None) -> Dict:
    """
    GET firmado. Devuelve siempre un dict:
      {"ok": True, "data": ..., "latencia_ms": n}
      {"ok": False, "motivo": "...", "código": n | None}
    Nunca levanta: un fallo de red es un resultado, no una excepción que tumbe el ciclo.
    """
    # Los valores se mandan como texto y la firma se calcula sobre ese mismo texto.
    params = {k: str(v) for k, v in (params or {}).items() if v is not None}
    cab = _cabeceras(params)
    if cab is None:
        return {"ok": False, "código": None, "motivo": "sin credenciales (BITUNIX_API_KEY/SECRET)"}

    t0 = time.time()
    try:
        r = requests.get(f"{BASE_URL}{ruta}", params=params, headers=cab, timeout=TIMEOUT)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "código": None, "motivo": f"sin respuesta: {type(e).__name__}"}
    latencia = int((time.time() - t0) * 1000)

    try:
        cuerpo = r.json()
    except ValueError:
        return {"ok": False, "código": None, "http": r.status_code, "latencia_ms": latencia,
                "motivo": "respuesta no es JSON"}

    codigo = cuerpo.get("code")
    # Bitunix contesta HTTP 200 con code != 0 ante errores de negocio: no es un éxito.
    if r.status_code == 200 and str(codigo) in ("0", "00000"):
        return {"ok": True, "data": cuerpo.get("data"), "latencia_ms": latencia}

    try:
        cod = int(codigo)
    except (TypeError, ValueError):
        cod = None
    return {"ok": False, "código": cod, "http": r.status_code, "latencia_ms": latencia,
            "motivo": MOTIVOS.get(cod) or str(cuerpo.get("msg") or f"HTTP {r.status_code}")}


# ── Lecturas ───────────────────────────────────────────────────────────────

def _lado(valor) -> Optional[str]:
    """
    'long' / 'short' desde lo que informa Bitunix. La doc dice LONG/SHORT para posiciones y BUY/SELL para órdenes, pero
    una posición real (14/12/2026) llegó con "SELL": se aceptan las dos formas. Un valor desconocido da None en vez de
    adivinar un sentido, porque un lado mal leído invierte la exposición que el bot cree tener.
    """
    v = str(valor or "").strip().upper()
    if v in ("LONG", "BUY"):
        return "long"
    if v in ("SHORT", "SELL"):
        return "short"
    return None


def _numero(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def saldo(moneda: str = "USDT") -> Dict:
    """
    Saldo de la cuenta de futuros. La doc muestra `data` como lista; se acepta lista u objeto.

    `equity_usdt` = disponible + margen en posiciones + órdenes congeladas + PnL no realizado cross:
    es el equivalente al saldo en USDT que usa el bot de Bybit para dimensionar.
    """
    r = _get(RUTA_CUENTA, {"marginCoin": moneda})
    if not r["ok"]:
        return r
    data = r.get("data")
    fila = (data[0] if isinstance(data, list) and data else data) or {}
    if not isinstance(fila, dict) or not fila:
        return {"ok": False, "código": None, "motivo": f"la cuenta no devolvió datos de {moneda}"}
    disponible = _numero(fila.get("available"))
    equity = (disponible + _numero(fila.get("margin")) + _numero(fila.get("frozen"))
              + _numero(fila.get("crossUnrealizedPNL")) + _numero(fila.get("isolationUnrealizedPNL")))
    return {"ok": True, "moneda": moneda, "disponible": disponible, "equity_usdt": round(equity, 8),
            "margen_en_posiciones": _numero(fila.get("margin")), "congelado": _numero(fila.get("frozen")),
            "pnl_no_realizado": _numero(fila.get("crossUnrealizedPNL")) + _numero(fila.get("isolationUnrealizedPNL")),
            "modo_posicion": fila.get("positionMode"), "latencia_ms": r.get("latencia_ms")}


def posiciones(symbol: Optional[str] = None) -> Dict:
    """Posiciones abiertas, normalizadas al vocabulario del bot (long/short)."""
    r = _get(RUTA_POSICIONES, {"symbol": symbol})
    if not r["ok"]:
        return r
    lista = r.get("data") or []
    out = []
    for p in lista if isinstance(lista, list) else []:
        out.append({
            "id": p.get("positionId"),
            "symbol": p.get("symbol"),
            "side": _lado(p.get("side")),
            "qty": _numero(p.get("qty")),
            "entrada": _numero(p.get("avgOpenPrice")),
            "apalancamiento": p.get("leverage"),
            "modo_margen": p.get("marginMode"),
            "liquidacion": (_numero(p.get("liqPrice")) if _numero(p.get("liqPrice")) > 0 else None),  # <= 0: sin precio
            "pnl_no_realizado": _numero(p.get("unrealizedPNL")),
            "abierta_ms": p.get("ctime"),
        })
    return {"ok": True, "posiciones": out, "latencia_ms": r.get("latencia_ms")}


def tpsl_pendientes(symbol: Optional[str] = None, position_id: Optional[str] = None) -> Dict:
    """
    Stops y objetivos VIVOS. Verificado en vivo el 14/12/2026: el slPrice/tpPrice que se manda en place_order NO aparece en
    la orden ni en `ordenes_abiertas`: nace como dos órdenes TP/SL separadas (una de objetivo, una de stop), atadas al
    positionId, cada una con su cantidad. Sin tipo de disparo explícito el exchange usa LAST_PRICE. Se cancelan solas
    (SYSTEM_CANCELED) cuando la posición se cierra.
    """
    r = _get(RUTA_TPSL_PENDIENTES, {"symbol": symbol, "positionId": position_id})
    if not r["ok"]:
        return r
    lista = r.get("data") or []
    out = []
    for o in lista if isinstance(lista, list) else []:
        out.append({
            "id": o.get("id"),
            "position_id": o.get("positionId"),
            "symbol": o.get("symbol"),
            "stop": _numero(o.get("slPrice")) or None,
            "stop_qty": _numero(o.get("slQty")) or None,
            "objetivo": _numero(o.get("tpPrice")) or None,
            "objetivo_qty": _numero(o.get("tpQty")) or None,
            "disparo": o.get("slStopType") if o.get("slPrice") else o.get("tpStopType"),
        })
    return {"ok": True, "ordenes": out, "latencia_ms": r.get("latencia_ms")}


def historial_posiciones(symbol: Optional[str] = None, limite: int = 20) -> Dict:
    """
    Posiciones ya cerradas. `pnl_neto` es `realizedPNL` tal cual viene: ya descuenta las comisiones (verificado: -0,00166 =
    +0,00062 bruto - 0,00228 de `fee`, que suma la de entrada y la de salida). `funding` aparte (0 en la prueba).
    """
    r = _get(RUTA_HIST_POSICIONES, {"symbol": symbol, "limit": limite})
    if not r["ok"]:
        return r
    data = r.get("data")
    lista = (data.get("positionList") if isinstance(data, dict) else data) or []
    out = []
    for p in lista:
        out.append({
            "id": p.get("positionId"), "symbol": p.get("symbol"), "side": _lado(p.get("side")),
            "qty": _numero(p.get("qty")), "entrada": _numero(p.get("entryPrice")), "cierre": _numero(p.get("closePrice")),
            "comisiones": _numero(p.get("fee")), "funding": _numero(p.get("funding")),
            "pnl_neto": _numero(p.get("realizedPNL")), "apalancamiento": p.get("leverage"),
            "abierta_ms": p.get("ctime"), "cerrada_ms": p.get("mtime"),
        })
    return {"ok": True, "posiciones": out, "latencia_ms": r.get("latencia_ms")}


def historial_ordenes(symbol: Optional[str] = None, limite: int = 50, desde_ms: Optional[int] = None) -> Dict:
    """
    Órdenes ya terminadas (llenas o canceladas), de la más nueva a la más vieja. Campos verificados en vivo (14/12/2026):
    `avgPrice` (precio medio de llenado; no está en la doc), `tradeQty`, `fee` de ESA orden, `price` = "MARKET" en las de
    mercado, `reduceOnly`, `effect` (IOC en mercado), y SL/TP en null (esos viven en las órdenes TP/SL, no en la orden).
    """
    r = _get(RUTA_HIST_ORDENES, {"symbol": symbol, "limit": limite, "startTime": desde_ms})
    if not r["ok"]:
        return r
    data = r.get("data")
    lista = (data.get("orderList") if isinstance(data, dict) else data) or []
    out = []
    for o in lista:
        out.append({
            "id": o.get("orderId"), "client_id": o.get("clientId"), "symbol": o.get("symbol"),
            "side": _lado(o.get("side")), "tipo": o.get("orderType"), "estado": o.get("status"),
            "qty": _numero(o.get("qty")), "ejecutado": _numero(o.get("tradeQty")),
            "precio_medio": _numero(o.get("avgPrice")) or None, "fee": _numero(o.get("fee")),
            "pnl": _numero(o.get("realizedPNL")), "reduce_only": bool(o.get("reduceOnly")),
            "creada_ms": o.get("ctime"), "actualizada_ms": o.get("mtime"),
        })
    return {"ok": True, "ordenes": out, "latencia_ms": r.get("latencia_ms")}


def ordenes_abiertas(symbol: Optional[str] = None, limite: int = 100) -> Dict:
    """Órdenes pendientes (NEW o PART_FILLED), con su stop y take profit si los tienen."""
    r = _get(RUTA_ORDENES, {"symbol": symbol, "limit": limite})
    if not r["ok"]:
        return r
    lista = ((r.get("data") or {}).get("orderList") or []) if isinstance(r.get("data"), dict) else []
    out = []
    for o in lista:
        out.append({
            "id": o.get("orderId"),
            "client_id": o.get("clientId"),
            "symbol": o.get("symbol"),
            "side": _lado(o.get("side")),
            "tipo": o.get("orderType") or o.get("type"),
            "qty": _numero(o.get("qty")),
            "llenado": _numero(o.get("tradeQty")),
            "precio": _numero(o.get("price")) or None,
            "estado": o.get("status"),
            "reduce_only": bool(o.get("reduceOnly")),
            "stop": _numero(o.get("slPrice")) or None,
            "take_profit": _numero(o.get("tpPrice")) or None,
            "creada_ms": o.get("ctime"),
        })
    return {"ok": True, "ordenes": out, "total": (r.get("data") or {}).get("total"),
            "latencia_ms": r.get("latencia_ms")}


def instrumentos(symbols: Optional[str] = None) -> Dict:
    """Reglas de cada par: mínimo, precisión, apalancamiento y si la API puede operarlo. Es público (no requiere firma
    válida) pero se firma igual para no tener un camino de red distinto."""
    r = _get(RUTA_PARES, {"symbols": symbols})
    if not r["ok"]:
        return r
    out = {}
    for p in r.get("data") or []:
        out[p.get("symbol")] = {
            "min_qty": _numero(p.get("minTradeVolume")),
            "decimales_qty": p.get("basePrecision"),
            "decimales_precio": p.get("quotePrecision"),
            "apalancamiento_max": p.get("maxLeverage"),
            "estado": p.get("symbolStatus"),
            "api_habilitada": bool(p.get("isApiSupported")),
        }
    return {"ok": True, "instrumentos": out, "latencia_ms": r.get("latencia_ms")}


# ── Diagnóstico ────────────────────────────────────────────────────────────

def verificar(simbolos=("BTCUSDT", "ETHUSDT")) -> Dict:
    """
    Comprueba de punta a punta la clave con lecturas solamente. No escribe nada en el exchange.
    Devuelve un dict legible con el resultado de cada paso y un `ok` global.
    """
    api_key, _ = _credenciales()
    pasos = {}

    r = saldo()
    pasos["saldo"] = ({"ok": True, "equity_usdt": r["equity_usdt"], "disponible": r["disponible"],
                       "modo_posicion": r["modo_posicion"]} if r["ok"] else {"ok": False, "motivo": r["motivo"]})
    r = posiciones()
    pasos["posiciones"] = ({"ok": True, "abiertas": len(r["posiciones"])} if r["ok"]
                           else {"ok": False, "motivo": r["motivo"]})
    r = ordenes_abiertas()
    pasos["ordenes_abiertas"] = ({"ok": True, "pendientes": len(r["ordenes"])} if r["ok"]
                                  else {"ok": False, "motivo": r["motivo"]})
    r = instrumentos(",".join(simbolos))
    if r["ok"]:
        pasos["instrumentos"] = {"ok": True, "pares": {
            s: ({"api_habilitada": v["api_habilitada"], "estado": v["estado"], "min_qty": v["min_qty"]}
                if (v := r["instrumentos"].get(s)) else "no existe")
            for s in simbolos}}
    else:
        pasos["instrumentos"] = {"ok": False, "motivo": r["motivo"]}

    return {"ok": all(p["ok"] for p in pasos.values()), "clave": enmascarar(api_key),
            "base": BASE_URL, "pasos": pasos}


if __name__ == "__main__":  # python -m signals.bitunix_auth  -> diagnóstico de solo lectura
    import json
    res = verificar()
    print(json.dumps(res, ensure_ascii=False, indent=2))
    raise SystemExit(0 if res["ok"] else 1)
