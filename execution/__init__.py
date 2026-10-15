"""
Ejecución del LIQ-Bot: lo que convierte una señal en una orden.

    modos.py        OFF / PAPER / LIVE por setup, y el portón del scorecard
    kill_switch.py  las siete condiciones que frenan el bot
    ordenes.py      el único módulo que le manda algo al exchange
    avisos.py       Telegram
    resumen.py      el resumen diario
    ciclo.py        una pasada: verificar, generar, colocar
    cli.py          las acciones manuales (reanudar, cambiar modo, saldo)

El límite con `signals/` es: signals DECIDE, execution ACTÚA. Nada en signals
manda órdenes, y nada en execution decide si una señal es buena. Mantener esa
línea es lo que permite correr el motor contra datos históricos sin riesgo de
que algo toque el exchange.
"""

__all__ = ["modos", "kill_switch", "ordenes", "avisos", "resumen", "ciclo"]
