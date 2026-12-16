"""
Bitunix con la interfaz de `bybit_auth`: el bot habla "Bybit" y este módulo lo traduce a Bitunix.

POR QUÉ UN TRADUCTOR Y NO REESCRIBIR EL BOT
-------------------------------------------
La lógica del bot que decide qué hacer con lo que informa el exchange (reparto de cierres entre trades que comparten
posición, cierre reconstruido por órdenes, reconciliación, kill switch, vencimiento de entradas) está probada y parte de
ella nació de incidentes reales. Reescribirla para otro exchange es arriesgarse a perder esos aprendizajes. En cambio,
este módulo expone EXACTAMENTE las funciones que el bot ya le pide a `bybit_auth` (`get`, `post`, `posiciones`,
`ordenes_abiertas`, `saldo`) y devuelve los datos con la forma de Bybit. El bot elige uno u otro con `signals/exchange.py`
(BOT_EXCHANGE=bitunix); con Bybit no cambia nada.

TRADUCCIONES (todas verificadas contra la API real el 14/12/2026 salvo lo marcado)
  * lado: Bitunix da SELL/BUY para posiciones (no LONG/SHORT). Posición long = "Buy" en Bybit.
  * stop y objetivo de una posición: Bitunix los guarda como órdenes TP/SL aparte (tpsl/get_pending_orders), no en la
    posición; se unen por positionId para dar `stopLoss`/`takeProfit`. Si esa lectura falla, TODA la lectura de posiciones
    falla (la reconciliación lo toma como "no se pudo consultar" y no opera): una posición sin stop visible no se informa
    como si estuviera bien.
  * closed-pnl: una fila por posición cerrada (get_history_positions). `closedPnl` = realizedPNL, que ya es neto de
    comisiones, igual que el de Bybit. Bitunix no separa comisión de apertura y cierre: va todo en `openFee`.
  * `transaction-log` (comisiones y funding del reporte): se arma desde el historial de posiciones cerradas, una fila de comisión
    (`fee`, positiva si se pagó) y una de funding por posición. Bitunix no tiene un log de transacciones. El signo del funding se
    pasa tal cual viene: todavía no se vio uno distinto de 0, así que no está verificado. `startTime` (ms) filtra por cierre.
  * Entradas con disparo por precio (triggerPrice, "entrada stop"): Bitunix no las tiene en place_order. Se RECHAZAN con un
    motivo claro; nunca se convierten en una orden a mercado.

SEGURIDAD
  * Toda escritura pasa por `bitunix_ordenes`, que está apagado sin BITUNIX_ESCRITURA=1 y exige stop y clientId.
  * El apalancamiento lo manda BITUNIX_APALANCAMIENTO (defecto 1), no lo que pida el bot: la cuenta real arranca en 1x.
  * La cuenta es HEDGE (BITUNIX_MODO_POSICION=HEDGE por defecto).
"""

from __future__ import annotations

import os
import time
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

from signals import bitunix_auth as A
from signals import bitunix_ordenes as O

ESTADOS = {"NEW": "New", "PART_FILLED": "PartiallyFilled", "FILLED": "Filled", "CANCELED": "Cancelled",
           "PART_FILLED_CANCELED": "Cancelled", "EXPIRED": "Cancelled", "INIT": "Created"}

# Códigos propios (el bot sólo mira si hay código y si es 5xx): -1 = rechazo claro nuestro, nunca llegó al exchange.
RECHAZO_PROPIO = -1


def base() -> str:
    return A.BASE_URL


def _modo_posicion() -> str:
    return os.environ.get("BITUNIX_MODO_POSICION", "HEDGE").strip().upper() or "HEDGE"


def apalancamiento() -> int:
    try:
        return int(os.environ.get("BITUNIX_APALANCAMIENTO", "1"))
    except ValueError:
        return 1


def _rechazo(motivo: str, codigo: Optional[int] = RECHAZO_PROPIO) -> Dict:
    return {"ok": False, "código": codigo, "motivo": motivo}


