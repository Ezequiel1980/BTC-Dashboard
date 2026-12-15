"""
Bitunix (futuros): ESCRITURA de órdenes para el bot real. Etapa 2a: cliente + validaciones, todavía SIN conectar al bot.

Nada del bot importa este módulo. Es el único lugar del repo que puede mandar una orden a Bitunix, y está APAGADO por defecto:
sin `BITUNIX_ESCRITURA=1` en el entorno ninguna función de escritura toca la red (devuelve {"ok": False, "motivo": "escritura
desactivada"}). Bitunix no tiene testnet: cualquier prueba con la escritura prendida es dinero real.

Por qué es un módulo aparte de `bitunix_auth.py`: ese es de SOLO LECTURA y sus tests prohíben cualquier ruta de escritura. Acá se
reutilizan su firma y sus lecturas, pero lo que opera vive separado y es fácil de auditar.

Contrato de los resultados (igual que bitunix_auth, nunca levantan):
    {"ok": True, ...}
    {"ok": False, "motivo": "...", "código": n | None, "incierta": bool}
`incierta=True` significa que NO se sabe si la orden llegó (timeout, respuesta ilegible): hay que preguntar por `clientId` antes de
reintentar; reenviar a ciegas puede duplicar la posición. Con el mismo `clientId`, Bitunix rechaza el duplicado (30042).

REGLAS QUE ESTE MÓDULO IMPONE (no son opcionales)
  * Toda orden que ABRE posición lleva stop (slPrice) y del lado correcto del precio (long: stop abajo; short: stop arriba).
  * El `clientId` es obligatorio al abrir: sin él no hay forma de confirmar una respuesta incierta.
  * La cantidad es positiva y se manda como texto (la firma se calcula sobre el mismo texto que viaja).
  * Cuenta en HEDGE (la actual): abrir = tradeSide OPEN; cerrar = tradeSide CLOSE + positionId. En ONE_WAY no se manda tradeSide.

NO se manda tpStopType/slStopType: la doc usa "MARK" en los ejemplos y "MARK_PRICE" en las tablas, y no se puede resolver sin
probar en vivo; se deja el valor por defecto del exchange. VERIFICADO el 14/12/2026 con una orden real: sin tipo explícito el exchange usa LAST_PRICE y la
orden con slPrice/tpPrice nace protegida (ver bitunix_auth.tpsl_pendientes).
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
from typing import Any, Dict, Optional

import requests

from signals import bitunix_auth as A

TIMEOUT = A.TIMEOUT

RUTA_ORDEN = "/api/v1/futures/trade/place_order"
RUTA_CANCELAR = "/api/v1/futures/trade/cancel_orders"
RUTA_CERRAR_YA = "/api/v1/futures/trade/flash_close_position"
RUTA_APALANCAMIENTO = "/api/v1/futures/account/change_leverage"
RUTA_MARGEN = "/api/v1/futures/account/change_margin_mode"
RUTA_SLTP_POSICION = "/api/v1/futures/tpsl/position/place_order"
RUTA_MODIFICAR_SLTP_POSICION = "/api/v1/futures/tpsl/position/modify_order"
RUTA_DETALLE = "/api/v1/futures/trade/get_order_detail"
RUTA_HISTORIAL = "/api/v1/futures/trade/get_history_orders"

# Errores de negocio que la doc lista para trade y que conviene explicar.
MOTIVOS = {
    **A.MOTIVOS,
    20003: "saldo insuficiente",
    20005: "apalancamiento inválido",
    20006: "no se puede cambiar apalancamiento ni margen con órdenes abiertas",
    20007: "orden no encontrada",
    30001: "la orden liquidaría de inmediato: ajustar precio o apalancamiento",
    30004: "la posición no existe",
    30013: "se excede la cantidad máxima por orden",
    30016: "la cantidad es menor que la permitida",
    30017: "la cantidad es menor que el mínimo",
    30018: "reduce-only sin posición abierta",
    30019: "reduce-only no puede ir en el mismo sentido que la posición",
    30040: "el trading de futuros está prohibido en esta cuenta",
    30042: "clientId duplicado",
}

ESTADOS_FINALES = ("FILLED", "CANCELED", "PART_FILLED_CANCELED", "EXPIRED")
_CLIENT_ID = re.compile(r"^[A-Za-z0-9_\-]{1,36}$")


class OrdenInvalida(ValueError):
    """La orden no cumple las reglas del módulo. Se levanta SOLO al preparar, antes de tocar la red."""


def escritura_habilitada() -> bool:
    return os.environ.get("BITUNIX_ESCRITURA", "").strip() == "1"


def _texto(x: float) -> str:
    """Número a texto sin notación científica ni ceros de más (la firma usa este mismo texto)."""
    return f"{float(x):.10f}".rstrip("0").rstrip(".") or "0"


def generar_client_id(prefijo: str = "liq") -> str:
    """clientId único y corto (<= 36). El del bot debería derivarse del trade para que reintentar sea idempotente."""
    return f"{prefijo}-{int(time.time())}-{secrets.token_hex(4)}"


# ── Armado del cuerpo (puro, sin red) ──────────────────────────────────────

def preparar_orden(symbol: str, lado: str, qty: float, *, tipo: str = "MARKET", precio: Optional[float] = None,
                   sl: Optional[float] = None, tp: Optional[float] = None, client_id: Optional[str] = None,
                   modo_posicion: str = "HEDGE", reduce_only: bool = False,
                   abrir: bool = True, position_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Cuerpo de place_order, validado. `lado` es el de la POSICIÓN ("long"/"short"), no el de la orden: abrir un long es BUY, y
    cerrar un long es SELL. Levanta OrdenInvalida ante cualquier cosa dudosa; no toca la red.
    """
    lado = (lado or "").lower()
    if lado not in ("long", "short"):
        raise OrdenInvalida(f"lado inválido: {lado!r}")
    tipo = (tipo or "").upper()
    if tipo not in ("MARKET", "LIMIT"):
        raise OrdenInvalida(f"tipo inválido: {tipo!r}")
    modo_posicion = (modo_posicion or "").upper()
    if modo_posicion not in ("HEDGE", "ONE_WAY"):
        raise OrdenInvalida(f"modo de posición inválido: {modo_posicion!r}")
    if not symbol or not re.fullmatch(r"[A-Z0-9]{4,20}", symbol):
        raise OrdenInvalida(f"símbolo inválido: {symbol!r}")
    try:
        qty = float(qty)
    except (TypeError, ValueError):
        raise OrdenInvalida(f"cantidad inválida: {qty!r}") from None
    if not qty > 0 or qty != qty or qty == float("inf"):
        raise OrdenInvalida(f"la cantidad tiene que ser positiva: {qty!r}")
    if tipo == "LIMIT" and not (precio and precio > 0):
        raise OrdenInvalida("una orden LIMIT necesita precio")
    if client_id is not None and not _CLIENT_ID.match(client_id):
        raise OrdenInvalida(f"clientId inválido (1-36 caracteres alfanuméricos, _ o -): {client_id!r}")

    # Abrir un long compra; cerrar un long vende. Con short, al revés.
    compra = (lado == "long") == bool(abrir)
    cuerpo: Dict[str, Any] = {
        "symbol": symbol,
        "qty": _texto(qty),
        "side": "BUY" if compra else "SELL",
        "orderType": tipo,
    }
    if tipo == "LIMIT":
        cuerpo["price"] = _texto(precio)
        cuerpo["effect"] = "GTC"
    if modo_posicion == "HEDGE":
        cuerpo["tradeSide"] = "OPEN" if abrir else "CLOSE"
    if client_id:
        cuerpo["clientId"] = client_id

    if abrir:
        if not client_id:
            raise OrdenInvalida("abrir posición exige clientId: sin él no se puede confirmar una respuesta incierta")
        if reduce_only:
            raise OrdenInvalida("una orden que abre no puede ser reduce-only")
        if not (sl and sl > 0):
            raise OrdenInvalida("toda posición nueva tiene que llevar stop (sl)")
        if precio:                                   # sólo se puede validar el lado contra un precio conocido
            if lado == "long" and not (sl < precio and (not tp or tp > precio)):
                raise OrdenInvalida("long: el stop va debajo del precio y el objetivo arriba")
            if lado == "short" and not (sl > precio and (not tp or tp < precio)):
                raise OrdenInvalida("short: el stop va encima del precio y el objetivo abajo")
        elif tp and tp > 0 and sl and ((lado == "long" and tp <= sl) or (lado == "short" and tp >= sl)):
            raise OrdenInvalida("el objetivo está del mismo lado que el stop")
        cuerpo["slPrice"] = _texto(sl)
        cuerpo["slOrderType"] = "MARKET"
        if tp and tp > 0:
            cuerpo["tpPrice"] = _texto(tp)
            cuerpo["tpOrderType"] = "MARKET"
    else:
        if modo_posicion == "HEDGE":
            if not position_id:
                raise OrdenInvalida("cerrar en HEDGE exige positionId")
            cuerpo["positionId"] = str(position_id)
        cuerpo["reduceOnly"] = True
    return cuerpo


