"""archivar_heatmap_cohortes.py: foto horaria verificada del mapa de cohortes (el que lee el bot), idempotente, sin archivar un mapa viejo, con rotación segura."""
import json
import lzma
from datetime import datetime, timedelta, timezone

import pytest

import archivar_heatmap_cohortes as A

AHORA = datetime(2026, 11, 22, 1, 0, tzinfo=timezone.utc)


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    datos, arch = tmp_path / "datos", tmp_path / "arch"
    datos.mkdir()
    monkeypatch.setattr(A, "DATA_DIR", datos)
    monkeypatch.setattr(A, "ARCHIVO_DIR", arch)
    monkeypatch.setattr(A, "RETENER_DIAS", 90.0)
    return datos, arch


def _mapa(datos, simbolo="BTCUSDT", gen="2026-11-22T00:53:39Z", extra=1):
    (datos / f"liq_heatmap_{simbolo}.json").write_text(json.dumps({"symbol": simbolo, "generated_at": gen, "x": [extra, 2]}), encoding="utf-8")


def test_archiva_con_nombre_de_su_generado_at_y_es_identico(dirs):
    datos, arch = dirs
    _mapa(datos)
    assert A.archivar_uno("BTCUSDT", AHORA) == "ok"
    destino = arch / "BTCUSDT" / "20261122T0053Z.json.xz"                    # el nombre es la hora del mapa, no la de corrida
    assert destino.exists()
    assert lzma.decompress(destino.read_bytes()) == (datos / "liq_heatmap_BTCUSDT.json").read_bytes()
    assert not list(arch.rglob("*.tmp"))


def test_idempotente_y_no_pisa(dirs):
    datos, arch = dirs
    _mapa(datos)
    A.archivar_uno("BTCUSDT", AHORA)
    destino = arch / "BTCUSDT" / "20261122T0053Z.json.xz"
    destino.write_bytes(lzma.compress(b"marca"))
    assert A.archivar_uno("BTCUSDT", AHORA) == "ya"
    assert lzma.decompress(destino.read_bytes()) == b"marca"


def test_un_mapa_nuevo_hace_otra_foto(dirs):
    datos, arch = dirs
    _mapa(datos)
    A.archivar_uno("BTCUSDT", AHORA)
    _mapa(datos, gen="2026-11-22T00:58:41Z", extra=9)
    assert A.archivar_uno("BTCUSDT", AHORA) == "ok"
    assert sorted(p.name for p in (arch / "BTCUSDT").iterdir()) == ["20261122T0053Z.json.xz", "20261122T0058Z.json.xz"]


def test_mapa_viejo_no_se_archiva(dirs):
    datos, arch = dirs
    _mapa(datos, gen="2026-11-22T00:20:00Z")                                    # 40 min: el ciclo está frenado
    assert A.archivar_uno("BTCUSDT", AHORA) == "viejo"
    assert not arch.exists() or not list(arch.rglob("*.xz"))


def test_sin_archivo_e_ilegible(dirs):
    datos, _ = dirs
    assert A.archivar_uno("ETHUSDT", AHORA) == "sin_archivo"
    (datos / "liq_heatmap_ETHUSDT.json").write_text("{no es json", encoding="utf-8")
    assert A.archivar_uno("ETHUSDT", AHORA) == "ilegible"
    (datos / "liq_heatmap_ETHUSDT.json").write_text(json.dumps({"generated_at": "ayer"}), encoding="utf-8")
    assert A.archivar_uno("ETHUSDT", AHORA) == "ilegible"


def test_copia_que_no_verifica_no_queda(dirs, monkeypatch):
    datos, arch = dirs
    _mapa(datos)
    real = lzma.compress                               # la real, ANTES de parchear (si no, el parche se llama a sí mismo y revienta por recursión)
    monkeypatch.setattr(A.lzma, "compress", lambda *a, **k: real(b"otra cosa"))
    with pytest.raises(RuntimeError, match="no coincide"):
        A.archivar_uno("BTCUSDT", AHORA)
    assert not list(arch.rglob("*.xz")) and not list(arch.rglob("*.tmp"))


def test_rotacion_borra_solo_lo_viejo_y_solo_fotos(dirs):
    datos, arch = dirs
    carpeta = arch / "BTCUSDT"
    carpeta.mkdir(parents=True)
    corte = AHORA - timedelta(days=90)
    nombres = {
        "viejo": A.nombre_de(corte - timedelta(hours=1)),
        "justo_dentro": A.nombre_de(corte + timedelta(hours=1)),
        "reciente": A.nombre_de(AHORA - timedelta(hours=3)),
    }
    for n in nombres.values():
        (carpeta / n).write_bytes(b"x")
    (carpeta / "notas.txt").write_text("no es una foto")
    (carpeta / "20200101T0000Z.json.xz.tmp").write_bytes(b"a medio escribir")        # no es una foto: no se toca
    (carpeta / "99999999T9999Z.json.xz").write_bytes(b"x")                           # fecha imposible: no se toca
    assert A.rotar("BTCUSDT", AHORA) == 1
    quedan = {p.name for p in carpeta.iterdir()}
    assert nombres["viejo"] not in quedan
    assert {nombres["justo_dentro"], nombres["reciente"], "notas.txt", "20200101T0000Z.json.xz.tmp", "99999999T9999Z.json.xz"} <= quedan


def test_main_rota_solo_tras_un_archivo_bueno(dirs, monkeypatch):
    datos, arch = dirs
    viejo = arch / "BTCUSDT" / A.nombre_de(datetime.now(timezone.utc) - timedelta(days=120))
    viejo.parent.mkdir(parents=True)
    viejo.write_bytes(b"x")
    # BTC: el mapa está viejo -> NO se archiva y por lo tanto NO se rota (una caída del ciclo no vacía la carpeta)
    _mapa(datos, gen="2020-01-01T00:00:00Z")
    assert A.main(["BTCUSDT"]) == 0
    assert viejo.exists()
    # con un mapa fresco sí archiva y rota
    _mapa(datos, gen=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert A.main(["BTCUSDT"]) == 0
    assert not viejo.exists() and len(list((arch / "BTCUSDT").glob("*.json.xz"))) == 1


def test_main_recorre_los_dos_y_falla_si_uno_no_verifica(dirs, monkeypatch):
    datos, arch = dirs
    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _mapa(datos, "BTCUSDT", ahora)
    _mapa(datos, "ETHUSDT", ahora)
    assert A.main([]) == 0
    assert (arch / "BTCUSDT").exists() and (arch / "ETHUSDT").exists()
    _mapa(datos, "BTCUSDT", (datetime.now(timezone.utc) + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ"), extra=5)
    real = lzma.compress
    monkeypatch.setattr(A.lzma, "compress", lambda *a, **k: real(b"corrupto"))
    assert A.main(["BTCUSDT"]) == 1
    assert len(list((arch / "BTCUSDT").glob("*.json.xz"))) == 1            # no quedó la copia corrupta
