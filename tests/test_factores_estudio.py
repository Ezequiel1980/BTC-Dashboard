"""
Tests de factores_estudio.py con datos sintéticos de respuesta conocida.

Lo que más importa: que ningún factor ni ningún reajuste mire el futuro, y que
la inferencia no dé "significativo" sobre ruido y SÍ detecte una señal plantada.
Un estudio de predictibilidad que falla en cualquiera de las dos certifica
cualquier cosa.

    python -m pytest tests/test_factores_estudio.py -q
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import factores_estudio as E  # noqa: E402


def sintetico(n=1700, semilla=0, planta=0.0, simbolo_extra=0):
    """
    Un DataFrame diario con las columnas del estudio. Con `planta` > 0 el
    funding lleva información del retorno FUTURO a 5 días: una señal plantada
    que el modelo debería encontrar y que no existe en el caso de ruido.
    """
    g = np.random.default_rng(semilla + simbolo_extra)
    r = g.normal(0, 0.03, n)
    c = 100 * np.exp(np.cumsum(r))
    fut = np.full(n, np.nan)
    fut[:-5] = np.log(c[5:] / c[:-5])
    ruido = g.normal(0, 1e-4, n)
    funding = ruido.copy()
    if planta > 0:
        funding = ruido + planta * np.nan_to_num(fut)
    vol = 1000 + g.normal(0, 50, n)
    return pd.DataFrame({
        "c": c, "vol": vol, "taker": vol * (0.5 + g.normal(0, 0.02, n)),
        "spot": c * (1 + g.normal(0, 0.001, n)), "funding": funding,
    })


def cierres_y_otros(planta=0.0, n=1700, semilla=0):
    datos = {s: sintetico(n, semilla, planta, i) for i, s in enumerate(E.SIMBOLOS)}
    return ({s: d["c"] for s, d in datos.items()},
            {s: E.factores_otros(d) for s, d in datos.items()})


# ── Factores: nada mira el futuro ──────────────────────────────────────────

def test_los_factores_no_miran_el_futuro():
    """Cambiar los datos posteriores al día k no puede mover ningún factor hasta k."""
    d = sintetico()
    z1 = E.estandarizar(pd.concat([E.factores_de_precio(d["c"]), E.factores_otros(d)], axis=1))
    d2 = d.copy()
    d2.loc[1000:, ["c", "vol", "taker", "spot", "funding"]] *= 7.0   # el futuro cambia
    z2 = E.estandarizar(pd.concat([E.factores_de_precio(d2["c"]), E.factores_otros(d2)], axis=1))
    pd.testing.assert_frame_equal(z1.iloc[:1000], z2.iloc[:1000])


def test_el_dia_t_no_entra_en_su_propia_estandarizacion():
    raw = pd.DataFrame({f: np.random.default_rng(1).normal(0, 1, 400) for f in E.FACTORES})
    raw.loc[300, "mom28"] = 50.0
    z = E.estandarizar(raw)
    previo = raw["mom28"].iloc[120:300]
    assert z["mom28"].iloc[300] == pytest.approx((50.0 - previo.mean()) / previo.std(ddof=1))
    assert z["mom28"].iloc[300] > 20          # no se auto-atenúa


def test_un_factor_constante_no_da_basura():
    raw = pd.DataFrame({f: np.full(400, 0.0003) for f in E.FACTORES})
    assert E.estandarizar(raw).isna().all().all()


def test_los_promedios_de_7_dias_exigen_los_7():
    d = sintetico(200)
    d.loc[100, "funding"] = np.nan
    f7 = E.factores_otros(d)["fund7"]
    # la ventana que termina en i cubre i-6..i: las que terminan en 100..106
    # contienen el hueco, y la que termina en 107 ya no
    assert f7.iloc[100:107].isna().all()
    assert not np.isnan(f7.iloc[107])


def test_el_objetivo_mira_cinco_dias_y_el_final_queda_sin_realizar():
    c = pd.Series(np.exp(np.cumsum(np.random.default_rng(2).normal(0, 0.01, 100))))
    y = E.objetivo(c)
    assert y.iloc[10] == pytest.approx(np.log(c.iloc[15] / c.iloc[10]))
    assert y.iloc[-5:].isna().all()
    assert not y.iloc[:-5].isna().any()


# ── Ridge ──────────────────────────────────────────────────────────────────

def test_ridge_recupera_el_signo_de_una_relacion_real():
    g = np.random.default_rng(3)
    X = g.normal(0, 1, (800, 6))
    y = 0.02 * X[:, 0] - 0.01 * X[:, 3] + g.normal(0, 0.02, 800)
    b = E.ridge(X, y)
    assert b[0] > 0 > b[3]
    assert abs(b[1]) < abs(b[0])


def test_ridge_no_incluye_la_deriva():
    """Con y de media enorme y X sin relación, las predicciones no heredan la media."""
    g = np.random.default_rng(4)
    X = g.normal(0, 1, (800, 6))
    y = 5.0 + g.normal(0, 0.01, 800)
    pred = X @ E.ridge(X, y)
    assert abs(pred.mean()) < 0.01             # no arrastra el 5,0 de la deriva


# ── Walk-forward: cero fugas ───────────────────────────────────────────────

def _z_y(n=1500, semilla=5):
    g = np.random.default_rng(semilla)
    Z = pd.DataFrame(g.normal(0, 1, (n, 6)), columns=E.FACTORES)
    y = pd.Series(0.02 * Z["mom28"].to_numpy() + g.normal(0, 0.03, n))
    return Z, y


def test_el_reajuste_no_usa_objetivos_no_realizados():
    """
    En la fecha de reajuste T el objetivo del día t mira hasta t+5. Entrenar con
    t > T-5 sería usar retornos que aún no ocurrieron. Cambiar y en (T-5, T] y
    en adelante NO puede mover las predicciones de ese tramo.
    """
    Z, y = _z_y()
    pred, t0, _ = E.walk_forward(Z, y)
    assert t0 is not None
    y2 = y.copy()
    y2.iloc[t0 - E.HORIZONTE + 1:] = 999.0                # nada de esto estaba realizado
    pred2, _, _ = E.walk_forward(Z, y2)
    np.testing.assert_array_equal(pred.iloc[t0:t0 + E.REAJUSTE_CADA].to_numpy(),
                                  pred2.iloc[t0:t0 + E.REAJUSTE_CADA].to_numpy())


def test_la_prediccion_de_un_dia_no_depende_de_factores_posteriores():
    Z, y = _z_y()
    pred, t0, _ = E.walk_forward(Z, y)
    Z2 = Z.copy()
    Z2.iloc[t0 + 10:, :] = 123.0
    pred2, _, _ = E.walk_forward(Z2, y)
    np.testing.assert_array_equal(pred.iloc[t0:t0 + 10].to_numpy(),
                                  pred2.iloc[t0:t0 + 10].to_numpy())


def test_sin_datos_suficientes_no_hay_prediccion():
    Z, y = _z_y(n=400)
    pred, t0, _ = E.walk_forward(Z, y)
    assert t0 is None and pred.isna().all()


def test_encuentra_una_relacion_real():
    Z, y = _z_y(n=2000)
    pred, t0, betas = E.walk_forward(Z, y)
    assert all(b[0] > 0 for b in betas)                    # mom28 es la que importa
    ok = ~pred.isna() & ~y.isna()
    assert np.corrcoef(pred[ok], y[ok])[0, 1] > 0.3


# ── Períodos y costos ──────────────────────────────────────────────────────

def _una_serie(pred_vals, y_vals):
    n = len(pred_vals)
    return {"A": pd.Series(pred_vals, dtype=float)}, {"A": pd.Series(y_vals, dtype=float)}, n


def test_un_giro_de_signo_cuesta_el_doble_que_abrir():
    pred = [1.0] + [np.nan] * 4 + [-1.0] + [np.nan] * 4 + [-1.0] + [np.nan] * 9
    y = [0.01] * 5 + [0.01] * 5 + [0.01] * 5 + [0.01] * 5
    p, yy, _ = _una_serie(pred + [np.nan] * 0, y + [0.01] * 0)
    per = E.retornos_por_periodo({"A": p["A"]}, {"A": yy["A"]}, inicio=0)
    r = per["cartera"].to_numpy()
    assert r[0] == pytest.approx(0.01 - E.COSTO * 1)       # abrir largo: 1 unidad
    assert r[1] == pytest.approx(-0.01 - E.COSTO * 2)      # largo a corto: 2 unidades
    assert r[2] == pytest.approx(-0.01)                    # mantener corto: sin costo


def test_sin_prediccion_la_posicion_es_cero_y_no_opera():
    p = pd.Series([np.nan] * 20)
    y = pd.Series([0.05] * 20)
    per = E.retornos_por_periodo({"A": p}, {"A": y}, inicio=0)
    assert (per["pos_A"] == 0).all() and (per["cartera"] == 0).all()


def test_el_retorno_del_periodo_usa_el_signo_de_la_prediccion():
    p = pd.Series([2.0] * 5 + [-3.0] * 5 + [0.0] * 10)
    y = pd.Series([0.02] * 20)
    per = E.retornos_por_periodo({"A": p}, {"A": y}, inicio=0)
    assert per["pos_A"].iloc[0] == 1.0
    assert per["pos_A"].iloc[1] == -1.0
    assert per["pos_A"].iloc[2] == -1.0        # una predicción en 0 cuenta como "no mayor que 0"


# ── Nulo: barajar bloques ──────────────────────────────────────────────────

def test_barajar_conserva_la_distribucion_de_retornos():
    cierres, _ = cierres_y_otros(n=900)
    rng = np.random.default_rng(0)
    nuevo = E.barajar_precios(cierres, rng)
    for s in cierres:
        a = np.sort(np.log(cierres[s]).diff().dropna().to_numpy())
        b = np.sort(np.log(nuevo[s]).diff().dropna().to_numpy())
        np.testing.assert_allclose(a, b, atol=1e-9)        # mismos retornos, otro orden
        assert nuevo[s].iloc[0] == pytest.approx(cierres[s].iloc[0])


def test_barajar_usa_el_mismo_orden_en_todos_los_simbolos():
    """Se conserva la dependencia entre BTC y ETH: la correlación no cambia."""
    n = 900
    g = np.random.default_rng(1)
    comun = g.normal(0, 0.03, n)
    c1 = pd.Series(100 * np.exp(np.cumsum(comun + g.normal(0, 0.005, n))))
    c2 = pd.Series(100 * np.exp(np.cumsum(comun + g.normal(0, 0.005, n))))
    antes = np.corrcoef(np.log(c1).diff().dropna(), np.log(c2).diff().dropna())[0, 1]
    nuevo = E.barajar_precios({"A": c1, "B": c2}, np.random.default_rng(2))
    despues = np.corrcoef(np.log(nuevo["A"]).diff().dropna(),
                          np.log(nuevo["B"]).diff().dropna())[0, 1]
    assert despues == pytest.approx(antes, abs=1e-6)
    assert antes > 0.9


def test_barajar_es_reproducible_con_semilla():
    cierres, _ = cierres_y_otros(n=600)
    a = E.barajar_precios(cierres, np.random.default_rng(3))
    b = E.barajar_precios(cierres, np.random.default_rng(3))
    for s in cierres:
        pd.testing.assert_series_equal(a[s], b[s])


# ── De punta a punta ───────────────────────────────────────────────────────

def test_sobre_ruido_el_procedimiento_no_da_significativo():
    """
    Sin ninguna señal, el Sharpe observado tiene que caer adentro del nulo la
    mayoría de las veces. Un p-valor chico sobre ruido sería un falso positivo
    del propio estudio.
    """
    falsos = 0
    for semilla in range(6):
        cierres, otros = cierres_y_otros(planta=0.0, semilla=semilla)
        per, inicio = E.procedimiento(cierres, otros)
        sh = E.sharpe_anual(per["cartera"].to_numpy())
        dist = E.nulo(cierres, otros, inicio, n_perm=25, semilla=semilla)
        p = (np.sum(dist >= sh) + 1) / (len(dist) + 1)
        falsos += p < 0.05
    assert falsos <= 2


def test_con_una_senal_plantada_el_procedimiento_la_detecta():
    cierres, otros = cierres_y_otros(planta=0.3)
    per, inicio = E.procedimiento(cierres, otros)
    sh = E.sharpe_anual(per["cartera"].to_numpy())
    dist = E.nulo(cierres, otros, inicio, n_perm=25)
    p = (np.sum(dist >= sh) + 1) / (len(dist) + 1)
    assert sh > 1.0
    assert p < 0.05


def test_el_nulo_es_reproducible():
    cierres, otros = cierres_y_otros(n=1400)
    per, inicio = E.procedimiento(cierres, otros)
    a = E.nulo(cierres, otros, inicio, n_perm=5, semilla=7)
    b = E.nulo(cierres, otros, inicio, n_perm=5, semilla=7)
    np.testing.assert_array_equal(a, b)


# ── Guardas contra fallos silenciosos ──────────────────────────────────────

def test_barajar_se_niega_si_hay_un_hueco_dentro_de_la_ventana_comun():
    """
    Un NaN propagado por la suma acumulada deja TODO el precio reconstruido en
    NaN: así se perdieron las 500 barajadas de la primera corrida real.
    """
    cierres, _ = cierres_y_otros(n=600)
    s0 = next(iter(cierres))
    cierres[s0] = cierres[s0].copy()
    cierres[s0].iloc[300:310] = np.nan
    with pytest.raises(ValueError):
        E.barajar_precios(cierres, np.random.default_rng(0))


def test_barajar_deja_intacto_el_tramo_previo_de_un_simbolo_con_mas_historia():
    """
    BTC tiene ~3 meses más de perpetuo que ETH. Ese tramo no se baraja ni se
    recorta: recortarlo le sacaba historia de entrenamiento a BTC y movía su
    primer reajuste, o sea cambiaba el resultado observado (de -1,020 a -0,982
    en la corrida real) respecto del preregistro, que usa los datos desde 2019-09.
    """
    cierres, _ = cierres_y_otros(n=600)
    a, b = list(cierres)
    cierres[b] = cierres[b].copy()
    cierres[b].iloc[:80] = np.nan              # b existe más tarde que a
    nuevo = E.barajar_precios(cierres, np.random.default_rng(0))

    pd.testing.assert_series_equal(nuevo[a].iloc[:80], cierres[a].iloc[:80])   # intacto
    assert nuevo[b].iloc[:80].isna().all()                                      # sigue vacío
    assert nuevo[a].iloc[80] == pytest.approx(cierres[a].iloc[80])              # empalme
    assert nuevo[b].iloc[80] == pytest.approx(cierres[b].iloc[80])
    # y la ventana común sí se baraja, conservando los mismos retornos
    ra = np.sort(np.log(cierres[a].iloc[80:]).diff().dropna().to_numpy())
    rn = np.sort(np.log(nuevo[a].iloc[80:]).diff().dropna().to_numpy())
    np.testing.assert_allclose(ra, rn, atol=1e-9)
    assert not np.allclose(cierres[a].iloc[100:200].to_numpy(),
                           nuevo[a].iloc[100:200].to_numpy())


def test_el_nulo_se_niega_a_descartar_barajadas_en_silencio(monkeypatch):
    cierres, otros = cierres_y_otros(n=1400)
    per, inicio = E.procedimiento(cierres, otros)
    monkeypatch.setattr(E, "procedimiento", lambda *a, **k: (None, None))
    with pytest.raises(RuntimeError):
        E.nulo(cierres, otros, inicio, n_perm=10)
