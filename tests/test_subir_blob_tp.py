"""subir_blob_tp.py: sube sólo lo que cambió, con ruta secreta estable, sin filtrar el token y sin tocar nada fuera de los CSV."""
import json
import stat
import sys

import pytest

import subir_blob_tp as S


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    salida = tmp_path / "salida"
    salida.mkdir()
    monkeypatch.setattr(S, "SALIDA_DIR", salida)
    monkeypatch.setattr(S, "ARCHIVO_TOKEN", tmp_path / "no_existe")
    monkeypatch.setenv("BLOB_READ_WRITE_TOKEN", "vercel_blob_rw_secreto")
    subidas = []

    def falso(pathname, datos, token):
        subidas.append((pathname, datos, token))
        return f"https://x.public.blob.vercel-storage.com/{pathname}"

    monkeypatch.setattr(S, "subir", falso)
    return salida, subidas


def test_sube_los_csv_con_ruta_secreta_y_no_vuelve_a_subir_si_no_cambian(entorno):
    salida, subidas = entorno
    (salida / "BTCUSDT.csv").write_text("time,precio\n1,2\n", encoding="utf-8")
    (salida / "notas.txt").write_text("no es un csv", encoding="utf-8")
    assert S.main([]) == 0
    assert len(subidas) == 1                                       # sólo el .csv
    ruta, _, token = subidas[0]
    assert ruta.startswith("niveles/") and ruta.endswith("/BTCUSDT.csv") and len(ruta.split("/")[1]) == 24
    assert token == "vercel_blob_rw_secreto"
    assert S.main([]) == 0 and len(subidas) == 1                   # mismo contenido: no sube de nuevo
    (salida / "BTCUSDT.csv").write_text("time,precio\n1,2\n3,4\n", encoding="utf-8")
    assert S.main([]) == 0 and len(subidas) == 2                   # cambió: sube
    assert subidas[1][0] == ruta                                   # la ruta (y por lo tanto la URL) es estable


def test_forzar_sube_aunque_no_haya_cambios(entorno):
    salida, subidas = entorno
    (salida / "BTCUSDT.csv").write_text("a\n", encoding="utf-8")
    S.main([])
    S.main(["--forzar"])
    assert len(subidas) == 2


def test_el_segmento_secreto_queda_con_permisos_600_y_se_reutiliza(entorno):
    salida, _ = entorno
    s1 = S.segmento_secreto()
    assert s1 == S.segmento_secreto()
    if sys.platform != "win32":
        assert stat.S_IMODE((salida / ".ruta").stat().st_mode) == 0o600


def test_un_fallo_se_informa_con_codigo_1_y_no_marca_como_subido(entorno, monkeypatch, capsys):
    salida, _ = entorno
    (salida / "BTCUSDT.csv").write_text("a\n", encoding="utf-8")

    def roto(*a, **k):
        raise RuntimeError("HTTP 500")

    monkeypatch.setattr(S, "subir", roto)
    assert S.main([]) == 1
    assert "FALLO" in capsys.readouterr().out
    assert json.loads((salida / ".subido.json").read_text(encoding="utf-8")) == {}     # reintenta en la próxima corrida


def test_el_token_se_lee_del_archivo_y_nunca_se_imprime(entorno, monkeypatch, tmp_path, capsys):
    salida, _ = entorno
    monkeypatch.delenv("BLOB_READ_WRITE_TOKEN")
    archivo = tmp_path / ".blob_env"
    archivo.write_text('BLOB_READ_WRITE_TOKEN="vercel_blob_rw_del_archivo"\n', encoding="utf-8")
    monkeypatch.setattr(S, "ARCHIVO_TOKEN", archivo)
    assert S.leer_token() == "vercel_blob_rw_del_archivo"
    (salida / "BTCUSDT.csv").write_text("a\n", encoding="utf-8")
    S.main([])
    assert "vercel_blob_rw" not in capsys.readouterr().out


def test_sin_token_falla_con_un_mensaje_claro(entorno, monkeypatch):
    monkeypatch.delenv("BLOB_READ_WRITE_TOKEN")
    with pytest.raises(RuntimeError, match="BLOB_READ_WRITE_TOKEN"):
        S.leer_token()