# ── Red ────────────────────────────────────────────────────────────────────

def _cuerpo_json(cuerpo: Dict[str, Any]) -> str:
    """JSON compacto: la firma se calcula sobre ESTE texto exacto y es el mismo que viaja."""
    return json.dumps(cuerpo, separators=(",", ":"), ensure_ascii=False)


def _post(ruta: str, cuerpo: Dict[str, Any]) -> Dict:
    """
    POST firmado. {"ok": True, "data": ...} o {"ok": False, "motivo", "código", "incierta"}.
    `incierta` = no se sabe si el servidor lo procesó (excepción de red o respuesta ilegible). Un rechazo claro del exchange
    (code != 0) NO es incierto: la orden no existe.
    """
    if not escritura_habilitada():
        return {"ok": False, "código": None, "incierta": False, "motivo": "escritura desactivada (falta BITUNIX_ESCRITURA=1)"}
    api_key, secret = A._credenciales()
    if not api_key or not secret:
        return {"ok": False, "código": None, "incierta": False, "motivo": "sin credenciales (BITUNIX_API_KEY/SECRET)"}

    texto = _cuerpo_json(cuerpo)
    nonce = secrets.token_hex(16)
    timestamp = str(int(time.time() * 1000))
    cabeceras = {
        "api-key": api_key, "nonce": nonce, "timestamp": timestamp,
        "sign": A.firmar(api_key, secret, nonce, timestamp, None, texto),
        "language": "en-US", "Content-Type": "application/json",
    }
    t0 = time.time()
    try:
        r = requests.post(f"{A.BASE_URL}{ruta}", data=texto.encode("utf-8"), headers=cabeceras, timeout=TIMEOUT)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "código": None, "incierta": True, "motivo": f"sin respuesta: {type(e).__name__}"}
    latencia = int((time.time() - t0) * 1000)
    try:
        cuerpo_r = r.json()
    except ValueError:
        return {"ok": False, "código": None, "incierta": True, "http": r.status_code, "latencia_ms": latencia,
                "motivo": "respuesta no es JSON"}
    codigo = cuerpo_r.get("code")
    if r.status_code == 200 and str(codigo) in ("0", "00000"):
        return {"ok": True, "data": cuerpo_r.get("data"), "latencia_ms": latencia}
    try:
        cod = int(codigo)
    except (TypeError, ValueError):
        cod = None
    # Un 5xx puede haber procesado la orden antes de fallar: incierto. Un 4xx/200 con código de negocio: rechazo claro.
    return {"ok": False, "código": cod, "http": r.status_code, "latencia_ms": latencia,
            "incierta": r.status_code >= 500,
            "motivo": MOTIVOS.get(cod) or str(cuerpo_r.get("msg") or f"HTTP {r.status_code}")}


