"""
Fase 19: el motor Turtle 4h tiene que cumplir las reglas congeladas y no mirar adelante.
"""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import turtle4h as T  # noqa: E402

H4 = T.VELA_S


def serie(cierres, ancho=1.0, t0=1_600_000_000 // H4 * H4):
    """Velas con apertura = cierre anterior y mechas de ±ancho/2."""
    c = np.array(cierres, dtype=float)
    o = np.concatenate([[c[0]], c[:-1]])
    h = np.maximum(o, c) + ancho / 2
    l = np.minimum(o, c) - ancho / 2
    t = t0 + np.arange(len(c)) * float(H4)
    return t, o, h, l, c


def plano(n=60, nivel=100.0, ancho=1.0):
    return serie([nivel] * n, ancho)


def correr(t, o, h, l, c, i0=0, fnd=None):
    return T.simular(t, o, h, l, c, i0, fnd or [], "BTCUSDT")


# --- indicadores ------------------------------------------------------------------

def test_atr_wilder_semilla_y_recurrencia():
    n = 30
    t, o, h, l, c = serie([100.0] * n, ancho=2.0)         # TR = 2 en todas las velas
    a = T.atr_wilder(h, l, c)
    assert np.isnan(a[19]) and np.isclose(a[20], 2.0) and np.isclose(a[29], 2.0)
    h2 = h.copy()
    h2[21] += 38.0                                         # TR de 40 en la vela 21: (19*2 + 40) / 20 = 3,9
    a2 = T.atr_wilder(h2, l, c)
    assert np.isclose(a2[21], 3.9) and np.isclose(a2[22], (19 * 3.9 + 2) / 20)


def test_max55_excluye_la_vela_actual():
    t, o, h, l, c = plano(200)
    h[60] = 500.0
    ind = T.indicadores(h, l, c)
    assert ind["max55"][60] < 500.0                        # la vela 60 no entra en su propio máximo
    assert ind["max55"][61] == 500.0 and ind["max55"][60 + 55] == 500.0 and ind["max55"][60 + 56] < 500.0
    assert np.isnan(ind["max55"][54]) and not np.isnan(ind["max55"][55])


# --- entrada: sólo con cierre sobre el máximo de las 55 ANTERIORES ---------------------------

def test_un_maximo_en_la_misma_vela_sin_cierre_no_dispara():
    t, o, h, l, c = plano(80)
    h[70] = 200.0                                          # mecha enorme, pero cierra en 100
    r = correr(t, o, h, l, c)
    assert r["trades"] == [] and r["estado"]["pos"] is None and r["estado"]["pend_entrada"] is None


def test_entra_en_la_apertura_siguiente_con_stop_fijo_a_2_atr():
    cierres = [100.0] * 60 + [103.0] + [104.0] * 5
    t, o, h, l, c = serie(cierres, ancho=2.0)
    r = correr(t, o, h, l, c)
    est = r["estado"]
    atr = T.atr_wilder(h, l, c)[60]
    assert est["pos"] is not None and est["pos"]["lado"] == 1
    assert est["pos"]["entrada"] == o[61] == 103.0                       # apertura de la vela siguiente a la señal
    assert np.isclose(est["pos"]["stop"], 103.0 - 2 * atr)               # cierre de la señal - 2 ATR20
    assert est["pos"]["t_senal"] == t[60] and est["pos"]["t_entrada"] == t[61]


def test_corto_es_el_espejo():
    cierres = [100.0] * 60 + [97.0] + [96.0] * 5
    t, o, h, l, c = serie(cierres, ancho=2.0)
    est = correr(t, o, h, l, c)["estado"]
    atr = T.atr_wilder(h, l, c)[60]
    assert est["pos"]["lado"] == -1 and est["pos"]["entrada"] == 97.0
    assert np.isclose(est["pos"]["stop"], 97.0 + 2 * atr)


def test_si_abre_mas_alla_del_stop_no_opera():
    cierres = [100.0] * 60 + [103.0]
    t, o, h, l, c = serie(cierres, ancho=2.0)
    stop = 103.0 - 2 * T.atr_wilder(h, l, c)[60]
    # la vela siguiente abre por debajo del stop de la señal
    t = np.append(t, t[-1] + H4); o = np.append(o, stop - 1.0); h = np.append(h, stop + 1.0)
    l = np.append(l, stop - 2.0); c = np.append(c, stop)
    r = correr(t, o, h, l, c)
    assert r["estado"]["pos"] is None and len(r["omitidas"]) == 1 and r["trades"] == []


# --- stop ---------------------------------------------------------------------------------

def _stop_base():
    t, o, h, l, c = serie([100.0] * 60 + [103.0, 104.0, 104.0], ancho=2.0)
    return 103.0 - 2 * T.atr_wilder(h, l, c)[60]


def _con_posicion_larga(extra):
    cierres = [100.0] * 60 + [103.0, 104.0, 104.0]
    t, o, h, l, c = serie(cierres, ancho=2.0)
    stop = 103.0 - 2 * T.atr_wilder(h, l, c)[60]
    n = len(c)
    for k, (ap, mx, mn, cl) in enumerate(extra):
        t = np.append(t, t[-1] + H4); o = np.append(o, ap); h = np.append(h, mx); l = np.append(l, mn); c = np.append(c, cl)
    return t, o, h, l, c, stop, n


def test_un_gap_que_atraviesa_el_stop_sale_en_la_apertura():
    t, o, h, l, c, stop, n = _con_posicion_larga([(95.0, 96.0, 90.0, 92.0)])    # abre 95 < stop (~99)
    r = correr(t, o, h, l, c)
    assert len(r["trades"]) == 1
    tr = r["trades"][0]
    assert tr["motivo"] == "stop" and tr["salida"] == 95.0 and tr["salida"] < stop
    assert r["estado"]["pos"] is None


def test_el_stop_intravela_sale_en_el_precio_del_stop():
    t, o, h, l, c, stop, n = _con_posicion_larga([(104.0, 105.0, _stop_base() - 3.0, 100.0)])
    tr = correr(t, o, h, l, c)["trades"][0]
    assert tr["motivo"] == "stop" and np.isclose(tr["salida"], stop)


def test_stop_y_salida_por_senal_en_la_misma_vela_gana_el_stop():
    # la vela baja del stop Y cierra bajo el Min20: la salida por señal sería en la apertura siguiente, pero el stop ya sacó la posición
    t, o, h, l, c, stop, n = _con_posicion_larga([(104.0, 105.0, _stop_base() - 3.0, 90.0)])
    r = correr(t, o, h, l, c)
    assert len(r["trades"]) == 1 and r["trades"][0]["motivo"] == "stop" and not r["estado"]["pend_salida"]


def test_el_stop_puede_saltar_en_la_misma_vela_de_la_entrada():
    cierres = [100.0] * 60 + [103.0]
    t, o, h, l, c = serie(cierres, ancho=2.0)
    stop = 103.0 - 2 * T.atr_wilder(h, l, c)[60]
    t = np.append(t, t[-1] + H4); o = np.append(o, 103.0); h = np.append(h, 103.5)
    l = np.append(l, stop - 1.0); c = np.append(c, 100.0)
    r = correr(t, o, h, l, c)
    assert len(r["trades"]) == 1 and r["trades"][0]["duracion_velas"] == 0 and r["trades"][0]["motivo"] == "stop"


# --- salida por señal -----------------------------------------------------------------------

def test_salida_por_min20_se_ejecuta_en_la_apertura_siguiente():
    # sube, se sostiene y luego cierra por debajo del mínimo de las 20 anteriores sin tocar el stop
    cierres = [100.0] * 60 + [103.0] + [110.0] * 22
    t, o, h, l, c = serie(cierres, ancho=2.0)
    n = len(c)
    # vela que cierra < Min20 (≈ 109) pero > stop
    t = np.append(t, t[-1] + H4); o = np.append(o, 110.0); h = np.append(h, 110.5); l = np.append(l, 107.0); c = np.append(c, 107.5)
    t = np.append(t, t[-1] + H4); o = np.append(o, 107.0); h = np.append(h, 108.0); l = np.append(l, 106.0); c = np.append(c, 106.5)
    r = correr(t, o, h, l, c)
    assert len(r["trades"]) == 1
    tr = r["trades"][0]
    assert tr["motivo"] == "señal" and tr["salida"] == 107.0 and tr["t_salida"] == t[-1]
    assert tr["duracion_velas"] == (len(c) - 1) - 61


def test_salida_por_max20_en_corto():
    cierres = [100.0] * 60 + [97.0] + [90.0] * 22
    t, o, h, l, c = serie(cierres, ancho=2.0)
    t = np.append(t, t[-1] + H4); o = np.append(o, 90.0); h = np.append(h, 93.0); l = np.append(l, 89.5); c = np.append(c, 92.5)
    t = np.append(t, t[-1] + H4); o = np.append(o, 93.0); h = np.append(h, 94.0); l = np.append(l, 92.0); c = np.append(c, 93.0)
    tr = correr(t, o, h, l, c)["trades"][0]
    assert tr["lado"] == "SHORT" and tr["motivo"] == "señal" and tr["salida"] == 93.0


# --- una sola posición por activo ----------------------------------------------------------

def test_una_sola_posicion_y_sin_reentrada_mientras_esta_abierta():
    # tendencia que sigue haciendo nuevos máximos de 55 velas: sólo una operación abierta, ninguna cerrada
    cierres = [100.0] * 60 + list(np.linspace(103, 160, 60))
    t, o, h, l, c = serie(cierres, ancho=1.0)
    r = correr(t, o, h, l, c)
    assert len(r["trades"]) == 0 and r["estado"]["pos"] is not None and r["estado"]["pend_entrada"] is None


def test_puede_reentrar_despues_de_cerrar():
    rng = np.random.default_rng(4)
    c = 100 + np.cumsum(rng.normal(0, 1.2, 2500))
    t, o, h, l, cc = serie(c, ancho=1.0)
    r = correr(t, o, h, l, cc)
    assert len(r["trades"]) > 5
    ts = sorted(r["trades"], key=lambda x: x["t_entrada"])
    for a, b in zip(ts, ts[1:]):
        assert b["t_entrada"] >= a["t_salida"]                     # nunca dos a la vez


# --- costos y R ----------------------------------------------------------------------------

def test_r_neto_descuenta_comision_y_funding():
    # entrada 100, stop 98 (2%), salida 104 (+4% = 2R bruto); comisión 0,14%; funding largo paga 0,02%
    m = T._r(1, 100.0, 104.0, 98.0, 0.0002)
    assert np.isclose(m["r_bruto"], 2.0)
    assert np.isclose(m["r_neto"], (0.04 - 0.0014 - 0.0002) / 0.02)
    assert np.isclose(m["r_x2"], (0.04 - 0.0028 - 0.0004) / 0.02)
    # corto con funding positivo: cobra; el x2 no duplica lo que cobra
    s = T._r(-1, 100.0, 96.0, 102.0, 0.0002)
    assert np.isclose(s["r_neto"], (0.04 - 0.0014 + 0.0002) / 0.02)
    assert np.isclose(s["r_x2"], (0.04 - 0.0028 + 0.0002) / 0.02)


def test_el_funding_se_cuenta_entre_la_entrada_y_la_salida():
    ev = [(100.0, 0.001), (200.0, 0.002), (300.0, 0.004)]
    assert T.funding_neto(ev, 100.0, 300.0) == 0.006            # (100, 300]: excluye el de la entrada, incluye el de la salida
    assert T.funding_neto(ev, 0.0, 99.0) == 0.0


def test_el_funding_entra_en_el_r_del_trade():
    cierres = [100.0] * 60 + [103.0] + [104.0] * 4 + [95.0]
    t, o, h, l, c = serie(cierres, ancho=2.0)
    base = correr(t, o, h, l, c)["trades"][0]
    ev = [(float(t[63]), 0.001)]
    con = correr(t, o, h, l, c, fnd=ev)["trades"][0]
    assert con["r_neto"] < base["r_neto"] and np.isclose(con["funding_pct"], 0.1)


# --- determinismo: lo vivo es el replay ------------------------------------------------------

def test_no_mira_adelante_el_pasado_no_cambia_al_agregar_velas():
    rng = np.random.default_rng(9)
    c = 100 + np.cumsum(rng.normal(0, 1.5, 3000))
    t, o, h, l, cc = serie(c, ancho=1.2)
    completo = correr(t, o, h, l, cc)["trades"]
    corte = 2000
    parcial = correr(t[:corte], o[:corte], h[:corte], l[:corte], cc[:corte])["trades"]
    assert len(parcial) > 3
    k = lambda x: (x["t_senal"], x["lado"], round(x["entrada"], 9), round(x["salida"], 9), x["motivo"])  # noqa: E731
    assert [k(x) for x in completo[:len(parcial)]] == [k(x) for x in parcial]


def test_correr_registra_sin_reescribir_y_detecta_divergencias(tmp_path):
    rng = np.random.default_rng(2)
    c = 100 + np.cumsum(rng.normal(0, 1.5, 700))
    t, o, h, l, cc = serie(c, ancho=1.2)
    v = np.column_stack([t, o, h, l, cc, np.ones(len(c))])
    datos = {"BTCUSDT": {"velas": v, "funding": []}, "ETHUSDT": {"velas": v, "funding": []}}
    ini = float(t[100])
    (tmp_path / "turtle4h_inicio.json").write_text(json.dumps({"inicio_t": ini}))
    ahora = float(t[400]) + H4 + 60
    e1 = T.correr(tmp_path, ahora, datos)
    n1 = len((tmp_path / "turtle4h_trades.jsonl").read_text().splitlines()) if (tmp_path / "turtle4h_trades.jsonl").exists() else 0
    e1b = T.correr(tmp_path, ahora, datos)                       # misma hora: no agrega nada
    assert len((tmp_path / "turtle4h_trades.jsonl").read_text().splitlines()) == n1 and not e1b["divergencias"]
    e2 = T.correr(tmp_path, float(t[699]) + H4 + 60, datos)       # más velas: sólo agrega
    lineas = (tmp_path / "turtle4h_trades.jsonl").read_text().splitlines()
    assert len(lineas) >= n1 and not e2["divergencias"]
    # alguien altera lo registrado: se avisa y no se reescribe
    prim = json.loads(lineas[0]); prim["salida"] += 1.0
    (tmp_path / "turtle4h_trades.jsonl").write_text("\n".join([json.dumps(prim)] + lineas[1:]) + "\n")
    e3 = T.correr(tmp_path, float(t[699]) + H4 + 60, datos)
    assert e3["divergencias"] and json.loads((tmp_path / "turtle4h_trades.jsonl").read_text().splitlines()[0])["salida"] == prim["salida"]
    assert "Turtle 4h" in T.resumen(tmp_path, float(t[699]) + H4 + 60)


def test_la_corrida_ignora_la_vela_que_todavia_no_cerro(tmp_path):
    c = [100.0] * 60 + [103.0] * 10
    t, o, h, l, cc = serie(c, ancho=1.0)
    v = np.column_stack([t, o, h, l, cc, np.ones(len(c))])
    datos = {s: {"velas": v, "funding": []} for s in T.SIMBOLOS}
    (tmp_path / "turtle4h_inicio.json").write_text(json.dumps({"inicio_t": float(t[0])}))
    e = T.correr(tmp_path, float(t[-1]) + 10, datos)              # la última vela abre antes pero aún no cerró
    assert e["activos"]["BTCUSDT"]["velas_procesadas"] == len(c) - 1


# --- Fase 19b: breakeven (estudio, apagado por defecto) --------------------------------------

def test_be_apagado_no_cambia_nada_y_encendido_mueve_el_stop_desde_la_vela_siguiente():
    rng = np.random.default_rng(4)
    c = 100 + np.cumsum(rng.normal(0, 1.2, 2500))
    t, o, h, l, cc = serie(c, ancho=1.0)
    base = T.simular(t, o, h, l, cc, 0, [], "X")
    assert T.simular(t, o, h, l, cc, 0, [], "X", be_en_r=None)["trades"] == base["trades"]
    # trade a mano: entra en 103 (stop ~99), sube 2R en una vela y luego vuelve a la entrada
    cierres = [100.0] * 60 + [103.0]
    t, o, h, l, c2 = serie(cierres, ancho=2.0)
    stop = 103.0 - 2 * T.atr_wilder(h, l, c2)[60]
    riesgo = 103.0 - stop
    def vela(tt, ap, mx, mn, cl):
        return (np.append(t, tt), None)
    ext = [(103.0, 103.0 + 2.1 * riesgo, 103.5, 103.5), (103.5, 104.0, 102.5, 103.0)]   # 2R tocado; luego cae bajo la entrada
    tt, oo, hh, ll, cc2 = t, o, h, l, c2
    for ap, mx, mn, cl in ext:
        tt = np.append(tt, tt[-1] + H4); oo = np.append(oo, ap); hh = np.append(hh, mx); ll = np.append(ll, mn); cc2 = np.append(cc2, cl)
    sin = T.simular(tt, oo, hh, ll, cc2, 0, [], "X")
    con = T.simular(tt, oo, hh, ll, cc2, 0, [], "X", be_en_r=2.0)
    assert sin["trades"] == [] and sin["estado"]["pos"] is not None          # sin BE sigue abierta
    assert len(con["trades"]) == 1 and np.isclose(con["trades"][0]["salida"], 103.0)
    assert np.isclose(con["trades"][0]["stop"], stop)                        # el R se mide contra el stop inicial
    assert con["trades"][0]["r_neto"] < 0 and con["trades"][0]["r_neto"] > -0.3   # sólo cuesta comisiones
