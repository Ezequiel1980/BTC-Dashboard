"""
¿El score elige bien, o sólo estábamos del lado correcto del mercado?

=== POR QUÉ HACE FALTA ESTO ===

Midiendo la v1 sobre 4.5 días de historia real apareció esto (retorno a +4h,
por bucket de volumen):

    bucket        trades   estrategia   always-long
    >$100M            37      +0.888%       -0.788%
    $10-100M         208      -0.511%       +0.631%

La columna `always-long` es casi el ESPEJO de la estrategia. La explicación no
es que el score funcione en un bucket y falle en otro: el 82% de las entradas
en activos líquidos fueron short, y el mercado bajó en esa ventana. O sea que
el "+0.888%" es *"estuvimos short y el mercado cayó"* — una apuesta
direccional que salió bien, no evidencia de que el score elija nada.

Un promedio de retornos, solo, NO puede distinguir esos dos casos. Este módulo
existe para distinguirlos.

=== EL NULO, Y POR QUÉ SE PERMUTA DENTRO DE CADA TIMESTAMP ===

Hipótesis nula: **los valores de score son reales, pero a qué activo le tocó
cada uno es azar.**

Para simularla se barajan los scores ENTRE LOS ACTIVOS DE UN MISMO CICLO, y
recién después se vuelve a aplicar la regla de entrada. Eso preserva, exacto:

  - la deriva del mercado de ese momento (mismos activos, mismos retornos)
  - la correlación transversal (cuando todo se mueve junto, sigue junto)
  - la distribución de scores, y con ella el balance long/short y cuántas
    entradas dispara cada ciclo

Lo ÚNICO que cambia es la asignación score→activo. Así, lo que quede de
diferencia contra el nulo sólo puede venir de que el score haya identificado
bien QUÉ activo y en QUÉ dirección — que es la pregunta real.

Un shuffle global (barajar entre ciclos distintos) NO serviría: rompería la
estructura temporal y compararía contra un mundo donde la deriva del mercado
no existe, con lo cual cualquier apuesta direccional afortunada volvería a
aparecer como "señal". Sería el mismo error que este módulo viene a evitar.

**El universo que se pasa tiene que ser TODO el candidato del ciclo, no sólo
lo que disparó entrada.** El trabajo del score es elegir un subconjunto; si
sólo se permuta entre los ya elegidos, no se está poniendo a prueba esa
elección.
"""

from __future__ import annotations

import random
import statistics

from .strategy import MIN_SAMPLES, entry_direction

#: Ciclos con señal mínimos antes de que un p-valor quiera decir algo. Por
#: debajo de esto el veredicto es "sin muestra", no "no significativo": son
#: afirmaciones distintas y confundirlas es justamente lo que este proyecto
#: evita en todos lados (ver los tres estados de forward_returns.py).
#:
#: La unidad es el CICLO, no el trade: en un mismo ciclo entran varios activos
#: a la vez y sus retornos están correlacionados (un movimiento de mercado los
#: mueve juntos). Contar trades infla la muestra y da confianza falsa.
MIN_CYCLES_FOR_VERDICT = 30

N_PERMUTATIONS = 2000

#: Semilla fija: dos consultas seguidas con los mismos datos tienen que dar el
#: mismo p-valor. Si variara, invitaría a refrescar hasta ver un número lindo.
DEFAULT_SEED = 20260907


def strategy_returns(cycle: list[dict], threshold: float) -> list[float]:
    """
    Retornos de la estrategia para un ciclo, aplicando la regla de entrada.

    Usa `strategy.entry_direction` en vez de reimplementar la regla: si el test
    de significancia evaluara una regla distinta de la que corre en vivo, el
    p-valor mediría una estrategia que nadie opera. El filtro de `n_samples` se
    asume ya aplicado al armar los ciclos, de ahí el default.
    """
    out = []
    for o in cycle:
        s, r = o.get("score"), o.get("ret")
        if r is None:
            continue
        d = entry_direction(s, o.get("n_samples", MIN_SAMPLES), threshold)
        if d is None:
            continue
        out.append(r if d == "long" else -r)
    return out


def _permute(cycle: list[dict], rng: random.Random) -> list[dict]:
    """Reasigna al azar los scores del ciclo entre sus propios activos."""
    scores = [o.get("score") for o in cycle]
    rng.shuffle(scores)
    return [
        {"score": s, "ret": o.get("ret"), "n_samples": o.get("n_samples", MIN_SAMPLES)}
        for s, o in zip(scores, cycle)
    ]


def permutation_test(
    cycles: list[list[dict]],
    threshold: float = 0.6,
    n_permutations: int = N_PERMUTATIONS,
    seed: int = DEFAULT_SEED,
) -> dict:
    """
    `cycles` es una lista de ciclos; cada ciclo, la lista COMPLETA de activos
    candidatos de ese momento, cada uno con `score` y `ret` (el retorno crudo
    del precio, o el relativo al mercado — el test funciona igual con ambos y
    conviene mirar los dos).
    """
    rng = random.Random(seed)

    observed_returns: list[float] = []
    n_cycles_with_signal = 0
    for c in cycles:
        rs = strategy_returns(c, threshold)
        if rs:
            n_cycles_with_signal += 1
            observed_returns.extend(rs)

    if not observed_returns:
        return {
            "verdict": "sin_muestra",
            "reason": "ninguna entrada superó el umbral",
            "observed_mean_pct": None,
            "p_value": None,
            "n_trades": 0,
            "n_cycles": 0,
            "min_cycles": MIN_CYCLES_FOR_VERDICT,
        }

    observed = statistics.mean(observed_returns)

    null: list[float] = []
    for _ in range(n_permutations):
        vals: list[float] = []
        for c in cycles:
            vals.extend(strategy_returns(_permute(c, rng), threshold))
        if vals:
            null.append(statistics.mean(vals))

    # Corrección +1 (Davison & Hinkley): sin ella, cero permutaciones tan
    # extremas daría p=0.000, que afirma más de lo que 2000 sorteos pueden
    # sostener. Con la corrección el piso es 1/(n+1), que es la resolución
    # real del test.
    p_two = (sum(1 for v in null if abs(v) >= abs(observed)) + 1) / (len(null) + 1) if null else None
    p_one = (sum(1 for v in null if v >= observed) + 1) / (len(null) + 1) if null else None

    if n_cycles_with_signal < MIN_CYCLES_FOR_VERDICT:
        verdict = "sin_muestra"
        reason = (
            f"{n_cycles_with_signal} ciclos con señal, hacen falta al menos "
            f"{MIN_CYCLES_FOR_VERDICT} para que el p-valor quiera decir algo"
        )
    elif p_two is not None and p_two < 0.05:
        verdict = "significativo"
        reason = "el resultado no se explica por la deriva del mercado ni por el azar de asignación"
    else:
        verdict = "sin_evidencia"
        reason = "indistinguible de asignar los scores al azar dentro de cada ciclo"

    return {
        "verdict": verdict,
        "reason": reason,
        "observed_mean_pct": observed,
        # El p de dos colas es el que manda: un resultado fuertemente negativo
        # también sería "el score dice algo" (invertido), así que mirar sólo
        # una cola infla la confianza.
        "p_value": p_two,
        "p_value_one_sided": p_one,
        "null_mean_pct": statistics.mean(null) if null else None,
        "null_sd_pct": statistics.pstdev(null) if len(null) > 1 else None,
        "n_trades": len(observed_returns),
        "n_cycles": n_cycles_with_signal,
        "min_cycles": MIN_CYCLES_FOR_VERDICT,
        "n_permutations": len(null),
        "threshold": threshold,
    }