def estado_orden(client_id: str) -> Dict:
    """Lee la orden por clientId. {"ok": True, "existe": bool, "estado", "orderId", "qty", "ejecutado", "fee", "pnl"}."""
    r = A._get(RUTA_DETALLE, {"clientId": client_id})
    if not r.get("ok"):
        # "orden no encontrada" es una respuesta, no un fallo de lectura: significa que NUNCA llegó.
        if r.get("código") == 20007:
            return {"ok": True, "existe": False}
        return r
    d = r.get("data") or {}
    if not d or not d.get("orderId"):
        return {"ok": True, "existe": False}
    return {"ok": True, "existe": True, "estado": str(d.get("status") or ""), "orderId": str(d.get("orderId")),
            "qty": A._numero(d.get("qty")), "ejecutado": A._numero(d.get("tradeQty")),
            # avgPrice no está en la doc, pero viene en las órdenes reales
            "precio_medio": A._numero(d.get("avgPrice")) or None, "fee": A._numero(d.get("fee")),
            "pnl": A._numero(d.get("realizedPNL")), "lado": A._lado(d.get("side")), "precio": A._numero(d.get("price")),
            "sl": A._numero(d.get("slPrice")), "tp": A._numero(d.get("tpPrice"))}


def colocar_orden(symbol: str, lado: str, qty: float, **kw) -> Dict:
    """
    Abre una posición (con stop). Si la respuesta es incierta o el clientId ya existe, CONSULTA antes de dar nada por hecho:
      * la orden existe  -> {"ok": True, "confirmada_por_consulta": True, ...}
      * no existe        -> {"ok": False, "incierta": False, "motivo": ...}  (seguro reintentar con el mismo clientId)
      * no se pudo saber -> {"ok": False, "incierta": True, ...}              (NO reintentar a ciegas)
    Una OrdenInvalida se devuelve como resultado, no se levanta: el ciclo no se cae por una orden mal armada.
    """
    try:
        cuerpo = preparar_orden(symbol, lado, qty, **kw)
    except OrdenInvalida as e:
        return {"ok": False, "código": None, "incierta": False, "invalida": True, "motivo": f"orden inválida: {e}"}
    resp = _post(RUTA_ORDEN, cuerpo)
    if resp.get("ok"):
        d = resp.get("data") or {}
        return {"ok": True, "orderId": str(d.get("orderId") or ""), "clientId": d.get("clientId") or cuerpo.get("clientId"),
                "latencia_ms": resp.get("latencia_ms")}
    if not (resp.get("incierta") or resp.get("código") == 30042):
        return resp
    cid = cuerpo["clientId"]
    est = estado_orden(cid)
    if est.get("ok") and est.get("existe"):
        return {"ok": True, "orderId": est["orderId"], "clientId": cid, "confirmada_por_consulta": True,
                "estado": est["estado"]}
    if est.get("ok"):
        return {"ok": False, "código": resp.get("código"), "incierta": False,
                "motivo": f"{resp.get('motivo')}; consultada: la orden no existe"}
    return {**resp, "incierta": True, "motivo": f"{resp.get('motivo')}; y no se pudo confirmar por consulta ({est.get('motivo')})"}


