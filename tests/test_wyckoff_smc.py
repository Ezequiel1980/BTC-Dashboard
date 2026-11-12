"""
Fase 10: los detectores tienen que encontrar lo que hay, no inventar, y NO mirar
adelante. Series sintéticas con la respuesta conocida.
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import wyckoff_smc as W  # noqa: E402


def serie_rango(n=120, centro=100.0, amp=1.0, periodo=8):
    """Oscilación cuidada: toques repetidos a techo y piso, mechas chicas."""
    t = np.arange(n)
    c = centro + amp * 0.8 * np.sin(2 * np.pi * t / periodo)
    h = c + 0.2 * amp
    l = c - 0.2 * amp
    return h.copy(), l.copy(), c.copy()


# --- ATR -------------------------------------------------------------------

def test_atr_constante():
    h = np.full(30, 101.0)
    l = np.full(30, 99.0)
    c = np.full(30, 100.0)
    a = W.atr(h, l, c)
    assert np.isnan(a[12]) and abs(a[13] - 2.0) < 1e-9 and abs(a[-1] - 2.0) < 1e-9


# --- Estructura ------------------------------------------------------------

def zigzag(niveles, paso=8):
    """Cierres que van de nivel en nivel en `paso` velas, con mechas mínimas."""
    c = []
    for a, b in zip(niveles[:-1], niveles[1:]):
        c.extend(np.linspace(a, b, paso, endpoint=False))
    c.append(niveles[-1])
    c = np.array(c)
    return c + 0.05, c - 0.05, c


def test_bos_en_tendencia_alcista_y_choch_al_romper_el_minimo():
    # sube escalonado (HH/HL) y después rompe el último mínimo
    h, l, c = zigzag([100, 110, 105, 115, 108, 120, 112, 130, 118, 95, 98])
    tipos = [e["tipo"] for e in W.eventos_estructura(h, l, c)]
    assert "BOS_UP" in tipos
    assert "CHOCH_DOWN" in tipos
    assert tipos.index("BOS_UP") < tipos.index("CHOCH_DOWN")


def test_la_primera_ruptura_fija_tendencia_y_no_cuenta():
    h, l, c = zigzag([100, 110, 105, 115])
    ev = W.eventos_estructura(h, l, c)
    assert all(e["tipo"] != "CHOCH_UP" for e in ev)      # no hay tendencia previa que dar vuelta


def test_un_pivote_roto_no_vuelve_a_disparar():
    h, l, c = zigzag([100, 110, 105, 120, 125, 130])
    ev = [e for e in W.eventos_estructura(h, l, c) if e["tipo"] == "BOS_UP"]
    assert len({e["i"] for e in ev}) == len(ev)


def test_estructura_no_mira_adelante():
    h, l, c = zigzag([100, 110, 105, 115, 108, 120, 112, 130, 118, 95, 98, 90])
    completo = W.eventos_estructura(h, l, c)
    for corte in range(30, len(c), 7):
        parcial = W.eventos_estructura(h[:corte], l[:corte], c[:corte])
        assert parcial == [e for e in completo if e["i"] < corte]


# --- Rango y Wyckoff -------------------------------------------------------

def test_rango_detectado_en_oscilacion_cuidada():
    h, l, c = serie_rango()
    a = W.atr(h, l, c)
    r = W.rango_previo(h, l, a, 90)
    assert r is not None and r["techo"] > r["piso"]


def test_tendencia_no_es_rango():
    t = np.arange(120, dtype=float)
    c = 100 + t
    assert W.rango_previo(c + 0.3, c - 0.3, W.atr(c + 0.3, c - 0.3, c), 100) is None


def test_spring_perfora_el_piso_y_cierra_adentro():
    h, l, c = serie_rango(100)
    piso = l[-40:].min()
    h = np.append(h, 100.0)
    l = np.append(l, piso - 1.0)        # mecha 1 por debajo del piso
    c = np.append(c, 99.5)              # cierra adentro del rango
    ev = W.eventos_wyckoff(h, l, c)
    assert ev and ev[-1]["tipo"] == "SPRING" and ev[-1]["i"] == len(c) - 1


def test_ruptura_con_cierre_afuera_no_es_spring():
    h, l, c = serie_rango(100)
    piso = l[-40:].min()
    h = np.append(h, 99.5)
    l = np.append(l, piso - 2.0)
    c = np.append(c, piso - 1.5)        # cierra AFUERA: es una ruptura
    assert not [e for e in W.eventos_wyckoff(h, l, c) if e["i"] == len(c) - 1]


def test_upthrust_es_simetrico():
    h, l, c = serie_rango(100)
    techo = h[-40:].max()
    h = np.append(h, techo + 1.0)
    l = np.append(l, 100.0)
    c = np.append(c, 100.5)
    ev = W.eventos_wyckoff(h, l, c)
    assert ev and ev[-1]["tipo"] == "UPTHRUST"


def test_perforacion_trivial_no_cuenta():
    h, l, c = serie_rango(100)
    piso = l[-40:].min()
    h = np.append(h, 100.0)
    l = np.append(l, piso - 0.001)      # menos de 0,1 ATR
    c = np.append(c, 99.5)
    assert not [e for e in W.eventos_wyckoff(h, l, c) if e["i"] == len(c) - 1]


def test_wyckoff_no_mira_adelante():
    h, l, c = serie_rango(100)
    piso = l[-40:].min()
    h = np.append(h, [100.0, 101.0, 102.0])
    l = np.append(l, [piso - 1.0, 100.0, 101.0])
    c = np.append(c, [99.5, 100.5, 101.5])
    completo = W.eventos_wyckoff(h, l, c)
    for corte in range(60, len(c)):
        parcial = W.eventos_wyckoff(h[:corte], l[:corte], c[:corte])
        assert [(e["i"], e["tipo"]) for e in parcial] == [(e["i"], e["tipo"]) for e in completo if e["i"] < corte]


def test_el_rango_no_incluye_la_vela_del_evento():
    # Si la vela t entrara en su propio rango, la mecha agrandaría el piso y nunca "perforaría".
    h, l, c = serie_rango(100)
    a = W.atr(h, l, c)
    r_antes = W.rango_previo(h, l, a, 99)
    l2 = l.copy()
    l2[99] -= 5.0
    r_despues = W.rango_previo(h, l2, a, 99)
    assert r_antes == r_despues


# --- Utilidades ------------------------------------------------------------

def test_espaciar_descarta_los_cercanos():
    ev = [{"i": 10}, {"i": 20}, {"i": 40}, {"i": 70}]
    assert [e["i"] for e in W.espaciar(ev, 24)] == [10, 40, 70]


def test_retorno_futuro():
    c = [100.0, 110.0, 121.0]
    assert abs(W.retorno_futuro(c, 0, 2) - np.log(1.21)) < 1e-12
    assert W.retorno_futuro(c, 1, 2) is None
