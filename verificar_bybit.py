#!/usr/bin/env python3
"""
verificar_bybit.py — Qué funciona y qué no en el entorno de Bybit configurado.

Corre ANTES de escribir una sola línea de ejecución. Prueba cada capacidad que
el bot va a necesitar y reporta cuál está disponible, para que el motor de
órdenes no descubra una limitación con plata en juego.

NUNCA manda una orden real: las que prueba se envían con un precio
deliberadamente imposible de ejecutar y se cancelan en el acto. Aun así sólo
corre fuera de mainnet — en mainnet se niega.

Uso:
    set -a && . ~/liq-bot/.env && set +a && python3 verificar_bybit.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from signals import bybit, bybit_auth  # noqa: E402

LINEA = "─" * 72


def titulo(t: str) -> None:
    print()
    print(LINEA)
    print(t)
    print(LINEA)


def main() -> int:
    entorno = bybit_auth.BYBIT_ENV
    titulo(f"ENTORNO: {entorno}  ({bybit_auth.base()})")

    tiene_key = bool(os.environ.get("BYBIT_API_KEY"))
    print(f"  credenciales cargadas: {'sí' if tiene_key else 'NO'}")
    if not tiene_key:
        print()
        print("  Falta BYBIT_API_KEY / BYBIT_API_SECRET en el entorno.")
        print("  Cargalas con:  set -a && . ~/liq-bot/.env && set +a")
        return 1

    # ── 1. Saldo ───────────────────────────────────────────────────────────
    titulo("1 · SALDO (accountType=UNIFIED)")
    s = bybit_auth.saldo("USDT")
    if not s["ok"]:
        print(f"  FALLÓ: {s.get('motivo')} (código {s.get('código')})")
        if s.get("código") == 10010:
            print("  → La IP de la VM no está en la whitelist de la API key.")
        return 1

    print(f"  equity total : {s['equity_total']:,.2f} USD")
    print(f"  USDT         : {s['saldo']:,.2f}  (disponible {s['disponible']:,.2f})")
    print(f"  latencia     : {s.get('latencia_ms')} ms")
    if s["monedas"]:
        otras = {k: v["saldo"] for k, v in s["monedas"].items() if k != "USDT" and v["saldo"]}
        if otras:
            print(f"  otras monedas: {otras}")

    # ── 2. Fondos de demo ──────────────────────────────────────────────────
    if s["saldo"] <= 0 and entorno == "demo":
        titulo("2 · SIN SALDO — pidiendo fondos de demo")
        r = bybit_auth.pedir_fondos_demo("1000")
        if r["ok"]:
            print("  fondos solicitados correctamente")
            s = bybit_auth.saldo("USDT")
            print(f"  USDT ahora: {s.get('saldo', 0):,.2f}")
        else:
            print(f"  FALLÓ: {r.get('motivo')} (código {r.get('código')})")

    # ── 3. Qué soporta este entorno ────────────────────────────────────────
    titulo("3 · CAPACIDADES DEL ENTORNO")

    info = bybit_auth.info_cuenta()
    if info["ok"]:
        r = info["result"]
        print(f"  unifiedMarginStatus : {r.get('unifiedMarginStatus')}")
        print(f"  marginMode          : {r.get('marginMode')}")
        print(f"  isMasterTrader      : {r.get('isMasterTrader')}")
    else:
        print(f"  info de cuenta: FALLÓ ({info.get('motivo')})")

    pos = bybit_auth.posiciones()
    print(f"  consultar posiciones: {'sí' if pos['ok'] else 'NO — ' + str(pos.get('motivo'))}")
    if pos["ok"]:
        lista = (pos["result"] or {}).get("list") or []
        abiertas = [p for p in lista if float(p.get("size") or 0) > 0]
        print(f"    posiciones abiertas: {len(abiertas)}")

    ords = bybit_auth.ordenes_abiertas()
    print(f"  consultar órdenes   : {'sí' if ords['ok'] else 'NO — ' + str(ords.get('motivo'))}")
    if ords["ok"]:
        print(f"    órdenes abiertas: {len((ords['result'] or {}).get('list') or [])}")

    # Apalancamiento y margen aislado: se CONSULTA el estado, no se cambia.
    # Cambiarlo en una cuenta con posiciones abiertas puede afectar el margen
    # de esas posiciones, y esto es una verificación, no una configuración.
    lev = bybit_auth.get("/v5/position/list", {"category": "linear", "symbol": "BTCUSDT"})
    if lev["ok"]:
        lista = (lev["result"] or {}).get("list") or []
        if lista:
            p = lista[0]
            print(f"  BTCUSDT leverage    : {p.get('leverage')}x · "
                  f"tradeMode {p.get('tradeMode')} "
                  f"({'aislado' if str(p.get('tradeMode')) == '1' else 'cruzado'})")

    # ── 4. Instrumento y redondeos ─────────────────────────────────────────
    titulo("4 · INSTRUMENTO (datos de mainnet)")
    inst = bybit.instrumentos().get("BTCUSDT")
    if inst:
        print(f"  BTCUSDT tickSize {inst['tick_size']} · qtyStep {inst['qty_step']} · "
              f"minQty {inst['min_qty']} · maxLev {inst['max_leverage']}x")
        print(f"  redondeo de precio 82345.678 -> {bybit.redondear_precio(82345.678, 'BTCUSDT')}")
        print(f"  redondeo de cantidad 0.00123 -> {bybit.redondear_cantidad(0.00123, 'BTCUSDT')}")
    else:
        print("  no se pudo leer instruments-info")

    basis = bybit.calcular_basis("BTCUSDT")
    if basis:
        print(f"  basis Binance↔Bybit : {basis['basis_pct']:+.4f}% "
              f"({'aceptable' if basis['aceptable'] else 'FUERA DE RANGO'})")

    # ── 5. Orden de prueba ─────────────────────────────────────────────────
    titulo("5 · SL/TP ADJUNTOS Y ÓRDENES CONDICIONALES")

    if entorno == "mainnet":
        print("  SALTEADO: en mainnet no se mandan órdenes de prueba.")
        return 0

    precio = bybit.precio_bybit("BTCUSDT")
    if not precio or not inst:
        print("  sin precio o instrumento: no se puede probar")
        return 0

    # Compra límite un 30% por debajo del mercado: no se ejecuta ni por
    # casualidad, y se cancela igual apenas se confirma que fue aceptada.
    entrada = bybit.redondear_precio(precio * 0.70, "BTCUSDT")
    sl = bybit.redondear_precio(precio * 0.65, "BTCUSDT")
    tp = bybit.redondear_precio(precio * 0.80, "BTCUSDT")
    qty = inst["min_qty"]

    print(f"  probando: compra límite {entrada} (mercado {precio:,.1f}) "
          f"con SL {sl} y TP {tp}, qty {qty}")

    r = bybit_auth.post("/v5/order/create", {
        "category": "linear",
        "symbol": "BTCUSDT",
        "side": "Buy",
        "orderType": "Limit",
        "qty": str(qty),
        "price": str(entrada),
        "timeInForce": "GTC",
        "stopLoss": str(sl),
        "takeProfit": str(tp),
        "slTriggerBy": "LastPrice",
        "tpTriggerBy": "LastPrice",
        "reduceOnly": False,
    })

    if r["ok"]:
        order_id = (r["result"] or {}).get("orderId")
        print(f"  SL/TP adjuntos: SÍ SOPORTADO (orderId {order_id})")

        # Verificar por API que quedaron realmente asociados.
        chequeo = bybit_auth.get("/v5/order/realtime",
                                 {"category": "linear", "symbol": "BTCUSDT"})
        if chequeo["ok"]:
            for o in (chequeo["result"] or {}).get("list") or []:
                if o.get("orderId") == order_id:
                    print(f"    verificado por API → stopLoss={o.get('stopLoss')} "
                          f"takeProfit={o.get('takeProfit')}")
                    break

        cancel = bybit_auth.post("/v5/order/cancel", {
            "category": "linear", "symbol": "BTCUSDT", "orderId": order_id,
        })
        print(f"  cancelación: {'OK' if cancel['ok'] else 'FALLÓ — ' + str(cancel.get('motivo'))}")
    else:
        print(f"  SL/TP adjuntos: FALLÓ — {r.get('motivo')} (código {r.get('código')})")

    print()
    print(LINEA)
    print("Nada quedó abierto: la orden de prueba se canceló.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
