"""
tamano.dimensionar y la red de la liquidación: cuánto se arriesga y si el stop actúa antes que la liquidación.
Sin red: instrumentos y capital se simulan.
"""
import importlib

import pytest

from tests.test_bot import sin_red  # noqa: F401  (fixture: instrumentos de prueba)

CAP, MARGEN = 50_000.0, 2_500.0


@pytest.fixture
def tam(sin_red, monkeypatch):  # noqa: F811
    monkeypatch.delenv("BOT_RIESGO_PCT_CAPITAL", raising=False)
    monkeypatch.delenv("BOT_RIESGO_MAX_USD", raising=False)
    monkeypatch.delenv("BOT_APALANCAMIENTO", raising=False)
    monkeypatch.delenv("BOT_MULTIPLO_LIQUIDACION", raising=False)
    from signals import tamano, capital
    importlib.reload(tamano)
    monkeypatch.setattr(capital, "resumen", lambda *a, **k: {
        "ok": True, "capital_bot": CAP, "margen_por_trade": MARGEN})
    return tamano


def _senal(side="short", entry=100.0, stop=100.4, symbol="BTCUSDT"):
    from signals.modelo import Signal
    return Signal(symbol=symbol, setup="A", side=side, entry=entry, entry_type="limit",
                  stop=stop, targets=[entry - 1.2 if side == "short" else entry + 1.2], rr=3.0)


# ── dimensionar ────────────────────────────────────────────────────────────

def test_senal_valida_queda_dimensionada_y_sin_rechazos(tam):
    s = _senal()                                   # stop a 0,4%: el margen manda
    r = tam.dimensionar(s)
    assert r["ok"] and s.rechazos == []
    assert s.context["tamaño"] is r
    assert s.context["liquidacion"]["ok"]
    assert r["notional_usd"] == pytest.approx(7_500.0)          # 2.500 x 3
    assert r["riesgo_usd"] == pytest.approx(30.0, abs=0.1)      # 7.500 x 0,4%


def test_stop_ancho_achica_la_posicion_por_el_tope_de_riesgo(tam):
    s = _senal(stop=102.0)                         # stop a 2%: 55 / 0,02 = 2.750 < 7.500
    r = tam.dimensionar(s)
    assert r["ok"] and r["tope_riesgo_aplicado"]
    assert r["notional_usd"] == pytest.approx(2_750.0, abs=1.0)
    assert r["riesgo_usd"] <= 55.0 + 0.5
    assert s.rechazos == []


def test_nunca_agranda_por_encima_del_margen(tam):
    s = _senal(stop=100.05)                        # stop minúsculo: el tope daría un nocional enorme
    r = tam.dimensionar(s)
    assert r["ok"] and not r["tope_riesgo_aplicado"]
    assert r["notional_usd"] <= 7_500.0 + 0.01


def test_sin_capital_se_rechaza_con_motivo(tam, monkeypatch):
    from signals import capital
    monkeypatch.setattr(capital, "resumen", lambda *a, **k: {"ok": False, "motivo": "no se pudo leer el equity"})
    s = _senal()
    r = tam.dimensionar(s)
    assert not r["ok"]
    assert s.rechazos == ["tamaño: sin capital: no se pudo leer el equity"]
    assert "liquidacion" not in s.context           # no se validó la liquidación sin tamaño


def test_stop_igual_a_la_entrada_se_rechaza(tam):
    s = _senal(stop=100.0)
    assert not tam.dimensionar(s)["ok"]
    assert "stop en el precio de entrada" in s.rechazos[0]


def test_simbolo_inexistente_se_rechaza(tam):
    s = _senal(symbol="XXXUSDT")
    assert not tam.dimensionar(s)["ok"]
    assert "no está en Bybit linear" in s.rechazos[0]


def test_minimo_del_exchange_mayor_al_permitido_no_sube_al_minimo(tam):
    # 1 USD de margen x 3 = 3 USD de nocional = 0,00003 BTC, muy por debajo del mínimo de 0,001.
    r = tam.calcular(100_000.0, 108_000.0, "BTCUSDT", margen_usd=1.0, capital_bot=CAP, riesgo_max_usd=0)
    assert not r["ok"] and "mínimo del exchange" in r["motivo"]
    assert "cantidad" not in r                      # no se opera "al mínimo" aunque exceda el 5%


