#!/usr/bin/env python3
"""
bot_sim.py — el SIMULADOR ÚNICO de lo que hace el bot LIVE (config v8). Ver docs/SIMULADORES.md: cuál simulador mide qué.

Reglas (las del bot real, no las de una estrategia hipotética):

  * ENTRADA límite, válida 4 h desde que se coloca (`BOT_HORAS_VALIDEZ_ENTRADA`). Se llena SÓLO si el precio ATRAVIESA el nivel (un corto: el máximo de una
    vela de 5 min es MAYOR que la entrada; un largo: el mínimo es MENOR), no si lo toca. Es una regla elegida (Ezequiel, 2026-11-16): se valida contra las órdenes reales.
  * SALIDA por stop o por objetivo, puestos en el exchange junto con la orden. Dentro de una misma vela, STOP PRIMERO. Tocar alcanza (el exchange dispara al llegar).
  * SIN cierre por tiempo: el camino LIVE no tiene ninguno (`seguimiento._resolver_live`). Una posición que sigue abierta es PENDIENTE: no cuenta para ningún resultado.
  * R neto con la definición única del bot (`signals/costos_r.py`): comisión de ida y vuelta 0,075% ÷ distancia del stop + 0,03 R de deslizamiento en la fracción que sale por stop.

No simula tamaño, margen, topes de posiciones ni reconciliación: mide la señal, no la cartera.
"""

from __future__ import annotations

import os
from typing import Dict, List, Optional, Sequence

from signals import costos_r

PASO_S = 60                  # las velas son de 1 minuto: con 5 min no se sabe si el máximo fue antes o después de colocar la orden (ver la validación)
VALIDEZ_H = float(os.environ.get("BOT_HORAS_VALIDEZ_ENTRADA", "4"))

ESTADOS = ("sin_velas", "pendiente_entrada", "no_llenada", "abierta", "cerrada")


def atraviesa(lado: str, entrada: float, vela: Sequence[float]) -> bool:
    """¿El precio atravesó el nivel (no sólo lo tocó) dentro de la vela [t, o, h, l, c]?"""
    return (vela[3] < entrada) if lado == "long" else (vela[2] > entrada)


def toca(lado: str, nivel: float, vela: Sequence[float], hacia_arriba: bool) -> bool:
    """¿El precio llegó al nivel (tocar alcanza) en esa vela?"""
    return (vela[2] >= nivel) if hacia_arriba else (vela[3] <= nivel)


def simular(sg: Dict, velas: Sequence[Sequence[float]], ahora: int, estricto: bool = True) -> Dict:
    """
    `estricto=False` llena al TOCAR el nivel (sólo para comparar contra la realidad: la regla acordada es atravesar).
    `sg`: symbol, side, ts (cuando se COLOCÓ la orden, segundos), entry, stop, target. `velas`: [t_apertura_s, o, h, l, c] de 1 min.
    Sólo se usan velas cerradas hasta `ahora`. Devuelve el estado y, si cerró, el R de precios y el R neto.
    """
    lado = sg["side"]
    s = 1 if lado == "long" else -1
    e, stop, tg = float(sg["entry"]), float(sg["stop"]), float(sg["target"])
    cerradas = [v for v in velas if v[0] + PASO_S <= ahora]
    # La vela EN LA QUE se colocó la orden cuenta: la orden ya estaba viva en el resto de esa vela. Con velas de 5 min esto era ambiguo (el 03/11 la entrada de BTC se
    # colocó a las 13:31:11 y se llenó en la vela de las 13:30: ignorarla daba un llenado 2 h tarde, incluirla llenaba dos órdenes que seguían pendientes);
    # con velas de 1 min la ambigüedad es de segundos y las 24 órdenes demo reales coinciden (ver validar_simulador_bot.py).
    desde = next((i for i, v in enumerate(cerradas) if v[0] + PASO_S > sg["ts"]), None)
    if desde is None:
        return {"estado": "sin_velas"}
    vence = sg["ts"] + VALIDEZ_H * 3600
    idx = None
    for i in range(desde, len(cerradas)):
        if cerradas[i][0] >= vence:
            break
        if (atraviesa(lado, e, cerradas[i]) if estricto else toca(lado, e, cerradas[i], hacia_arriba=(lado == "short"))):
            idx = i
            break
    if idx is None:
        if ahora < vence:
            return {"estado": "pendiente_entrada"}
        return {"estado": "no_llenada" if (not cerradas or cerradas[-1][0] + PASO_S >= vence) else "sin_velas"}
    t_fill = int(cerradas[idx][0])
    for j in range(idx, len(cerradas)):
        v = cerradas[j]
        # stop primero: para un largo el stop está debajo (se toca con el mínimo); para un corto, arriba (con el máximo)
        if toca(lado, stop, v, hacia_arriba=(s == -1)):
            salida, motivo = stop, "stop"
            break
        if toca(lado, tg, v, hacia_arriba=(s == 1)):
            salida, motivo = tg, "objetivo"
            break
    else:
        return {"estado": "abierta", "t_fill": t_fill}
    riesgo = abs(e - stop)
    r_bruto = s * (salida - e) / riesgo
    neto = costos_r.a_neto(r_bruto, e, stop, 1.0 if motivo == "stop" else 0.0)
    return {"estado": "cerrada", "t_fill": t_fill, "t_exit": int(cerradas[j][0]), "salida": motivo, "r_bruto": round(r_bruto, 4),
            "r_neto": neto["r_multiple"], "costo_comisiones_r": neto["costo_comisiones_r"]}
