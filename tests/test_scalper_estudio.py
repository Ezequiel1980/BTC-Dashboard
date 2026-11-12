"""
Fase 13b: el simulador por temporalidad tiene que reproducir el paseo aleatorio, no
mirar adelante y contar bien el costo en R.
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import scalper_estudio as S  # noqa: E402


def v1m_sintetico(n, semilla=1, sigma=0.0004, t0=1_700_000_040.0):
    """Velas de 1 min de un paseo aleatorio sin deriva (t0 múltiplo de 60)."""
    rng = np.random.default_rng(semilla)
    p = 100.0
    filas = []
    for i in range(n):
        ruta = p * np.cumprod(1.0 + sigma * rng.standard_normal(4))
        filas.append([t0 + 60 * i, p, max(p, ruta.max()), min(p, ruta.min()), ruta[-1]])
        p = ruta[-1]
    return np.array(filas)


# --- Agregación --------------------------------------------------------------

def test_agregar_arma_velas_completas_con_ohlc_correcto():
    t0 = 1_700_000_100.0 - (1_700_000_100.0 % 300)          # múltiplo de 5 min
    filas = [[t0 + 60 * i, 10 + i, 11 + i, 9 + i, 10.5 + i] for i in range(10)]
    a = S.agregar(np.array(filas), 5)
    assert len(a) == 2
    assert list(a[0]) == [t0, 10, 15, 9, 14.5] and list(a[1]) == [t0 + 300, 15, 20, 14, 19.5]


def test_agregar_descarta_los_grupos_incompletos():
    t0 = 1_700_000_100.0 - (1_700_000_100.0 % 300)
    filas = [[t0 + 60 * i, 1, 2, 0, 1] for i in range(8) if i != 3]      # falta un minuto del primer grupo
    assert len(S.agregar(np.array(filas), 5)) == 0
    filas = [[t0 + 60 * i, 1, 2, 0, 1] for i in range(8)]                # el segundo grupo está incompleto
    assert len(S.agregar(np.array(filas), 5)) == 1


# --- Resolución ----------------------------------------------------------------

def _camino(*pares):
    h = np.array([a for a, _ in pares], dtype=float)
    l = np.array([b for _, b in pares], dtype=float)
    return h, l, (h + l) / 2


def test_largo_gana_si_toca_el_objetivo_antes_que_el_stop():
    h, l, c = _camino((100.2, 99.9), (101.1, 100.0), (101.0, 98.0))
    r = S.resolver(100.0, 1, 1.0, h, l, c, (0.5, 1.0, 3.0))
    assert r[0.5]["resultado"] == "gana" and r[1.0]["resultado"] == "gana" and r[1.0]["r"] == 1.0
    assert r[3.0]["resultado"] == "pierde" and r[3.0]["r"] == -1.0


def test_vela_con_stop_y_objetivo_a_la_vez_cuenta_stop():
    h, l, c = _camino((101.5, 98.5))
    assert S.resolver(100.0, 1, 1.0, h, l, c, (1.0,))[1.0]["resultado"] == "pierde"


def test_corto_es_simetrico():
    h, l, c = _camino((100.2, 99.9), (100.1, 98.9))
    r = S.resolver(100.0, -1, 1.0, h, l, c, (1.0,))
    assert r[1.0]["resultado"] == "gana"
    h, l, c = _camino((101.2, 99.9))
    assert S.resolver(100.0, -1, 1.0, h, l, c, (1.0,))[1.0]["resultado"] == "pierde"


def test_sin_tocar_nada_sale_a_mercado_al_cierre():
    h, l, c = _camino((100.3, 99.8), (100.4, 99.7))
    r = S.resolver(100.0, 1, 1.0, h, l, c, (2.0,))[2.0]
    assert r["resultado"] == "horizonte" and abs(r["r"] - (c[-1] - 100.0)) < 1e-12


# --- Costo en R -----------------------------------------------------------------

def test_costo_en_r_es_el_costo_en_pb_sobre_el_stop():
    assert abs(S.costo_r("pierde", 0.0015, "bot") - 7.5e-4 / 0.0015) < 1e-12          # 0,5R con un stop de 0,15%
    assert abs(S.costo_r("gana", 0.0015, "bot") - 7.5e-4 / 0.0015) < 1e-12
    assert abs(S.costo_r("gana", 0.0015, "limite") - 4e-4 / 0.0015) < 1e-12           # el límite abarata sólo al que gana
    assert abs(S.costo_r("pierde", 0.0015, "limite") - 7.5e-4 / 0.0015) < 1e-12


def test_a_menor_stop_mayor_costo_en_r():
    assert S.costo_r("pierde", 0.0003, "bot") > S.costo_r("pierde", 0.003, "bot") * 9


# --- Muestreo sin mirar adelante ---------------------------------------------------

def test_el_atr_de_cada_entrada_usa_solo_velas_cerradas():
    v = v1m_sintetico(6000)
    base = S.muestrear(v, 15, 200, semilla=3)
    # Dos series idénticas hasta 2000 minutos antes del final: lo que ocurra en el futuro lejano
    # no cambia las muestras cuya ventana no llega hasta allí (misma semilla, mismos instantes).
    v2 = v.copy()
    v2[-1500:, 1:] = v2[-1500:, 1:] * 3.0
    alt = S.muestrear(v2, 15, 200, semilla=3)
    # el rango de entradas depende del largo (igual en ambas), así que son los mismos instantes
    assert len(base) == len(alt)
    iguales = sum(1 for a, b in zip(base, alt) if abs(a["stop_pct"] - b["stop_pct"]) < 1e-12)
    assert iguales >= 0.7 * len(base)                      # las que no tocan el tramo alterado


def test_mitad_largos_mitad_cortos():
    m = S.muestrear(v1m_sintetico(6000), 5, 400, semilla=2)
    largos = sum(1 for x in m if x["lado"] == 1)
    assert abs(largos - len(m) / 2) <= 0.05 * len(m)


def test_espejo_invierte_los_resultados():
    """Reflejar los precios intercambia largos con cortos: el acierto agregado no cambia."""
    v = v1m_sintetico(8000, semilla=4)
    espejo = v.copy()
    espejo[:, 1] = 200.0 - v[:, 1]
    espejo[:, 2] = 200.0 - v[:, 3]
    espejo[:, 3] = 200.0 - v[:, 2]
    espejo[:, 4] = 200.0 - v[:, 4]
    a = S.resumir(S.muestrear(v, 15, 800, 5))["ks"][1.0]["acierto_resueltas"]
    b = S.resumir(S.muestrear(espejo, 15, 800, 5))["ks"][1.0]["acierto_resueltas"]
    assert abs(a - b) < 0.05


# --- Validación: el paseo aleatorio da 1/(1+k) ----------------------------------------

def test_el_acierto_al_azar_se_acerca_a_uno_sobre_uno_mas_k():
    v = v1m_sintetico(60000, semilla=9, sigma=0.0004)
    r = S.resumir(S.muestrear(v, 15, 2500, 11))
    for k in (0.5, 1.0, 2.0, 3.0):
        medido = r["ks"][k]["acierto_resueltas"]
        assert abs(medido - 1 / (1 + k)) < 0.045, (k, medido)


def test_el_resultado_neto_es_el_costo_cuando_no_hay_edge():
    v = v1m_sintetico(60000, semilla=13, sigma=0.0004)
    r = S.resumir(S.muestrear(v, 15, 2500, 17))
    x = r["ks"][1.0]
    assert abs(x["r_bruto"]) < 0.12                         # sin edge, el bruto es ~0
    assert x["r_neto_bot"] < x["r_bruto"] and x["r_neto_limite"] > x["r_neto_bot"]
