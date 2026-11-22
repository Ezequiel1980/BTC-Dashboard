"""archivar_mapa_largo.py: copia diaria verificada, idempotente, sin archivar un archivo viejo."""
import gzip
import json
from datetime import datetime, timezone

import pytest

import archivar_mapa_largo as A

AHORA = datetime(2026, 11, 21, 4, 30, tzinfo=timezone.utc)


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    datos, arch = tmp_path / "datos", tmp_path / "arch"
    datos.mkdir()
    monkeypatch.setattr(A, "DATA_DIR", datos)
    monkeypatch.setattr(A, "ARCHIVO_DIR", arch)
    return datos, arch


def _mapa(datos, simbolo="BTCUSDT", gen="2026-11-21T03:40:19Z"):
    (datos / f"liq_eventos_mapa_{simbolo}LARGO.json").write_text(
        json.dumps({"symbol": simbolo, "generado_at": gen, "x": [1, 2]}), encoding="utf-8")


def test_archiva_y_es_identico(dirs):
    datos, arch = dirs
    _mapa(datos)
    assert A.archivar_uno("BTCUSDT", {"BTCUSDT": {"exponente": 1.2}}, AHORA) == "ok"
    original = (datos / "liq_eventos_mapa_BTCUSDTLARGO.json").read_bytes()
    assert gzip.decompress((arch / "BTCUSDT" / "2026-11-21.json.gz").read_bytes()) == original
    assert json.loads((arch / "BTCUSDT" / "2026-11-21.estado.json").read_text())["exponente"] == 1.2
    assert not list(arch.rglob("*.tmp"))


def test_idempotente_y_no_pisa(dirs):
    datos, arch = dirs
    _mapa(datos)
    A.archivar_uno("BTCUSDT", {}, AHORA)
    destino = arch / "BTCUSDT" / "2026-11-21.json.gz"
    destino.write_bytes(gzip.compress(b"marca"))
    assert A.archivar_uno("BTCUSDT", {}, AHORA) == "ya"
    assert gzip.decompress(destino.read_bytes()) == b"marca"


def test_archivo_viejo_no_se_archiva(dirs):
    datos, arch = dirs
    _mapa(datos, gen="2026-11-19T03:40:19Z")
    assert A.archivar_uno("BTCUSDT", {}, AHORA) == "viejo"
    assert not arch.exists() or not list(arch.rglob("*.gz"))


def test_sin_archivo_e_ilegible(dirs):
    datos, _ = dirs
    assert A.archivar_uno("ETHUSDT", {}, AHORA) == "sin_archivo"
    (datos / "liq_eventos_mapa_ETHUSDTLARGO.json").write_text("{no es json", encoding="utf-8")
    assert A.archivar_uno("ETHUSDT", {}, AHORA) == "ilegible"


def test_copia_que_no_verifica_no_queda(dirs, monkeypatch):
    datos, arch = dirs
    _mapa(datos)
    real = gzip.compress                               # la real, ANTES de parchear (si no, el parche se llama a sí mismo y revienta por recursión)
    monkeypatch.setattr(A.gzip, "compress", lambda *a, **k: real(b"otra cosa"))
    with pytest.raises(RuntimeError, match="no coincide"):
        A.archivar_uno("BTCUSDT", {}, AHORA)
    assert not list(arch.rglob("*.gz")) and not list(arch.rglob("*.tmp"))


def test_main_recorre_todos(dirs, monkeypatch):
    datos, arch = dirs
    _mapa(datos, "BTCUSDT", "2026-11-21T03:40:19Z")
    _mapa(datos, "ETHUSDT", "2026-11-21T03:41:00Z")
    monkeypatch.setattr(A, "MAX_EDAD_H", 10**7)          # main usa el reloj real: que no dependa de la fecha de hoy
    assert A.main([]) == 0
    assert (arch / "BTCUSDT" / "2026-11-21.json.gz").exists() and (arch / "ETHUSDT" / "2026-11-21.json.gz").exists()
