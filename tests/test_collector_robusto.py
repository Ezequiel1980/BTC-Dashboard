"""
Robustez del collector del mapa (revisión 14/12): lo que falla tiene que verse, y no puede borrar lo acumulado.

  1. Un liq_state.json ilegible NO reinicia el scorecard: se restaura del .bak o se aborta el ciclo, conservando una copia.
  2. Un fallo parcial de Binance (OI o klines) NO se publica como fresco: se sirve el caché marcado stale y el estado no se toca.
  3. El render no estampa fecha de ahora sobre datos viejos del modelo.
  4. Una muestra de OI en cero no rompe `construir` (escala 0 -> división por cero): se trata como muestra faltante.

Nada de esto cambia la salida del modelo con datos sanos (ver tests/test_modelo_cache.py).
"""
import json
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

import collector as C  # noqa: E402
import liq_pools_eventos as L  # noqa: E402
import liq_pools_eventos_render as R  # noqa: E402


@pytest.fixture
def datos(tmp_path, monkeypatch):
    for nombre in ("STATE_PATH", "CACHE_PATH", "OUTPUT_PATH"):
        monkeypatch.setattr(C, nombre, tmp_path / Path(str(getattr(C, nombre))).name)
    return tmp_path


def _estado_bueno():
    return {"cohorts": [{"k": 1}], "retired": [], "last_kline_ts": 5, "pending_evaluations": [],
            "scorecard": [{"id": 1, "resuelto": True}, {"id": 2, "resuelto": True}]}


# --- 1. estado ilegible ---------------------------------------------------------------------------------

def test_estado_ausente_arranca_vacio_sin_error(datos):
    st = C.load_state()
    assert st["scorecard"] == [] and st["cohorts"] == []


def test_estado_sano_se_lee_y_deja_respaldo(datos):
    C.STATE_PATH.write_text(json.dumps(_estado_bueno()))
    st = C.load_state()
    assert len(st["scorecard"]) == 2
    bak = C.STATE_PATH.with_suffix(".json.bak")
    assert json.loads(bak.read_text())["scorecard"] == _estado_bueno()["scorecard"]


def test_estado_ilegible_se_restaura_del_respaldo_sin_perder_el_scorecard(datos):
    C.STATE_PATH.write_text(json.dumps(_estado_bueno()))
    C.load_state()                                   # deja el .bak
    C.STATE_PATH.write_text('{"cohorts": [')          # corrupto a mitad de escritura
    st = C.load_state()
    assert len(st["scorecard"]) == 2
    assert list(datos.glob("liq_state.json.ilegible-*")), "tiene que guardar copia del archivo roto"


def test_estado_ilegible_sin_respaldo_aborta_y_conserva_el_archivo(datos):
    C.STATE_PATH.write_text('{"cohorts": [')
    with pytest.raises(C.EstadoIlegible):
        C.load_state()
    assert C.STATE_PATH.read_text() == '{"cohorts": ['
    assert list(datos.glob("liq_state.json.ilegible-*"))


def test_estado_vacio_de_cero_bytes_no_cuenta_como_ausente(datos):
    C.STATE_PATH.write_text("")                      # disco lleno: archivo truncado
    with pytest.raises(C.EstadoIlegible):
        C.load_state()


# --- 2. fallo parcial / estado ilegible dentro del ciclo -------------------------------------------------

def _preparar_ciclo(monkeypatch, datos, oi="ok", klines="ok"):
    import pandas as pd
    cache = {"timestamp": "2026-12-14T10:00:00Z", "price": 1.0, "stale": False, "pools": {"x10": []}}
    C.CACHE_PATH.write_text(json.dumps(cache))
    C.STATE_PATH.write_text(json.dumps(_estado_bueno()))
    monkeypatch.setattr(C, "fetch_current_price", lambda: 100.0)
    vacio = pd.DataFrame({"timestamp": [], "open_interest": [], "open_interest_value": []})
    monkeypatch.setattr(C, "fetch_open_interest_history", lambda *a, **k: None if oi is None else vacio)
    monkeypatch.setattr(C, "fetch_klines", lambda *a, **k: None if klines is None else pd.DataFrame())
    llamado = {"n": 0}

    def no_deberia(*a, **k):
        llamado["n"] += 1
        raise AssertionError("el ciclo siguió adelante con datos incompletos")
    monkeypatch.setattr(C, "fetch_funding_rate", no_deberia)
    return llamado


@pytest.mark.parametrize("oi,klines", [(None, "ok"), ("ok", None), (None, None)])
def test_fallo_parcial_de_binance_sirve_cache_stale_y_no_toca_el_estado(monkeypatch, datos, oi, klines):
    _preparar_ciclo(monkeypatch, datos, oi=oi, klines=klines)
    antes = C.STATE_PATH.read_bytes()
    C.collect_and_compute()
    salida = json.loads(C.OUTPUT_PATH.read_text())
    assert salida["stale"] is True
    assert salida["timestamp"] == "2026-12-14T10:00:00Z", "no puede llevar la fecha de ahora"
    assert C.STATE_PATH.read_bytes() == antes


def test_fallo_parcial_sin_cache_no_publica_nada(monkeypatch, datos):
    _preparar_ciclo(monkeypatch, datos, oi=None)
    C.CACHE_PATH.unlink()
    C.collect_and_compute()
    assert not C.OUTPUT_PATH.exists()