def cancelar_orden(symbol: str, client_id: str) -> Dict:
    """Cancela una orden pendiente por clientId. ok sólo si Bitunix la lista en successList."""
    resp = _post(RUTA_CANCELAR, {"symbol": symbol, "orderList": [{"clientId": client_id}]})
    if not resp.get("ok"):
        return resp
    d = resp.get("data") or {}
    if any((x or {}).get("clientId") == client_id for x in d.get("successList") or []):
        return {"ok": True}
    fallo = next((x for x in d.get("failureList") or [] if (x or {}).get("clientId") == client_id), {}) or {}
    return {"ok": False, "código": fallo.get("errorCode"), "incierta": False,
            "motivo": str(fallo.get("errorMsg") or "Bitunix no confirmó la cancelación")}


def fijar_apalancamiento(symbol: str, apalancamiento: int, moneda: str = "USDT") -> Dict:
    """Apalancamiento explícito (la cuenta decía 40 y la posición salió con 1: no asumir)."""
    if not isinstance(apalancamiento, int) or isinstance(apalancamiento, bool) or not 1 <= apalancamiento <= 125:
        return {"ok": False, "código": None, "incierta": False, "motivo": f"apalancamiento inválido: {apalancamiento!r}"}
    return _post(RUTA_APALANCAMIENTO, {"symbol": symbol, "marginCoin": moneda, "leverage": apalancamiento})


def fijar_margen_aislado(symbol: str, moneda: str = "USDT") -> Dict:
    """Margen aislado (el modelo de liquidación del bot lo asume). La doc prohíbe cambiarlo con posiciones u órdenes abiertas."""
    return _post(RUTA_MARGEN, {"symbol": symbol, "marginCoin": moneda, "marginMode": "ISOLATION"})


def cerrar_posicion_ya(position_id: str) -> Dict:
    """Cierra a mercado TODA la posición (flash close). Es la salida de emergencia del kill switch."""
    if not position_id:
        return {"ok": False, "código": None, "incierta": False, "motivo": "falta positionId"}
    return _post(RUTA_CERRAR_YA, {"positionId": str(position_id)})


def mover_stop_posicion(symbol: str, position_id: str, sl: float) -> Dict:
    """Cambia el stop de una posición abierta (break-even, trailing). Un solo TP/SL por posición, según la doc."""
    if not (sl and sl > 0):
        return {"ok": False, "código": None, "incierta": False, "motivo": f"stop inválido: {sl!r}"}
    return _post(RUTA_MODIFICAR_SLTP_POSICION, {"symbol": symbol, "positionId": str(position_id), "slPrice": _texto(sl)})
