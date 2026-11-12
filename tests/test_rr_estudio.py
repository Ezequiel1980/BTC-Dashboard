"""
Fase 13: el simulador tiene que reproducir lo que dice la teoría (acierto de paseo
aleatorio = 1/(1+k)) antes de que sus números sobre R:R decidan algo.
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import gestion_salidas_test as G  # noqa: E402
import rr_estudio as R  # noqa: E402


def v(t, hi, lo):
    return [t, (hi + lo) / 2, hi, lo, (hi + lo) / 2]


SHORT = {"symbol": "BTCUSDT", "side": "short", "ts": 0, "entry": 100.0, "stop": 100.5, "target": 98.0}
LONG = {"symbol": "BTCUSDT", "side": "long", "ts": 0, "entry": 100.0, "stop": 99.5, "target": 102.0}


def camino_short(*extra):
    base = [v(300, 99.55, 99.45), v(600, 99.55, 99.45), v(900, 100.0, 99.6)]
    return base + [v(1200 + 300 * i, h, l) for i, (h, l) in enumerate(extra)]


# --- Objetivo fijo ------------------------------------------------------------

def test_objetivo_fijo_en_k_veces_el_riesgo_short_y_long():
    s = R.con_objetivo_fijo(SHORT, 2.0)
    assert abs(s["target"] - (100.0 - 2.0 * 0.5)) < 1e-9
    assert abs(R.con_objetivo_fijo(LONG, 1.5)["target"] - (100.0 + 1.5 * 0.5)) < 1e-9


def test_el_objetivo_fijo_usa_el_riesgo_tras_el_piso():
    angosta = dict(SHORT, stop=100.2)                       # 0,2% < piso de 0,375%
    assert abs(R.con_objetivo_fijo(angosta, 2.0)["target"] - (100.0 - 2 * 0.375)) < 1e-9


def test_objetivo_a_1r_acierta_donde_el_de_3r_no():
    # Baja 0,6 y vuelve a subir hasta el stop: el objetivo de 1R (99,5) se toca; el de 3R (98,5) no.
    cam = camino_short((99.9, 99.4), (100.6, 99.8))
    b1 = R.simular_config(("B", 1.0), SHORT, cam)
    b3 = R.simular_config(("B", 3.0), SHORT, cam)
    assert b1["motivo"] == "objetivo" and b1["r"] > 0
    assert b3["motivo"] == "stop" and b3["r"] < 0


def test_la_puerta_de_rr_deja_pasar_o_no_la_senal():
    # Objetivo del pool a 1,2% con stop de 0,5%: R:R = 2,4
    s = dict(SHORT, target=98.8)
    cam = camino_short((99.9, 98.7))
    assert R.simular_config(("A", 2.0), s, cam)["llenado"]
    assert not R.simular_config(("A", 3.0), s, cam)["llenado"]


def test_la_referencia_es_la_de_la_fase_8():
    s = dict(SHORT, target=98.5)                            # R:R 3 exacto
    cam = camino_short((99.9, 98.4))
    assert R.simular_config(("A", 3.0), s, cam) == G.simular(s, cam, "B0")


# --- Estadísticas ---------------------------------------------------------------

def test_racha_y_drawdown():
    assert R.racha_perdedora([1, -1, -1, 2, -1, -1, -1, 1]) == 3
    assert R.racha_perdedora([1, 2, 3]) == 0
    assert abs(R.drawdown_en_r([1, -1, -1, 2, -3]) - 3.0) < 1e-12     # pico 1 -> mínimo -2... 3 R abajo
    assert R.drawdown_en_r([]) == 0.0


def test_azar_en_b_es_uno_sobre_uno_mas_k():
    assert abs(R.azar_de(("B", 3.0), [{"rr": 3.0}]) - 0.25) < 1e-12
    assert abs(R.azar_de(("B", 1.0), [{"rr": 1.0}]) - 0.5) < 1e-12
    assert abs(R.azar_de(("A", 3.0), [{"rr": 3.0}, {"rr": 1.0}]) - (0.25 + 0.5) / 2) < 1e-12


def test_comparar_detecta_una_mejora_plantada_y_no_inventa():
    dias = [f"2026-11-{1 + i // 3:02d}" for i in range(60)]
    ref = [0.0] * 60
    mejor = R.comparar([0.3] * 60, ref, dias)
    assert mejor["dif"] > 0.29 and mejor["p"] < 0.01 and mejor["mitad_1"] > 0 and mejor["mitad_2"] > 0
    rng = np.random.default_rng(1)
    ruido = R.comparar(list(rng.choice([-0.3, 0.3], 60)), ref, dias)
    assert ruido["p"] > 0.05


def test_cumple_exige_las_cuatro():
    comp = {"dif": 0.2, "p": 0.001, "mitad_1": 0.1, "mitad_2": 0.3}
    assert all(R.cumple(comp, 0.05).values())
    assert not R.cumple(comp, -0.01)["3_r_medio>0"]
    assert not R.cumple(dict(comp, p=0.01), 0.05)["2_p<0.005"]
    assert not R.cumple(dict(comp, dif=0.05), 0.05)["1_dif>=+0.10R"]
    assert not R.cumple(dict(comp, mitad_2=-0.1), 0.05)["4_ambas_mitades"]


def test_la_grilla_son_las_12_del_preregistro():
    cfgs = R.configuraciones()
    assert len(cfgs) == 12 and len({R.nombre(c) for c in cfgs}) == 12
    assert R.REFERENCIA in cfgs


# --- Validación del simulador: paseo aleatorio ----------------------------------------

def paseo(n, semilla):
    """Velas de 5 minutos de un paseo aleatorio sin deriva."""
    rng = np.random.default_rng(semilla)
    p = 100.0
    velas = []
    for i in range(n):
        o = p
        pasos = p * (1 + 0.0008 * rng.standard_normal(6)).cumprod() / p
        ruta = o * pasos
        velas.append([300.0 * i, o, float(max(o, ruta.max())), float(min(o, ruta.min())), float(ruta[-1])])
        p = ruta[-1]
    return velas


def test_el_simulador_reproduce_el_acierto_de_un_paseo_aleatorio():
    """
    Sin ventaja, la probabilidad de tocar +k R antes de -1 R es 1/(1+k). Si el
    simulador no lo reproduce, ningún número sobre R:R sirve.
    """
    velas = paseo(20000, semilla=7)
    esperado = {1.0: 0.5, 2.0: 1 / 3, 3.0: 0.25}
    rng = np.random.default_rng(3)
    for k, p in esperado.items():
        ganadas = perdidas = 0
        for _ in range(900):
            i = int(rng.integers(50, 17000))
            px = velas[i][4]
            senal = {"symbol": "X", "side": "long", "ts": velas[i][0], "entry": px, "stop": px * 0.99,
                     "target": px * 1.01}
            # limit en el precio actual: se llena en la vela siguiente casi siempre
            r = R.simular_config(("B", k), senal, velas)
            if not r["llenado"] or r["motivo"] not in ("objetivo", "stop"):
                continue
            ganadas += r["motivo"] == "objetivo"
            perdidas += r["motivo"] == "stop"
        medido = ganadas / (ganadas + perdidas)
        assert abs(medido - p) < 0.06, (k, medido, p)
