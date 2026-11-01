"""
Tests de funding_senal_test.py con datos sintéticos de respuesta conocida.

Lo que más importa verificar es que la señal NO mire el futuro y que la
inferencia no dé "significativo" sobre series sin relación: un test de
predictibilidad que se equivoca en cualquiera de las dos cosas certifica
cualquier cosa.

    python -m pytest tests/test_funding_senal.py -q
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import funding_senal_test as F  # noqa: E402


# ── señal_z ────────────────────────────────────────────────────────────────

def test_la_señal_no_mira_el_futuro():
    """Cambiar los valores futuros no puede mover la señal de días anteriores."""
    g = np.random.default_rng(1)
    f = g.normal(0, 1, 300)
    z1 = F.señal_z(f)
    f2 = f.copy()
    f2[200:] = 999.0                       # el futuro cambia por completo
    z2 = F.señal_z(f2)
    np.testing.assert_array_equal(z1[:200], z2[:200])


def test_el_dia_t_no_entra_en_su_propia_estandarizacion():
    """
    Un pico no se auto-atenúa: si t entrara en su media y su desvío, un valor
    enorme quedaría con una señal mucho menor que la que se habría visto.
    """
    f = np.zeros(120)
    f[:100] = np.random.default_rng(2).normal(0, 1, 100)
    f[100] = 50.0
    z = F.señal_z(f)
    previo = f[10:100]
    esperado = (50.0 - previo.mean()) / previo.std(ddof=1)
    assert z[100] == pytest.approx(esperado)
    assert z[100] > 20


def test_los_primeros_dias_no_tienen_señal():
    z = F.señal_z(np.random.default_rng(3).normal(0, 1, 200))
    assert np.isnan(z[:F.VENTANA_Z]).all()
    assert not np.isnan(z[F.VENTANA_Z:]).any()


def test_un_hueco_no_se_rellena_con_cero():
    """
    Un día faltante invalida las señales cuya ventana lo incluye, en vez de
    entrar como un cero que sesgaría la media y el desvío de los 90 días.
    """
    f = np.random.default_rng(4).normal(0, 1, 250)
    f[120] = np.nan
    z = F.señal_z(f)
    assert np.isnan(z[120])                          # el propio día
    assert np.isnan(z[121:120 + F.VENTANA_Z + 1]).all()   # ventanas que lo contienen
    assert not np.isnan(z[120 + F.VENTANA_Z + 1:]).any()  # después se recupera


def test_serie_constante_no_revienta():
    z = F.señal_z(np.full(200, 0.0001))
    assert np.isnan(z).all()                         # desvío cero: sin señal


# ── retorno a 3 días ───────────────────────────────────────────────────────

def test_el_retorno_sale_del_cierre_de_t_hacia_adelante():
    n = 200
    c = np.exp(np.cumsum(np.random.default_rng(5).normal(0, 0.01, n)))
    f = np.random.default_rng(6).normal(0, 1, n)
    idx = np.arange(n)
    dias, z, ret = F.alinear(idx, f, c)
    t = int(dias[0])
    assert ret[0] == pytest.approx(np.log(c[t + F.HORIZONTE] / c[t]))
    assert dias[-1] <= n - 1 - F.HORIZONTE           # el último día no tiene futuro


# ── rangos y Spearman ──────────────────────────────────────────────────────

def test_rangos_promedian_los_empates():
    np.testing.assert_array_equal(F.rangos(np.array([10., 20., 20., 30.])),
                                  [1.0, 2.5, 2.5, 4.0])


def test_spearman_de_una_relacion_monotona_es_uno():
    x = np.linspace(0, 1, 50)
    assert F.spearman(x, np.exp(x)) == pytest.approx(1.0)
    assert F.spearman(x, -np.exp(x)) == pytest.approx(-1.0)


def test_spearman_de_independientes_es_chico():
    g = np.random.default_rng(7)
    assert abs(F.spearman(g.normal(size=4000), g.normal(size=4000))) < 0.05


# ── Inferencia por desplazamientos ─────────────────────────────────────────

def _p(z_list, r_list, n=300, semilla=0):
    rho = float(np.mean([F.spearman(z, r) for z, r in zip(z_list, r_list)]))
    nulo = F.desplazamientos(z_list, r_list, n_desplaz=n, semilla=semilla)
    return rho, float(((np.abs(nulo) >= abs(rho)).sum() + 1) / (n + 1)), nulo


def _ar1(n, phi, g):
    x = np.zeros(n)
    for i in range(1, n):
        x[i] = phi * x[i - 1] + g.normal()
    return x


def test_series_persistentes_sin_relacion_no_dan_significativo():
    """
    El caso que justifica el método. Dos series MUY persistentes e
    independientes dan correlaciones espurias altas con frecuencia: una
    permutación común las declararía significativas; el desplazamiento circular,
    que conserva la autocorrelación, no.
    """
    falsos = 0
    for semilla in range(12):
        g = np.random.default_rng(100 + semilla)
        z = [_ar1(1500, 0.97, g)]
        r = [_ar1(1500, 0.97, g)]
        _, p, _ = _p(z, r, n=200, semilla=semilla)
        falsos += p < 0.05
    assert falsos <= 3          # ~5% nominal; con n chico se tolera algo de ruido

    # contraste: el mismo caso con una permutación común sí da falsos positivos
    g = np.random.default_rng(100)
    z, r = _ar1(1500, 0.97, g), _ar1(1500, 0.97, g)
    rho = F.spearman(z, r)
    perm = [F.spearman(g.permutation(z), r) for _ in range(200)]
    assert (np.abs(perm) >= abs(rho)).mean() < 0.05 or abs(rho) < 0.1


def test_una_relacion_de_verdad_si_da_significativo():
    g = np.random.default_rng(8)
    z = _ar1(1500, 0.9, g)
    r = 0.5 * z + g.normal(0, 1, 1500)
    rho, p, _ = _p([z], [r], n=300)
    assert rho > 0.3
    assert p < 0.01


def test_la_nula_esta_centrada_en_cero():
    g = np.random.default_rng(9)
    z = [_ar1(1200, 0.9, g), _ar1(1200, 0.9, g)]
    r = [_ar1(1200, 0.9, g), _ar1(1200, 0.9, g)]
    nulo = F.desplazamientos(z, r, n_desplaz=400, semilla=1)
    assert abs(nulo.mean()) < 0.05


def test_el_mismo_desplazamiento_conserva_la_dependencia_entre_simbolos():
    """
    Con dos símbolos casi idénticos, el promedio varía como UN símbolo; con
    desplazamientos independientes variaría menos y los p-valores saldrían
    demasiado chicos. Se verifica que la dispersión de la nula sea la de uno.
    """
    g = np.random.default_rng(10)
    base_z = _ar1(1200, 0.95, g)
    base_r = _ar1(1200, 0.95, g)
    z = [base_z, base_z + g.normal(0, 0.05, 1200)]
    r = [base_r, base_r + g.normal(0, 0.05, 1200)]
    junto = F.desplazamientos(z, r, n_desplaz=500, semilla=2)
    uno = F.desplazamientos([base_z], [base_r], n_desplaz=500, semilla=2)
    assert junto.std() == pytest.approx(uno.std(), rel=0.25)


def test_la_inferencia_es_reproducible():
    g = np.random.default_rng(11)
    z, r = [_ar1(800, 0.9, g)], [_ar1(800, 0.9, g)]
    a = F.desplazamientos(z, r, n_desplaz=100, semilla=5)
    b = F.desplazamientos(z, r, n_desplaz=100, semilla=5)
    np.testing.assert_array_equal(a, b)
