"""
Fase 10: el contraste no puede ver un efecto donde no lo hay, ni perder uno que sí.
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import wyckoff_estudio as E  # noqa: E402


def test_detecta_un_efecto_plantado():
    rng = np.random.default_rng(1)
    n = 200
    et = np.array([1, 0] * (n // 2))
    ret = rng.normal(0, 0.01, n) + 0.01 * et            # el grupo 1 rinde 1% más
    r = E.permutacion_estratificada(ret, et, ["a"] * n, n_perm=2000)
    assert r["D"] > 0.007 and r["p"] < 0.01


def test_sobre_ruido_no_es_significativo():
    rng = np.random.default_rng(2)
    n = 200
    et = np.array([1, 0] * (n // 2))
    r = E.permutacion_estratificada(rng.normal(0, 0.01, n), et, ["a"] * n, n_perm=2000)
    assert r["p"] > 0.05


def test_la_deriva_comun_no_genera_efecto():
    # Dos regímenes con deriva opuesta y las dos etiquetas repartidas por igual en
    # cada uno: sin estratos parecería un efecto; con estratos, no.
    rng = np.random.default_rng(3)
    ret, et, est = [], [], []
    for deriva, nombre, p1 in ((0.02, "sube", 0.8), (-0.02, "baja", 0.2)):
        for _ in range(100):
            et.append(1 if rng.random() < p1 else 0)
            ret.append(deriva + rng.normal(0, 0.005))
            est.append(nombre)
    sin = E.permutacion_estratificada(ret, et, ["todo"] * len(et), n_perm=2000)
    con = E.permutacion_estratificada(ret, et, est, n_perm=2000)
    assert sin["p"] < 0.01                              # sin estratos, la deriva se confunde con efecto
    assert con["p"] > 0.05                              # con estratos, no


def test_una_sola_etiqueta_no_se_puede_contrastar():
    r = E.permutacion_estratificada([0.1, 0.2], [1, 1], ["a", "a"], n_perm=10)
    assert np.isnan(r["D"])


def test_h1_exige_las_cuatro_condiciones():
    ok = {"D": 0.004, "p": 0.01, "por_simbolo": {"BTCUSDT": 0.003, "ETHUSDT": 0.005}, "mitades": [0.002, 0.006]}
    assert all(E.h1_cumple(ok).values())
    assert not E.h1_cumple(dict(ok, D=0.002))["2_D>=0.30%"]
    assert not E.h1_cumple(dict(ok, p=0.04))["1_D>0_y_p<0.025"]
    assert not E.h1_cumple(dict(ok, por_simbolo={"BTCUSDT": 0.01, "ETHUSDT": -0.001}))["3_D>0_en_BTC_y_ETH"]
    assert not E.h1_cumple(dict(ok, mitades=[0.01, -0.001]))["4_D>0_en_ambas_mitades"]


def test_trimestre():
    assert E._trimestre(1_700_000_000) == "2023Q4"
