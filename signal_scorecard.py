#!/usr/bin/env python3
"""
signal_scorecard.py — Marco único para evaluar cualquier señal.

Hoy cada módulo valida a su manera: el scorecard de barridos compara contra una
tasa base, el paper A/B mira expectativa en R, y /quant no compara contra nada.
Tres formas distintas de contestar la misma pregunta, y ninguna dice si el
resultado se distingue del azar.

Este módulo es esa única forma. Recibe eventos de cualquier señal —barridos,
Setup A/B, divergence score, lo que venga— y devuelve siempre lo mismo:

    n, n efectivo, acierto, tasa base, diferencia, p-valor,
    expectativa en R con IC 95%, y un veredicto.

LAS TRES COSAS QUE ESTE MÓDULO NO DEJA HACER
--------------------------------------------
1. **Celebrar un acierto sin tasa base.** Un 75% de acierto puede ser
   exactamente lo que da tirar una moneda cargada. Lo único que importa es
   acierto MENOS tasa base.

2. **Contar eventos correlacionados como independientes.** Cinco barridos del
   mismo nivel en la misma tarde no son cinco pruebas: son una. El n efectivo
   agrupa por día y dirección, y es el que manda para el veredicto.

3. **Afirmar con muestra chica.** Con n efectivo por debajo de N_MINIMO, el
   veredicto es SIN EVIDENCIA, aunque el acierto se vea hermoso. No es que la
   señal no sirva: es que todavía no se sabe, que es una afirmación distinta.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Iterable, Optional, Sequence

# Debajo de este n EFECTIVO no se emite veredicto de edge. Sale de que con
# ~100 observaciones independientes y una tasa base del 50%, el error estándar
# del acierto es de 5 puntos: diferencias menores a eso no son distinguibles.
N_MINIMO_EFECTIVO = 100

# p-valor por debajo del cual la diferencia contra la tasa base se considera
# no atribuible al azar.
ALFA = 0.05

Z_95 = 1.959963985

VEREDICTOS = ("sin_evidencia", "sin_edge", "edge_probable")


# ============================================================================
# Estadística
# ============================================================================

def _log_coef_binomial(n: int, k: int) -> float:
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


def test_binomial(aciertos: int, n: int, p0: float) -> Optional[float]:
    """
    p-valor bilateral de observar `aciertos` de `n` si la probabilidad real
    fuera `p0` (la tasa base).

    Exacto, sin aproximación normal: con n chico —que es el caso de casi todo
    lo que medimos acá— la aproximación normal miente, y justamente con n
    chico es cuando más importa no engañarse.
    """
    if n <= 0 or not (0 < p0 < 1):
        return None

    def prob(k: int) -> float:
        return math.exp(_log_coef_binomial(n, k) + k * math.log(p0)
                        + (n - k) * math.log(1 - p0))

    observada = prob(aciertos)
    # Suma de todas las cantidades de aciertos al menos tan improbables como
    # la observada: eso es un p-valor bilateral exacto.
    total = sum(prob(k) for k in range(n + 1) if prob(k) <= observada * (1 + 1e-9))
    return min(1.0, total)


def ic_95_proporcion(aciertos: int, n: int) -> Optional[list[float]]:
    """IC 95% de una proporción por Wilson, que no se rompe con n chico ni
    con proporciones cerca de 0 o 1 (a diferencia del intervalo normal)."""
    if n <= 0:
        return None
    p = aciertos / n
    z2 = Z_95 ** 2
    centro = (p + z2 / (2 * n)) / (1 + z2 / n)
    margen = (Z_95 / (1 + z2 / n)) * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n))
    return [round(max(0.0, centro - margen), 4), round(min(1.0, centro + margen), 4)]


def expectativa_r(rs: Sequence[float]) -> dict:
    """Expectativa en R con IC 95%. Mismo criterio que el journal."""
    n = len(rs)
    if n == 0:
        return {"n": 0, "media": None, "ic95": None, "significativo": None}
    media = sum(rs) / n
    if n < 2:
        return {"n": n, "media": round(media, 3), "ic95": None, "significativo": None}

    var = sum((r - media) ** 2 for r in rs) / (n - 1)
    err = math.sqrt(var) / math.sqrt(n)
    bajo, alto = media - Z_95 * err, media + Z_95 * err
    return {
        "n": n,
        "media": round(media, 3),
        "ic95": [round(bajo, 3), round(alto, 3)],
        "significativo": bool(bajo > 0 or alto < 0),
    }


# ============================================================================
# n efectivo
# ============================================================================

def n_efectivo(eventos: Iterable[dict]) -> int:
    """
    Cuántas observaciones INDEPENDIENTES hay de verdad.

    Agrupa por (día, dirección): varios eventos del mismo día y para el mismo
    lado comparten el mismo movimiento de mercado, así que aportan evidencia
    de uno solo. Sin esto, una tarde con ocho barridos del mismo nivel infla
    la muestra ocho veces y hace que cualquier cosa parezca significativa.

    Es una cota conservadora, no una corrección exacta de autocorrelación: no
    hace falta más para la pregunta que se contesta acá, que es si alcanza
    para afirmar algo.
    """
    grupos = set()
    for e in eventos:
        fecha = (e.get("fecha") or e.get("date") or "")[:10]
        grupos.add((fecha, e.get("direccion") or e.get("side")))
    return len(grupos)


# ============================================================================
# Evaluación
# ============================================================================

def evaluar(
    eventos: Sequence[dict],
    tasa_base: float | dict,
    *,
    nombre: str = "señal",
    por_regimen: bool = True,
) -> dict:
    """
    Evalúa una señal. Cada evento necesita:

        acierto    bool — si salió como la señal decía
        direccion  'long' | 'short'
        fecha      ISO, para agrupar correlacionados
        r          float, opcional — resultado en R
        regimen    'alcista' | 'bajista', opcional

    `tasa_base` puede ser un número o un dict por dirección, en cuyo caso se
    pondera por la mezcla de lados de la señal: cada señal se mide contra el
    azar de los lados que ella misma eligió, no contra un promedio ajeno.
    """
    n = len(eventos)
    if n == 0:
        return {"nombre": nombre, "n": 0, "veredicto": "sin_evidencia",
                "motivo": "sin eventos"}

    aciertos = sum(1 for e in eventos if e.get("acierto"))
    por_lado: dict[str, int] = defaultdict(int)
    for e in eventos:
        por_lado[e.get("direccion") or e.get("side") or "?"] += 1

    if isinstance(tasa_base, dict):
        base = sum(tasa_base.get(lado, 0) * (cant / n) for lado, cant in por_lado.items())
    else:
        base = float(tasa_base)

    efectivo = n_efectivo(eventos)

    # El test se hace sobre el n EFECTIVO, escalando los aciertos en la misma
    # proporción: usar el n crudo daría p-valores diminutos por eventos que
    # son la misma observación contada varias veces.
    aciertos_ef = round(aciertos * efectivo / n) if n else 0
    p = test_binomial(aciertos_ef, efectivo, base) if 0 < base < 1 else None

    acierto = aciertos / n
    diferencia = acierto - base

    rs = [e["r"] for e in eventos if e.get("r") is not None]
    exp_r = expectativa_r(rs) if rs else None

    # El veredicto es deliberadamente difícil de aprobar.
    if efectivo < N_MINIMO_EFECTIVO:
        veredicto = "sin_evidencia"
        motivo = f"n efectivo {efectivo} < {N_MINIMO_EFECTIVO}"
    elif p is not None and p < ALFA and diferencia > 0:
        veredicto = "edge_probable"
        motivo = f"supera la tasa base por {diferencia:+.1%} (p={p:.3f})"
    else:
        veredicto = "sin_edge"
        motivo = (f"indistinguible del azar (p={p:.3f})" if p is not None
                  else "no se pudo testear")

    salida = {
        "nombre": nombre,
        "n": n,
        "n_efectivo": efectivo,
        "aciertos": aciertos,
        "acierto": round(acierto, 4),
        "ic95_acierto": ic_95_proporcion(aciertos, n),
        "tasa_base": round(base, 4),
        "diferencia": round(diferencia, 4),
        "p_valor": round(p, 4) if p is not None else None,
        "por_lado": dict(por_lado),
        "expectativa_r": exp_r,
        "veredicto": veredicto,
        "motivo": motivo,
    }

    if por_regimen:
        salida["por_regimen"] = _por_regimen(eventos, tasa_base)

    return salida


def _por_regimen(eventos: Sequence[dict], tasa_base) -> dict:
    """La misma señal puede andar en tendencia y fallar en rango. Separarlo
    evita que un régimen tape al otro en el promedio."""
    grupos: dict[str, list] = defaultdict(list)
    for e in eventos:
        reg = e.get("regimen")
        if reg:
            grupos[reg].append(e)

    return {
        reg: evaluar(evs, tasa_base, nombre=reg, por_regimen=False)
        for reg, evs in grupos.items()
    }


def comparar(señales: dict[str, dict]) -> list[dict]:
    """Ordena varias señales ya evaluadas, de mejor a peor. Las que no tienen
    evidencia van al final: no compiten, todavía no se sabe qué son."""
    orden = {"edge_probable": 0, "sin_edge": 1, "sin_evidencia": 2}
    return sorted(
        señales.values(),
        key=lambda s: (orden.get(s.get("veredicto"), 9), -(s.get("diferencia") or -9)),
    )