def _error(r: Dict) -> Dict:
    """Un fallo de Bitunix con la forma de uno de Bybit: `código` None = sin respuesta (incierto)."""
    return {"ok": False, "código": r.get("código"), "http": r.get("http"), "motivo": r.get("motivo")}


def _bybit_lado(lado: Optional[str]) -> str:
    return "Buy" if lado == "long" else "Sell"


def _lista(filas: List[Dict], latencia=None) -> Dict:
    return {"ok": True, "result": {"list": filas}, "latencia_ms": latencia}


# ── Lecturas ───────────────────────────────────────────────────────────────

def saldo(moneda: str = "USDT") -> Dict:
    r = A.saldo(moneda)
    if not r.get("ok"):
        return _error(r)
    wallet = r["equity_usdt"] - r["pnl_no_realizado"]          # el saldo SIN el PnL no realizado de lo abierto
    return {"ok": True, "entorno": "bitunix", "moneda": moneda, "saldo": wallet, "disponible": r["disponible"],
            "equity_total": r["equity_usdt"],
            "monedas": {moneda: {"saldo": wallet, "disponible": r["disponible"], "equity": r["equity_usdt"],
                                 "usd": r["equity_usdt"]}},
            "latencia_ms": r.get("latencia_ms")}


def posiciones(symbol: Optional[str] = None) -> Dict:
    pos = A.posiciones(symbol)
    if not pos.get("ok"):
        return _error(pos)
    filas = []
    protecciones: Dict[str, Dict] = {}
    if pos["posiciones"]:
        tp = A.tpsl_pendientes(symbol)
        if not tp.get("ok"):
            return _error(tp)                                   # sin saber si tiene stop no se informa nada
        for o in tp["ordenes"]:
            d = protecciones.setdefault(str(o["position_id"]), {})
            if o.get("stop"):
                d["stop"] = o["stop"]
            if o.get("objetivo"):
                d["objetivo"] = o["objetivo"]
    for p in pos["posiciones"]:
        prot = protecciones.get(str(p["id"]), {})
        filas.append({
            "symbol": p["symbol"], "side": _bybit_lado(p["side"]), "size": str(p["qty"]), "avgPrice": str(p["entrada"]),
            "stopLoss": str(prot.get("stop", "")), "takeProfit": str(prot.get("objetivo", "")),
            "leverage": str(p["apalancamiento"]), "liqPrice": str(p["liquidacion"] or ""),
            "unrealisedPnl": str(p["pnl_no_realizado"]), "positionId": p["id"],
        })
    return _lista(filas, pos.get("latencia_ms"))


def ordenes_abiertas(symbol: Optional[str] = None) -> Dict:
    r = A.ordenes_abiertas(symbol)
    if not r.get("ok"):
        return _error(r)
    filas = []
    for o in r["ordenes"]:
        filas.append({
            "symbol": o["symbol"], "side": _bybit_lado(o["side"]), "orderType": "Limit" if str(o["tipo"]).upper() == "LIMIT" else "Market",
            "price": str(o["precio"] or ""), "qty": str(o["qty"]), "orderId": o["id"], "orderLinkId": o["client_id"],
            "stopLoss": str(o["stop"] or ""), "takeProfit": str(o["take_profit"] or ""),
            "createdTime": str(o.get("creada_ms") or 0),
        })
    return _lista(filas, r.get("latencia_ms"))


def _orden_bybit(o: Dict) -> Dict:
    ejecutado = o.get("ejecutado") or 0.0
    medio = o.get("precio_medio") or 0.0
    return {
        "orderId": o.get("id"), "orderLinkId": o.get("client_id"), "symbol": o.get("symbol"),
        "side": _bybit_lado(o.get("side")), "orderType": "Limit" if str(o.get("tipo")).upper() == "LIMIT" else "Market",
        "orderStatus": ESTADOS.get(str(o.get("estado")), str(o.get("estado"))), "reduceOnly": bool(o.get("reduce_only")),
        "cumExecQty": str(ejecutado), "cumExecValue": str(round(ejecutado * medio, 8)), "cumExecFee": str(o.get("fee") or 0.0),
        "updatedTime": str(o.get("actualizada_ms") or 0), "stopOrderType": "",
    }


