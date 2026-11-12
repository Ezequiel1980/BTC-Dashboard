"""
Fase 12: el backtest entre monedas tiene que ser punto-en-el-tiempo, neutral y contar
bien los costos antes de que sus números decidan algo. Paneles sintéticos con la
respuesta conocida.
"""

import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import transversal_estudio as X  # noqa: E402


def dia(y, m, d):
    return int(datetime(y, m, d, tzinfo=timezone.utc).timestamp() // 86400)


def panel_sintetico(n_sim=25, n_dias=900, desde=(2021, 1, 1), persistente=0.0, vol=0.03, semilla=1,
                    altas=None, volumen=None):
    """Retornos diarios con una deriva propia de cada moneda (el efecto plantado)."""
    rng = np.random.default_rng(semilla)
    d0 = dia(*desde)
    paneles = {}
    mu = persistente * rng.standard_normal(n_sim)
    for j in range(n_sim):
        alta = (altas or {}).get(j, 0)
        ret = mu[j] + vol * rng.standard_normal(n_dias)
        c = 10.0 * np.cumprod(1.0 + ret)
        q = (volumen or {}).get(j, 1e8 * (1 + j)) * np.ones(n_dias)
        paneles[f"S{j:02d}"] = {
            "c": {d0 + k: float(c[k]) for k in range(alta, n_dias)},
            "q": {d0 + k: float(q[k]) for k in range(alta, n_dias)},
            "f": {d0 + k: 0.0 for k in range(alta, n_dias)},
        }
    return X.construir(paneles)


# --- Calendario y panel -----------------------------------------------------

def test_domingo():
    assert X.es_domingo(dia(2024, 12, 29)) and not X.es_domingo(dia(2024, 12, 30))
    assert X.es_domingo(dia(2021, 1, 3))


def test_construir_deja_nan_antes_del_alta():
    p = panel_sintetico(n_sim=3, n_dias=50, altas={1: 20})
    assert np.isnan(p["close"][10, 1]) and not np.isnan(p["close"][25, 1])
    assert not np.isnan(p["close"][10, 0])


# --- Universo punto-en-el-tiempo ------------------------------------------------

def test_elegibles_exige_historia_y_toma_las_de_mas_volumen():
    p = panel_sintetico(n_sim=30, n_dias=400, altas={0: 350})        # la 0 (la de menor volumen) es nueva
    idx = X.elegibles(p, 380)
    assert 0 not in idx                                               # sin 91 días de historia
    # volumen = 1e8 * (1 + j): las 20 de mayor volumen son j = 10..29, de mayor a menor
    assert list(idx) == list(range(29, 9, -1))


def test_con_historia_completa_la_de_menos_volumen_tambien_compite():
    p = panel_sintetico(n_sim=30, n_dias=400)
    assert list(X.elegibles(p, 380)) == list(range(29, 9, -1))        # sigue habiendo sólo 20 lugares


def test_una_moneda_atada_al_dolar_se_excluye():
    p = panel_sintetico(n_sim=24, n_dias=400, vol=0.03, volumen={23: 1e12})   # la 23 sería la de más volumen
    col = p["simbolos"].index("S23")
    p["close"][:, col] = 1.0 + 1e-5 * np.arange(len(p["close"]))              # casi plana
    assert col not in X.elegibles(p, 380)


def test_el_universo_y_los_puntajes_no_miran_adelante():
    p = panel_sintetico(n_sim=26, n_dias=420)
    i = 300
    idx = X.elegibles(p, i)
    futuro = {k: (v.copy() if isinstance(v, np.ndarray) else v) for k, v in p.items()}
    for clave in ("close", "qv", "fund"):
        futuro[clave][i + 1:] = futuro[clave][i + 1:] * 7.3 + 1.0                # el futuro cambia por completo
    assert list(X.elegibles(futuro, i)) == list(idx)
    for cfg in X.CONFIGS:
        np.testing.assert_allclose(X.puntaje(cfg, p, i, idx), X.puntaje(cfg, futuro, i, idx))


def test_los_puntajes_tienen_el_signo_que_dice_su_nombre():
    p = panel_sintetico(n_sim=22, n_dias=400, persistente=0.004)
    i = 300
    idx = X.elegibles(p, i)
    np.testing.assert_allclose(X.puntaje("M30", p, i, idx), -X.puntaje("R30", p, i, idx))
    np.testing.assert_allclose(X.puntaje("V30", p, i, idx), -X.puntaje("HV30", p, i, idx))
    assert np.all(X.puntaje("V30", p, i, idx) < 0)                              # largo en la menos volátil


def test_carry_va_largo_en_el_funding_bajo():
    p = panel_sintetico(n_sim=22, n_dias=400)
    i = 300
    idx = X.elegibles(p, i)
    p["fund"][i - 6:i + 1, idx[0]] = 0.01                                       # la primera paga mucho funding
    p["fund"][i - 6:i + 1, idx[1]] = -0.01
    s = X.puntaje("C7", p, i, idx)
    assert s[1] > s[0] and s.argmin() == 0 and s.argmax() == 1


# --- Cartera ----------------------------------------------------------------------

def test_pesos_neutrales_bruto_uno_y_minimo_por_lado():
    for n in (12, 15, 20):
        w = X.pesos(np.arange(float(n)))
        k = max(X.MIN_POR_LADO, int(round(0.2 * n)))
        assert abs(w.sum()) < 1e-12 and abs(np.abs(w).sum() - 1.0) < 1e-12
        assert (w > 0).sum() == k and (w < 0).sum() == k
        assert w[-1] > 0 and w[0] < 0


def _semanas_fijas(n_sem, n_act=12, r=0.0, f=0.0):
    return [{"i": 100 + 7 * k, "idx": np.arange(n_act), "ok": True,
             "r": np.full(n_act, r), "f": np.full(n_act, f)} for k in range(n_sem)]


def test_el_costo_se_paga_al_entrar_y_no_si_la_cartera_no_cambia():
    sem = _semanas_fijas(4)
    punt = [np.arange(12.0)] * 4
    r = X.retornos_semanales("M7", {}, sem, puntajes=punt)
    assert abs(r[0] + X.COSTO * 1.0) < 1e-12                                    # entra bruto 1
    np.testing.assert_allclose(r[1:], 0.0, atol=1e-15)


def test_dar_vuelta_la_cartera_cuesta_el_doble():
    sem = _semanas_fijas(2)
    punt = [np.arange(12.0), -np.arange(12.0)]
    r = X.retornos_semanales("M7", {}, sem, puntajes=punt)
    assert abs(r[1] + X.COSTO * 2.0) < 1e-12                                    # cierra 1 y abre 1


def test_semana_no_operable_cierra_todo_y_paga():
    sem = _semanas_fijas(3)
    sem[1] = {"i": 107, "idx": np.arange(5), "ok": False}
    punt = [np.arange(12.0), None, np.arange(12.0)]
    r = X.retornos_semanales("M7", {}, sem, puntajes=punt)
    assert abs(r[1] + X.COSTO * 1.0) < 1e-12 and abs(r[2] + X.COSTO * 1.0) < 1e-12


def test_el_funding_lo_paga_el_largo_y_lo_cobra_el_corto():
    n = 12
    punt = [np.arange(float(n))]
    largo = _semanas_fijas(1)
    largo[0]["f"] = np.zeros(n)
    largo[0]["f"][-3:] = 0.01                                                   # sólo las 3 más largas pagan
    corto = _semanas_fijas(1)
    corto[0]["f"] = np.zeros(n)
    corto[0]["f"][:3] = 0.01                                                    # sólo las 3 cortas "pagan": el corto cobra
    rl = X.retornos_semanales("M7", {}, largo, puntajes=punt)[0] + X.COSTO
    rc = X.retornos_semanales("M7", {}, corto, puntajes=punt)[0] + X.COSTO
    assert abs(rl + 0.5 * 0.01) < 1e-12 and abs(rc - 0.5 * 0.01) < 1e-12


def test_costos_x3_y_funding_x2():
    sem = _semanas_fijas(1, f=0.0)
    sem[0]["f"][-3:] = 0.01
    punt = [np.arange(12.0)]
    base = X.retornos_semanales("M7", {}, sem, puntajes=punt)[0]
    x = X.retornos_semanales("M7", {}, sem, puntajes=punt, mult_costo=3.0, mult_fund=2.0)[0]
    assert abs(x - (-3 * X.COSTO - 2 * 0.005)) < 1e-12 and base > x


def test_domingos_respeta_el_fin_del_desarrollo():
    p = panel_sintetico(n_sim=3, n_dias=900)
    fechas = X.domingos(p, X.PRIMER_DOMINGO_DEV, X.FIN_DEV)
    assert all(es for es in (X.es_domingo(p["d0"] + i) for i in fechas))
    assert all(p["d0"] + i + 7 <= X.FIN_DEV for i in fechas)
    assert p["d0"] + fechas[0] == X.PRIMER_DOMINGO_DEV


# --- El estudio detecta lo que hay y no inventa -----------------------------------

def _estudio(p, n_perm=60):
    semanas = X.preparar(p, X.domingos(p, X.PRIMER_DOMINGO_DEV, X.FIN_DEV))
    filas = {c: X.evaluar_config(c, p, semanas) for c in X.CONFIGS}
    mejor = max(f["sharpe"] for f in filas.values())
    return semanas, filas, X.permutacion_maximo(p, semanas, X.CONFIGS, mejor, n_perm=n_perm)


def test_detecta_un_momentum_plantado():
    p = panel_sintetico(n_sim=30, n_dias=1500, persistente=0.0015, vol=0.02, semilla=5)
    semanas, filas, pv = _estudio(p)
    assert filas["M90"]["sharpe"] > 1.0 and filas["R90"]["sharpe"] < -1.0
    assert pv < 0.05


def test_sobre_ruido_no_encuentra_nada():
    p = panel_sintetico(n_sim=30, n_dias=1500, persistente=0.0, vol=0.03, semilla=11)
    semanas, filas, pv = _estudio(p)
    assert pv > 0.05
    assert X.elegir_ganadora(list(filas.values())) is None


def test_la_reversion_exige_un_sharpe_mayor():
    assert X.minimo_sharpe("R30") == X.SHARPE_MIN_REVERSION > X.SHARPE_MIN == X.minimo_sharpe("M30")
    assert X.minimo_sharpe("C7") == X.SHARPE_MIN


def test_elegir_ganadora_toma_el_mayor_sharpe_de_las_que_pasan():
    ok = {"c1_sharpe": True, "c2_dd": True, "c3_anios": True, "c4_estres": True}
    filas = [dict(ok, id="a", sharpe=0.9), dict(ok, id="b", sharpe=1.4),
             dict(ok, id="c", sharpe=3.0, c4_estres=False)]
    assert X.elegir_ganadora(filas)["id"] == "b"
    assert X.elegir_ganadora([dict(ok, id="x", sharpe=2.0, c2_dd=False)]) is None


def test_la_grilla_son_las_12_del_preregistro():
    assert len(X.CONFIGS) == 12 and len(set(X.CONFIGS)) == 12
    assert set(X.CONFIGS) == {"M7", "M30", "M90", "R7", "R30", "R90", "C7", "C30", "V30", "V90", "HV30", "HV90"}
