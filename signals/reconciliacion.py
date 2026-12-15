"""
Reconciliación: qué cree el bot que tiene vs. qué tiene de verdad en Bybit.

Corre al arrancar y después de cada reconexión, ANTES de operar. Es la
diferencia entre un bot que sabe en qué está parado y uno que opera a ciegas
sobre un estado que cree verdadero.

LOS CUATRO DESACUERDOS POSIBLES
-------------------------------
    huérfana     posición en el exchange que el bot no conoce
    fantasma     posición que el bot cree abierta y no existe
    desajustada  existe en los dos lados pero con tamaño o lado distinto
    sin_proteger posición abierta sin stop loss

El más peligroso NO es el que parece. Una huérfana es incómoda pero visible.
`sin_proteger` es el que arruina una cuenta: una posición abierta sin stop,
que nadie está mirando porque el bot no la tiene en su estado.

QUÉ HACE AL ENCONTRAR UNO
-------------------------
Reporta y pausa. **No cierra nada ni corrige nada por su cuenta.** Cerrar una
posición que el bot no entiende puede realizar una pérdida que iba a
recuperarse, o cancelar la cobertura de algo que sí estaba bien. La decisión
es de una persona; el trabajo de este módulo es que la persona se entere.

La única excepción propuesta —y que igual requiere aprobación explícita— es
poner un stop a una posición desprotegida: ahí el riesgo de no hacer nada es
ilimitado.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from .exchange import bybit_auth

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
TRADES = DATA_DIR / "bot_trades.json"
SALIDA = DATA_DIR / "bot_reconciliacion.json"

# Los estados en los que el bot cree que el trade está vivo en el exchange.
ESTADOS_VIVOS = ("colocada", "abierto")

# Los modos que NO existen en el exchange: no se comparan contra él.
MODOS_SIMULADOS = ("PAPER", "VIRTUAL", "OFF")


def _estado_local() -> List[Dict]:
    """
    Lo que el bot cree tener EN EL EXCHANGE. Vacío si todavía no operó nunca.

    Sale del libro de trades, que es donde el bot anota lo que coloca. Antes
    leía un `bot_posiciones.json` que NINGÚN módulo escribe: el archivo nunca
    existió, así que esta función devolvía siempre una lista vacía y la
    reconciliación contestaba "ok, 0 y 0" en todos los ciclos sin comparar
    nada. Eso no es un chequeo, es una frase tranquilizadora — y es lo que
    tapó durante seis días que el bot tenía dos posiciones trabadas que le
    impedían operar: el log decía 0 posiciones y el gating rechazaba todo
    porque ya había 2.

    Sólo entran las de modo LIVE. Las de PAPER y VIRTUAL no existen del otro
    lado, y compararlas inventaría una "fantasma" por cada una en cada
    ciclo — que frena el bot por un desacuerdo que no existe.
    """
    try:
        if not TRADES.exists():
            return []
        datos = json.loads(TRADES.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"estado local ilegible: {e}")
        return []

    out = []
    for t in datos.get("trades") or []:
        if t.get("modo") in MODOS_SIMULADOS or t.get("virtual"):
            continue
        if t.get("estado") not in ESTADOS_VIVOS:
            continue
        try:
            size = float(t.get("qty") or 0)
        except (TypeError, ValueError):
            size = 0.0
        out.append({
            "symbol": t.get("symbol"),
            "side": t.get("side"),
            "size": size,
            "entry": t.get("entry"),
            "estado": t.get("estado"),
            "order_link_id": t.get("order_link_id"),
        })
    return out


def _posiciones_exchange() -> Optional[List[Dict]]:
    """
    Lo que Bybit dice que hay. None si no se pudo consultar — que NO es lo
    mismo que "no hay nada", y por eso no se devuelve lista vacía.
    """
    resp = bybit_auth.posiciones()
    if not resp["ok"]:
        logger.error(f"no se pudieron leer las posiciones: {resp.get('motivo')}")
        return None

    out = []
    for p in (resp["result"] or {}).get("list") or []:
        try:
            tamaño = float(p.get("size") or 0)
        except (TypeError, ValueError):
            continue
        if tamaño <= 0:
            continue
        out.append({
            "symbol": p.get("symbol"),
            "side": "long" if p.get("side") == "Buy" else "short",
            "size": tamaño,
            "entry": float(p.get("avgPrice") or 0),
            "stop_loss": float(p.get("stopLoss") or 0) or None,
            "take_profit": float(p.get("takeProfit") or 0) or None,
            "leverage": p.get("leverage"),
            "liq_price": float(p.get("liqPrice") or 0) or None,
            "pnl_no_realizado": float(p.get("unrealisedPnl") or 0),
        })
    return out


def _ordenes_exchange() -> List[Dict]:
    resp = bybit_auth.ordenes_abiertas()
    if not resp["ok"]:
        return []
    return [
        {
            "symbol": o.get("symbol"),
            "side": "long" if o.get("side") == "Buy" else "short",
            "tipo": o.get("orderType"),
            "precio": o.get("price"),
            "qty": o.get("qty"),
            "order_id": o.get("orderId"),
            "stop_loss": o.get("stopLoss") or None,
            "take_profit": o.get("takeProfit") or None,
        }
        for o in (resp["result"] or {}).get("list") or []
    ]


def reconciliar() -> Dict:
    """
    Compara los dos estados y reporta los desacuerdos.

    `puede_operar` es False ante cualquier desacuerdo **y** si no se pudo
    consultar el exchange: no saber qué hay abierto es razón suficiente para
    no abrir nada más.
    """
    locales = _estado_local()
    remotas = _posiciones_exchange()
    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if remotas is None:
        salida = {
            "revisado_at": ahora,
            "ok": False,
            "puede_operar": False,
            "motivo": "no se pudo consultar el exchange",
            "desacuerdos": [],
        }
        _guardar(salida)
        return salida

    por_clave_local = {(p["symbol"], p["side"]): p for p in locales}
    por_clave_remota = {(p["symbol"], p["side"]): p for p in remotas}

    # Las órdenes abiertas se consultan una sola vez: además del conteo del
    # informe, son lo que distingue "entrada límite esperando que el precio
    # llegue" de "el bot cree que tiene algo que no existe". El estado local
    # no alcanza para esa diferencia —"colocada" es lo mismo en los dos
    # casos— y sin ella toda orden límite sin llenar sería una fantasma y
    # frenaría el bot en el ciclo siguiente a colocarla.
    ordenes_abiertas = _ordenes_exchange()
    con_orden = {(o.get("symbol"), o.get("side")) for o in ordenes_abiertas}

    desacuerdos = []

    for clave, remota in por_clave_remota.items():
        local = por_clave_local.get(clave)

        if not local:
            desacuerdos.append({
                "tipo": "huerfana",
                "symbol": remota["symbol"],
                "detalle": (
                    f"{remota['side']} {remota['size']} abierta en el exchange "
                    f"y el bot no la conoce"
                ),
                "posicion": remota,
            })
        elif (local.get("estado") == "colocada" and clave in con_orden):
            # Se está llenando: queda parte de la orden en el libro, así que
            # el tamaño de la posición todavía no tiene por qué coincidir.
            pass
        elif abs(local.get("size", 0) - remota["size"]) > 1e-9:
            desacuerdos.append({
                "tipo": "desajustada",
                "symbol": remota["symbol"],
                "detalle": (
                    f"el bot cree {local.get('size')} y el exchange tiene "
                    f"{remota['size']}"
                ),
                "posicion": remota,
            })

        # Se revisa SIEMPRE, la conozca el bot o no: una posición sin stop es
        # el problema más caro de los cuatro.
        if not remota.get("stop_loss"):
            desacuerdos.append({
                "tipo": "sin_proteger",
                "symbol": remota["symbol"],
                "detalle": (
                    f"{remota['side']} {remota['size']} abierta SIN stop loss "
                    f"(liquidación en {remota.get('liq_price') or 'desconocida'})"
                ),
                "posicion": remota,
            })

    for clave, local in por_clave_local.items():
        if clave in por_clave_remota:
            continue
        if local.get("estado") == "colocada" and clave in con_orden:
            # La entrada límite está puesta y el precio no llegó. No hay
            # posición porque todavía no tiene que haberla.
            continue
        desacuerdos.append({
            "tipo": "fantasma",
            "symbol": local.get("symbol"),
            "detalle": "el bot la cree abierta y no existe en el exchange",
            "posicion": local,
        })

    salida = {
        "revisado_at": ahora,
        "ok": not desacuerdos,
        "puede_operar": not desacuerdos,
        "posiciones_exchange": len(remotas),
        "posiciones_bot": len(locales),
        "ordenes_abiertas": len(ordenes_abiertas),
        "desacuerdos": desacuerdos,
        # El bot NO corrige solo: reporta y pausa. Cerrar algo que no entiende
        # puede realizar una pérdida que iba a recuperarse.
        "accion": "ninguna automática: revisar y resolver a mano",
    }

    _guardar(salida)

    if desacuerdos:
        for d in desacuerdos:
            logger.error(f"RECONCILIACIÓN · {d['tipo']} · {d['symbol']}: {d['detalle']}")
    else:
        logger.info(
            f"reconciliación OK: {len(remotas)} posiciones, "
            f"{salida['ordenes_abiertas']} órdenes"
        )

    return salida


def _guardar(salida: Dict) -> None:
    try:
        tmp = SALIDA.with_suffix(".tmp")
        tmp.write_text(json.dumps(salida, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, SALIDA)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo guardar la reconciliación: {e}")


def mensaje_alerta(salida: Dict) -> str:
    """Texto para Telegram cuando hay desacuerdos."""
    if salida.get("ok"):
        return ""

    lineas = ["⚠️ <b>Reconciliación con desacuerdos</b>", ""]

    if salida.get("motivo"):
        lineas.append(salida["motivo"])
    else:
        for d in salida.get("desacuerdos", []):
            etiqueta = {
                "huerfana": "Posición desconocida",
                "fantasma": "Posición que no existe",
                "desajustada": "Tamaño distinto",
                "sin_proteger": "SIN STOP LOSS",
            }.get(d["tipo"], d["tipo"])
            lineas.append(f"• <b>{etiqueta}</b> — {d['symbol']}: {d['detalle']}")

    lineas += ["", "El bot no abre nada nuevo hasta que esto se resuelva."]
    return "\n".join(lineas)


def configurar_apalancamiento(symbols: List[str], objetivo: float = 3.0) -> Dict:
    """
    Fija el apalancamiento por símbolo, SOLO donde no hay posición abierta.

    Cambiarlo con una posición abierta recalcula su margen y puede mover el
    precio de liquidación de algo que ya está corriendo. No vale la pena: el
    símbolo queda como está y se informa.
    """
    remotas = _posiciones_exchange()
    if remotas is None:
        return {"ok": False, "motivo": "no se pudieron leer las posiciones"}

    con_posicion = {p["symbol"] for p in remotas}
    resultados = {}

    for symbol in symbols:
        if symbol in con_posicion:
            resultados[symbol] = "salteado: tiene posición abierta"
            continue

        r = bybit_auth.post("/v5/position/set-leverage", {
            "category": "linear",
            "symbol": symbol,
            "buyLeverage": str(objetivo),
            "sellLeverage": str(objetivo),
        })

        if r["ok"]:
            resultados[symbol] = f"{objetivo}x"
        elif r.get("código") == 110043:
            # "leverage not modified": ya estaba en ese valor.
            resultados[symbol] = f"{objetivo}x (ya estaba)"
        else:
            resultados[symbol] = f"falló: {r.get('motivo')}"

    return {"ok": True, "objetivo": objetivo, "resultados": resultados}
