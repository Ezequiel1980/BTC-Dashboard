"""
Fase 21: el perfil de volumen y los tres eventos tienen que encontrar lo que hay, no inventar, y NO mirar adelante. Sólo datos sintéticos.
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import perfil_volumen as P  # noqa: E402

T0 = 1_700_006_400            # medianoche UTC (múltiplo de 86400)


def test_t0_es_medianoche():
    assert T0 % P.DIA == 0


def test_el_vpoc_esta_donde_esta_el_volumen_y_el_area_tiene_el_70():
    # 100 velas angostas: casi todo el volumen en 100,0; un poco repartido entre 98 y 102
    h = np.array([100.02] * 80 + list(np.linspace(98.2, 102, 20)))
    l = h - 0.02
    l[80:] = h[80:] - 0.2
    v = np.array([10.0] * 80 + [1.0] * 20)
    p = P.perfil(h, l, v, 100.0)
    assert abs(p["vpoc"] - 100.0) < 0.1
    assert p["val"] <= 100.0 <= p["vah"] and p["vah"] - p["val"] < 1.0


def test_area_de_valor_simetrica_en_perfil_uniforme():
    h = np.full(50, 101.0)
    l = np.full(50, 99.0)
    v = np.ones(50)
    p = P.perfil(h, l, v, 100.0)
    assert abs((p["vah"] - p["val"]) - 1.4) < 0.1           # 70 % de un rango de 2 = 1,4
    assert 99.0 - 1e-9 <= p["val"] and p["vah"] <= 101.0 + 0.06


PERF = {"val": 99.0, "vah": 101.0, "vpoc": 100.0}


def dia(cierres, apertura):
    c = np.array(cierres, float)
    o = np.concatenate([[apertura], c[:-1]])
    return o, np.maximum(o, c) + 0.05, np.minimum(o, c) - 0.05, c


def test_r80_alcista_y_bajista():
    assert P.eventos_del_dia(*dia([98.5, 99.5, 100.2, 100.5], 98.0), PERF) == [("R80", "R80_UP", 2)]
    assert P.eventos_del_dia(*dia([101.5, 100.8, 100.1], 102.0), PERF) == [("R80", "R80_DN", 2)]
    assert P.eventos_del_dia(*dia([98.5, 99.5, 98.7, 99.6], 98.0), PERF) == []      # nunca dos cierres seguidos adentro


def test_rechazo_y_acepta():
    o, h, l, c = dia([100.0, 100.2, 100.1, 100.0], 100.0)
    l[1] = 98.8                                                                     # perfora VAL y cierra adentro
    assert P.eventos_del_dia(o, h, l, c, PERF) == [("RECHAZO", "REJ_VAL", 1)]
    ev = P.eventos_del_dia(*dia([100.5, 101.3, 101.6, 101.8], 100.0), PERF)
    assert ("ACEPTA", "ACC_UP", 2) in ev
    ev = P.eventos_del_dia(*dia([99.5, 98.8, 98.6], 100.0), PERF)
    assert ("ACEPTA", "ACC_DN", 2) in ev


def sinteticas(dias=25, semilla=3):
    rng = np.random.default_rng(semilla)
    n = dias * P.VELAS_5M_DIA
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.002, n)))
    o = np.concatenate([[100.0], c[:-1]])
    h = np.maximum(o, c) * (1 + rng.uniform(0, 0.001, n))
    l = np.minimum(o, c) * (1 - rng.uniform(0, 0.001, n))
    v = rng.lognormal(3, 1, n)
    t = T0 + np.arange(n) * 300.0
    return np.column_stack([t, o, h, l, c, v])


def _clave(evs):
    return [(e["fam"], e["tipo"], e["i"], e["ts"], round(e["val"], 9), round(e["vah"], 9)) for e in evs]


def test_hay_eventos_de_las_tres_familias():
    evs, _ = P.detectar(sinteticas(60))
    assert {e["fam"] for e in evs} == {"R80", "RECHAZO", "ACEPTA"}


def test_cortar_o_alterar_el_futuro_no_cambia_los_eventos_pasados():
    a = sinteticas(30)
    evs, _ = P.detectar(a)
    rng = np.random.default_rng(9)
    for corte_h in rng.integers(30, 30 * 24 - 5, size=12):
        T = T0 + int(corte_h) * P.HORA                       # cortamos a la hora en punto: todo lo que abre desde T no existe
        antes = [e for e in evs if e["ts"] <= T]
        cortado, _ = P.detectar(a[a[:, 0] < T])
        assert _clave(cortado) == _clave(antes)
        b = a.copy()
        fut = b[:, 0] >= T
        b[fut, 1:5] *= 1.3
        b[fut, 5] *= 7
        alterado, _ = P.detectar(b)
        assert _clave([e for e in alterado if e["ts"] <= T]) == _clave(antes)


def test_control_negativo_alterar_el_dia_anterior_si_cambia_el_perfil():
    a = sinteticas(30)
    evs, _ = P.detectar(a)
    e = evs[len(evs) // 2]
    b = a.copy()
    previo = (b[:, 0] // P.DIA) == e["dia"] - 1
    b[previo, 5] = np.where(np.arange(previo.sum()) < 100, 1e6, 1.0)     # todo el volumen en las primeras 100 velas
    otros, _ = P.detectar(b)
    mismo_dia = [x for x in otros if x["dia"] == e["dia"]]
    assert not mismo_dia or (mismo_dia[0]["val"], mismo_dia[0]["vah"]) != (e["val"], e["vah"])


def test_el_evento_se_fecha_al_cierre_de_su_vela_y_usa_ese_cierre():
    a = sinteticas(20)
    evs, v1 = P.detectar(a)
    for e in evs[:20]:
        assert e["ts"] == v1["t"][e["i"]] + P.HORA
        j = np.searchsorted(a[:, 0], e["ts"]) - 1                         # última vela de 5m de esa hora
        assert v1["c"][e["i"]] == a[j, 4]


def test_toca_en_el_dia_no_pasa_a_mañana():
    a = sinteticas(3)
    fin_dia1 = T0 + P.DIA
    max_dia2 = a[(a[:, 0] >= fin_dia1) & (a[:, 0] < fin_dia1 + P.DIA), 2].max()
    max_dia1_tarde = a[(a[:, 0] >= fin_dia1 - P.HORA) & (a[:, 0] < fin_dia1), 2].max()
    nivel = (max_dia1_tarde + max_dia2) / 2 if max_dia2 > max_dia1_tarde else max_dia1_tarde + 1
    assert not P.toca_en_el_dia(a, fin_dia1 - P.HORA, nivel, True)
    assert P.toca_en_el_dia(a, fin_dia1 - P.HORA, max_dia1_tarde, True)
