"""El control del confusor (investigacion/iman_confusor.py): la herramienta tiene que NO ver señal donde sólo hay retorno pasado, y SÍ verla donde la hay."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "investigacion"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import iman_confusor as I  # noqa: E402

H = 3_600_000


def matrices(n=8, K=700, seed=0):
    rng = np.random.default_rng(seed)
    pasado = rng.normal(size=(n, K))
    ruido = rng.normal(size=(n, K))
    return rng, pasado, ruido


def test_una_senal_que_es_pura_funcion_del_retorno_pasado_da_parcial_cero():
    rng, pasado, ruido = matrices()
    fwd = {24: -0.7 * pasado + ruido}                       # el futuro revierte al pasado
    x = -pasado + 0.05 * rng.normal(size=pasado.shape)      # el predictor es el pasado invertido: "parece" predecir
    C = {"r24": pasado}
    crudo = I.estadistico(x, fwd, C, [], 24, np.random.default_rng(1))
    parcial = I.estadistico(x, fwd, C, ["r24"], 24, np.random.default_rng(1))
    assert crudo["rho_parcial"] > 0.4                       # sin control, parece una señal fuerte
    assert abs(parcial["rho_parcial"]) < 0.08               # con el control no queda nada
    assert parcial["ic95"][0] < 0 < parcial["ic95"][1]


def test_una_senal_real_mas_alla_del_pasado_se_detecta_con_control():
    rng, pasado, ruido = matrices(seed=3)
    extra = rng.normal(size=pasado.shape)
    fwd = {24: -0.5 * pasado + 0.8 * extra + 0.6 * ruido}
    x = extra + 0.3 * rng.normal(size=pasado.shape)
    r = I.estadistico(x, fwd, {"r24": pasado}, ["r24"], 24, np.random.default_rng(2))
    assert r["rho_parcial"] > 0.4 and r["p_nulo"] < 0.05 and r["ic95"][0] > 0


def test_ruido_puro_no_da_nada_y_el_nulo_no_es_trivial():
    rng, pasado, ruido = matrices(seed=5)
    r = I.estadistico(rng.normal(size=pasado.shape), {24: ruido}, {"r24": pasado}, ["r24"], 24, np.random.default_rng(4))
    assert abs(r["rho_parcial"]) < 0.1 and r["p_nulo"] > 0.05 and r["sd_nulo"] > 0.005


def test_residuos_sin_controles_son_los_rangos_centrados():
    x = np.arange(100, dtype=float)
    rx, ry = I.residuos(x, x[::-1].copy(), [])
    assert np.isfinite(rx).all() and abs(np.corrcoef(rx, ry)[0, 1] + 1) < 1e-9


def _camino(n=6000, seed=1):
    rng = np.random.default_rng(seed)
    cl = 100 * np.exp(np.cumsum(rng.normal(scale=0.002, size=n)))
    hi, lo = cl * 1.001, cl * 0.999
    t0 = 1_800_000_000_000
    return pd.DataFrame({"high": hi, "low": lo, "close": cl}, index=t0 + np.arange(n) * 300_000), t0


def test_el_placebo_no_mira_el_futuro_y_esta_acotado():
    v, t0 = _camino()
    ts = np.array([t0 + 4000 * 300_000, t0 + 5000 * 300_000], float)
    a = I.placebo_a20(v, ts)
    assert np.all(np.abs(a[np.isfinite(a)]) <= 1.0) and np.isfinite(a).all()
    # alterar TODO lo posterior al primer instante no cambia su valor
    v2 = v.copy()
    v2.iloc[4001:] = v2.iloc[4001:] * 1.37
    b = I.placebo_a20(v2, ts)
    assert a[0] == b[0] and a[1] != b[1]


def test_el_placebo_es_simetrico_en_un_camino_plano_y_responde_a_lo_barrido():
    # sin movimiento el mapa sintético es simétrico (shorts y longs a igual distancia): score exactamente 0.
    # Con una suba o una baja fuerte cambia: se barren pools de un lado. (El signo NO se afirma: es una propiedad a mirar.)
    n = 3000
    t0 = 1_800_000_000_000
    idx = t0 + np.arange(n) * 300_000
    plano = np.full(n, 100.0)
    suba = np.concatenate([plano[:2000], np.linspace(100, 112, 1000)])
    baja = np.concatenate([plano[:2000], np.linspace(100, 88, 1000)])
    def df(c): return pd.DataFrame({"high": c * 1.0005, "low": c * 0.9995, "close": c}, index=idx)
    ts = np.array([t0 + n * 300_000], float)
    a_suba, a_baja = I.placebo_a20(df(suba), ts)[0], I.placebo_a20(df(baja), ts)[0]
    a_plano = I.placebo_a20(df(np.full(n, 100.0)), ts)[0]
    assert abs(a_plano) < 1e-9
    assert abs(a_suba) > 1e-3 and abs(a_baja) > 1e-3 and a_suba != a_baja


def test_los_controles_no_usan_velas_posteriores():
    idx = np.arange(0, 400) * H
    cierre = pd.Series(100 + np.cumsum(np.random.default_rng(0).normal(size=400)), index=idx)
    ts = np.array([300 * H], float)
    a = I.controles(cierre, ts)
    c2 = cierre.copy()
    c2.iloc[300:] = c2.iloc[300:] * 3                       # el futuro (velas que terminan DESPUÉS de t) cambia
    b = I.controles(c2, ts)
    assert all(a[k][0] == b[k][0] for k in a)
