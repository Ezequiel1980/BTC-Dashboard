"""
sombra_seguimiento.py — la evolución de cada operación VIRTUAL de la sombra de monedas volátiles.

Para cada señal que cuenta (la regla de la Fase 8) se simula con velas de 5 minutos lo que habría hecho el bot
con su regla actual (B0), con los costos de la Fase 9 (spread medido y deslizamiento del 10% del ATR en el stop).
El capital no interviene: el resultado en R depende sólo del precio. "tamaño: sin capital" es la razón por la
que el bot REAL no la tomaría, no un obstáculo para medirla.

Esto es SEGUIMIENTO, no la evaluación del preregistro: muestra cada operación por separado y no calcula ningún
promedio ni tasa de acierto. Con pocas operaciones esos números no dicen nada y invitan a ajustar reglas.

Estados: esperando_entrada · en_curso · cerrada · no_lleno · descartada
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence

import gestion_salidas_test as G

PUNTOS_MAX = 72               # puntos del mini gráfico (uno por hora, como mucho)


def seguir(senal: Dict, velas: Sequence[Sequence[float]], ahora: int, costos: Optional[Dict[str, float]] = None) -> Dict:
    """`velas`: [t_apertura_s, open, high, low, close] de 5 minutos. `ahora`: segundos UTC."""
    costos = costos or {}
    base = {"symbol": senal["symbol"], "lado": senal["side"], "ts": senal["ts"], "entrada": senal["entry"],
            "stop": senal["stop"], "objetivo": senal["target"]}
    # Sólo hasta ahora: una vela en curso no se conoce completa.
    velas = [v for v in velas if v[0] + G.PASO_S <= ahora]
    res = G.simular(senal, velas, "B0", **costos)

    if not res["llenado"]:
        motivo = res["motivo"]
        if motivo == "no se llenó":
            if ahora < senal["ts"] + G.VENTANA_ENTRADA_H * 3600:
                return {**base, "estado": "esperando_entrada", "r": None, "detalle":
                        f"el precio todavía no tocó la entrada (la orden vale {G.VENTANA_ENTRADA_H} h)"}
            return {**base, "estado": "no_lleno", "r": 0.0, "detalle": "el precio no llegó a la entrada en 4 h: no se opera"}
        return {**base, "estado": "descartada", "r": 0.0, "detalle": motivo}

    s = 1 if senal["side"] == "long" else -1
    e, d = senal["entry"], res["riesgo_pct"]
    riesgo = e * d
    t_fill, t_fin = res["t_fill"], res["t_salida"]
    tramo = [v for v in velas if t_fill <= v[0] <= t_fin]
    mark = lambda px: s * (px - e) / riesgo
    mfe = max(mark(v[2] if s == 1 else v[3]) for v in tramo)
    mae = min(mark(v[3] if s == 1 else v[2]) for v in tramo)

    cerrada = res["motivo"] in ("stop", "objetivo", "entrada") or ahora >= t_fill + G.HORIZONTE_H * 3600
    por_hora = [v for v in tramo if (v[0] - t_fill) % 3600 == 0] or tramo[:1]
    if tramo and por_hora[-1] is not tramo[-1]:
        por_hora.append(tramo[-1])
    paso = max(1, -(-len(por_hora) // PUNTOS_MAX))
    trayectoria = [[round((v[0] - t_fill) / 3600, 2), round(mark(v[4]), 3)] for v in por_hora[::paso]]
    if trayectoria[-1][0] != round((tramo[-1][0] - t_fill) / 3600, 2):
        trayectoria.append([round((tramo[-1][0] - t_fill) / 3600, 2), round(mark(tramo[-1][4]), 3)])

    objetivo_r = round(abs(senal["target"] - e) / riesgo, 2)
    return {**base, "estado": "cerrada" if cerrada else "en_curso",
            "resultado": ({"stop": "stop", "objetivo": "objetivo", "entrada": "stop"}.get(res["motivo"], "tiempo")
                          if cerrada else None),
            "r": round(res["r"], 3), "mfe_r": round(mfe, 2), "mae_r": round(mae, 2),
            "t_fill": t_fill, "t_cierre": t_fin if cerrada else None, "objetivo_r": objetivo_r,
            "stop_efectivo": round(e - s * riesgo, 6), "trayectoria": trayectoria,
            "detalle": None if cerrada else "R si se cerrara ahora, neto de costos"}


def seguir_todas(senales: List[Dict], velas_por_simbolo: Dict[str, list], ahora: int, costos_de) -> List[Dict]:
    out = [seguir(sg, velas_por_simbolo.get(sg["symbol"], []), ahora, costos_de(sg)) for sg in senales]
    return sorted(out, key=lambda o: o["ts"], reverse=True)