def test_ciclo_con_estado_ilegible_no_lo_pisa(monkeypatch, datos):
    _preparar_ciclo(monkeypatch, datos)
    C.STATE_PATH.write_text('{"cohorts": [')
    import pandas as pd
    monkeypatch.setattr(C, "fetch_open_interest_history", lambda *a, **k: pd.DataFrame(
        {"timestamp": [], "open_interest": [], "open_interest_value": []}))
    monkeypatch.setattr(C, "fetch_funding_rate", lambda *a, **k: 0.0)
    C.collect_and_compute()
    assert C.STATE_PATH.read_text() == '{"cohorts": ['
    assert json.loads(C.OUTPUT_PATH.read_text())["stale"] is True


# --- 3. el render no rejuvenece al modelo ----------------------------------------------------------------

def _correr_render(monkeypatch, tmp_path, d):
    monkeypatch.setattr(R, "DATA_DIR", tmp_path)
    monkeypatch.setattr(R, "BITACORA_IMAN", tmp_path / "iman.jsonl")
    monkeypatch.setattr(R, "_cargar", lambda s: d)
    monkeypatch.setattr(R, "_pools_con_vida", lambda x: [])
    monkeypatch.setattr(R, "escala_absoluta", lambda *a, **k: {})
    monkeypatch.setattr(R, "construir", lambda *a, **k: {
        "times": [], "acumulados": {}, "paredes": {"arriba": [], "abajo": []},
        "totales_lado_nivel": {}, "segments": {}, "pools_en_ventana": 0})
    return R.correr("BTCUSDT")


def test_el_render_conserva_la_fecha_del_modelo(monkeypatch, tmp_path):
    out = _correr_render(monkeypatch, tmp_path, {"precio": 1.0, "metricas": {}, "generado_at": "2026-12-13T01:02:03Z"})
    assert out["generado_at"] == "2026-12-13T01:02:03Z"
    assert out["renderizado_at"] > out["generado_at"]
    assert json.loads((tmp_path / "liq_eventos_mapa_BTCUSDT.json").read_text())["generado_at"] == "2026-12-13T01:02:03Z"


def test_sin_fecha_en_el_modelo_el_render_usa_la_de_ahora(monkeypatch, tmp_path):
    out = _correr_render(monkeypatch, tmp_path, {"precio": 1.0, "metricas": {}})
    assert out["generado_at"] == out["renderizado_at"]


# --- 4. OI en cero -----------------------------------------------------------------------------------------

def _velas_y_oi(n=120, cero_en=None):
    t0 = 1_700_000_000_000 // 300_000 * 300_000
    velas, oi = [], {}
    precio = 60_000.0
    for i in range(n):
        t = t0 + i * 300_000
        c = precio * (1 + 0.0004 * ((i % 7) - 3))
        velas.append([t, f"{precio:.2f}", f"{max(precio, c) * 1.0003:.2f}", f"{min(precio, c) * 0.9997:.2f}", f"{c:.2f}",
                      "10.0", t + 299_999, f"{10 * c:.2f}", 100, "5.0", f"{5 * c:.2f}", "0"])
        oi[t] = 50_000.0 + 40.0 * ((i * 37) % 11) - 200 * (i % 5 == 0)
        precio = c
    if cero_en is not None:
        oi[velas[cero_en][0]] = 0.0
    return velas, oi


def _construir(monkeypatch, velas, oi):
    monkeypatch.setattr(L, "klines_5m", lambda *a, **k: velas)
    monkeypatch.setattr(L, "oi_hist", lambda *a, **k: oi)
    monkeypatch.setattr(L, "ls_ratio", lambda *a, **k: {})
    monkeypatch.setattr(L, "subprecios_1m", lambda *a, **k: {})
    return L.construir("BTCUSDT", dias=1)


def test_una_muestra_de_oi_en_cero_no_rompe_el_modelo(monkeypatch):
    velas, oi = _velas_y_oi(cero_en=60)
    assert _construir(monkeypatch, velas, oi) is not None


def test_una_muestra_en_cero_equivale_a_una_muestra_faltante(monkeypatch):
    velas, oi_cero = _velas_y_oi(cero_en=60)
    _, oi_sano = _velas_y_oi()
    oi_faltante = dict(oi_sano)
    del oi_faltante[velas[60][0]]
    a = _construir(monkeypatch, velas, oi_cero)
    b = _construir(monkeypatch, velas, oi_faltante)
    for r in (a, b):
        r.pop("generado_at", None)
    assert json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


def test_el_primer_oi_en_cero_tampoco_rompe(monkeypatch):
    velas, oi = _velas_y_oi(cero_en=0)
    assert _construir(monkeypatch, velas, oi) is not None


# --- 5. los barridos cubren la ventana más larga que se dibuja ---------------------------------------------

def test_los_barridos_guardados_cubren_la_ventana_del_1d():
    assert L.BARRIDOS_VENTANA_H >= max(R.VENTANAS_H.values()) + 24


def test_un_barrido_de_25_dias_se_guarda_y_uno_de_30_no(monkeypatch):
    import time
    ahora = int(time.time() * 1000)
    def muerto(h):
        return {"precio": 60_000.0, "lado": "long", "nivel": "x10", "nacido_en": ahora - (h + 5) * 3600_000,
                "muerto_en": ahora - h * 3600_000, "velas_vivo": 10, "notional_usd": 1000.0}
    solo_600 = L._agrupar_barridos([muerto(600)], 60_000.0)
    solo_720 = L._agrupar_barridos([muerto(720)], 60_000.0)
    assert len(solo_600) == 1, "un barrido de 25 días tiene que guardarse"
    assert solo_720 == [], "uno de 30 días no entra en ninguna ventana"
