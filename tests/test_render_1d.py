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
    assert R.VENTANAS_H_BASE["5m"] == 12 and R.VENTANAS_H["4h"] == 480
    assert R.PASO_MIN["4h"] == 240 and R.CELDA_PCT_POR_TF["4h"] == 0.0015 and R.RANGO_VISTA_POR_TF["4h"] == 0.05


def test_la_bitacora_del_iman_sigue_con_los_cuatro_de_siempre(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "BITACORA_IMAN", tmp_path / "iman.jsonl")
    tfs = {tf: {"acumulados": {}} for tf in R.VENTANAS_H}
    R._anotar_iman("BTCUSDT", 100.0, tfs)
    import json
    fila = json.loads((tmp_path / "iman.jsonl").read_text().splitlines()[0])
    assert "1d" not in fila and all(tf in fila for tf in R.TF_BITACORA)


# --- Ventana ancha de 1h (2026-11-22): se dibuja más historia, lo que se mide no cambia ---

def test_1h_dibuja_20_dias_pero_la_escala_de_color_sigue_en_120_h():
    assert R.VENTANAS_H["1h"] == 480 == R.VENTANAS_H["4h"]
    assert R.VENTANAS_H_ESCALA["1h"] == R.VENTANA_1H_BASE_H == 120
    assert R.VENTANAS_H_ESCALA["4h"] == 480 and R.VENTANAS_H_ESCALA["5m"] == 12 and R.VENTANAS_H_ESCALA["15m"] == 36


def test_con_ventana_ancha_acumulados_y_paredes_salen_de_la_ventana_base(tmp_path, monkeypatch):
    llamadas = []

    def falso_construir(symbol, tf, d=None, pools=None, ventana_h=None, rango_pct=None):
        llamadas.append((tf, ventana_h, rango_pct))
        ancho = ventana_h is None
        return {"times": ["ancha"] if ancho else ["base"], "acumulados": {"de": "ancha" if ancho else "base"},
                "paredes": {"arriba": [], "abajo": [], "de": "ancha" if ancho else "base"},
                "totales_lado_nivel": {"de": "ancha" if ancho else "base"},
                "segments": {}, "pools_en_ventana": 0}

    monkeypatch.setattr(R, "DATA_DIR", tmp_path)
    monkeypatch.setattr(R, "BITACORA_IMAN", tmp_path / "iman.jsonl")
    monkeypatch.setattr(R, "_cargar", lambda s: {"precio": 100.0, "metricas": {}})
    monkeypatch.setattr(R, "_pools_con_vida", lambda d: [])
    monkeypatch.setattr(R, "escala_absoluta", lambda *a, **k: {})
    monkeypatch.setattr(R, "construir", falso_construir)
    monkeypatch.setattr(R, "VENTANAS_H", {**R.VENTANAS_H, "1h": 480})

    out = R.correr("BTCUSDT")
    h1 = out["timeframes"]["1h"]
    assert h1["times"] == ["ancha"]                       # se dibuja con la ventana ancha
    assert h1["acumulados"] == {"de": "base"}              # lo medido, con la de siempre
    assert h1["paredes"]["de"] == "base"
    assert h1["totales_lado_nivel"] == {"de": "base"}
    assert ("1h", R.VENTANA_1H_BASE_H, R.RANGO_PCT) in llamadas
    # 1h y 4h hacen la pasada base (ventana y/o rango ancho); 5m, 15m y 1d no
    # 5m, 15m, 1h y 4h hacen la pasada base (ventana y/o rango ancho); 1d no
    assert sorted(t for t, v, r in llamadas if v is not None) == ["15m", "1h", "4h", "5m"]
    # el imán de 5m y 15m sigue midiéndose con la pasada base (±20%): sin acumulados_ancho
    assert "acumulados_ancho" not in out["timeframes"]["5m"] and "acumulados_ancho" in out["timeframes"]["1h"]


