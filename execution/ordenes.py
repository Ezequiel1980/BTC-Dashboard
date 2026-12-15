"""
Colocar órdenes. El único módulo que manda algo al exchange.

UNA ORDEN, TRES PARTES, UNA SOLA LLAMADA
----------------------------------------
Entrada, stop y take profit se mandan juntos en el mismo `/v5/order/create`.
No es por elegancia: si la entrada se coloca primero y el stop después, existe
una ventana —entre que la entrada se llena y el stop se coloca— en la que hay
una posición apalancada sin pérdida máxima definida. Esa ventana puede durar
milisegundos o, si la segunda llamada falla, para siempre.

Bybit acepta `stopLoss` y `takeProfit` en la creación, así que la posición
nace protegida. Si la API rechazara el combo, se rechaza la operación entera:
no se cae de vuelta a "entro ahora y protejo después".

IDEMPOTENCIA
------------
Cada orden lleva un `orderLinkId` derivado de la señal (símbolo, setup, lado,
precio de entrada y vela de 15m). Si el motor corre dos veces en el mismo
ciclo —un reinicio, un cron solapado—, la segunda orden es rechazada por el
exchange por ID duplicado en vez de abrir una posición doble. El exchange es
el que lleva la cuenta, no una variable del proceso.

PAPER
-----
En PAPER no se llama al exchange: se registra lo que se habría mandado, con
el mismo formato, en el mismo archivo. Así el scorecard mide paper y demo con
el mismo código y los resultados se pueden comparar.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
TRADES = DATA_DIR / "bot_trades.json"

APALANCAMIENTO = float(os.environ.get("BOT_APALANCAMIENTO", "3"))


def _ahora() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _id_orden(señal: Dict) -> str:
    """
    ID estable para la misma señal dentro de la misma vela de 15m.

    Se incluye la vela y no el timestamp exacto: dos corridas del motor en el
    mismo ciclo tienen que producir el MISMO id (para que la segunda choque),
    y dos ciclos distintos ids distintos (para que la señal pueda reaparecer
    en la vela siguiente si el nivel sigue vigente).
    """
    ahora = datetime.now(timezone.utc)
    vela = ahora.replace(minute=(ahora.minute // 15) * 15, second=0, microsecond=0)
    crudo = "|".join([
        señal.get("symbol", ""),
        señal.get("setup", ""),
        señal.get("side", ""),
        f"{señal.get('entry')}",
        vela.strftime("%Y%m%d%H%M"),
    ])
    # Bybit limita orderLinkId a 36 caracteres.
    return "liq" + hashlib.sha1(crudo.encode()).hexdigest()[:24]


def _version_config() -> Optional[str]:
    try:
        from . import config_version
        return config_version.hash_actual()
    except Exception:  # noqa: BLE001
        return None


def _leer_trades() -> Dict:
    """Estricto: si el archivo existe y no se lee, levanta TradesIlegibles (ver bloqueo)."""
    from .bloqueo import leer_trades_estricto
    return leer_trades_estricto(TRADES)


def _guardar_trade(registro: Dict) -> None:
    d = _leer_trades()
    d.setdefault("trades", []).append(registro)
    d["actualizado_at"] = _ahora()
    tmp = TRADES.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, TRADES)


def _ya_registrada(order_link_id: str) -> bool:
    return any(t.get("order_link_id") == order_link_id
               for t in _leer_trades().get("trades") or [])


ESTADOS_VIVOS = ("pendiente", "colocada", "abierto", "abierto_paper")


def virtual_viva(symbol, setup, side) -> Optional[str]:
    """order_link_id de una virtual todavía sin resolver del mismo símbolo/setup/lado, o None."""
    for t in _leer_trades().get("trades") or []:
        if ((t.get("modo") == "VIRTUAL" or t.get("virtual"))
                and t.get("estado") in ESTADOS_VIVOS
                and (t.get("symbol"), t.get("setup"), t.get("side")) == (symbol, setup, side)):
            return t.get("order_link_id")
    return None


def _registro_base(señal: Dict, modo: str, order_link_id: str) -> Dict:
    ctx = señal.get("context") or {}
    tam = ctx.get("tamaño") or {}
    sesgo = ctx.get("sesgo") or {}
    return {
        # Qué variantes habrían tomado esta operación. Se guarda en cada
        # trade —real o virtual— porque es la clave con la que el scorecard
        # arma las cuatro curvas sobre la misma muestra.
        "variantes": ctx.get("variantes") or {},
        "variante_activa": sesgo.get("activa"),
        "order_link_id": order_link_id,
        "modo": modo,
        "entorno": os.environ.get("BYBIT_ENV", "demo"),
        "estado": "pendiente",
        "abierto_at": _ahora(),
        "symbol": señal.get("symbol"),
        "setup": señal.get("setup"),
        "side": señal.get("side"),
        "entry": señal.get("entry"),
        "entry_type": señal.get("entry_type"),
        "stop": señal.get("stop"),
        "targets": señal.get("targets"),
        "rr_planeado": señal.get("rr"),
        "qty": tam.get("cantidad"),
        "riesgo_usd": tam.get("riesgo_usd"),
        "riesgo_objetivo_usd": tam.get("riesgo_objetivo_usd"),
        "notional_usd": tam.get("notional_usd"),
        "margen_usd": tam.get("margen_usd"),
        "model_version": señal.get("model_version"),
        # La versión de config con la que se tomó. Sin esto, un cambio de
        # parámetros en medio de una ventana de medición mezcla dos
        # estrategias en el mismo promedio y nadie se entera.
        "config_version": _version_config(),
        # Trazabilidad: por qué se tomó ESTA señal, no una parecida.
        "trazabilidad": {
            "atr": ctx.get("volatilidad"),
            # El sesgo calculado para el símbolo y para BTC (1h/4h) y el detalle de
            # las cuatro variantes: antes sólo se guardaba el resultado (pasa/no pasa).
            "sesgo": ctx.get("sesgo"),
            # Los nombres de abajo no coincidían con los que escribe el motor
            # (regimen_btc, scorecard_setup, correlacionado_btc): quedaban en null.
            "sesgo_btc": ctx.get("sesgo_btc") or ctx.get("regimen_btc"),
            "regimen_informe": ctx.get("regimen_informe"),
            "basis": ctx.get("basis"),
            "nivel_medido": ctx.get("nivel_medido"),
            "nivel": ctx.get("nivel_barrido") or ctx.get("nivel_objetivo"),
            "correlacion_btc": (ctx.get("correlacion_btc")
                                if ctx.get("correlacion_btc") is not None
                                else ctx.get("correlacionado_btc")),
            "scorecard": ctx.get("scorecard") or ctx.get("scorecard_setup"),
            "tamano": ctx.get("tamaño"),
            "confluencias": señal.get("confluences"),
            # Liquidez mediana (la que decidió) y foto del libro en el
            # instante de la entrada (la que explica el slippage después).
            # Las dos, porque contestan preguntas distintas: una es "¿se
            # podía operar?" y la otra "¿por qué entró a ese precio?".
            "liquidez": ctx.get("liquidez"),
            "libro_en_entrada": ctx.get("libro_en_entrada"),
        },
    }


def registrar_virtual(señal: Dict, motivo_rechazo: Optional[str] = None) -> Dict:
    """
    Registra una señal que NO se ejecuta, para medirla igual.

    Son las que la variante activa rechazó pero alguna otra habría tomado.
    Se guardan con `modo: VIRTUAL` y las resuelve el mismo seguimiento que a
    las de paper, con las velas de 15m.

    Sin esto, comparar V1 contra V3 sería comparar dos períodos distintos: la
    que ejecuta acumula resultados y la otra no acumula nada. Medir las
    cuatro sobre la misma muestra es lo único que hace la comparación
    honesta.

    Una señal que ninguna variante habría tomado no se registra: no aporta a
    ninguna curva y sólo haría crecer el archivo.
    """
    variantes = (señal.get("context") or {}).get("variantes") or {}
    if not any(variantes.values()):
        return {"ok": False, "motivo": "ninguna variante la habría tomado"}

    olid = _id_orden(señal) + "v"
    if _ya_registrada(olid):
        return {"ok": False, "duplicada": True,
                "motivo": "ya registrada en esta vela"}

    # UNA VIRTUAL VIVA POR (SÍMBOLO, SETUP, LADO). El id de arriba incluye el
    # precio de entrada, que se corre unos pesos en cada ciclo mientras el
    # mismo setup sigue vigente; sin este chequeo cada ciclo de 15 min creaba
    # una virtual nueva de la MISMA idea (27/11/2026: 23 largos de BTC en 8 h,
    # un solo episodio contado 23 veces). Es la misma regla que ya frena a las
    # reales; las virtuales siguen sin ocupar lugar en los límites de exposición.
    viva = virtual_viva(señal.get("symbol"), señal.get("setup"), señal.get("side"))
    if viva:
        return {"ok": False, "duplicada": True,
                "motivo": f"ya hay una virtual viva del mismo setup ({viva})"}

    registro = _registro_base(señal, "VIRTUAL", olid)
    registro["estado"] = "abierto_paper"
    registro["virtual"] = True
    registro["motivo_no_ejecutada"] = motivo_rechazo
    _guardar_trade(registro)

    tomadas = [v for v, p in variantes.items() if p]
    logger.info(f"VIRTUAL · {señal.get('symbol')} {señal.get('side')} "
                f"· la habrían tomado: {', '.join(tomadas)}")
    return {"ok": True, "modo": "VIRTUAL", "orden_id": olid,
            "variantes_que_entran": tomadas}


def colocar(señal: Dict, permiso: Dict) -> Dict:
    """
    Coloca una señal según el modo que decidió `modos.puede_ejecutar`.

    Devuelve lo que pasó. Nunca tira: un fallo de colocación se convierte en
    un error contado por el kill switch, y tres seguidos frenan el bot.
    """
    modo = permiso.get("modo")
    if not permiso.get("ejecutar"):
        return {"ok": False, "modo": modo, "motivo": permiso.get("motivo")}

    olid = _id_orden(señal)

    if _ya_registrada(olid):
        return {"ok": False, "modo": modo, "duplicada": True,
                "motivo": f"la señal ya se registró en esta vela ({olid})"}

    registro = _registro_base(señal, modo, olid)
    # Instancia REAL que copia al demo (signals/espejo.py): de qué orden del demo viene. Sólo si existe: el registro del demo no cambia.
    if (señal.get("context") or {}).get("espejo_de"):
        registro["espejo_de"] = señal["context"]["espejo_de"]

    if not permiso.get("real"):
        registro["estado"] = "abierto_paper"
        if permiso.get("degradado"):
            registro["degradado_de_live"] = permiso.get("motivo")
        _guardar_trade(registro)
        logger.info(f"PAPER · {señal.get('symbol')} {señal.get('side')} "
                    f"{registro.get('qty')} @ {señal.get('entry')}")
        return {"ok": True, "modo": "PAPER", "real": False,
                "orden_id": olid, "degradado": permiso.get("degradado"),
                "motivo": permiso.get("motivo")}

    return _colocar_real(señal, registro, olid, permiso)


def _es_incierta(resp: Dict) -> bool:
    """True si no sabemos si el exchange procesó el pedido (no hubo un rechazo explícito)."""
    if resp.get("ok"):
        return False
    if resp.get("código") is not None and int(resp.get("http") or 200) < 500:
        return False  # el exchange contestó con un retCode: rechazo claro
    # Sin credenciales nunca se mandó nada: no hay nada que confirmar.
    return not str(resp.get("motivo", "")).startswith("sin credenciales")


def _consultar_por_link_id(symbol, olid: str) -> Dict:
    """
    Pregunta al exchange si existe una orden con ese orderLinkId.
    {"consulta_ok": bool, "existe": bool, "orderId": str|None}. Mira las órdenes
    recientes (realtime incluye las ya llenadas/canceladas) y, si no está, el historial.
    """
    from signals.exchange import bybit_auth

    ok = False
    for ruta in ("/v5/order/realtime", "/v5/order/history"):
        r = bybit_auth.get(ruta, {"category": "linear", "symbol": symbol, "orderLinkId": olid})
        if not r.get("ok"):
            continue
        ok = True
        for o in (r.get("result") or {}).get("list") or []:
            if o.get("orderLinkId") == olid:
                return {"consulta_ok": True, "existe": True, "orderId": o.get("orderId")}
    return {"consulta_ok": ok, "existe": False, "orderId": None}


def _colocar_real(señal: Dict, registro: Dict, olid: str,
                  permiso: Dict) -> Dict:
    from signals.exchange import bybit_auth
    from . import kill_switch

    qty = registro.get("qty")
    if not qty:
        return {"ok": False, "modo": "LIVE",
                "motivo": "la señal no tiene tamaño calculado"}

    lado = "Buy" if señal.get("side") == "long" else "Sell"

    cuerpo = {
        "category": "linear",
        "symbol": señal.get("symbol"),
        "side": lado,
        "orderType": "Limit" if señal.get("entry_type") == "limit" else "Market",
        "qty": str(qty),
        "timeInForce": "GTC",
        "orderLinkId": olid,
        # Stop y TP en la misma llamada: la posición nace protegida.
        "stopLoss": str(señal.get("stop")),
        "slTriggerBy": "MarkPrice",
        "positionIdx": 0,
        "reduceOnly": False,
    }

    if señal.get("entry_type") == "limit":
        cuerpo["price"] = str(señal.get("entry"))
    else:
        # Entrada stop: orden condicional que se activa al cruzar el precio.
        cuerpo["orderType"] = "Market"
        cuerpo["triggerPrice"] = str(señal.get("entry"))
        cuerpo["triggerDirection"] = 1 if señal.get("side") == "long" else 2
        cuerpo["triggerBy"] = "LastPrice"

    targets = señal.get("targets") or []
    if targets:
        cuerpo["takeProfit"] = str(targets[0])
        cuerpo["tpTriggerBy"] = "MarkPrice"

    resp = bybit_auth.post("/v5/order/create", cuerpo)

    # RESPUESTA INCIERTA (timeout, corte, respuesta que no es JSON, HTTP 5xx): el
    # exchange pudo haber recibido y ejecutado la orden aunque nosotros no
    # lo sepamos. Marcarla "fallida" sin mirar deja una posición real que el bot
    # no sigue. Se pregunta por el orderLinkId antes de decidir.
    incierta = False
    if not resp.get("ok") and _es_incierta(resp):
        estado_ex = _consultar_por_link_id(señal.get("symbol"), olid)
        if estado_ex.get("existe"):
            logger.warning(f"orden {olid}: sin respuesta al crear, pero el exchange SÍ la tiene "
                           f"({estado_ex.get('orderId')}); se registra como colocada")
            resp = {"ok": True, "result": {"orderId": estado_ex.get("orderId")}}
            registro["confirmada_tras_incierto"] = True
        elif estado_ex.get("consulta_ok"):
            registro["incierta_descartada"] = resp.get("motivo")  # confirmado: no existe
        else:
            incierta = True

    if incierta:
        # No se pudo confirmar ni descartar. Se deja como colocada para que el
        # seguimiento la resuelva contra el exchange (la cancela si no existe,
        # la sigue si existe) y se cuenta como error para el kill switch.
        motivo = resp.get("motivo") or "respuesta incierta"
        registro["estado"] = "colocada"
        registro["sin_confirmar"] = True
        registro["error"] = motivo
        _guardar_trade(registro)
        kill_switch.registrar_error(
            f"{señal.get('symbol')} {señal.get('side')}: {motivo} (orden sin confirmar)")
        logger.error(f"orden {olid} SIN CONFIRMAR · {señal.get('symbol')}: {motivo}; "
                     "queda registrada para que el seguimiento la resuelva")
        return {"ok": False, "modo": "LIVE", "motivo": f"{motivo} (sin confirmar)",
                "sin_confirmar": True}

    if not resp.get("ok"):
        motivo = resp.get("motivo") or "error desconocido"
        registro["estado"] = "fallida"
        registro["error"] = motivo
        _guardar_trade(registro)
        kill_switch.registrar_error(
            f"{señal.get('symbol')} {señal.get('side')}: {motivo}")
        logger.error(f"orden rechazada · {señal.get('symbol')}: {motivo}")
        return {"ok": False, "modo": "LIVE", "motivo": motivo,
                "código": resp.get("código")}

    kill_switch.limpiar_errores()

    resultado = resp.get("result") or {}
    registro["estado"] = "colocada"
    registro["order_id"] = resultado.get("orderId")
    try:
        _guardar_trade(registro)
    except Exception as e:  # noqa: BLE001
        # La orden YA está en el exchange y no se pudo anotar: se deja el
        # registro completo en el log y se frena el bot hasta que alguien lo
        # concilie a mano. Callarlo dejaría una posición real sin seguimiento.
        logger.critical(f"ORDEN REAL SIN REGISTRAR ({e!r}): "
                        + json.dumps(registro, ensure_ascii=False, default=str))
        kill_switch.disparar(
            f"orden real {olid} colocada pero no se pudo registrar: {e!r}",
            {"registro": registro})
        return {"ok": False, "modo": "LIVE", "sin_registrar": True,
                "motivo": f"orden colocada pero no registrada: {e!r}",
                "order_link_id": olid, "orden_id": resultado.get("orderId")}

    logger.info(f"ORDEN · {señal.get('symbol')} {lado} {qty} @ "
                f"{señal.get('entry')} sl {señal.get('stop')} "
                f"· {resultado.get('orderId')}")

    return {"ok": True, "modo": "LIVE", "real": True,
            "entorno": permiso.get("entorno"),
            "orden_id": resultado.get("orderId"), "order_link_id": olid}


def configurar_apalancamiento(symbols: List[str]) -> Dict:
    """
    Fija el apalancamiento antes de operar.

    Se hace una vez por símbolo y no en cada orden: el apalancamiento es
    propiedad de la posición en Bybit, y mandarlo repetido devuelve 110043
    ("leverage not modified"), que no es un error pero ensucia el log.
    """
    from signals.exchange import bybit_auth

    out = {}
    for s in symbols:
        resp = bybit_auth.post("/v5/position/set-leverage", {
            "category": "linear", "symbol": s,
            "buyLeverage": str(APALANCAMIENTO),
            "sellLeverage": str(APALANCAMIENTO),
        })
        if resp.get("ok") or resp.get("código") == 110043:
            out[s] = f"{APALANCAMIENTO}x"
        else:
            out[s] = f"error: {resp.get('motivo')}"
    return out


def abiertos() -> List[Dict]:
    """Los trades que el bot cree abiertos. Lo que el exchange cree lo dice
    reconciliacion.py — y cuando no coinciden, manda el kill switch."""
    return [t for t in _leer_trades().get("trades") or []
            if t.get("estado") in ("pendiente", "colocada", "abierto",
                                   "abierto_paper")]
