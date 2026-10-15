#!/usr/bin/env python3
"""
Las señales de la corrida actual, con todo lo que hace falta para auditarlas.

Existe aparte del motor porque contesta una pregunta distinta: el motor decide
y registra; esto explica una decisión a una persona. Imprime los números del
dimensionamiento, el ATR, la distancia a liquidación y el estado del
scorecard, que es lo que hay que mirar antes de confiar en una señal.

    ./venv/bin/python3 mostrar_senales.py
    ./venv/bin/python3 mostrar_senales.py --saltear-horario
    ./venv/bin/python3 mostrar_senales.py --symbols BTCUSDT,ETHUSDT
"""

from __future__ import annotations

import argparse
import logging
import sys

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--saltear-horario", action="store_true")
    ap.add_argument("--symbols", default=None)
    ap.add_argument("--incluir-rechazadas", action="store_true")
    args = ap.parse_args()

    from signals import capital, motor, tamano

    cap = capital.resumen(forzar=True)
    if not cap.get("ok"):
        print(f"No se pudo leer el capital: {cap.get('motivo')}")
        return 1

    print("CAPITAL")
    print(f"  equity total de la cuenta  {cap['equity_total']:>14,.2f} USD")
    print(f"  capital del bot ({cap['capital_pct']:.0%})      "
          f"{cap['capital_bot']:>14,.2f} USD")
    print(f"  margen por trade ({cap['margen_pct']:.0%})     "
          f"{cap['margen_por_trade']:>14,.2f} USD")
    print(f"  nocional por trade ({cap['apalancamiento']:.0f}x)  "
          f"{cap['nocional_por_trade']:>14,.2f} USD")
    print()

    symbols = args.symbols.split(",") if args.symbols else None
    r = motor.correr(saltear_horario=args.saltear_horario, symbols=symbols)

    señales = list(r.get("señales") or [])
    if args.incluir_rechazadas:
        señales += list(r.get("rechazadas") or [])

    if not señales:
        print("Sin señales en esta corrida.")
        print(f"({r['resumen']['evaluadas']} evaluadas, "
              f"{r['resumen']['rechazadas']} rechazadas)")
        return 0

    print(f"SEÑALES ({r['resumen']['validas']} válidas de "
          f"{r['resumen']['evaluadas']} evaluadas · BTC {r.get('regimen_btc')})")
    print()

    for i, s in enumerate(señales, 1):
        ctx = s.get("context") or {}
        tam = ctx.get("tamaño") or {}
        vol = ctx.get("volatilidad") or {}
        liq = ctx.get("liquidacion") or {}
        sc = ctx.get("scorecard") or {}
        rechazos = s.get("rechazos") or []

        estado = "RECHAZADA" if rechazos else "ACEPTADA"
        print(f"{i}. {s['symbol']} · Setup {s['setup']} · "
              f"{s['side'].upper()} · {estado}")
        print(f"   entrada {s['entry']} ({s['entry_type']})  "
              f"stop {s['stop']}  T1 {(s.get('targets') or [None])[0]}  "
              f"R:R {s.get('rr')}")

        if tam.get("ok"):
            print(f"   margen   {tam['margen_usd']:>12,.2f} USD "
                  f"({tam['margen_pct_capital']}% del capital)")
            print(f"   nocional {tam['notional_usd']:>12,.2f} USD "
                  f"({tam['apalancamiento']:.0f}x)")
            print(f"   cantidad {tam['cantidad']:>12}")
            print(f"   1R       {tam['riesgo_usd']:>12,.2f} USD "
                  f"({tam['riesgo_pct_capital']}% del capital) · "
                  f"stop a {tam['distancia_stop_pct']}%")
        elif tam:
            print(f"   sin tamaño: {tam.get('motivo')}")

        if vol.get("atr_pct") is not None:
            ajuste = (" · stop AJUSTADO por ATR" if vol.get("ajustado")
                      else " · sin ajustar")
            print(f"   ATR 15m  {vol['atr_pct']}% · stop a "
                  f"{vol.get('stop_en_atr')} ATR{ajuste}")
            if vol.get("ajustado"):
                print(f"            R:R pasó de {vol.get('rr_original')} a "
                      f"{vol.get('rr_final')} al alejar el stop")

        if liq:
            print(f"   liquidación {liq.get('precio_liquidacion')} · "
                  f"{liq.get('multiplo')}x la distancia del stop "
                  f"(mínimo {liq.get('multiplo_minimo')}x)")

        if sc.get("veredicto"):
            print(f"   scorecard {s['setup']}: {sc['veredicto']} "
                  f"(n efectivo {sc.get('n_efectivo')})")

        conf = s.get("confluences") or []
        if conf:
            for c in conf:
                if isinstance(c, dict):
                    print(f"   confluencia: {c.get('detalle')} "
                          f"[{c.get('estado')}] suma={c.get('suma')}")

        if rechazos:
            for m in rechazos:
                print(f"   RECHAZO: {m}")
        print()

    return 0


if __name__ == "__main__":
    sys.exit(main())