def test_sin_ventana_ancha_no_hay_pasada_extra(tmp_path, monkeypatch):
    llamadas = []

    def falso_construir(symbol, tf, d=None, pools=None, ventana_h=None, rango_pct=None):
        llamadas.append((tf, ventana_h))
        return {"times": [], "acumulados": {}, "paredes": {"arriba": [], "abajo": []}, "segments": {},
                "pools_en_ventana": 0}

    monkeypatch.setattr(R, "DATA_DIR", tmp_path)
    monkeypatch.setattr(R, "BITACORA_IMAN", tmp_path / "iman.jsonl")
    monkeypatch.setattr(R, "_cargar", lambda s: {"precio": 100.0, "metricas": {}})
    monkeypatch.setattr(R, "_pools_con_vida", lambda d: [])
    monkeypatch.setattr(R, "escala_absoluta", lambda *a, **k: {})
    monkeypatch.setattr(R, "construir", falso_construir)
    monkeypatch.setattr(R, "VENTANAS_H", dict(R.VENTANAS_H_BASE))
    monkeypatch.setattr(R, "RANGO_PCT_POR_TF", {tf: R.RANGO_PCT for tf in R.VENTANAS_H})
    R.correr("BTCUSDT")
    assert all(v is None for _, v in llamadas)


def test_se_dibuja_hasta_60_por_ciento_salvo_el_1d_que_sigue_en_20():
    assert R.RANGO_PCT == 0.20
    assert R.RANGO_PCT_POR_TF == {"5m": 0.60, "15m": 0.60, "1h": 0.60, "4h": 0.60, "1d": 0.20}
    assert R.VENTANAS_H["5m"] == 72 and R.VENTANAS_H["15m"] == 240
    assert set(R.RANGO_PCT_POR_TF) == set(R.VENTANAS_H)


# --- El imán incluye los pools lejanos (2026-11-22) ---

def test_la_bitacora_del_iman_usa_las_acumulaciones_anchas_y_se_etiqueta_v2(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(R, "BITACORA_IMAN", tmp_path / "iman.jsonl")
    cerca = {"short": [{"precio": 101.0, "notional": 10.0, "acumulado": 10.0}], "long": []}
    lejos = {"short": [{"precio": 101.0, "notional": 10.0, "acumulado": 10.0},
                       {"precio": 140.0, "notional": 1000.0, "acumulado": 1010.0}], "long": []}
    tfs = {tf: {"acumulados": cerca, "rango_pct": 20.0} for tf in R.VENTANAS_H}
    tfs["1h"] = {"acumulados": cerca, "acumulados_ancho": lejos, "rango_pct": 60.0}
    R._anotar_iman("BTCUSDT", 100.0, tfs)
    fila = json.loads((tmp_path / "iman.jsonl").read_text().splitlines()[0])
    assert fila["iman_v"] == 2
    assert fila["iman_rango_pct"]["1h"] == 60.0 and fila["iman_rango_pct"]["5m"] == 20.0
    # el pool lejano sube el pull_up de 1h; 5m (sin acumulados_ancho) no cambia
    assert fila["1h"]["pull_up"] > fila["5m"]["pull_up"]
    assert fila["5m"]["pull_up"] == R.iman(cerca, 100.0)["pull_up"]
    assert fila["1h"]["pull_up"] == R.iman(lejos, 100.0)["pull_up"]


def test_con_ventana_ancha_el_json_trae_acumulados_ancho_y_los_medidos_siguen_en_base(tmp_path, monkeypatch):
    def falso_construir(symbol, tf, d=None, pools=None, ventana_h=None, rango_pct=None):
        ancha = ventana_h is None
        return {"times": [], "acumulados": {"de": "ancha" if ancha else "base"},
                "paredes": {"arriba": [], "abajo": []}, "totales_lado_nivel": {}, "segments": {},
                "pools_en_ventana": 0}

    monkeypatch.setattr(R, "DATA_DIR", tmp_path)
    monkeypatch.setattr(R, "BITACORA_IMAN", tmp_path / "iman.jsonl")
    monkeypatch.setattr(R, "_cargar", lambda s: {"precio": 100.0, "metricas": {}})
    monkeypatch.setattr(R, "_pools_con_vida", lambda d: [])
    monkeypatch.setattr(R, "escala_absoluta", lambda *a, **k: {})
    monkeypatch.setattr(R, "construir", falso_construir)
    out = R.correr("BTCUSDT")
    h1, m5 = out["timeframes"]["1h"], out["timeframes"]["5m"]
    assert h1["acumulados"] == {"de": "base"} and h1["acumulados_ancho"] == {"de": "ancha"}
    assert "acumulados_ancho" not in m5
