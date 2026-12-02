"""Fase 27 (niveles_toque_estudio): los niveles no miran el futuro, la función de resultado clasifica bien y el placebo contra el placebo da cero."""
import numpy as np
import pytest

import niveles_toque_estudio as N


def _a5(dias=40, semilla=3):
    """Caminata aleatoria de 5m con volumen, desde un lunes 00:00 UTC, sin huecos."""
    rng = np.random.default_rng(semilla)
    n = 288 * dias
    t = N.LUNES_0 + 1_700_000_000 // N.SEMANA * N.SEMANA + np.arange(n) * 300.0
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.0015, n)))
    o = np.concatenate(([c[0]], c[:-1]))
    h = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.0007, n)))
    l = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.0007, n)))
    v = rng.uniform(1, 10, n)
    return np.column_stack([t, o, h, l, c, v])


def _arrays(n=120, base_h=100.9, base_l=100.5):
    return np.full(n, base_h), np.full(n, base_l)


def _caso(editar, precio=101.0, cierre=100.7, atr=1.0, i=10):
    h, l = _arrays()
    editar(h, l)
    t, r, b = N.resultado(h, l, np.array([i]), np.array([precio]), np.array([atr]), np.array([cierre]))
    return bool(t[0]), bool(r[0]), bool(b[0])


def test_resultado_resistencia():
    assert _caso(lambda h, l: None) == (False, False, False)                                    # nunca toca
    def toca(h, l): h[13] = 101.1
    assert _caso(toca) == (True, False, False)                                                  # toca y no resuelve
    def respeta(h, l): h[13] = 101.1; l[14] = 99.9
    assert _caso(respeta) == (True, True, False)
    def rompe(h, l): h[13] = 101.1; h[14] = 102.1
    assert _caso(rompe) == (True, False, True)
    def ambiguo(h, l): h[13] = 101.1; h[14] = 102.1; l[14] = 99.9
    assert _caso(ambiguo) == (True, False, False)                                               # misma vela con ambas: se descarta
    def rompe_en_la_del_toque(h, l): h[13] = 102.5; l[13] = 99.0
    assert _caso(rompe_en_la_del_toque) == (True, False, True)                                  # el rebote de la vela del toque no cuenta
    def rebote_tarde(h, l): h[13] = 101.1; l[13 + N.VENTANA + 1] = 99.9
    assert _caso(rebote_tarde) == (True, False, False)                                          # fuera de las 24 velas
    def toque_tarde(h, l): h[11 + N.VENTANA] = 101.1
    assert _caso(toque_tarde)[0] is False                                                       # el toque número 25 no es toque


def test_resultado_soporte_es_el_espejo():
    h, l = _arrays(base_h=99.5, base_l=99.1)
    l[13] = 98.9; h[14] = 100.1
    t, r, b = N.resultado(h, l, np.array([10]), np.array([99.0]), np.array([1.0]), np.array([99.3]))
    assert (bool(t[0]), bool(r[0]), bool(b[0])) == (True, True, False)
    h, l = _arrays(base_h=99.5, base_l=99.1)
    l[13] = 98.9; l[14] = 97.9
    t, r, b = N.resultado(h, l, np.array([10]), np.array([99.0]), np.array([1.0]), np.array([99.3]))
    assert (bool(t[0]), bool(r[0]), bool(b[0])) == (True, False, True)


def test_niveles_sin_futuro():
    a5 = _a5(dias=21)
    t, h, l, c, completo = N.calcular_niveles(a5)
    corte = 288 * 12 + 36                       # 12 días y 3 horas, alineado a la hora
    _, h2, _, _, parcial = N.calcular_niveles(a5[:corte])
    m = len(h2)
    for k in N.NIVELES:
        a, b = completo[k][:m], parcial[k][:m]
        assert np.array_equal(np.isnan(a), np.isnan(b)), k
        assert np.allclose(a[~np.isnan(a)], b[~np.isnan(b)], rtol=0, atol=0), k
    # y hay de todo: previos, de hoy y de la semana
    assert all(np.isfinite(completo[k]).sum() > 50 for k in N.NIVELES)


def test_cuando_existen_los_niveles_en_desarrollo():
    a5 = _a5(dias=16)
    t, *_x, niv = N.calcular_niveles(a5)
    hod = ((t % N.DIA) // N.HORA).astype(int)
    assert np.isnan(niv["POC"][hod < N.HORA_MIN_HOY]).all() and np.isfinite(niv["POC"][hod >= N.HORA_MIN_HOY][5:]).any()
    horas = ((t - N.LUNES_0) % N.SEMANA) // N.HORA
    assert np.isnan(niv["POCW"][horas < N.HORAS_MIN_SEMANA]).all()
    assert (niv["VAH"] >= niv["POC"] - 1e-9)[np.isfinite(niv["VAH"])].all() and (niv["VAL"] <= niv["POC"] + 1e-9)[np.isfinite(niv["VAL"])].all()


def test_atr():
    h = np.arange(1.0, 31.0) + 1
    l = np.arange(1.0, 31.0)
    c = (h + l) / 2
    a = N.atr_1h(h, l, c, 24)
    assert np.isnan(a[:23]).all() and np.isfinite(a[23:]).all() and a[-1] > 0


def test_placebo_contra_placebo_da_cero():
    a5 = _a5(dias=120, semilla=11)
    res = N.correr({"BTCUSDT": a5}, semilla=5, b=300)
    vistos = 0
    for k, r in res.items():
        if r.get("n", 0) < 800:
            continue
        vistos += 1
        assert abs(r["control_placebo"]["toque"]) < 0.02, (k, r["control_placebo"])
    assert vistos >= 3
    # en una caminata aleatoria sin memoria ningún nivel debe "servir"
    assert not any(r.get("veredicto_toque") == "SIRVE" or r.get("veredicto_resp") == "SIRVE" for r in res.values())


def test_veredicto():
    assert N.veredicto(0.05, 0.001, .1, .1, .1, .1, 1000) == "SIRVE"
    assert N.veredicto(0.05, 0.001, .1, -.1, .1, .1, 1000) == "no"           # ETH al revés
    assert N.veredicto(0.05, 0.001, .1, .1, .1, .1, 100) == "sin potencia"
    assert N.veredicto(0.02, 0.0001, .1, .1, .1, .1, 1000) == "no"           # chico
    assert N.veredicto(-0.05, 0.9999, -.1, -.1, -.1, -.1, 1000) == "EVITA"
