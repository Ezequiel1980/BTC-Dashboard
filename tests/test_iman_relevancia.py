"""El estudio del imán con relevancia (investigacion/iman_relevancia.py): los predictores, el nulo y la regla de decisión."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "investigacion"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import iman_relevancia as I  # noqa: E402

H = 3_600_000


def pools(lista):
    """lista de (precio, lado, notional, nace, muere)."""
    return {
        "pr": np.array([x[0] for x in lista], float), "short": np.array([x[1] == "short" for x in lista]),
        "nt": np.array([x[2] for x in lista], float), "nace": np.array([x[3] for x in lista], float),
        "muere": np.array([x[4] for x in lista], float),
    }


P = 1000.0
T = 10 * H
INF = np.inf


def test_solo_cuentan_los_pools_vivos_en_t():
    p = pools([
        (1010, "short", 100, 0, INF),        # vivo
        (1010, "short", 999, T + 1, INF),    # nace DESPUÉS de t: no existe todavía
        (1010, "short", 999, 0, T),          # murió en t: ya no está
        (990, "long", 100, 0, INF),
    ])
    r = I.predictores_en(p, T, P)
    assert abs(r["NAIVE"]) < 1e-9            # 100 contra 100


def test_un_long_por_encima_del_precio_o_un_short_por_debajo_esta_barrido():
    p = pools([(1010, "long", 500, 0, INF), (990, "short", 500, 0, INF), (1010, "short", 10, 0, INF)])
    r = I.predictores_en(p, T, P)
    assert r["NAIVE"] == 1.0                 # sólo cuenta el short de 1010


def test_la_zona_chica_pegada_al_precio_no_es_relevante_pero_el_control_si_la_ve():
    p = pools([
        (1003, "short", 1, 0, INF),                       # chiquita, a 0,3%
        (1014, "short", 20, 0, INF), (1015, "short", 10, 0, INF),   # la zona que importa, a 1,4%
        (985, "long", 6, 0, INF),                          # un long a 1,5%: 6/30 = 20% < 35%
    ])
    r = I.predictores_en(p, T, P)
    assert r["Dnear"] == 1.0                  # el más cercano a secas es la chica (short, arriba)
    assert r["Bnear"] == 1.0                  # el relevante más cercano es la grande (short, arriba)
    # con el long relevante (>=35%) cerca, B5 cambia de lado y Bnear gana el long si está más cerca
    p2 = pools([(1003, "short", 1, 0, INF), (1014, "short", 20, 0, INF), (995, "long", 20, 0, INF)])
    r2 = I.predictores_en(p2, T, P)
    assert r2["Dnear"] == 1.0                 # a 0,3% el short chico
    assert r2["Bnear"] == -1.0                # el long de 20 a 0,5% es relevante y más cercano que el de 1,4%


def test_la_relevancia_filtra_lo_chico_del_imbalance():
    # muchos shorts chicos cerca + un long grande un poco más lejos: A5 los suma, B5 sólo ve lo grande
    chicos = [(1000 + 1 * i, "short", 0.3, 0, INF) for i in range(1, 4)] + [(1030, "short", 0.2, 0, INF)]
    grande = [(985, "long", 30, 0, INF), (986, "long", 30, 0, INF)]
    r = I.predictores_en(pools(chicos + grande), T, P)
    assert r["B5"] < -0.5
    assert I.predictores_en(pools(chicos + grande), T, P)["Bnear"] == -1.0


def test_sin_pools_da_nan_sin_romper():
    r = I.predictores_en(pools([(1500, "short", 5, 0, INF)]), T, P)   # fuera de ±20%... y de ±60%? 50% está dentro de A60
    assert np.isnan(r["B5"]) and np.isnan(r["Bnear"]) and np.isnan(r["NAIVE"])
    assert np.isfinite(r["A60"])


def test_rho_medio_detecta_una_senal_plantada_y_no_ve_nada_en_ruido():
    rng = np.random.default_rng(1)
    K, n = 400, 6
    fwd = rng.normal(size=(n, K))
    senal = fwd + rng.normal(scale=0.7, size=(n, K))            # predictor informativo
    ruido = rng.normal(size=(n, K))
    assert I.rho_medio(senal, fwd) > 0.5
    assert abs(I.rho_medio(ruido, fwd)) < 0.15


def test_el_nulo_por_desplazamiento_da_p_chico_a_la_senal_y_no_a_el_ruido():
    rng = np.random.default_rng(2)
    K, n = 500, 6
    base = np.cumsum(rng.normal(size=(n, K)), axis=1)           # series autocorrelacionadas (como un precio)
    fwd = np.diff(base, axis=1, prepend=base[:, :1])
    senal = np.roll(fwd, 0, axis=1) + rng.normal(scale=1.0, size=(n, K))
    ruido = np.cumsum(rng.normal(size=(n, K)), axis=1)          # otra serie autocorrelacionada, independiente
    ps = I.p_nulo(I.rho_medio(senal, fwd), I.nulo_desplazamiento(senal, fwd))
    pr = I.p_nulo(I.rho_medio(ruido, fwd), I.nulo_desplazamiento(ruido, fwd))
    assert ps < 0.02
    assert pr > 0.05


def test_holm_nunca_baja_un_p_y_respeta_el_orden():
    aj = I.holm([0.01, 0.04, 0.03, 0.2])
    assert all(a >= p for a, p in zip(aj, [0.01, 0.04, 0.03, 0.2]))
    assert aj[0] == 0.04 and max(aj) <= 1.0
