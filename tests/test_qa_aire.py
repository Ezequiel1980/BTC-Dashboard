import datetime as dt
import sys
from pathlib import Path

import pytest

QA = Path(__file__).resolve().parents[1] / "qa"
sys.path.insert(0, str(QA))
import captura  # noqa: E402
import verificar_aire as V  # noqa: E402


def test_estabilizada_pide_tres_lecturas_iguales_y_positivas():
    assert not captura.estabilizada([5000, 5000])
    assert not captura.estabilizada([0, 0, 0])
    assert captura.estabilizada([100, 5000, 5010, 4990])
    assert not captura.estabilizada([5000, 5000, 9000])               # cambió de timeframe a mitad de la espera
    assert not captura.estabilizada([5000, 2300, 5000])


def test_pasa_a_la_primera_sin_reintentar_ni_guardar():
    llamadas = []
    ok, h = V.verificar(["a", "b"], 0.15, lambda p: 0.0, lambda: llamadas.append("cap"), guardar=lambda *a: llamadas.append("g"))
    assert ok and h == [0.0] and llamadas == []


def test_la_falla_de_captura_se_recupera_con_el_reintento_y_guarda_la_fallida():
    medidas = iter([17.66, 0.0, 0.0, 0.0])
    guardadas, recap = [], []
    ok, h = V.verificar(["a", "b"], 0.15, lambda p: next(medidas), lambda: recap.append(1),
                        guardar=lambda pngs, n: guardadas.append((tuple(pngs), n)) or [Path("x.png")])
    assert ok and h == [17.66, 0.0] and recap == [1] and guardadas == [(("a", "b"), 1)]


def test_dos_fallas_seguidas_fallan_y_guardan_las_dos():
    guardadas = []
    ok, h = V.verificar(["a"], 0.15, lambda p: 17.66, lambda: None, guardar=lambda pngs, n: guardadas.append(n) or [])
    assert not ok and h == [17.66, 17.66] and guardadas == [1, 2]


def test_sin_velas_no_inventa_un_resultado():
    ok, h = V.verificar(["a"], 0.15, lambda p: None, lambda: pytest.fail("no debía reintentar"))
    assert ok and h == []


def test_guardar_fallidas_no_sobrescribe(tmp_path):
    png = tmp_path / "deploy-BTCUSDT-5m.png"
    png.write_bytes(b"uno")
    png.with_suffix(".geom.json").write_text("{}")
    ahora = dt.datetime(2026, 11, 15, 21, 0, 0, tzinfo=dt.timezone.utc)
    d = tmp_path / "fallidas"
    a = V.guardar_fallidas([png], 1, ahora, d)[0]
    png.write_bytes(b"dos")
    b = V.guardar_fallidas([png], 1, ahora, d)[0]                      # mismo segundo, mismo intento
    assert a != b and a.read_bytes() == b"uno" and b.read_bytes() == b"dos"
    assert a.name == "20261115-210000-intento1-deploy-BTCUSDT-5m.png" and a.with_suffix(".geom.json").exists()
