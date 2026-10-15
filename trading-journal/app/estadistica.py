"""
Estadística de la operativa: expectativa, incertidumbre y forma de la curva.

La idea de todo este módulo es una sola: **un promedio sin intervalo de
confianza no dice nada**. Con 50 operaciones, una expectativa de +0,1R y otra
de −0,1R pueden ser la misma cosa vista dos veces. Si el intervalo cruza el
cero, lo honesto es decir que todavía no se sabe.

Es el mismo criterio que el resto del repo aplica a las señales del mapa: antes
de celebrar un hit rate hay que preguntarse contra qué se lo compara y con
cuántos datos.
"""

from __future__ import annotations

import math
from typing import Optional

# z de la normal para un intervalo bilateral del 95%.
Z_95 = 1.959963985

# Debajo de esta cantidad de operaciones, cualquier conclusión es ruido. No
# bloquea el cálculo: marca el resultado para que la UI lo diga.
N_MINIMO = 30


def expectativa_r(rs: list[float]) -> dict:
    """
    Expectativa por operación en R, con intervalo de confianza del 95%.

    Usa el error estándar de la media (desvío / raíz de n). Con n chico el
    intervalo sale ancho, que es exactamente lo que tiene que pasar: refleja
    que no se sabe.

    `significativo` es True sólo si el intervalo entero está de un lado del
    cero. Es la pregunta que importa: ¿se puede afirmar que esto gana o pierde,
    o el resultado es compatible con no tener ninguna ventaja?
    """
    n = len(rs)
    if n == 0:
        return {"n": 0, "media": None, "ic95": None, "significativo": None,
                "suficiente_muestra": False}

    media = sum(rs) / n

    if n < 2:
        return {"n": n, "media": round(media, 3), "ic95": None,
                "significativo": None, "suficiente_muestra": False}

    varianza = sum((r - media) ** 2 for r in rs) / (n - 1)
    desvio = math.sqrt(varianza)
    error = desvio / math.sqrt(n)
    margen = Z_95 * error

    bajo = media - margen
    alto = media + margen

    return {
        "n": n,
        "media": round(media, 3),
        "desvio": round(desvio, 3),
        "error_estandar": round(error, 4),
        "ic95": [round(bajo, 3), round(alto, 3)],
        # El intervalo no cruza el cero: el signo del resultado es afirmable.
        "significativo": bool(bajo > 0 or alto < 0),
        "suficiente_muestra": n >= N_MINIMO,
    }


def curva_equity(trades: list[dict]) -> dict:
    """
    Equity acumulada en R, operación por operación, con el drawdown máximo.

    En R y no en USDT a propósito: el tamaño de la cuenta cambia y la pregunta
    ("¿cuántas unidades de riesgo llevo ganadas o perdidas?") no.
    """
    puntos = []
    acumulado = 0.0
    pico = 0.0
    drawdown_max = 0.0
    fecha_drawdown = None

    for t in trades:
        r = t.get("r_real")
        if r is None:
            continue
        acumulado += r
        pico = max(pico, acumulado)
        dd = pico - acumulado
        if dd > drawdown_max:
            drawdown_max = dd
            fecha_drawdown = t.get("closed_at")

        puntos.append({
            "fecha": t.get("closed_at"),
            "r": round(r, 3),
            "acumulado": round(acumulado, 3),
            "symbol": t.get("symbol"),
        })

    return {
        "puntos": puntos,
        "r_final": round(acumulado, 2),
        "r_pico": round(pico, 2),
        "drawdown_max_r": round(drawdown_max, 2),
        "drawdown_fecha": fecha_drawdown,
    }


def histograma_r(rs: list[float], ancho: float = 0.5) -> dict:
    """
    Distribución de resultados en R, en cubetas de medio R.

    Lo que se busca mirando esto es la forma de la cola izquierda: muchas
    pérdidas apenas mayores a 1R son dimensionamiento; una sola pérdida de 11R
    es un incidente de disciplina, y necesita una respuesta distinta.
    """
    if not rs:
        return {"cubetas": [], "ancho": ancho}

    minimo = math.floor(min(rs) / ancho) * ancho
    maximo = math.ceil(max(rs) / ancho) * ancho

    cuentas: dict[float, int] = {}
    paso = minimo
    while paso < maximo + ancho / 2:
        cuentas[round(paso, 2)] = 0
        paso += ancho

    for r in rs:
        cubeta = round(math.floor(r / ancho) * ancho, 2)
        if cubeta in cuentas:
            cuentas[cubeta] += 1
        else:
            cuentas[cubeta] = 1

    return {
        "ancho": ancho,
        "cubetas": [
            {"desde": k, "hasta": round(k + ancho, 2), "n": v}
            for k, v in sorted(cuentas.items())
        ],
    }


def comparar(grupo_a: list[float], grupo_b: list[float]) -> dict:
    """
    Compara dos grupos en R (por ejemplo, cumple plan vs. no cumple).

    No hace un test formal de diferencia de medias: devuelve las dos
    expectativas con sus intervalos y si se solapan. Si dos intervalos se
    solapan, la diferencia entre los grupos no se puede afirmar, y decirlo así
    es más claro que un p-valor suelto.
    """
    a = expectativa_r(grupo_a)
    b = expectativa_r(grupo_b)

    solapan: Optional[bool] = None
    if a.get("ic95") and b.get("ic95"):
        solapan = not (a["ic95"][1] < b["ic95"][0] or b["ic95"][1] < a["ic95"][0])

    return {
        "a": a,
        "b": b,
        "intervalos_se_solapan": solapan,
        "diferencia_afirmable": (solapan is False),
    }