def _ordenes_por_link_id(olid: str, symbol: Optional[str]) -> Dict:
    est = O.estado_orden(olid)
    if not est.get("ok"):
        return _error(est)
    if not est.get("existe"):
        return _lista([])
    return _lista([_orden_bybit({
        "id": est["orderId"], "client_id": olid, "symbol": symbol, "side": est.get("lado"), "estado": est["estado"],
        "ejecutado": est["ejecutado"], "precio_medio": est.get("precio_medio"), "fee": est["fee"],
        "tipo": "MARKET" if not est.get("precio") else "LIMIT", "reduce_only": False})])


def _historial_ordenes(symbol: Optional[str], limite: int) -> Dict:
    r = A.historial_ordenes(symbol, limite)
    if not r.get("ok"):
        return _error(r)
    return _lista([_orden_bybit(o) for o in r["ordenes"]], r.get("latencia_ms"))


def _closed_pnl(symbol: Optional[str], limite: int) -> Dict:
    r = A.historial_posiciones(symbol, limite)
    if not r.get("ok"):
        return _error(r)
    filas = []
    for p in r["posiciones"]:
        filas.append({
            "symbol": p["symbol"],
            # En closed-pnl `side` es el lado del CIERRE: una posición long se cierra vendiendo.
            "side": "Sell" if p["side"] == "long" else "Buy",
            "closedSize": str(p["qty"]), "avgEntryPrice": str(p["entrada"]), "avgExitPrice": str(p["cierre"]),
            "openFee": str(p["comisiones"]), "closeFee": "0", "closedPnl": str(p["pnl_neto"]),
            "updatedTime": str(p["cerrada_ms"] or 0), "orderId": p["id"],
        })
    return _lista(filas, r.get("latencia_ms"))


def _transaction_log(desde_ms: int, limite: int) -> Dict:
    r = A.historial_posiciones(None, min(max(limite, 1), 100))
    if not r.get("ok"):
        return _error(r)
    filas = []
    for p in r["posiciones"]:
        if desde_ms and int(p.get("cerrada_ms") or 0) < desde_ms:
            continue
        t = str(p.get("cerrada_ms") or 0)
        filas.append({"type": "TRADE", "symbol": p["symbol"], "fee": str(p.get("comisiones") or 0), "cashFlow": "0",
                      "transactionTime": t})
        if p.get("funding"):
            filas.append({"type": "FUNDING", "symbol": p["symbol"], "fee": "0", "cashFlow": str(p["funding"]),
                          "transactionTime": t})
    return _lista(filas, r.get("latencia_ms"))


def get(ruta: str, params: Optional[Dict[str, Any]] = None) -> Dict:
    params = params or {}
    symbol = params.get("symbol")
    if ruta == "/v5/account/transaction-log":
        return _transaction_log(int(params.get("startTime") or 0), int(params.get("limit") or 100))
    if ruta in ("/v5/order/realtime", "/v5/order/history"):
        if params.get("orderLinkId"):
            return _ordenes_por_link_id(params["orderLinkId"], symbol)
        return _historial_ordenes(symbol, int(params.get("limit") or 50))
    if ruta == "/v5/position/closed-pnl":
        return _closed_pnl(symbol, int(params.get("limit") or 50))
    return _rechazo(f"{ruta}: sin traducción a Bitunix (no disponible)")


# ── Escrituras ─────────────────────────────────────────────────────────────

