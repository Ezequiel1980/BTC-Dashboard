"""
Fase 11: el backtest tiene que contar bien y no mirar adelante antes de que sus
números decidan algo. Series sintéticas con la respuesta conocida.
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tendencia_estudio as T  # noqa: E402


def camino(n=400, deriva=0.001, vol=0.02, semilla=1):
    rng = np.random.default_rng(semilla)
    return 100.0 * np.cumprod(1.0 + deriva + vol * rng.standard_normal(n))


def datos(n=400, semilla=1):
    return {"dias": np.arange(18000, 18000 + n), "btc": camino(n, semilla=semilla), "eth": camino(n, semilla=semilla + 1),
            "f_btc": np.zeros(n), "f_eth": np.zeros(n)}


# --- Volatilidad ------------------------------------------------------------

def test_vol_ewma_recupera_la_volatilidad_verdadera():
    rng = np.random.default_rng(0)
    ret = 0.02 * rng.standard_normal(3000)
    v = T.vol_ewma(ret)
    assert np.isnan(v[10]) and not np.isnan(v[25])
    assert abs(np.nanmean(v[500:]) - 0.02 * np.sqrt(365)) < 0.06


# --- Señales ----------------------------------------------------------------

def test_tsmom_signo_del_retorno_de_k_dias():
    c = np.array([100, 101, 102, 103, 102, 100, 98, 96.0])
    s = T.senal_tsmom(c, 2, ls=True)
    assert list(s[:2]) == [0, 0]                       # sin k días de historia
    assert s[2] == 1 and s[3] == 1 and s[5] == -1 and s[6] == -1
    assert list(T.senal_tsmom(c, 2, ls=False)) == [max(x, 0) for x in s]   # largo/neutral


def test_cruce_de_medias():
    c = np.concatenate([np.linspace(100, 150, 150), np.linspace(150, 90, 150)])
    s = T.senal_cruce(c, 10, 50, ls=True)
    assert s[:49].tolist() == [0.0] * 49               # sin la lenta, neutral
    assert s[120] == 1 and s[-1] == -1


def test_donchian_entra_en_la_ruptura_y_sale_en_el_minimo_corto():
    c = np.concatenate([np.full(30, 100.0), [101.0], np.linspace(101, 110, 20), np.linspace(110, 95, 20)])
    s = T.senal_donchian(c, 20, ls=False)
    assert s[30] == 1.0                                # 101 supera el máximo de 20 días
    assert s[-1] == 0.0                                # cayó por debajo del mínimo de 10 días
    assert s[29] == 0.0


def test_donchian_largo_corto_entra_corto_al_perder_el_minimo():
    c = np.concatenate([np.full(30, 100.0), [99.0], np.linspace(99, 90, 15)])
    assert T.senal_donchian(c, 20, ls=True)[30] == -1.0
    assert T.senal_donchian(c, 20, ls=False)[30] == 0.0


def test_las_senales_no_miran_adelante():
    c = camino(300)
    pruebas = [lambda x: T.senal_tsmom(x, 50, True), lambda x: T.senal_donchian(x, 20, True),
               lambda x: T.senal_cruce(x, 20, 100, True),
               lambda x: T.posicion(T.senal_tsmom(x, 20, True), T.vol_ewma(T.retornos(x)), 0.4)]
    for f in pruebas:
        completo = f(c)
        for corte in (120, 180, 250):
            np.testing.assert_allclose(f(c[:corte]), completo[:corte], atol=1e-12)


def test_los_pares_no_miran_adelante():
    b, e = camino(300, semilla=4), camino(300, semilla=9)
    completo = T.posicion_pares(b, e, 20, 1.5)
    for corte in (120, 180, 250):
        np.testing.assert_allclose(T.posicion_pares(b[:corte], e[:corte], 20, 1.5), completo[:corte])


# --- Posición y backtest ----------------------------------------------------

def test_vol_objetivo_y_tope_de_apalancamiento():
    vol = np.array([np.nan, 0.8, 0.4, 0.1])
    pos = T.posicion(np.array([1.0, 1.0, 1.0, 1.0]), vol, 0.4)
    np.testing.assert_allclose(pos, [0.0, 0.5, 1.0, 2.0])     # sin σ: flat; tope en 2


def test_largo_constante_gana_el_retorno_menos_el_costo_de_entrar():
    ret = np.array([0.0, 0.01, 0.02, -0.01, 0.0])
    pos = np.ones(5)
    r = T.retorno_neto(pos, ret, np.zeros(5))
    np.testing.assert_allclose(r, [0.0, 0.01 - T.COSTO, 0.02, -0.01, 0.0], atol=1e-12)


def test_el_funding_lo_paga_el_largo_y_lo_cobra_el_corto():
    ret = np.zeros(4)
    fund = np.array([0.0, 0.001, 0.001, 0.001])
    largo = T.retorno_neto(np.ones(4), ret, fund)
    corto = T.retorno_neto(-np.ones(4), ret, fund)
    assert largo[2] == -0.001 and corto[2] == 0.001


def test_la_posicion_se_aplica_al_dia_siguiente():
    # La señal del día 2 (posición 1 desde el cierre del 2) rinde el retorno del día 3, no el del 2.
    ret = np.array([0.0, 0.0, 0.50, 0.10, 0.0])
    pos = np.array([0.0, 0.0, 1.0, 1.0, 1.0])
    r = T.retorno_neto(pos, ret, np.zeros(5))
    assert abs(r[2]) < 1e-12 and abs(r[3] - (0.10 - T.COSTO)) < 1e-12


def test_costos_x3():
    ret = np.array([0.0, 0.0, 0.0])
    pos = np.array([0.0, 1.0, 0.0])
    base = T.retorno_neto(pos, ret, np.zeros(3)).sum()
    triple = T.retorno_neto(pos, ret, np.zeros(3), mult_costo=3.0).sum()
    assert abs(triple - 3 * base) < 1e-12


def test_la_grilla_tiene_las_28_del_preregistro():
    g = T.grilla()
    assert len(g) == 28 and len({c["id"] for c in g}) == 28
    assert sum(c["fam"] == "T1" for c in g) == 16 and sum(c["fam"] == "T2" for c in g) == 6
    assert sum(c["fam"] == "T3" for c in g) == 4 and sum(c["fam"] == "T4" for c in g) == 2


def test_cartera_5050_es_el_promedio_de_las_patas():
    d = datos()
    c = {"id": "x", "fam": "T4", "obj": 0.4, "vt": False}
    r = T.retorno_cartera(c, d)
    manual = 0.5 * T.retorno_neto(np.ones(400), T.retornos(d["btc"]), d["f_btc"]) \
        + 0.5 * T.retorno_neto(np.ones(400), T.retornos(d["eth"]), d["f_eth"])
    np.testing.assert_allclose(r, manual, atol=1e-12)


# --- Estadísticas -----------------------------------------------------------

def test_sharpe_y_drawdown():
    r = np.array([0.1, -0.1, 0.1, -0.1])
    assert abs(T.max_drawdown(r) - (1 - 0.9801 / 1.1)) < 1e-12      # pico 1,1; piso 0,9801
    assert T.sharpe(np.zeros(10)) == 0.0
    assert T.sharpe(np.array([0.01, 0.02, 0.03])) > 0


def test_retorno_por_anio():
    dias = np.array([18262, 18263, 18628, 18629])          # 2020-01-01, 02 y 2021-01-01, 02
    por_anio = T.retorno_por_anio(np.array([0.1, 0.1, -0.1, 0.0]), dias)
    assert abs(por_anio[2020] - 0.21) < 1e-9 and abs(por_anio[2021] + 0.1) < 1e-9


def test_el_barajado_conserva_los_retornos_y_el_orden_comun_btc_eth():
    d = datos(300)
    dp = T.barajar_bloques(d, 200, semilla=5)
    rb, re_ = T.retornos(dp["btc"]), T.retornos(dp["eth"])
    assert len(dp["btc"]) == 200
    assert sorted(np.round(rb[1:], 10)) == sorted(np.round(T.retornos(d["btc"])[1:200], 10))
    # mismo orden de bloques: el par (retorno BTC, retorno ETH) de cada día se conserva
    pares_orig = sorted(zip(np.round(T.retornos(d["btc"])[1:200], 10), np.round(T.retornos(d["eth"])[1:200], 10)))
    pares_baj = sorted(zip(np.round(rb[1:], 10), np.round(re_[1:], 10)))
    assert pares_orig == pares_baj


def test_el_barajado_es_reproducible_y_distinto_con_otra_semilla():
    d = datos(300)
    a, b, c = (T.barajar_bloques(d, 200, s)["btc"] for s in (1, 1, 2))
    np.testing.assert_allclose(a, b)
    assert not np.allclose(a, c)


def test_la_tendencia_gana_en_un_mercado_con_tendencia_y_no_en_un_paseo_con_el_orden_barajado():
    # Mercado con tendencias largas (régimen persistente): el seguidor de tendencia gana.
    rng = np.random.default_rng(3)
    regimen = np.repeat(rng.choice([-1.0, 1.0], 40), 15)
    ret = 0.004 * regimen + 0.01 * rng.standard_normal(600)
    close = 100.0 * np.cumprod(1.0 + ret)
    d = {"dias": np.arange(600), "btc": close, "eth": close.copy(), "f_btc": np.zeros(600), "f_eth": np.zeros(600)}
    c = {"id": "t", "fam": "T1", "k": 20, "ls": True, "vt": False}
    visto = T.sharpe(T.retorno_cartera(c, d))
    baraja = [T.sharpe(T.retorno_cartera(c, T.barajar_bloques(d, 600, 100 + i, bloque=1))) for i in range(30)]
    assert visto > 1.0 and visto > np.percentile(baraja, 95)


def test_elegir_ganadora_exige_las_cuatro_y_toma_el_mayor_sharpe():
    base = {"c1_sharpe": True, "c2_dd": True, "c3_anios": True, "c4_estres": True}
    filas = [dict(base, id="a", sharpe=0.9), dict(base, id="b", sharpe=1.2),
             dict(base, id="c", sharpe=2.0, c3_anios=False), dict(base, id="d", sharpe=3.0, c4_estres=False)]
    assert T.elegir_ganadora(filas)["id"] == "b"
    assert T.elegir_ganadora([dict(base, id="x", sharpe=1.0, c2_dd=False)]) is None


# --- Pares ------------------------------------------------------------------

def test_pares_entra_corto_cuando_el_spread_esta_muy_alto_y_sale_al_volver():
    n = 200
    btc = np.full(n, 100.0)
    eth = np.full(n, 100.0)
    eth[120:130] = 130.0                                    # el spread se dispara
    pos = T.posicion_pares(btc, eth, 20, 1.5)
    assert pos[121] == -1.0                                 # spread alto -> corto el spread
    assert pos[160] == 0.0                                  # volvió y salió
    assert pos[50] == 0.0


def test_pares_no_pierde_por_costo_si_no_opera():
    d = datos(100)
    pos = np.zeros(100)
    assert abs(T.retorno_pares(pos, d).sum()) < 1e-15
