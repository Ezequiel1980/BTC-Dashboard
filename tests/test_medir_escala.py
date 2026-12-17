"""medir_escala.py: mide sin tocar nada y una medición que falla no corta las demás."""
import importlib.util
import json
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("medir_escala", RAIZ / "vm" / "liq-collector" / "medir_escala.py")
me = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(me)


def _armar(home: Path):
    (home / "liq-collector").mkdir(parents=True)
    (home / "liq-archivo" / "mapa_ciclo" / "BTCUSDT").mkdir(parents=True)
    (home / "liq-archivo" / "mapa_ciclo" / "BTCUSDT" / "a.xz").write_bytes(b"x" * 2_097_152)
    (home / "liq-collector" / "bot_status.json").write_text("{}" * 512)
    (home / "liq-collector" / ".liq_eventos_ciclo.json").write_text('{"t":1797512732,"total":211,"modelo":97,"render":114,"tope":270}')


def test_mide_carpetas_archivos_y_ciclo(tmp_path):
    _armar(tmp_path)
    m = me.medir(tmp_path, con_docker=False)
    assert m["carpetas_mb"]["mapa_ciclo"] == 2.0
    assert m["archivos_kb"]["bot_status_demo"] == 1.0
    assert m["ciclo_eventos"]["total"] == 211 and m["ciclo_eventos"]["tope"] == 270
    assert m["ciclo_eventos"]["medido_at"].endswith("Z")
    assert m["disco"]["total_gb"] > 0


def test_lo_que_no_existe_queda_en_null_y_no_corta_el_resto(tmp_path):
    (tmp_path / "liq-collector").mkdir()
    m = me.medir(tmp_path, con_docker=False)
    assert m["ciclo_eventos"] is None and m["carpetas_mb"]["mapa_largo"] is None
    assert m["archivos_kb"]["iman_bitacora"] is None and m["disco"] is not None


def test_el_archivo_de_ciclo_ilegible_no_rompe(tmp_path):
    _armar(tmp_path)
    (tmp_path / "liq-collector" / ".liq_eventos_ciclo.json").write_text("{basura")
    assert me.medir(tmp_path, con_docker=False)["ciclo_eventos"] is None


def test_main_agrega_una_linea_por_corrida_y_no_toca_lo_medido(tmp_path, monkeypatch):
    _armar(tmp_path)
    antes = (tmp_path / "liq-collector" / "bot_status.json").read_bytes()
    monkeypatch.setattr(me, "SALIDA", tmp_path / "liq-collector" / "escala_historial.jsonl")
    monkeypatch.setattr(me, "HOME", tmp_path)
    monkeypatch.setattr(me, "volumenes_docker", lambda: {"hlwt-data": 2900.0})
    assert me.main() == 0 and me.main() == 0
    lineas = (tmp_path / "liq-collector" / "escala_historial.jsonl").read_text().splitlines()
    assert len(lineas) == 2 and json.loads(lineas[0])["volumenes_docker_mb"] == {"hlwt-data": 2900.0}
    assert (tmp_path / "liq-collector" / "bot_status.json").read_bytes() == antes


def test_parsea_los_volumenes_de_docker(monkeypatch):
    salida = ("Images space usage:\n\nREPO TAG\n\nLocal Volumes space usage:\n\n"
              "VOLUME NAME                   LINKS     SIZE\n"
              "hyperliquid-whale-tracker_hlwt-data   1   2.84GB\n"
              "trading-journal_journal-data   1   327.7kB\n\nBuild cache usage: 0B\n")

    class R:
        returncode = 0
        stdout = salida
    monkeypatch.setattr(me.subprocess, "run", lambda *a, **k: R())
    v = me.volumenes_docker()
    assert v["hyperliquid-whale-tracker_hlwt-data"] == 2908.2 and v["trading-journal_journal-data"] == 0.3


def test_docker_caido_devuelve_none(monkeypatch):
    def boom(*a, **k):
        raise OSError("sin docker")
    monkeypatch.setattr(me.subprocess, "run", boom)
    assert me.volumenes_docker() is None
