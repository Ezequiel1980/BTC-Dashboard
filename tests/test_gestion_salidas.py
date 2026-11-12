"""
Fase 8: el reproductor de señales tiene que contar bien antes de que sus números
decidan algo. Todo sobre velas sintéticas con la respuesta conocida.
"""

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import gestion_salidas_test as G  # noqa: E402

SHORT = {"symbol": "BTCUSDT", "side": "short", "ts": 0,
         "entry": 100.0, "stop": 100.5, "target": 98.5}       # 0,5% de stop, R:R 3
LONG = {"symbol": "BTCUSDT", "side": "long", "ts": 0,
        "entry": 100.0, "stop": 99.5, "target": 101.5}


def v(t, hi, lo, op=None, cl=None):
    op = op if op is not None else (hi + lo) / 2
    cl = cl if cl is not None else (hi + lo) / 2
    return [t, op, hi, lo, cl]


def plano(n, desde=300, precio=99.5):
    return [v(desde + 300 * i, precio + 0.05, precio - 0.05) for i in range(n)]


def camino_short(*extra):
    """Dos velas sin llenar, una que toca la entrada, y luego las que se pidan."""
    base = plano(2) + [v(900, 100.0, 99.6)]
    return base + [v(1200 + 300 * i, h, l) for i, (h, l) in enumerate(extra)]


COSTO_R = 7.5 / 1e4 / 0.005          # 0,15R con stop de 0,5%


def test_objetivo_short_da_rr_menos_costo():
    r = G.simular(SHORT, camino_short((99.9, 98.4)), "B0")
    assert r["llenado"] and r["motivo"] == "objetivo"
    assert abs(r["r"] - (3.0 - COSTO_R)) < 1e-9


def test_stop_short_da_menos_uno_menos_costo():
    r = G.simular(SHORT, camino_short((100.6, 99.4)), "B0")
    assert r["motivo"] == "stop"
    assert abs(r["r"] - (-1.0 - COSTO_R)) < 1e-9


def test_vela_con_stop_y_objetivo_cuenta_stop():
    r = G.simular(SHORT, camino_short((100.6, 98.0)), "B0")
    assert r["motivo"] == "stop"


def test_sin_llenar_en_la_ventana_no_opera():
    velas = plano(60, precio=99.0)                       # el precio nunca llega a 100
    r = G.simular(SHORT, velas, "B0")
    assert not r["llenado"] and r["r"] == 0.0


def test_entrada_tras_la_ventana_no_se_llena():
    velas = plano(60, precio=99.0) + [v(300 * 60, 100.2, 99.0)]   # a las 5 h
    assert not G.simular(SHORT, velas, "B0")["llenado"]


def test_long_es_simetrico():
    base = plano(2, precio=100.5) + [v(900, 100.4, 100.0)]        # baja hasta la entrada
    gana = G.simular(LONG, base + [v(1200, 101.6, 100.1)], "B0")
    pierde = G.simular(LONG, base + [v(1200, 100.1, 99.4)], "B0")
    assert abs(gana["r"] - (3.0 - COSTO_R)) < 1e-9
    assert abs(pierde["r"] - (-1.0 - COSTO_R)) < 1e-9


def test_be_a_1_5r_evita_el_stop_completo():
    # Llega a 1,5R a favor (99,25), vuelve a la entrada y después va al stop.
    camino = camino_short((99.9, 99.2), (100.1, 99.8), (100.6, 99.9))
    be = G.simular(SHORT, camino, "M15")
    b0 = G.simular(SHORT, camino, "B0")
    assert be["motivo"] == "entrada" and abs(be["r"] - (0.0 - COSTO_R)) < 1e-9
    assert b0["motivo"] == "stop" and b0["r"] < -1.0


def test_be_no_rige_en_la_misma_vela_que_lo_dispara():
    # La vela que dispara el BE también vuelve a 100,1: no se sabe el orden, el
    # stop todavía no se movió, así que no se sale en la entrada.
    camino = camino_short((100.1, 99.2), (99.9, 99.5))
    r = G.simular(SHORT, camino, "M15")
    assert r["llenado"] and r["motivo"] == "horizonte"


def test_p20_parcial_y_luego_entrada():
    camino = camino_short((99.9, 98.9), (100.1, 99.8))
    r = G.simular(SHORT, camino, "P20")
    assert r["motivo"] == "entrada"
    assert abs(r["r"] - (0.5 * 2.0 - COSTO_R)) < 1e-9


