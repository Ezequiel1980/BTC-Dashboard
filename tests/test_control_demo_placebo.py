"""control_demo_placebo.py: el simulador resuelve stop/objetivo/tiempo y el placebo iguala al real cuando el mercado es el que manda."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "investigacion"))
import control_demo_placebo as C  # noqa: E402

T0 = 1_700_000_000_000
PASO = 300_000


def _velas(cierres, rango=0.0005):
    c = np.array(cierres, dtype=float)
    t = T0 + PASO * np.arange(len(c))
    return np.column_stack([t, c * (1 + rango), c * (1 - rango), c])


def _plano(n, precio=100.0):
    return _velas([precio] * n)


def test_corto_toca_stop_primero_en_la_misma_vela():
    v = _plano(2000)
    v[10, 1] = 101.2            # máximo de la vela 10 supera el stop 1 %
    v[10, 2] = 97.0             # y el mínimo supera el objetivo: se cuenta el stop
    assert C.simular(v, T0 + PASO * 5, "short", 0.01, 0.02) == -1.0


def test_corto_llega_al_objetivo():
    v = _plano(2000)
    v[20, 2] = 97.9
    assert C.simular(v, T0 + PASO * 5, "short", 0.01, 0.02) == 2.0


def test_largo_simetrico_y_sin_datos_devuelve_none():
    v = _plano(2000)
    v[20, 1] = 102.1
    assert C.simular(v, T0 + PASO * 5, "long", 0.01, 0.02) == 2.0
    assert C.simular(_plano(100), T0, "long", 0.01, 0.02) is None      # menos de 72 h posteriores


def test_sin_resolucion_cierra_a_mercado_en_R():
    c = [100.0] * 2000
    for k in range(60, 2000):
        c[k] = 99.5
    r = C.simular(_velas(c, 0.0001), T0 + PASO * 5, "short", 0.01, 0.05)
    assert abs(r - 0.5) < 1e-6


def test_tendencia_pura_real_y_placebo_dan_lo_mismo():
    # caída lineal del 40 % en 30 días: cualquier corto gana igual, en cualquier día
    n = 30 * 288
    v = _velas(list(np.linspace(100, 60, n)), 0.0002)
    trades = [{"symbol": "X", "side": "short", "entry": 100.0, "stop": 100.8, "targets": [98.0], "modo": "LIVE", "estado": "cerrado",
               "llenado_at": _iso(T0 + PASO * 288 * d), "r_multiple": 1.0} for d in (8, 12, 16)]
    r = C.comparar(trades, {"X": v}, k=20)
    assert r["n"] == 3
    assert abs(r["dif_real_menos_placebo"]) < 0.05
    assert r["r_real_simulado"] > 0 and r["r_placebo"] > 0


def _iso(ms):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_sin_deriva_el_corto_no_tiene_ventaja():
    rng = np.random.default_rng(3)
    n = 40 * 288
    pasos = rng.normal(0, 0.0008, n)
    v = _velas(list(100 * np.exp(np.cumsum(pasos))), 0.0003)
    trades = [{"symbol": "X", "side": "short", "entry": 100.0, "stop": 100.8, "targets": [101.0 * 0 + 98.4], "modo": "LIVE", "estado": "cerrado",
               "llenado_at": _iso(T0 + PASO * 288 * d), "r_multiple": 0.0} for d in range(8, 20)]
    r = C.comparar(trades, {"X": v}, k=30)
    assert r["n"] >= 8
    lo, hi = r["ic95"]
    assert lo <= 0.0 <= hi                      # sin deriva, el IC incluye 0
