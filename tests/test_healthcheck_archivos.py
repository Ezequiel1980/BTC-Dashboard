"""Los chequeos de los archivos de historia (interés abierto y fotos de pools) y del disco."""

import gzip
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import healthcheck as H  # noqa: E402

AHORA = datetime(2026, 11, 17, 5, 0, tzinfo=timezone.utc)


def escribir_oi(base, sym, hace_h, extra=""):
    t = int((AHORA - timedelta(hours=hace_h)).timestamp() * 1000)
    (base / f"oi_historico_{sym}.jsonl").write_text(
        json.dumps({"t": t - 300000, "oi": 1.0}) + "\n" + json.dumps({"t": t, "ls": 1.7}) + "\n" + extra)


def escribir_foto(base, sym, hace_h):
    d = base / "snapshots_pools" / sym
    d.mkdir(parents=True, exist_ok=True)
    nombre = (AHORA - timedelta(hours=hace_h)).strftime("%Y%m%dT%H%MZ") + ".json.gz"
    with gzip.open(d / nombre, "wt") as fh:
        fh.write("{}")


def test_oi_ok_con_muestras_recientes_aunque_la_ultima_no_tenga_oi(tmp_path):
    escribir_oi(tmp_path, "BTCUSDT", 3)
    escribir_oi(tmp_path, "ETHUSDT", 20)
    ok, det = H.check_archivo_oi(tmp_path, AHORA)
    assert ok and "2 símbolos" in det and "MB" in det


def test_oi_falla_si_un_simbolo_se_quedo_atras(tmp_path):
    escribir_oi(tmp_path, "BTCUSDT", 3)
    escribir_oi(tmp_path, "ETHUSDT", 40)
    ok, det = H.check_archivo_oi(tmp_path, AHORA)
    assert not ok and "ETHUSDT" in det and "BTCUSDT" not in det


def test_oi_falla_si_no_hay_archivos_o_estan_rotos(tmp_path):
    assert not H.check_archivo_oi(tmp_path, AHORA)[0]
    (tmp_path / "oi_historico_BTCUSDT.jsonl").write_text("basura\n")
    ok, det = H.check_archivo_oi(tmp_path, AHORA)
    assert not ok and "ilegible" in det


def test_pools_ok_y_falla_segun_la_ultima_foto(tmp_path):
    escribir_foto(tmp_path, "BTCUSDT", 5)
    escribir_foto(tmp_path, "BTCUSDT", 11)
    escribir_foto(tmp_path, "ETHUSDT", 5)
    ok, det = H.check_archivo_pools(tmp_path, AHORA)
    assert ok and "3 fotos" in det
    escribir_foto(tmp_path, "SOLUSDT", 20)
    ok, det = H.check_archivo_pools(tmp_path, AHORA)
    assert not ok and "SOLUSDT" in det


def test_pools_falla_sin_carpeta(tmp_path):
    assert not H.check_archivo_pools(tmp_path, AHORA)[0]


def test_disco_ok_con_espacio_y_falla_si_queda_poco(tmp_path, monkeypatch):
    assert H.check_disco(tmp_path)[0]
    monkeypatch.setattr(H, "DISCO_MIN_LIBRE_GB", 1e9)
    ok, det = H.check_disco(tmp_path)
    assert not ok and "mínimo" in det


def test_los_tres_chequeos_estan_registrados():
    assert {"archivo_oi", "archivo_pools", "disco"} <= set(H.CHECKS)
