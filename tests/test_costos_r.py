"""
La definición única de R (signals/costos_r.py). Se contrasta contra los trades REALES
del bot: el modelo tiene que reproducir lo que el exchange cobró de verdad.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from signals import costos_r as C  # noqa: E402

# Trades reales cerrados (bot_trades.json, 2026-10 y 11): entrada, stop, R de precios y R neto
# que guardó el bot a partir del PnL del exchange.
REALES = [
    # entry,    stop,     R de precios, R neto guardado
    (80369.60, 80657.96, -0.990, -1.199),     # BTC 24/10
    (80416.40, 80744.20, -0.998, -1.182),     # BTC 26/10
    (2326.14, 2332.65, -0.992, -1.260),       # ETH 29/10
    (2232.67, 2249.02, -1.031, -1.134),       # ETH 30/10
    (2247.33, 2265.56, -1.032, -1.169),       # ETH 30/10
    (2263.35, 2271.84, -0.996, -1.178),       # ETH 3/11
    (2272.80, 2281.32, -1.138, -1.339),       # ETH 3/11
    (77714.00, 78005.43, -1.059, -1.239),     # BTC 3/11
]


def test_las_comisiones_en_r_son_la_comision_sobre_la_distancia_al_stop():
    assert C.comisiones_en_r(100.0, 98.0) == pytest.approx(0.00075 / 0.02)
    assert C.comisiones_en_r(100.0, 102.0) == pytest.approx(0.00075 / 0.02)        # simétrico en corto
    assert C.comisiones_en_r(100.0, 100.0) == 0.0                                    # sin distancia, sin división por cero
    assert C.comisiones_en_r(0.0, 1.0) == 0.0


def test_a_menor_stop_mayor_costo_en_r():
    assert C.comisiones_en_r(100.0, 99.7) > 3 * C.comisiones_en_r(100.0, 98.5)


def test_el_modelo_reproduce_las_comisiones_de_los_trades_reales():  # error medio 0,001R
    """
    En cada stop real, R neto = R de precios - comisiones (el deslizamiento ya está en el R de
    precios, que sale por debajo de -1). El modelo de comisiones tiene que dar lo mismo que
    cobró el exchange, con un margen chico.
    """
    diferencias = []
    for entrada, stop, r_precio, r_neto in REALES:
        modelado = C.comisiones_en_r(entrada, stop)
        real = r_precio - r_neto
        diferencias.append(real - modelado)
        # 5 de 8 coinciden al milésimo. El modelo da el costo MEDIO, no el de cada trade: el de ETH
        # del 30/10 (2247,33) cobró 0,045R de más (la entrada se ejecutó como taker: 0,11% de ida y
        # vuelta) y dos cobraron ~0,02R de menos (6,7 pb en vez de 7,5).
        assert -0.03 <= real - modelado <= 0.05, (entrada, modelado, real)
    assert sum(diferencias) / len(diferencias) == pytest.approx(0.0, abs=0.01)


def test_el_deslizamiento_medio_de_los_stops_reales_es_el_de_la_constante():
    medio = -1.0 - sum(r for _, _, r, _ in REALES) / len(REALES)
    assert medio == pytest.approx(C.DESLIZAMIENTO_STOP_R, abs=0.005)


def test_un_stop_simulado_se_parece_a_un_stop_real():
    """El R neto modelado de un stop tiene que quedar cerca de lo que midió el exchange (-1,2 en media)."""
    modelados = [C.a_neto(-1.0, e, s, fraccion_stop=1.0)["r_multiple"] for e, s, _, _ in REALES]
    reales = [r for _, _, _, r in REALES]
    assert sum(modelados) / len(modelados) == pytest.approx(sum(reales) / len(reales), abs=0.04)


def test_a_neto_conserva_el_bruto_y_marca_la_definicion():
    r = C.a_neto(3.0, 100.0, 99.0, fraccion_stop=0.0)
    assert r["r_bruto"] == 3.0 and r["r_definicion"] == "neto"
    assert r["r_multiple"] == pytest.approx(3.0 - 0.075)
    assert r["costo_deslizamiento_r"] == 0.0


def test_solo_la_fraccion_que_sale_por_stop_desliza():
    entero = C.a_neto(-1.0, 100.0, 99.0, fraccion_stop=1.0)["costo_deslizamiento_r"]
    mitad = C.a_neto(-1.0, 100.0, 99.0, fraccion_stop=0.5)["costo_deslizamiento_r"]
    assert entero == pytest.approx(C.DESLIZAMIENTO_STOP_R) and mitad == pytest.approx(C.DESLIZAMIENTO_STOP_R / 2)
    assert C.a_neto(-1.0, 100.0, 99.0, fraccion_stop=7.0)["costo_deslizamiento_r"] == pytest.approx(entero)   # acotado a 1


def test_sin_distancia_no_se_inventan_costos():
    r = C.a_neto(0.0, 100.0, 100.0, fraccion_stop=1.0)
    assert r["r_multiple"] == 0.0 and r["costo_comisiones_r"] == 0.0 and r["costo_deslizamiento_r"] == 0.0


def test_el_acierto_de_equilibrio_con_costos_es_el_de_la_memoria():
    """R:R 3 con 0,18R de costo: el acierto mínimo no es 25% sino 29,5% ((1+c)/(1+k))."""
    c = 0.18
    assert (1 + c) / (1 + 3) == pytest.approx(0.295)
    # y es consistente con el modelo: a 0,375% de stop las comisiones son 0,2R
    assert C.comisiones_en_r(100.0, 100.375) == pytest.approx(0.2, abs=0.001)


# --- El paper A/B (signal_tracker) usa la misma definición ------------------------------------

def test_signal_tracker_cierra_en_r_neto():
    import signal_tracker as T
    state = {"open": {"A": {"setup": "A", "entry_price": 100.0, "stop": 99.0}}, "closed_trades": []}
    trade = state["open"]["A"]
    from datetime import datetime, timezone
    T.close_trade(state, "A", trade, 99.0, "stop", datetime(2026, 11, 12, tzinfo=timezone.utc), -1.0)
    t = state["closed_trades"][0]
    assert t["r_bruto"] == -1.0
    assert t["r_multiple"] == pytest.approx(-1.0 - 0.075 - C.DESLIZAMIENTO_STOP_R, abs=1e-3)
    assert t["r_definicion"] == "neto"


def test_signal_tracker_stop_tras_t1_desliza_la_mitad():
    import signal_tracker as T
    from datetime import datetime, timezone
    state = {"open": {"B": {"setup": "B", "entry_price": 100.0, "stop": 99.0, "t1_hit": True}}, "closed_trades": []}
    T.close_trade(state, "B", state["open"]["B"], 99.0, "stop", datetime(2026, 11, 12, tzinfo=timezone.utc), 0.5)
    assert state["closed_trades"][0]["costo_deslizamiento_r"] == pytest.approx(C.DESLIZAMIENTO_STOP_R / 2)