def _num(x) -> Optional[float]:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def _a_tick(valor: Optional[float], tick: Optional[float], modo) -> Optional[float]:
    """`valor` en un múltiplo exacto de `tick`. Sin tick conocido se devuelve igual (el exchange decidirá)."""
    if valor is None or not tick or tick <= 0:
        return valor
    t = Decimal(str(tick))
    return float((Decimal(str(valor)) / t).to_integral_value(rounding=modo) * t)


def _precios_al_tick(symbol: Optional[str], lado: str, precio, sl, tp):
    """Bitunix rechaza precios con más decimales que el par. El bot redondea la entrada, el stop y el objetivo al tick
    de Bybit, pero la regla de volatilidad aleja después el stop y lo deja con hasta 10 decimales (volatilidad.py).
    Acá se llevan al tick de Bitunix. El stop se redondea ALEJÁNDOSE de la entrada (long hacia abajo, short hacia
    arriba): nunca queda más cerca de lo que decidió el bot. El objetivo, hacia la entrada (conservador). Sólo en este
    camino: el de Bybit no cambia."""
    info = instrumentos().get(symbol or "") or {}
    tick = info.get("tick_size")
    lejos = ROUND_FLOOR if lado == "long" else ROUND_CEILING
    return (_a_tick(precio, tick, ROUND_HALF_UP), _a_tick(sl, tick, lejos), _a_tick(tp, tick, lejos))


RUTA_CONFIG = "/api/v1/futures/account/get_leverage_margin_mode"      # lectura; verificada en vivo el 15/12/2026


def _configuracion(symbol: Optional[str]) -> Optional[Dict[str, Any]]:
    """Modo de margen y apalancamiento que tiene HOY el par en Bitunix. None si no se pudo leer o no tiene la forma esperada."""
    r = A._get(RUTA_CONFIG, {"symbol": symbol, "marginCoin": "USDT"})
    d = r.get("data") if r.get("ok") else None
    if not isinstance(d, dict):
        return None
    try:
        base_ = d.get("leverage")
        return {"modo": str(d.get("marginMode") or "").upper(),
                "largo": int(d.get("longLeverage") or base_), "corto": int(d.get("shortLeverage") or base_)}
    except (TypeError, ValueError):
        return None


def _asegurar_configuracion(symbol: Optional[str]) -> Optional[str]:
    """Antes de ABRIR: el par debe estar en margen aislado y con el apalancamiento pedido (BITUNIX_APALANCAMIENTO).
    El tamaño de la posición y la distancia a la liquidación (tamano.py) se calculan con esos dos datos: abrir con otros
    sería operar un riesgo distinto del que el bot cree. Primero se LEE; sólo si difiere se intenta corregir (Bitunix no
    deja cambiarlo con órdenes o posiciones abiertas en el par) y se vuelve a leer. Devuelve None si está bien, o el motivo
    por el que la orden NO sale (nunca se abre con una configuración que no se pudo confirmar)."""
    deseado = apalancamiento()

    def bien(c):
        return bool(c) and c["modo"] == "ISOLATION" and c["largo"] == deseado and c["corto"] == deseado

    c = _configuracion(symbol)
    if bien(c):
        return None
    if c is None:
        return f"{symbol}: no se pudo leer el apalancamiento y el modo de margen en Bitunix; no se abre sin confirmarlos"
    if c["modo"] != "ISOLATION":
        O.fijar_margen_aislado(symbol)
    if c["largo"] != deseado or c["corto"] != deseado:
        O.fijar_apalancamiento(symbol, deseado)
    c2 = _configuracion(symbol)
    if bien(c2):
        return None
    ahora = c2 or c
    return (f"{symbol}: Bitunix está en {ahora['modo']} {ahora['largo']}x/{ahora['corto']}x y se pidió ISOLATION {deseado}x; "
            f"no se pudo corregir (¿hay órdenes o posiciones abiertas en el par?). No se abre.")


