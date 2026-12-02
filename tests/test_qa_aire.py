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


# --- Tarea 14: menos de 20 velas = "sin medir" ---------------------------------------------------

def _png(ruta, W, H, pixeles):
    import struct, zlib
    filas = b"".join(b"\x00" + b"".join(bytes(pixeles(x, y)) for x in range(W)) for y in range(H))
    def ch(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    ruta.write_bytes(b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
                     + ch(b"IDAT", zlib.compress(filas)) + ch(b"IEND", b""))


def _grafico(ruta, n_velas):
    import aire_velas as A
    W, H = 20 + 12 * n_velas, 80
    fondo = A.FONDO

    def px(x, y):
        k, r = divmod(x - 10, 12)
        if 0 <= k < n_velas and r in (3, 4) and 20 <= y < 50:           # mecha de 2 px de ancho, 30 de alto, color de vela
            return (0xef, 0x53, 0x50)
        return fondo
    _png(ruta, W, H, px)


def test_con_menos_de_20_velas_no_se_mide(tmp_path, capsys):
    import aire_velas as A
    _grafico(tmp_path / "poco.png", 7)
    assert A.medir(str(tmp_path / "poco.png")) is None
    assert "SIN MEDIR" in capsys.readouterr().out


def test_con_20_o_mas_velas_si_se_mide(tmp_path):
    import aire_velas as A
    _grafico(tmp_path / "mucho.png", 25)
    assert A.medir(str(tmp_path / "mucho.png")) == 0.0


# --- 2026-12-02: la captura tiene que mostrar el panel entero y cubrir los timeframes ampliados -----------------------

def test_la_captura_muestra_el_panel_entero_y_mide_5m_15m_y_4h():
    import inspect
    assert captura.ALTO >= 1100, "con 768 el panel (que arranca ~y=500 y mide 530) queda cortado y la sonda ve pocas velas"
    assert "5m,15m,4H" in inspect.getsource(captura.main) or "5m,15m,4H" in Path(captura.__file__).read_text(encoding="utf-8")
    assert '("5m", "15m", "4H")' in Path(V.__file__).read_text(encoding="utf-8")
