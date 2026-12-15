"""
Prueba MANUAL de ejecución en Bitunix: abre UNA posición mínima con su stop y su objetivo, muestra qué responde el exchange y
permite cerrarla. La corre una persona, a propósito, con dinero real (no hay testnet). El bot NO usa este módulo.

    python -m signals.bitunix_prueba plan   BTCUSDT long        # muestra el cuerpo exacto; NO manda nada
    python -m signals.bitunix_prueba abrir  BTCUSDT long --confirmo
    python -m signals.bitunix_prueba estado BTCUSDT             # posición, stop/objetivo y órdenes pendientes
    python -m signals.bitunix_prueba cerrar BTCUSDT --confirmo  # cierra a mercado lo que haya abierto

Para que `abrir` y `cerrar` escriban hacen falta DOS cosas: el flag --confirmo y BITUNIX_ESCRITURA=1 en el entorno. Sin las
dos sólo informa. Las credenciales (BITUNIX_API_KEY / BITUNIX_API_SECRET) se leen del entorno y nunca se muestran.

TOPES DUROS (no configurables desde la línea de comandos): sólo BTCUSDT y ETHUSDT; cantidad mínima del par por defecto y nunca
más de TOPE_NOTIONAL_USDT de nocional; apalancamiento por defecto 5, máximo 10; se niega a abrir si el símbolo ya tiene una
posición u órdenes pendientes. El stop va a 1 % del precio y el objetivo a 1,5 % salvo que se indique otra cosa (máx. 5 %).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Dict, Optional

from signals import bitunix_auth as A
from signals import bitunix_ordenes as O

SIMBOLOS = ("BTCUSDT", "ETHUSDT")
TOPE_NOTIONAL_USDT = 60.0
APALANCAMIENTO_DEFECTO = 1
APALANCAMIENTO_MAX = 10
STOP_PCT_DEFECTO = 1.0
TP_PCT_DEFECTO = 1.5
PCT_MAX = 5.0
RUTA_TICKERS = "/api/v1/futures/market/tickers"


class PruebaInvalida(Exception):
    pass


def precio_actual(symbol: str) -> float:
    r = A._get(RUTA_TICKERS, {"symbols": symbol})
    if not r.get("ok"):
        raise PruebaInvalida(f"no se pudo leer el precio de {symbol}: {r.get('motivo')}")
    data = r.get("data")
    fila = next((x for x in (data if isinstance(data, list) else [data]) if isinstance(x, dict) and x.get("symbol") == symbol), None)
    if not fila:
        raise PruebaInvalida(f"el exchange no devolvió el ticker de {symbol}")
    for campo in ("markPrice", "lastPrice"):
        p = A._numero(fila.get(campo))
        if p > 0:
            return p
    raise PruebaInvalida(f"{symbol}: el ticker no trae un precio válido")


def armar_plan(symbol: str, lado: str, precio: float, min_qty: float, *, qty: Optional[float] = None,
               stop_pct: float = STOP_PCT_DEFECTO, tp_pct: float = TP_PCT_DEFECTO,
               apalancamiento: int = APALANCAMIENTO_DEFECTO, dec_precio: Optional[int] = None,
               stop_precio: Optional[float] = None, tp_precio: Optional[float] = None) -> Dict:
    """Todo lo que se va a mandar, validado contra los topes. Puro: no toca la red."""
    if symbol not in SIMBOLOS:
        raise PruebaInvalida(f"símbolo no permitido en la prueba: {symbol} (sólo {', '.join(SIMBOLOS)})")
    if lado not in ("long", "short"):
        raise PruebaInvalida(f"lado inválido: {lado}")
    if not precio > 0 or not min_qty > 0:
        raise PruebaInvalida("precio o cantidad mínima inválidos")
    if not 0 < stop_pct <= PCT_MAX or not 0 < tp_pct <= PCT_MAX:
        raise PruebaInvalida(f"stop y objetivo tienen que estar entre 0 y {PCT_MAX} %")
    if not 1 <= apalancamiento <= APALANCAMIENTO_MAX:
        raise PruebaInvalida(f"apalancamiento entre 1 y {APALANCAMIENTO_MAX} en la prueba")
    cantidad = qty if qty is not None else min_qty
    if cantidad < min_qty:
        raise PruebaInvalida(f"la cantidad {cantidad} es menor que el mínimo del par ({min_qty})")
    nocional = cantidad * precio
    if nocional > TOPE_NOTIONAL_USDT:
        raise PruebaInvalida(f"nocional {nocional:.2f} USDT supera el tope de la prueba ({TOPE_NOTIONAL_USDT:.0f})")
    signo = 1 if lado == "long" else -1
    sl = precio * (1 - signo * stop_pct / 100)
    tp = precio * (1 + signo * tp_pct / 100)
    if stop_precio is not None:                          # niveles absolutos (los de un dibujo): mandan sobre los porcentajes
        sl = stop_precio
    if tp_precio is not None:
        tp = tp_precio
    for nombre, nivel in (("stop", sl), ("objetivo", tp)):
        if abs(nivel / precio - 1) * 100 > PCT_MAX:
            raise PruebaInvalida(f"el {nombre} {nivel} está a más de {PCT_MAX} % del precio {precio}")
    if (lado == "long" and not sl < precio < tp) or (lado == "short" and not tp < precio < sl):
        raise PruebaInvalida(f"con el precio {precio}, el stop {sl} y el objetivo {tp} no quedan del lado correcto de un {lado}")
    if dec_precio is not None:                           # el exchange rechaza precios con más decimales que el par
        sl, tp = round(sl, dec_precio), round(tp, dec_precio)
        if sl == tp or (lado == "long" and not sl < precio < tp) or (lado == "short" and not tp < precio < sl):
            raise PruebaInvalida("con la precisión del par, el stop o el objetivo quedan pegados al precio: usar distancias mayores")
    client_id = O.generar_client_id("prueba")
    cuerpo = O.preparar_orden(symbol, lado, cantidad, tipo="MARKET", sl=sl, tp=tp, client_id=client_id, precio=None)
    return {"symbol": symbol, "lado": lado, "precio_referencia": precio, "qty": cantidad, "nocional_usdt": round(nocional, 4),
            "margen_aprox_usdt": round(nocional / apalancamiento, 4), "apalancamiento": apalancamiento,
            "stop": cuerpo["slPrice"], "objetivo": cuerpo["tpPrice"], "perdida_max_aprox_usdt": round(cantidad * precio * stop_pct / 100, 4),
            "client_id": client_id, "cuerpo": cuerpo}


def _reglas(symbol: str) -> Dict:
    r = A.instrumentos(symbol)
    if not r.get("ok") or symbol not in r["instrumentos"]:
        raise PruebaInvalida(f"no se pudieron leer las reglas de {symbol}: {r.get('motivo')}")
    ins = r["instrumentos"][symbol]
    if not ins["api_habilitada"] or str(ins["estado"]).upper() != "OPEN":
        raise PruebaInvalida(f"{symbol} no está habilitado para operar por API ({ins})")
    return ins


def _permiso_de_escritura(confirmo: bool) -> bool:
    return bool(confirmo and O.escritura_habilitada())


def _imprimir(titulo: str, obj) -> None:
    print(f"\n== {titulo}")
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def _plan(a) -> Dict:
    reglas = _reglas(a.symbol)
    return armar_plan(a.symbol, a.lado, precio_actual(a.symbol), reglas["min_qty"], qty=a.qty, stop_pct=a.stop, tp_pct=a.tp,
                      apalancamiento=a.apal, dec_precio=int(reglas["decimales_precio"]),
                      stop_precio=a.stop_precio, tp_precio=a.tp_precio)


def cmd_plan(a) -> int:
    plan = _plan(a)
    _imprimir("Esto es lo que se mandaría (NO se manda nada)", plan)
    return 0


def cmd_abrir(a) -> int:
    plan = _plan(a)
    _imprimir("Plan", plan)
    if not _permiso_de_escritura(a.confirmo):
        print("\nNo se envió nada: faltan --confirmo y/o BITUNIX_ESCRITURA=1.")
        return 2

    pos = A.posiciones(a.symbol)
    ords = A.ordenes_abiertas(a.symbol)
    if not pos.get("ok") or not ords.get("ok"):
        print("No se pudo comprobar el estado actual de la cuenta; se aborta.")
        return 1
    if pos["posiciones"] or ords["ordenes"]:
        print(f"{a.symbol} ya tiene {len(pos['posiciones'])} posición(es) y {len(ords['ordenes'])} orden(es) pendientes; se aborta.")
        return 1

    for nombre, fn in (("margen aislado", lambda: O.fijar_margen_aislado(a.symbol)),
                       ("apalancamiento", lambda: O.fijar_apalancamiento(a.symbol, a.apal))):
        r = fn()
        print(f"{nombre}: {'ok' if r.get('ok') else 'ERROR ' + str(r.get('motivo'))}")
        if not r.get("ok"):
            print("Se aborta antes de operar.")
            return 1

    r = O.colocar_orden(a.symbol, a.lado, plan["qty"], tipo="MARKET", sl=float(plan["stop"]), tp=float(plan["objetivo"]),
                        client_id=plan["client_id"])
    _imprimir("Respuesta de colocar_orden", r)
    if not r.get("ok"):
        print("\nLa orden NO está confirmada." + (" Puede existir: mirá `estado` antes de reintentar." if r.get("incierta") else ""))
        return 1

    for _ in range(5):                                   # una orden a mercado se llena en un instante; se espera unos segundos
        time.sleep(1.5)
        est = O.estado_orden(plan["client_id"])
        if est.get("ok") and est.get("estado") in O.ESTADOS_FINALES:
            break
    _imprimir("Detalle de la orden por clientId", est)
    return cmd_estado(a)


def cmd_estado(a) -> int:
    pos = A.posiciones(a.symbol)
    ords = A.ordenes_abiertas(a.symbol)
    _imprimir("Posiciones", pos.get("posiciones") if pos.get("ok") else pos)
    _imprimir("Órdenes pendientes", ords.get("ordenes") if ords.get("ok") else ords)
    tpsl = A.tpsl_pendientes(a.symbol)
    _imprimir("Stop y objetivo vivos (órdenes TP/SL, aparte de las pendientes)", tpsl.get("ordenes") if tpsl.get("ok") else tpsl)
    return 0


def cmd_cerrar(a) -> int:
    pos = A.posiciones(a.symbol)
    if not pos.get("ok"):
        print(f"No se pudo leer la posición: {pos.get('motivo')}")
        return 1
    if not pos["posiciones"]:
        print(f"{a.symbol}: no hay posición abierta.")
        return 0
    _imprimir("Se cerraría a mercado", pos["posiciones"])
    if not _permiso_de_escritura(a.confirmo):
        print("\nNo se envió nada: faltan --confirmo y/o BITUNIX_ESCRITURA=1.")
        return 2
    codigo = 0
    for p in pos["posiciones"]:
        r = O.cerrar_posicion_ya(p["id"])
        _imprimir(f"flash close {p['id']}", r)
        codigo |= 0 if r.get("ok") else 1
    return codigo


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Prueba manual de ejecución en Bitunix (dinero real).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for nombre in ("plan", "abrir", "estado", "cerrar"):
        p = sub.add_parser(nombre)
        p.add_argument("symbol", choices=SIMBOLOS)
        if nombre in ("plan", "abrir"):
            p.add_argument("lado", choices=("long", "short"))
            p.add_argument("--qty", type=float, default=None, help="por defecto, la cantidad mínima del par")
            p.add_argument("--stop", type=float, default=STOP_PCT_DEFECTO, help="distancia del stop en %% (defecto 1)")
            p.add_argument("--tp", type=float, default=TP_PCT_DEFECTO, help="distancia del objetivo en %% (defecto 1,5)")
            p.add_argument("--apal", type=int, default=APALANCAMIENTO_DEFECTO)
            p.add_argument("--stop-precio", type=float, default=None, help="stop como precio (manda sobre --stop)")
            p.add_argument("--tp-precio", type=float, default=None, help="objetivo como precio (manda sobre --tp)")
        if nombre in ("abrir", "cerrar"):
            p.add_argument("--confirmo", action="store_true", help="autoriza a escribir (además de BITUNIX_ESCRITURA=1)")
    a = ap.parse_args(argv)
    try:
        return {"plan": cmd_plan, "abrir": cmd_abrir, "estado": cmd_estado, "cerrar": cmd_cerrar}[a.cmd](a)
    except (PruebaInvalida, O.OrdenInvalida) as e:
        print(f"No se puede: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
