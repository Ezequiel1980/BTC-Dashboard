"""Instancia paralela del bot real: portón anulado, riesgo como % del capital y hash sin cambios para el demo."""
import importlib

import pytest


def _recargar(monkeypatch, modulo, **env):
    for k, v in env.items():
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, v)
    return importlib.reload(importlib.import_module(modulo))


@pytest.fixture(autouse=True)
def _restaurar(monkeypatch):
    yield
    monkeypatch.undo()
    for m in ("execution.modos", "signals.tamano", "execution.config_version"):
        try:
            importlib.reload(importlib.import_module(m))
        except Exception:  # noqa: BLE001
            pass


def test_mainnet_sin_override_aplica_el_porton(monkeypatch, tmp_path):
    m = _recargar(monkeypatch, "execution.modos", BYBIT_ENV="mainnet", BOT_GATING_OVERRIDE=None, LIQ_DATA_DIR=str(tmp_path))
    assert m.gating_aplica() is True
    assert m.resumen()["gating_activo"] is True and m.resumen()["gating_anulado"] is False


def test_override_anula_el_porton_y_se_ve_en_el_resumen(monkeypatch, tmp_path):
    m = _recargar(monkeypatch, "execution.modos", BYBIT_ENV="mainnet", BOT_GATING_OVERRIDE="1", LIQ_DATA_DIR=str(tmp_path))
    assert m.gating_aplica() is False
    assert m.resumen()["gating_anulado"] is True
    assert m.revisar_degradacion() == []
    # setup A en LIVE ejecuta de verdad, sin pasar por el scorecard
    assert m.fijar_modo("A", "LIVE", "prueba")["ok"] is True
    r = m.puede_ejecutar("A")
    assert r["ejecutar"] and r["modo"] == "LIVE" and r["real"] is True and r["entorno"] == "mainnet"


def test_demo_no_cambia(monkeypatch, tmp_path):
    m = _recargar(monkeypatch, "execution.modos", BYBIT_ENV="demo", BOT_GATING_OVERRIDE=None, LIQ_DATA_DIR=str(tmp_path))
    assert m.gating_aplica() is False
    assert m.resumen()["gating_anulado"] is False


def test_riesgo_pct_del_capital_escala_con_el_capital(monkeypatch):
    t = _recargar(monkeypatch, "signals.tamano", BOT_RIESGO_PCT_CAPITAL="0.111")
    assert t.RIESGO_PCT_CAPITAL == pytest.approx(0.111)
    # Con el mismo stop, 10x el capital => ~10x el nocional por riesgo (mientras manda el tope y no el margen)
    chico = _calc(t, 1_000.0, 1_000.0, monkeypatch)       # margen alto: manda el tope de riesgo
    grande = _calc(t, 10_000.0, 10_000.0, monkeypatch)
    assert chico["riesgo_objetivo_usd"] == pytest.approx(1.11)
    assert grande["riesgo_objetivo_usd"] == pytest.approx(11.1)


def test_sin_pct_manda_el_tope_fijo(monkeypatch):
    t = _recargar(monkeypatch, "signals.tamano", BOT_RIESGO_PCT_CAPITAL=None, BOT_RIESGO_MAX_USD="55")
    r = _calc(t, 50_000.0, 50_000.0, monkeypatch)
    assert r["riesgo_objetivo_usd"] == pytest.approx(55.0)


def _calc(t, capital, margen, mp):
    from signals import bybit
    mp.setattr(bybit, "instrumentos", lambda: {"BTCUSDT": {"min_qty": 0.001, "qty_step": 0.001, "tick_size": 0.1,
                                              "max_leverage": 100, "estado": "Trading"}})
    mp.setattr(bybit, "redondear_cantidad", lambda q, s: round(q - (q % 0.001), 3) if q >= 0.001 else None)
    r = t.calcular(60_000.0, 59_700.0, "BTCUSDT", margen_usd=margen, capital_bot=capital)
    assert r["ok"], r
    return r


def test_hash_del_demo_no_incluye_las_claves_opcionales(monkeypatch):
    c = _recargar(monkeypatch, "execution.config_version", BOT_RIESGO_PCT_CAPITAL=None, BOT_GATING_OVERRIDE=None)
    v = c.valores()
    assert "BOT_RIESGO_PCT_CAPITAL" not in v and "BOT_GATING_OVERRIDE" not in v
    h_demo = c.hash_actual()
    c2 = _recargar(monkeypatch, "execution.config_version", BOT_RIESGO_PCT_CAPITAL="0.111")
    assert "BOT_RIESGO_PCT_CAPITAL" in c2.valores() and c2.hash_actual() != h_demo
