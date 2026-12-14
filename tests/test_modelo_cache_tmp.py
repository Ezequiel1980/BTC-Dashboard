"""Un fallo al guardar el caché del modelo no debe dejar archivos .tmp huérfanos (uno por ciclo con disco lleno)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import modelo_cache  # noqa: E402


def test_si_falla_el_replace_no_queda_el_tmp(tmp_path, monkeypatch):
    def falla(*_a, **_k):
        raise OSError("disco lleno (simulado)")
    monkeypatch.setattr(modelo_cache.os, "replace", falla)
    modelo_cache.guardar(tmp_path, "BTCUSDT_klines_5m", {"filas": [[1, 2, 3]]})   # no debe propagar el error
    sobrantes = [p.name for p in modelo_cache.directorio(tmp_path).glob("*.tmp")]
    assert sobrantes == []


def test_el_guardado_normal_sigue_funcionando(tmp_path):
    modelo_cache.guardar(tmp_path, "BTCUSDT_klines_5m", {"filas": [[1, 2, 3]]})
    d = modelo_cache.directorio(tmp_path)
    assert (d / "BTCUSDT_klines_5m.json").exists()
    assert list(d.glob("*.tmp")) == []