def test_dimensionar_rechaza_cuando_no_llega_al_minimo(tam, monkeypatch):
    from signals import capital
    monkeypatch.setattr(capital, "resumen", lambda *a, **k: {"ok": True, "capital_bot": 100.0, "margen_por_trade": 1.0})
    s = _senal(entry=100_000.0, stop=100_400.0)
    assert not tam.dimensionar(s)["ok"]
    assert "mínimo del exchange" in s.rechazos[0] and s.rechazos[0].startswith("tamaño:")


def test_liquidacion_demasiado_cerca_rechaza_pero_conserva_el_tamano(tam, monkeypatch):
    monkeypatch.setenv("BOT_APALANCAMIENTO", "20")
    importlib.reload(tam)
    s = _senal(stop=100.7)                         # 20x: liquidación a ~4,6%, stop a 0,7% -> 6,6x: pasa
    assert tam.dimensionar(s)["ok"] and s.rechazos == []
    s2 = _senal(stop=101.8)                        # stop a 1,8% -> 2,5x < 3x
    r2 = tam.dimensionar(s2)
    assert r2["ok"]                                # el tamaño se calculó
    assert s2.context["liquidacion"]["ok"] is False
    assert len(s2.rechazos) == 1 and "sólo" in s2.rechazos[0] and "se pide 3" in s2.rechazos[0]


def test_no_pisa_rechazos_anteriores(tam):
    s = _senal(stop=100.0)
    s.rechazar("otro motivo")
    tam.dimensionar(s)
    assert s.rechazos[0] == "otro motivo" and len(s.rechazos) == 2


# ── tope como % del capital (bot real) ─────────────────────────────────────

def test_tope_por_porcentaje_del_capital_manda_sobre_el_fijo(tam, monkeypatch):
    monkeypatch.setenv("BOT_RIESGO_PCT_CAPITAL", "0.1")     # 0,1% de 50.000 = 50 USD
    importlib.reload(tam)
    r = tam.calcular(100.0, 102.0, "BTCUSDT", margen_usd=MARGEN, capital_bot=CAP)
    assert r["ok"] and r["tope_riesgo_aplicado"]
    assert r["riesgo_objetivo_usd"] == pytest.approx(50.0)
    assert r["riesgo_usd"] <= 50.0 + 0.5
    # escala con el capital: el mismo % sobre una cuenta de la mitad arriesga la mitad
    r2 = tam.calcular(100.0, 102.0, "BTCUSDT", margen_usd=MARGEN, capital_bot=CAP / 2)
    assert r2["riesgo_objetivo_usd"] == pytest.approx(25.0)


def test_riesgo_max_explicito_ignora_el_porcentaje(tam, monkeypatch):
    monkeypatch.setenv("BOT_RIESGO_PCT_CAPITAL", "0.1")
    importlib.reload(tam)
    r = tam.calcular(100.0, 102.0, "BTCUSDT", margen_usd=MARGEN, capital_bot=CAP, riesgo_max_usd=20)
    assert r["riesgo_objetivo_usd"] == 20


# ── liquidación ────────────────────────────────────────────────────────────

def test_precio_de_liquidacion_largo_y_corto(tam):
    # 3x, MMR 0,4%: largo = 100 x (1 - 1/3 + 0,004); corto = 100 x (1 + 1/3 - 0,004)
    assert tam.precio_liquidacion(100.0, "long") == pytest.approx(67.0667, abs=1e-3)
    assert tam.precio_liquidacion(100.0, "short") == pytest.approx(132.9333, abs=1e-3)
    assert tam.precio_liquidacion(100.0, "long", apalancamiento=10) == pytest.approx(90.4, abs=1e-6)
    assert tam.precio_liquidacion(100.0, "long", apalancamiento=0.0) == pytest.approx(67.0667, abs=1e-3)


def test_liquidacion_exige_el_multiplo_justo(tam):
    # 10x: liquidación a 9,6% -> con stop a 3,2% el múltiplo es 3,0 (límite: pasa); a 3,3% no.
    ok = tam.validar_liquidacion(100.0, 103.2, "short", apalancamiento=10)
    assert ok["ok"] and ok["multiplo"] == pytest.approx(3.0, abs=0.01)
    no = tam.validar_liquidacion(100.0, 103.3, "short", apalancamiento=10)
    assert not no["ok"] and "sólo" in no["motivo"]


def test_liquidacion_con_stop_en_la_entrada(tam):
    assert not tam.validar_liquidacion(100.0, 100.0, "long")["ok"]
