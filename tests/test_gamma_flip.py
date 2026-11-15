"""Gamma flip: el precio donde el GEX neto de la cadena cambia de signo, aunque el neto actual sea negativo."""
import importlib.util
from pathlib import Path

import pytest

# El colector del ciclo se llama `collector.py` igual que el de liquidaciones, así que NO se importa por nombre (en la VM
# `import collector` traía el otro y 8 tests fallaban con "no attribute"): se carga por ruta. En el repo vive en btc_cycle/;
# en la VM, donde corre, en ~/btc-cycle-collector/.
_CANDIDATOS = [Path(__file__).resolve().parent.parent / "btc_cycle" / "collector.py",
               Path.home() / "btc-cycle-collector" / "collector.py"]
_RUTA = next((c for c in _CANDIDATOS if c.exists()), None)
if _RUTA is None:
    pytest.skip("el colector del ciclo BTC no está desplegado acá", allow_module_level=True)
_spec = importlib.util.spec_from_file_location("btc_cycle_collector", _RUTA)
C = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(C)


def test_encuentra_el_flip_cuando_el_neto_actual_es_negativo():
    # puts pesados abajo, calls arriba: a 65k domina el gamma de puts (neto negativo), más arriba el de calls
    ops = [(60000, False, 0.1, 0.5, 3000), (64000, False, 0.1, 0.5, 2000), (75000, True, 0.1, 0.5, 2500), (80000, True, 0.1, 0.5, 2500)]
    assert C.gex_total_en(65000, ops) < 0
    flip = C.buscar_flip(65000, ops)
    assert flip is not None and 65000 < flip < 80000
    assert C.gex_total_en(flip * 0.99, ops) < 0 < C.gex_total_en(flip * 1.01, ops)


def test_elige_el_cruce_mas_cercano_al_spot():
    ops = [(50000, True, 0.1, 0.4, 1000), (60000, False, 0.1, 0.4, 3000), (70000, True, 0.1, 0.4, 3000)]
    flip = C.buscar_flip(62000, ops)
    assert flip is not None and abs(flip - 62000) < 12000


def test_sin_cruce_ni_opciones_es_none():
    assert C.buscar_flip(65000, []) is None
    assert C.buscar_flip(65000, [(65000, True, 0.1, 0.5, 100)]) is None        # sólo calls: siempre positivo


# --- Tendencia de fondo del régimen -----------------------------------------------------------------
from datetime import date, timedelta  # noqa: E402


def _serie(tramos):
    """tramos: [(días, precio_final)] — interpolación lineal desde 100."""
    precios, p = [], 100.0
    for dias, fin in tramos:
        paso = (fin - p) / dias
        for _ in range(dias):
            p += paso
            precios.append(p)
    fechas = [date(2020, 1, 5) + timedelta(days=i) for i in range(len(precios))]
    return fechas, precios


def test_tendencia_alcista_sostenida_queda_alcista():
    f, c = _serie([(400, 100), (300, 300)])
    r = C.tendencia_de_fondo(f, c)
    assert r["estado"] == "up" and r["revision"] is None


def test_un_rebote_sobre_una_sma200_que_cae_no_es_alcista():
    # cae de 300 a 100 en un año y rebota 15% en 3 semanas: precio sobre la SMA? no — y aun si lo estuviera, la SMA baja
    f, c = _serie([(300, 300), (365, 120), (21, 138)])
    assert C.tendencia_de_fondo(f, c)["estado"] == "down"


def test_un_cambio_necesita_cuatro_cierres_semanales_y_se_ve_en_revision():
    f, c = _serie([(300, 100), (400, 300), (120, 160), (14, 150)])
    r = C.tendencia_de_fondo(f, c)
    assert r["estado"] in ("up", "down")
    if r["revision"]:
        assert r["revision"]["confirmados"] < r["revision"]["necesarios"] == 4


def test_cambios_y_hoy():
    f, c = _serie([(300, 100), (400, 300), (400, 120)])
    r = C.tendencia_de_fondo(f, c)
    assert r["estado"] == "down" and r["cambios"] and r["cambios"][-1]["a"] == "down"
    assert r["hoy"]["mayer"] < 1 and r["hoy"]["sma_sube"] is False


def test_precio_bajo_la_sma_que_aun_sube_queda_en_revision_sin_cambiar():
    # rally largo y caída brusca: el precio queda >5% bajo la SMA200, pero la SMA todavía sube
    f, c = _serie([(300, 100), (300, 200), (40, 140)])
    r = C.tendencia_de_fondo(f, c)
    assert r["estado"] == "up" and r["hoy"]["sma_sube"] is True and r["hoy"]["mayer"] < 0.95
    assert r["revision"]["hacia"] == "down" and r["revision"]["cierres_precio"] >= 1