def test_p20_parcial_y_luego_objetivo():
    camino = camino_short((99.9, 98.9), (99.8, 98.4))
    r = G.simular(SHORT, camino, "P20")
    assert r["motivo"] == "objetivo"
    assert abs(r["r"] - (0.5 * 2.0 + 0.5 * 3.0 - COSTO_R)) < 1e-9


def test_el_piso_ensancha_y_exige_rr():
    angosto = dict(SHORT, stop=100.2)                    # 0,2% < 0,375%
    r = G.simular(angosto, camino_short((99.9, 98.4)), "B0")
    # Con el piso: stop a 0,375%, R:R = 1,5/0,375 = 4: opera.
    assert r["llenado"]
    corto = dict(angosto, target=99.0)                   # R:R tras el piso = 2,67
    assert not G.simular(corto, camino_short((99.9, 98.9)), "B0")["llenado"]
    # La regla de stop ancho no exige R:R: opera igual.
    assert G.simular(corto, camino_short((99.9, 98.9)), "W75")["llenado"]


def test_stop_ancho_sobrevive_al_ruido_que_mata_a_b0():
    # Sube a 100,7 (más que el stop de 0,5%, menos que 0,75%) y luego cae al objetivo.
    camino = camino_short((100.7, 99.8), (99.9, 98.4))
    assert G.simular(SHORT, camino, "B0")["motivo"] == "stop"
    w = G.simular(SHORT, camino, "W75")
    assert w["motivo"] == "objetivo" and w["r"] > 0


def test_horizonte_cierra_a_mercado():
    camino = camino_short(*[(99.9, 99.6)] * 900)         # 75 h sin tocar nada
    r = G.simular(SHORT, camino, "B0")
    assert r["motivo"] == "horizonte"
    assert abs(r["r"]) < 1.0


def test_regla_desconocida_falla():
    try:
        G.simular(SHORT, plano(3), "XX")
    except ValueError:
        return
    raise AssertionError("debió fallar")


# --- Señales ---------------------------------------------------------------

def fila(ts, nivel=95.0, v1=True, rr=3.5, sym="BTCUSDT", setup="A"):
    return {"symbol": sym, "setup": setup, "side": "short", "entry": 100.0,
            "entry_type": "limit", "stop": 100.5, "targets": [98.0], "rr": rr, "ts": ts,
            "context": {"nivel_objetivo": nivel, "variantes": {"V1": v1}}}


def test_una_senal_por_nivel_mientras_siga_apareciendo():
    filas = [fila("2026-11-01T00:00:00Z"), fila("2026-11-01T00:15:00Z"),
             fila("2026-11-01T08:00:00Z")]
    assert len(G.extraer_senales(filas, ["BTCUSDT"])) == 1


def test_reaparece_tras_mas_de_12_horas_es_otra():
    filas = [fila("2026-11-01T00:00:00Z"), fila("2026-11-01T14:00:00Z")]
    assert len(G.extraer_senales(filas, ["BTCUSDT"])) == 2


def test_filtra_variante_rr_simbolo_y_setup():
    filas = [fila("2026-11-01T00:00:00Z", v1=False), fila("2026-11-01T01:00:00Z", nivel=94, rr=2.9),
             fila("2026-11-01T02:00:00Z", nivel=93, sym="SOLUSDT"),
             fila("2026-11-01T03:00:00Z", nivel=92, setup="B")]
    assert G.extraer_senales(filas, ["BTCUSDT"]) == []


# --- Estadística -----------------------------------------------------------

def test_contraste_detecta_efecto_plantado():
    dif = {f"d{i}": 0.5 for i in range(30)}
    assert G.contraste_dias(dif, 60)["p"] < 0.001


def test_contraste_sobre_ruido_no_es_significativo():
    rng = random.Random(1)
    dif = {f"d{i}": rng.choice([-1.0, 1.0]) for i in range(30)}
    assert G.contraste_dias(dif, 60)["p"] > 0.05


def test_evaluar_exige_las_cuatro_condiciones():
    dias = [f"2026-11-{1 + i // 2:02d}" for i in range(40)]
    base = [-0.2] * 40
    res = {r: list(base) for r in G.REGLAS}
    res["W75"] = [0.4] * 40                               # mejora todo, siempre
    res["M15"] = [0.4] * 20 + [-0.5] * 20                 # sólo mejora en una mitad y pierde
    ev = G.evaluar(res, dias)
    assert ev["W75"]["pasa"] is True
    assert ev["M15"]["pasa"] is False
    assert ev["M20"]["pasa"] is False                     # igual a B0: no mejora nada