def _crear_orden(c: Dict[str, Any]) -> Dict:
    if c.get("triggerPrice"):
        return _rechazo("Bitunix no tiene entradas con disparo por precio: la señal de entrada 'stop' no se puede ejecutar")
    if c.get("reduceOnly") in (True, "true", "True"):
        return _rechazo("las órdenes reduce-only no se envían desde acá (el stop y el objetivo viajan con la entrada)")
    tipo = str(c.get("orderType") or "").upper()
    lado = "long" if c.get("side") == "Buy" else "short" if c.get("side") == "Sell" else None
    if lado is None or tipo not in ("LIMIT", "MARKET"):
        return _rechazo(f"orden no traducible: side={c.get('side')!r} orderType={c.get('orderType')!r}")
    qty, precio = _num(c.get("qty")), _num(c.get("price"))
    desvio = _asegurar_configuracion(c.get("symbol"))
    if desvio:
        return _rechazo(desvio)
    precio, sl, tp = _precios_al_tick(c.get("symbol"), lado, precio, _num(c.get("stopLoss")), _num(c.get("takeProfit")))
    r = O.colocar_orden(c.get("symbol"), lado, qty or 0.0, tipo=tipo, precio=precio, sl=sl,
                        tp=tp, client_id=c.get("orderLinkId"), modo_posicion=_modo_posicion())
    if r.get("ok"):
        return {"ok": True, "result": {"orderId": r.get("orderId"), "orderLinkId": r.get("clientId")}}
    if r.get("incierta"):
        return {"ok": False, "código": None, "motivo": r.get("motivo")}          # sin código = el bot la trata como incierta
    return {"ok": False, "código": r.get("código") if r.get("código") is not None else RECHAZO_PROPIO,
            "http": r.get("http"), "motivo": r.get("motivo")}


def post(ruta: str, cuerpo: Optional[Dict[str, Any]] = None) -> Dict:
    c = cuerpo or {}
    if ruta == "/v5/order/create":
        return _crear_orden(c)
    if ruta == "/v5/order/cancel":
        if not c.get("orderLinkId"):
            return _rechazo("cancelar exige orderLinkId")
        r = O.cancelar_orden(c.get("symbol"), c["orderLinkId"])
        return {"ok": True, "result": {}} if r.get("ok") else {"ok": False, "código": r.get("código") or RECHAZO_PROPIO,
                                                               "motivo": r.get("motivo")}
    if ruta == "/v5/position/set-leverage":
        r = O.fijar_apalancamiento(c.get("symbol"), apalancamiento())
        return {"ok": True, "result": {}} if r.get("ok") else {"ok": False, "código": r.get("código") or RECHAZO_PROPIO,
                                                               "motivo": r.get("motivo")}
    return _rechazo(f"{ruta}: sin traducción a Bitunix (no disponible)")


_INSTRUMENTOS: Dict[str, Dict] = {}
_INSTRUMENTOS_TS = 0.0
_TTL = 3600


def instrumentos() -> Dict[str, Dict]:
    """Reglas de redondeo con el formato de `bybit.instrumentos()`: tick de precio, paso y mínimo de cantidad (cache 1 h)."""
    global _INSTRUMENTOS, _INSTRUMENTOS_TS
    if _INSTRUMENTOS and time.time() - _INSTRUMENTOS_TS < _TTL:
        return _INSTRUMENTOS
    r = A.instrumentos()
    if not r.get("ok"):
        return _INSTRUMENTOS                      # se conserva el cache viejo antes que quedar sin reglas
    out = {}
    for s, v in r["instrumentos"].items():
        try:
            out[s] = {"tick_size": 10 ** -int(v["decimales_precio"]), "qty_step": 10 ** -int(v["decimales_qty"]),
                      "min_qty": float(v["min_qty"]), "max_leverage": float(v["apalancamiento_max"] or 0),
                      "estado": "Trading" if str(v["estado"]).upper() == "OPEN" and v["api_habilitada"] else str(v["estado"])}
        except (KeyError, TypeError, ValueError):
            continue
    if out:
        _INSTRUMENTOS, _INSTRUMENTOS_TS = out, time.time()
    return out
