"""
Fase 18: la agregación, la estructura, los pools y la simulación de la orden tienen que dar lo que se sabe, y nada puede mirar adelante.
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import smc_modelo2022 as M  # noqa: E402
import wyckoff_smc as W  # noqa: E402


def serie_5m(n, semilla=3, paso=0.5):
    """Camino aleatorio de 5m [t, o, h, l, c, v] arrancando en un múltiplo de 4 h."""
    rng = np.random.default_rng(semilla)
    c = 100 + np.cumsum(rng.normal(0, paso, n))
    o = np.concatenate([[100.0], c[:-1]])
    h = np.maximum(o, c) + np.abs(rng.normal(0, paso / 3, n))
    l = np.minimum(o, c) - np.abs(rng.normal(0, paso / 3, n))
    t = 1_600_000_000 // 14400 * 14400 + np.arange(n) * 300.0
    return np.column_stack([t, o, h, l, c, np.full(n, 10.0)])


# --- agregación ------------------------------------------------------------

def test_agregar_arma_velas_completas_alineadas_y_visibles_desde_su_cierre():
    a = serie_5m(96)
    b = M.agregar(a, 15)
    assert len(b["t"]) == 32
    assert np.allclose(b["tc"], b["t"] + 900)
    assert b["o"][0] == a[0, 1] and b["c"][0] == a[2, 4]
    assert b["h"][0] == a[0:3, 2].max() and b["l"][0] == a[0:3, 3].min()
    assert np.isclose(b["v"][0], 30.0)


def test_agregar_descarta_el_grupo_incompleto():
    a = serie_5m(96)
    a = np.delete(a, 7, axis=0)                   # falta una vela de 5m en el grupo 2 (velas 6,7,8)
    assert len(M.agregar(a, 15)["t"]) == 31


# --- estructura ------------------------------------------------------------

def test_estructura_coincide_con_wyckoff_smc_y_agrega_el_pivote_roto():
    a = serie_5m(3000, semilla=5, paso=1.0)
    h, l, c = a[:, 2], a[:, 3], a[:, 4]
    nuevo = M.estructura(h, l, c)
    viejo = W.eventos_estructura(h, l, c)
    assert [(e["i"], e["tipo"]) for e in nuevo] == [(e["i"], e["tipo"]) for e in viejo]
    for e in nuevo:
        if e["tipo"].endswith("UP"):
            assert c[e["i"]] > h[e["piv"]] and e["piv"] < e["i"]
        else:
            assert c[e["i"]] < l[e["piv"]] and e["piv"] < e["i"]


# --- simulación de la orden ------------------------------------------------

def velas(h, l):
    return np.array(h, dtype=float), np.array(l, dtype=float)


def test_simular_largo_gana_cuando_llena_y_toca_el_objetivo():
    h, l = velas([101] * 3 + [101, 101, 110, 101], [100] * 3 + [98.5, 100, 100, 100])
    # orden colocada en la vela 2: entrada 99, stop 97, objetivo 105 -> llena en 3, gana en 5
    assert M.simular(h, l, 2, 1, 99.0, 97.0, 105.0) == ("win", 3, 5)


def test_simular_en_la_vela_de_llenado_solo_el_stop_resuelve():
    h, l = velas([101, 101, 101, 110, 101], [100, 100, 100, 96.0, 100])
    # la vela 3 toca la entrada, el stop (97) Y el objetivo: gana el stop
    assert M.simular(h, l, 2, 1, 99.0, 97.0, 105.0)[0] == "loss"
    h, l = velas([101, 101, 101, 110, 101], [100, 100, 100, 98.5, 100])
    # toca entrada y objetivo pero no el stop: el objetivo NO se acredita en esa vela
    assert M.simular(h, l, 2, 1, 99.0, 97.0, 105.0)[0] == "abierta"


def test_simular_cancela_si_toca_el_objetivo_antes_de_llenarse():
    h, l = velas([101, 101, 101, 106, 101, 101], [100, 100, 100, 100, 98.5, 100])
    assert M.simular(h, l, 2, 1, 99.0, 97.0, 105.0)[0] == "cancel"


def test_simular_nofill_y_stop_primero_en_la_misma_vela():
    h = np.full(60, 101.0)
    l = np.full(60, 100.0)
    assert M.simular(h, l, 2, 1, 99.0, 97.0, 105.0)[0] == "nofill"
    h, l = velas([101, 101, 101, 101, 110], [100, 100, 100, 98.5, 96.0])
    assert M.simular(h, l, 2, 1, 99.0, 97.0, 105.0)[0] == "loss"          # stop y objetivo en la misma vela


def test_simular_corto_es_el_espejo():
    h, l = velas([100] * 3 + [101.5, 100, 100, 100], [99] * 3 + [99, 99, 90, 99])
    assert M.simular(h, l, 2, -1, 101.0, 103.0, 95.0) == ("win", 3, 5)


def test_r_neto_descuenta_el_costo_en_r():
    # entrada 100, stop 99 (riesgo 1%): el costo de 0,15% son 0,15 R
    assert np.isclose(M.r_neto("win", 3.0, 100.0, 99.0), 3.0 - 0.15)
    assert np.isclose(M.r_neto("loss", 3.0, 100.0, 99.0), -1.0 - 0.15)
    assert M.r_neto("nofill", 3.0, 100.0, 99.0) is None


# --- pools -----------------------------------------------------------------

def test_pools_se_confirman_y_se_barren_sin_mirar_adelante():
    # 1H sintético: un pivote bajo en 10 (nivel 90) y una vela que lo perfora en 40
    n = 80
    l = np.full(n, 100.0) + np.arange(n) % 2 * 0.1
    h = l + 1
    l[10] = 90.0
    l[40] = 89.0
    t = np.arange(n) * 3600.0
    b1 = {"t": t, "tc": t + 3600, "h": h, "l": l, "c": h, "o": l, "v": np.ones(n)}
    P = M.pools_1h(b1, alto=False)
    k = int(np.flatnonzero(P["p"] == 10)[0])
    assert P["conf"][k] == b1["tc"][13]                  # se conoce al cerrar la vela p+3
    assert P["barrido"][k] == b1["tc"][40]               # y se barre al cerrar la vela que lo perfora
    assert 90.0 in M.pools_vivos(P, 20, b1["tc"][20])
    assert 90.0 not in M.pools_vivos(P, 12, b1["tc"][12])    # todavía no confirmado
    assert 90.0 not in M.pools_vivos(P, 45, b1["tc"][45])    # ya barrido


# --- generación: sin mirar adelante ---------------------------------------

def test_generar_no_mira_adelante():
    a = serie_5m(30000, semilla=11, paso=1.0)
    completo = M.generar(M.preparar(a), usa_pool=False, usa_sesgo=False, una_a_la_vez=False, rr_min=0.0)
    assert len(completo) > 5
    corte = 18000                                          # múltiplo de 48 velas de 5m (4 h): no parte una vela agregada
    parcial = M.generar(M.preparar(a[:corte]), usa_pool=False, usa_sesgo=False, una_a_la_vez=False, rr_min=0.0)
    clave = lambda o: (o["dir"], o["u"], round(o["entrada"], 9), round(o["stop"], 9), round(o["objetivo"], 9))  # noqa: E731
    esperado = [clave(o) for o in completo if o["u"] + M.VENTANA_CONFIRMACION + 1 < corte - 2000]
    obtenido = [clave(o) for o in parcial if o["u"] + M.VENTANA_CONFIRMACION + 1 < corte - 2000]
    assert esperado == obtenido and esperado


def test_generar_respeta_una_a_la_vez_y_los_filtros():
    a = serie_5m(30000, semilla=11, paso=1.0)
    d = M.preparar(a)
    libres = M.generar(d, usa_pool=False, usa_sesgo=False, una_a_la_vez=False, rr_min=0.0)
    una = M.generar(d, usa_pool=False, usa_sesgo=False, una_a_la_vez=True, rr_min=0.0)
    assert len(una) <= len(libres)
    for o1, o2 in zip(una, una[1:]):
        fin = o1["tu"] + M.VIGENCIA_ORDEN * 300 if o1["res"] in ("nofill", "cancel") else (
            d["t5"][o1["salida"]] + 300 if o1["salida"] is not None else np.inf)
        assert o2["tu"] > fin - 1e-9 or o2["tu"] >= fin
    con_filtros = M.generar(d)                              # con pool, sesgo y 3R: nunca más órdenes que sin filtros
    assert len(con_filtros) <= len(libres)
    assert all(o["rr"] >= M.RR_MIN for o in con_filtros)
