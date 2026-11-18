"""
Mapa de liquidaciones en 1D (2026-11-18): el generador del dibujo tiene que traer el timeframe diario completo en cada tabla
y no tiene que tocar la bitácora del imán, que es una serie que se está midiendo con los cuatro timeframes de siempre.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import liq_pools_eventos_render as R  # noqa: E402


def test_el_1d_esta_en_todas_las_tablas_por_timeframe():
    for tabla in (R.VENTANAS_H, R.PASO_MIN, R.CELDA_PCT_POR_TF, R.RANGO_VISTA_POR_TF):
        assert "1d" in tabla
    assert set(R.VENTANAS_H) == set(R.PASO_MIN) == set(R.CELDA_PCT_POR_TF) == set(R.RANGO_VISTA_POR_TF)


def test_el_1d_son_28_columnas_diarias_y_celdas_mas_gruesas_que_en_4h():
    assert R.PASO_MIN["1d"] == 1440 and R.VENTANAS_H["1d"] == 28 * 24
    assert R.VENTANAS_H["1d"] * 60 // R.PASO_MIN["1d"] == 28
    assert R.CELDA_PCT_POR_TF["1d"] > R.CELDA_PCT_POR_TF["4h"] > R.CELDA_PCT_POR_TF["1h"]


def test_los_timeframes_viejos_no_cambian_de_valor():
    assert R.VENTANAS_H["5m"] == 12 and R.VENTANAS_H["4h"] == 480
    assert R.PASO_MIN["4h"] == 240 and R.CELDA_PCT_POR_TF["4h"] == 0.0015 and R.RANGO_VISTA_POR_TF["4h"] == 0.05


def test_la_bitacora_del_iman_sigue_con_los_cuatro_de_siempre(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "BITACORA_IMAN", tmp_path / "iman.jsonl")
    tfs = {tf: {"acumulados": {}} for tf in R.VENTANAS_H}
    R._anotar_iman("BTCUSDT", 100.0, tfs)
    import json
    fila = json.loads((tmp_path / "iman.jsonl").read_text().splitlines()[0])
    assert "1d" not in fila and all(tf in fila for tf in R.TF_BITACORA)
