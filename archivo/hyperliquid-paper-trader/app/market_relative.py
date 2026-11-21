"""
Retorno relativo al mercado: separar "elegimos bien" de "el mercado se movió".

=== EL PROBLEMA QUE RESUELVE ===

En los datos reales de la v1, el 82% de las entradas en activos líquidos
fueron short y el mercado bajó en esa ventana. El PnL crudo salió bien, pero
no porque el score eligiera nada: cualquier posición corta habría ganado. Un
PnL crudo no puede distinguir esos dos casos, y con pocos días de historia el
drift domina completamente el resultado.

=== LA MEDIDA ===

Para cada posición se calcula además:

    retorno_idiosincrático = retorno_del_activo − mediana_del_universo

...sobre exactamente la misma ventana temporal. Lo que quede es el movimiento
PROPIO del activo, ya descontado lo que hizo el mercado entero.

Se usa la MEDIANA y no el promedio a propósito: con ~30 activos, un solo
outlier (una memecoin que hace +40% en 4 horas) desplaza el promedio y
contaminaría la referencia de todos los demás.

Esto es lo que el README de hyperliquid-monitor ya tenía anotado como
pendiente de fase 2: *"medida transversal que aísle lo idiosincrático de los
movimientos de mercado amplios"*.

**No reemplaza al PnL crudo, lo acompaña.** El crudo es lo que habría pasado
en la cuenta; el relativo es lo que dice si la señal aportó algo. Son dos
preguntas distintas y hay que poder ver las dos.
"""

from __future__ import annotations

import statistics
from datetime import datetime

from .pricing import nearest_price

#: Mínimo de activos para que la mediana transversal signifique algo. Con
#: menos, "el mercado" serían dos monedas y la referencia sería ruido; en ese
#: caso se devuelve None (sin dato), nunca 0 — un 0 afirmaría "el mercado no
#: se movió", que es una afirmación distinta.
MIN_UNIVERSE_FOR_MEDIAN = 5


def market_return_pct(
    universe_series: dict[str, list[dict]],
    t0: datetime,
    t1: datetime,
    tolerance_min: int,
) -> float | None:
    """
    Mediana del retorno % del universo entre t0 y t1.

    `universe_series` es {coin: puntos de /api/series}. Sólo entran los activos
    que tienen precio en AMBOS extremos: uno al que le falte una punta no
    aporta un retorno comparable.
    """
    rets: list[float] = []
    for points in universe_series.values():
        a = nearest_price(points, t0, tolerance_min)
        b = nearest_price(points, t1, tolerance_min)
        if a is None or b is None or a[1] <= 0:
            continue
        rets.append((b[1] / a[1] - 1) * 100)

    if len(rets) < MIN_UNIVERSE_FOR_MEDIAN:
        return None
    return statistics.median(rets)


def market_relative_pnl_pct(
    direction: str,
    entry_price: float,
    exit_price: float,
    market_ret_pct: float | None,
) -> float | None:
    """
    PnL de la posición una vez descontado el movimiento del mercado.

    Mismo criterio de signo que `strategy.pnl_pct`: un corto gana cuando el
    activo cae MÁS que el mercado (o sube menos).
    """
    if market_ret_pct is None or entry_price <= 0:
        return None
    idiosyncratic = (exit_price / entry_price - 1) * 100 - market_ret_pct
    return idiosyncratic if direction == "long" else -idiosyncratic
