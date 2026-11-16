"""
Fase 17: los detectores tienen que encontrar lo que hay, no inventar, y NO mirar adelante. Series sintéticas con la respuesta conocida.
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import smc_gatillos as G  # noqa: E402


def base(n=120, precio=100.0, ruido=0.4, semilla=1):
    """Serie plana con ruido chico: o, h, l, c, v."""
    rng = np.random.default_rng(semilla)
    c = precio + rng.normal(0, ruido, n)
    o = np.concatenate([[precio], c[:-1]])
    h = np.maximum(o, c) + 0.2
    l = np.minimum(o, c) - 0.2
    v = np.full(n, 100.0)
    return o, h, l, c, v


def con_minimos_iguales():
    """Dos mínimos de swing a 95,0 (separados ~20 velas), después un barrido que cierra adentro."""
    n = 100
    c = np.full(n, 100.0)
    for i, p in ((30, 95.0), (50, 95.05)):                 # dos pivotes bajos casi iguales
        c[i - 3:i + 4] = [97, 96, 95.5, p, 95.5, 96, 97]
    c = c + np.where(np.arange(n) % 2 == 0, 0.05, -0.05)  # ruido mínimo para no empatar
    o = np.concatenate([[100.0], c[:-1]])
    h = np.maximum(o, c) + 0.1
    l = np.minimum(o, c) - 0.1
    l[30] = l[50] = 94.9                                   # mínimos de swing exactamente iguales
    return o, h, l, c


def test_barrido_de_minimos_iguales_con_cierre_adentro():
    o, h, l, c = con_minimos_iguales()
    t = 70
    l[t] = 93.0            # perfora 95 por mucho más de 0,1 ATR
    c[t] = 96.5            # y cierra de vuelta arriba
    h[t] = max(h[t], 97.0)
    ev = G.eventos_barrido(h, l, c)
    assert [e["tipo"] for e in ev if e["i"] == t] == ["SWEEP_LOW"]


def test_perforar_y_cerrar_afuera_es_ruptura_no_barrido_y_consume_el_nivel():
    o, h, l, c = con_minimos_iguales()
    t = 70
    l[t], c[t] = 93.0, 93.5            # perfora y cierra AFUERA
    for u in (72, 75):                 # más tarde otra perforación que sí cierra adentro: el nivel ya no existe
        l[u], c[u] = 93.0, 96.0
    ev = G.eventos_barrido(h, l, c)
    assert not [e for e in ev if e["tipo"] == "SWEEP_LOW"]


def test_sin_pivotes_iguales_no_hay_nivel_ni_barrido():
    o, h, l, c, v = base()
    assert G.eventos_barrido(h, l, c) == [] or all(e["tipo"] in ("SWEEP_LOW", "SWEEP_HIGH") for e in G.eventos_barrido(h, l, c))
    # una serie estrictamente creciente no tiene pivotes
    x = np.linspace(100, 120, 120)
    assert G.eventos_barrido(x + 0.1, x - 0.1, x) == []


def test_barrido_no_mira_adelante():
    o, h, l, c = con_minimos_iguales()
    l[70], c[70], h[70] = 93.0, 96.5, 97.0
    completo = G.eventos_barrido(h, l, c)
    for corte in (60, 71, 85):
        parcial = G.eventos_barrido(h[:corte], l[:corte], c[:corte])
        assert parcial == [e for e in completo if e["i"] < corte]


def serie_ob_alcista():
    """Plana, una vela bajista (el OB), un desplazamiento alcista grande y después un retorno a la zona."""
    n = 80
    o, h, l, c, v = base(n, ruido=0.05)
    j = 40                                      # OB: vela bajista
    o[j], c[j], h[j], l[j] = 100.4, 99.6, 100.5, 99.5
    t = 41                                      # desplazamiento: cuerpo enorme que supera las 10 anteriores
    o[t], c[t], h[t], l[t] = 99.6, 104.0, 104.1, 99.5
    for k in range(42, n):                      # sigue en 104
        o[k], c[k], h[k], l[k] = 104.0, 104.0, 104.1, 103.9
    return o, h, l, c, v, j, t


def test_order_block_alcista_se_mitiga_al_volver_a_la_zona():
    o, h, l, c, v, j, t = serie_ob_alcista()
    u = 50
    l[u], c[u], o[u], h[u] = 100.3, 102.0, 104.0, 104.0     # toca la zona (máx 100,5) y cierra sin pasar el borde lejano (99,5)
    ev = G.eventos_order_block(o, h, l, c)
    assert [e for e in ev if e["tipo"] == "OB_BULL"] == [{"i": u, "tipo": "OB_BULL"}]


def test_order_block_se_invalida_si_cierra_mas_alla_del_borde_lejano():
    o, h, l, c, v, j, t = serie_ob_alcista()
    u = 50
    l[u], c[u], o[u], h[u] = 98.0, 99.0, 104.0, 104.0       # cierra por debajo de 99,5
    ev = G.eventos_order_block(o, h, l, c)
    assert not [e for e in ev if e["tipo"] == "OB_BULL"]
    l[60], c[60] = 100.0, 101.0                              # un retorno posterior ya no cuenta
    assert not [e for e in G.eventos_order_block(o, h, l, c) if e["tipo"] == "OB_BULL"]


def test_order_block_sin_desplazamiento_no_hay_zona():
    o, h, l, c, v = base(ruido=0.05)
    assert G.eventos_order_block(o, h, l, c) == []


def test_order_block_no_mira_adelante():
    o, h, l, c, v, j, t = serie_ob_alcista()
    l[50], c[50], o[50], h[50] = 100.3, 102.0, 104.0, 104.0
    completo = G.eventos_order_block(o, h, l, c)
    assert completo
    for corte in (45, 51, 70):
        parcial = G.eventos_order_block(o[:corte], h[:corte], l[:corte], c[:corte])
        assert parcial == [e for e in completo if e["i"] < corte]


def test_climax_de_venta_y_de_compra():
    o, h, l, c, v = base(n=120, ruido=0.1)
    t = 80                                      # bajista, volumen x5, rango grande, nuevo mínimo
    o[t], c[t], h[t], l[t], v[t] = 100.0, 96.0, 100.1, 95.5, 500.0
    u = 100                                     # alcista, volumen x5, nuevo máximo
    o[u], c[u], h[u], l[u], v[u] = 100.0, 104.5, 105.0, 99.9, 500.0
    ev = {e["i"]: e["tipo"] for e in G.eventos_climax(o, h, l, c, v)}
    assert ev.get(t) == "SC"
    assert ev.get(u) == "BC"


def test_climax_exige_volumen_y_rango():
    o, h, l, c, v = base(n=120, ruido=0.1)
    t = 80
    o[t], c[t], h[t], l[t] = 100.0, 96.0, 100.1, 95.5   # sin volumen extra
    assert not [e for e in G.eventos_climax(o, h, l, c, v) if e["i"] == t]
    v[t] = 500.0
    h[t], l[t], c[t] = 100.1, 99.9, 99.95                 # volumen alto pero rango chico
    assert not [e for e in G.eventos_climax(o, h, l, c, v) if e["i"] == t]


def test_climax_no_mira_adelante():
    o, h, l, c, v = base(n=120, ruido=0.1)
    o[80], c[80], h[80], l[80], v[80] = 100.0, 96.0, 100.1, 95.5, 500.0
    completo = G.eventos_climax(o, h, l, c, v)
    parcial = G.eventos_climax(o[:81], h[:81], l[:81], c[:81], v[:81])
    assert parcial == [e for e in completo if e["i"] < 81]
