"""
Tests de snapshot_pools.py. Guarda datos que no se pueden regenerar —el
notional que existía al decidir—, así que un bug acá se paga para siempre.

    python -m pytest tests/test_snapshot_pools.py -q
"""

from __future__ import annotations

import gzip
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import snapshot_pools as S  # noqa: E402


def pool(precio, lado="short", nivel="x50", notional=1000.0, nacido=1_790_000_000_000):
    return {"precio": precio, "lado": lado, "nivel": nivel,
            "notional_usd": notional, "nacido_en": nacido}


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "DATA_DIR", tmp_path)
    monkeypatch.setattr(S, "SALIDA", tmp_path / "snaps")
    return tmp_path


def escribir_modelo(dir_, symbol, generado, pools, precio=100.0):
    (dir_ / f"liq_pools_eventos_{symbol}.json").write_text(json.dumps({
        "symbol": symbol, "generado_at": iso(generado), "precio": precio,
        "pools": pools}), encoding="utf-8")


def test_filtra_por_banda_y_descarta_los_inutilizables():
    ps = [pool(103.0), pool(96.0, "long"), pool(120.0),          # 120 queda afuera
          pool(104.0, notional=0.0),                             # sin notional
          {"precio": None, "notional_usd": 5.0}]                 # sin precio
    out = S.filtrar_banda(ps, 100.0, banda_pct=5.0)
    assert [o[0] for o in out] == [103.0, 96.0]


def test_formato_compacto_codifica_lado_y_nivel():
    out = S.filtrar_banda([pool(103.0, "short", "x25", 500.0, 123)], 100.0)
    assert out == [[103.0, 1, 25, 500.0, 123]]
    assert S.filtrar_banda([pool(97.0, "long", "x100")], 100.0)[0][1:3] == [0, 100]


def test_guarda_un_snapshot_legible(entorno):
    ahora = time.time()
    escribir_modelo(entorno, "BTCUSDT", ahora - 30, [pool(102.0), pool(98.0, "long")])
    r = S.snapshot("BTCUSDT", ahora=ahora)
    assert r["ok"] and r["n_pools"] == 2
    archivo = next((entorno / "snaps" / "BTCUSDT").glob("*.json.gz"))
    cuerpo = json.loads(gzip.open(archivo, "rt", encoding="utf-8").read())
    assert cuerpo["precio"] == 100.0
    assert len(cuerpo["pools"]) == 2
    assert cuerpo["campos"][3] == "notional"


def test_no_guarda_si_el_modelo_esta_viejo(entorno):
    """Una foto del mapa congelado no es lo que se habría visto al decidir."""
    ahora = time.time()
    escribir_modelo(entorno, "BTCUSDT", ahora - 3600, [pool(102.0)])
    r = S.snapshot("BTCUSDT", ahora=ahora)
    assert not r["ok"]
    assert "antigüedad" in r["motivo"]
    assert not (entorno / "snaps").exists()


def test_el_mismo_dato_no_se_duplica(entorno):
    """El nombre lleva la hora del DATO: dos corridas que ven lo mismo no repiten."""
    ahora = time.time()
    escribir_modelo(entorno, "ETHUSDT", ahora - 60, [pool(102.0)])
    S.snapshot("ETHUSDT", ahora=ahora)
    r2 = S.snapshot("ETHUSDT", ahora=ahora + 10)
    assert r2["ok"] and r2.get("ya_existia")
    assert len(list((entorno / "snaps" / "ETHUSDT").glob("*.json.gz"))) == 1


def test_un_dato_nuevo_genera_un_archivo_nuevo(entorno):
    ahora = time.time()
    escribir_modelo(entorno, "BTCUSDT", ahora - 600, [pool(102.0)])
    S.snapshot("BTCUSDT", ahora=ahora)
    escribir_modelo(entorno, "BTCUSDT", ahora - 60, [pool(102.0), pool(101.0)])
    S.snapshot("BTCUSDT", ahora=ahora)
    assert len(list((entorno / "snaps" / "BTCUSDT").glob("*.json.gz"))) == 2


def test_sin_archivo_del_modelo_no_revienta(entorno):
    r = S.snapshot("BTCUSDT", ahora=time.time())
    assert not r["ok"]


def test_no_deja_archivos_temporales(entorno):
    ahora = time.time()
    escribir_modelo(entorno, "BTCUSDT", ahora - 30, [pool(102.0)])
    S.snapshot("BTCUSDT", ahora=ahora)
    assert not list((entorno / "snaps").rglob("*.tmp"))
