"""
Caché del modelo de pools (Tarea 16) y resultados livianos (Tarea 15): la salida tiene que ser IDÉNTICA a la de la versión anterior
sobre los mismos datos. Datos sintéticos con el formato de Binance; el mismo arnés (qa/modelo_identico.py) corre en la VM con datos reales.
"""
import random
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "qa"))
import modelo_identico as H  # noqa: E402


def _sintetico(simbolos=("BTCUSDT",), dias=2, semilla=7, final_ms=1_700_000_000_000 // 300_000 * 300_000):
    rng = random.Random(semilla)
    datos = {"klines": {}, "series": {}, "capturado_ms": final_ms, "simbolos": list(simbolos), "dias": dias}
    n5 = dias * 288 + 3
    ini5 = final_ms - (n5 - 1) * 300_000
    for s in simbolos:
        precio = 60_000.0 if s == "BTCUSDT" else 3_000.0
        v1, v5 = [], []
        t = ini5
        oi = 50_000.0
        ois, lss = [], []
        while t <= final_ms:
            o = precio
            c5 = h5 = l5 = o
            vol5 = qv5 = 0.0
            for m in range(5):
                tm = t + m * 60_000
                c = o * (1 + rng.gauss(0, 0.0004))
                h, l = max(o, c) * (1 + abs(rng.gauss(0, 0.0002))), min(o, c) * (1 - abs(rng.gauss(0, 0.0002)))
                vol = rng.uniform(1, 30)
                qv = vol * (o + c) / 2
                v1.append([tm, f"{o:.2f}", f"{h:.2f}", f"{l:.2f}", f"{c:.2f}", f"{vol:.3f}", tm + 59_999, f"{qv:.2f}", 100, f"{vol/2:.3f}", f"{qv/2:.2f}", "0"])
                h5, l5, c5, vol5, qv5 = max(h5, h), min(l5, l), c, vol5 + vol, qv5 + qv
                o = c
            v5.append([t, f"{precio:.2f}", f"{h5:.2f}", f"{l5:.2f}", f"{c5:.2f}", f"{vol5:.3f}", t + 299_999, f"{qv5:.2f}", 500, f"{vol5/2:.3f}", f"{qv5/2:.2f}", "0"])
            precio = c5
            oi *= 1 + rng.gauss(0, 0.002)
            ois.append({"symbol": s, "sumOpenInterest": f"{oi:.3f}", "sumOpenInterestValue": f"{oi * precio:.2f}", "timestamp": t})
            lss.append({"symbol": s, "longShortRatio": f"{rng.uniform(0.7, 1.6):.4f}", "longAccount": "0.5", "shortAccount": "0.5", "timestamp": t})
            t += 300_000
        datos["klines"][f"{s}|5m"], datos["klines"][f"{s}|1m"] = v5, v1
        datos["series"][f"openInterestHist|{s}"], datos["series"][f"topLongShortPositionRatio|{s}"] = ois, lss
    return datos


@pytest.fixture(scope="module")
def resultado(tmp_path_factory):
    datos = _sintetico()
    # La referencia es el modelo TAL COMO ERA antes del caché (congelado en tests/fixtures): descarga todo de cero, sin caché.
    ref = RAIZ / "tests" / "fixtures" / "liq_pools_eventos_referencia.py"
    return H.ejecutar(datos, ref, RAIZ / "liq_pools_eventos.py", ["BTCUSDT"], dias=2, log=lambda *a: None)


def test_con_cache_vacio_da_lo_mismo_que_la_version_anterior(resultado):
    e = resultado["escenarios"]["A: nueva, caché vacío"]
    assert e["ok"], e["diferencias"]


def test_con_cache_y_un_ciclo_previo_da_lo_mismo(resultado):
    e = resultado["escenarios"]["B: nueva, un ciclo previo (5 min antes)"]
    assert e["ok"], e["diferencias"]


def test_con_cuatro_ciclos_seguidos_da_lo_mismo(resultado):
    e = resultado["escenarios"]["C: nueva, cuatro ciclos consecutivos"]
    assert e["ok"], e["diferencias"]


def test_el_control_negativo_detecta_la_diferencia(resultado):
    """Si la ventana de revisión del OI no cubre lo revisado, la salida DIFIERE: así se sabe que la prueba puede fallar."""
    e = resultado["escenarios"]["D (control negativo): ventana de revisión del OI ~0"]
    assert e["ok"], "la prueba no detectó una diferencia que tenía que existir"


def test_el_ciclo_con_cache_pide_muchas_menos_requests(resultado):
    ref = resultado["referencia"]["requests"]
    warm = resultado["escenarios"]["B: nueva, un ciclo previo (5 min antes)"]["requests_por_ciclo"][-1]
    assert warm < ref, (ref, warm)               # con 2 días de datos todo cabe en una página: la baja grande se mide en la VM (28 días)
