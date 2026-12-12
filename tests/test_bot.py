"""
Tests del LIQ-Bot. Lo que tiene que andar antes de que haya plata en juego.

Los cinco bloques que pidió la Fase 4:

    1. Dimensionamiento   el tamaño sale del riesgo, no del saldo
    2. Stop loss          ATR mínimo, lado correcto, R:R recalculado
    3. Kill switch        dispara, no se levanta solo, cuenta errores
    4. Reglas duras       cada una rechaza lo que tiene que rechazar
    5. Gating de LIVE     sin EDGE PROBABLE no hay mainnet

Todos corren sin red y sin credenciales: lo que consulta el exchange se
reemplaza por valores fijos. Un test que necesita internet para pasar no se
corre antes de cada deploy, y uno que no se corre no sirve.

    python -m pytest tests/test_bot.py -q
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(autouse=True)
def datos_aislados(monkeypatch):
    """
    Cada test corre contra un directorio de datos vacío.

    Sin esto, un test que dispara el kill switch dejaría el bot de verdad
    frenado — los módulos leen y escriben el mismo ~/liq-collector que
    producción.
    """
    with tempfile.TemporaryDirectory() as tmp:
        monkeypatch.setenv("LIQ_DATA_DIR", tmp)
        import importlib
        from execution import kill_switch, modos, ordenes
        for mod in (kill_switch, modos, ordenes):
            importlib.reload(mod)
        yield Path(tmp)


def señal_falsa(**kw):
    """Una señal mínima, en el formato que devuelve Signal.to_dict()."""
    base = {
        "symbol": "BTCUSDT", "setup": "A", "side": "short",
        "entry": 82514.7, "entry_type": "limit",
        "stop": 82891.7, "targets": [81163.7], "rr": 3.58,
        "model_version": "test",
        "confluences": [],
        "context": {"precio_actual": 82000.0, "basis": 0.0001,
                    "nivel_medido": True,
                    # Las claves son las que devuelve tamano.calcular().
                    "tamaño": {"ok": True, "cantidad": 0.005,
                               "riesgo_usd": 1.88, "riesgo_objetivo_usd": 2.0,
                               "notional_usd": 412.57, "margen_usd": 137.52}},
    }
    base.update(kw)
    return base


# ── 1. Dimensionamiento ────────────────────────────────────────────────────

@pytest.fixture
def sin_red(monkeypatch):
    """
    Reemplaza la consulta de instrumentos por un simbolo de prueba.

    Los tests no tocan la red: uno que necesita internet para pasar no se
    corre antes de cada deploy, y uno que no se corre no sirve de nada.
    """
    from signals import bybit
    monkeypatch.setattr(bybit, "instrumentos", lambda: {
        "BTCUSDT": {"min_qty": 0.001, "qty_step": 0.001, "tick_size": 0.1},
    })
    monkeypatch.setattr(bybit, "redondear_cantidad",
                        lambda c, s: round(c, 3) if round(c, 3) >= 0.001 else None)
    return bybit


# Capital y margen de prueba: 100.000 de equity, 50% para el bot, 5% de
# margen por trade. Con 3x eso da 7.500 de nocional.
CAPITAL_TEST = 50_000.0
MARGEN_TEST = 2_500.0


def test_el_margen_define_el_tamano(sin_red):
    """
    El tamano sale del margen por el apalancamiento, no del riesgo.

    Es la inversion del modelo anterior: antes se fijaba el riesgo en 2 USD y
    se derivaba el tamano; ahora se fija el margen en 5% del capital y el
    riesgo es lo que resulta.
    """
    from signals import tamano

    r = tamano.calcular(entrada=100.0, stop=98.0, symbol="BTCUSDT",
                        margen_usd=MARGEN_TEST, capital_bot=CAPITAL_TEST,
                        riesgo_max_usd=0)
    assert r["ok"], r
    # 2.500 de margen x 3x = 7.500 de nocional / 100 = 75 unidades.
    assert r["cantidad"] == pytest.approx(75.0)
    assert r["notional_usd"] == pytest.approx(7_500.0)
    assert r["margen_usd"] == pytest.approx(2_500.0)
    assert r["margen_pct_capital"] == pytest.approx(5.0)


def test_el_riesgo_es_consecuencia_del_stop(sin_red):
    """
    Con margen fijo, un stop al doble de distancia arriesga el doble.

    Es la consecuencia central del cambio de sizing y conviene tenerla fijada
    en un test: la cantidad NO cambia con la distancia al stop, asi que cada
    trade tiene su propio valor de 1R en USD. Sumar R deja de traducirse
    linealmente al P&L de la cuenta.
    """
    from signals import tamano
    cerca = tamano.calcular(entrada=100.0, stop=98.0, symbol="BTCUSDT",
                            margen_usd=MARGEN_TEST, capital_bot=CAPITAL_TEST,
                        riesgo_max_usd=0)
    lejos = tamano.calcular(entrada=100.0, stop=96.0, symbol="BTCUSDT",
                            margen_usd=MARGEN_TEST, capital_bot=CAPITAL_TEST,
                        riesgo_max_usd=0)

    # Misma cantidad: el margen es el mismo.
    assert cerca["cantidad"] == lejos["cantidad"]
    # Y el doble de riesgo, porque el stop esta al doble de distancia.
    assert lejos["riesgo_usd"] == pytest.approx(2 * cerca["riesgo_usd"])
    # 7.500 x 2% = 150 USD, que es 0,3% de 50.000.
    assert cerca["riesgo_usd"] == pytest.approx(150.0)
    assert cerca["riesgo_pct_capital"] == pytest.approx(0.3)


# ── 1b. El tope de riesgo ──────────────────────────────────────────────────
#
# Medido el 2026-10-31: con margen fijo, 1R valia de $38 a $109 segun la
# distancia al stop, y un +3R en BTC y un -1R en ETH ya no eran comparables en
# dolares. El tope hace que un stop ancho achique la posicion.

def test_el_tope_achica_la_posicion_cuando_el_stop_es_ancho(sin_red):
    """Un stop a 2% con 7.500 de nocional arriesgaria 150: el tope lo baja a 55."""
    from signals import tamano
    r = tamano.calcular(entrada=100.0, stop=98.0, symbol="BTCUSDT",
                        margen_usd=MARGEN_TEST, capital_bot=CAPITAL_TEST,
                        riesgo_max_usd=55.0)
    assert r["ok"], r
    assert r["tope_riesgo_aplicado"] is True
    assert r["riesgo_usd"] <= 55.0
    # 55 / 2% = 2.750 de nocional / 100 = 27,5 unidades, no las 75 del margen.
    assert r["cantidad"] == pytest.approx(27.5, abs=0.01)
    assert r["riesgo_objetivo_usd"] == 55.0


def test_el_tope_no_toca_un_stop_corto(sin_red):
    """
    Nunca agranda la posicion: con un stop corto manda el margen, como antes.

    Un stop a 0,2% con 7.500 de nocional arriesga 15 USD, bien por debajo de
    55. El tope tendria que dejar esa posicion exactamente como estaba.
    """
    from signals import tamano
    con = tamano.calcular(entrada=100.0, stop=99.8, symbol="BTCUSDT",
                          margen_usd=MARGEN_TEST, capital_bot=CAPITAL_TEST,
                          riesgo_max_usd=55.0)
    sin = tamano.calcular(entrada=100.0, stop=99.8, symbol="BTCUSDT",
                          margen_usd=MARGEN_TEST, capital_bot=CAPITAL_TEST,
                          riesgo_max_usd=0)
    assert con["tope_riesgo_aplicado"] is False
    assert con["cantidad"] == sin["cantidad"]
    assert con["riesgo_usd"] == sin["riesgo_usd"]


def test_con_tope_dos_stops_distintos_cuestan_lo_mismo(sin_red):
    """
    Lo que se queria: un stop a 1% y uno a 4% arriesgan lo mismo en dolares.

    Sin tope el segundo arriesgaba el cuádruple. Con tope, mientras el stop sea
    lo bastante ancho como para que mande el tope, 1R vale lo mismo en los dos.
    """
    from signals import tamano
    a = tamano.calcular(entrada=100.0, stop=99.0, symbol="BTCUSDT",
                        margen_usd=MARGEN_TEST, capital_bot=CAPITAL_TEST,
                        riesgo_max_usd=55.0)
    b = tamano.calcular(entrada=100.0, stop=96.0, symbol="BTCUSDT",
                        margen_usd=MARGEN_TEST, capital_bot=CAPITAL_TEST,
                        riesgo_max_usd=55.0)
    assert a["riesgo_usd"] == pytest.approx(b["riesgo_usd"], abs=0.5)
    assert b["cantidad"] < a["cantidad"]


def test_el_tope_nunca_supera_el_margen_del_5_por_ciento(sin_red):
    """El 5% sigue siendo techo duro: el tope solo puede achicar, no agrandar."""
    from signals import tamano
    for stop in (99.9, 99.0, 98.0, 95.0):
        r = tamano.calcular(entrada=100.0, stop=stop, symbol="BTCUSDT",
                            margen_usd=MARGEN_TEST, capital_bot=CAPITAL_TEST,
                            riesgo_max_usd=55.0)
        assert r["ok"], r
        assert r["margen_pct_capital"] <= 5.0 + 1e-9
        assert r["riesgo_usd"] <= 55.0 + 1e-9 or r["tope_riesgo_aplicado"] is False


def test_el_rechazo_por_minimo_dice_que_fue_el_tope(sin_red):
    """Si el tope deja la posicion bajo el minimo del exchange, se explica."""
    from signals import tamano
    # Short a 100k con stop a 250k (150%): 55 / 1,5 = 36,7 USD de nocional,
    # o 0,00037 BTC, bien bajo el minimo de 0,001. Hace falta ir tan lejos
    # porque el redondeo del simulador `sin_red` es al mas cercano: con 55 USD
    # (0,00055 BTC) daba 0,001 y pasaba el minimo.
    r = tamano.calcular(entrada=100_000.0, stop=250_000.0, symbol="BTCUSDT",
                        margen_usd=MARGEN_TEST, capital_bot=CAPITAL_TEST,
                        riesgo_max_usd=55.0)
    assert not r["ok"]
    assert "tope de riesgo" in r["motivo"]


def test_la_cantidad_se_redondea_hacia_abajo(sin_red):
    """
    El redondeo hacia abajo deja el margen real por debajo del objetivo.

    Nunca por encima: pasarse del 5% para "aprovechar" el step seria operar
    mas grande de lo decidido.
    """
    from signals import tamano
    r = tamano.calcular(entrada=33_333.0, stop=32_000.0, symbol="BTCUSDT",
                        margen_usd=MARGEN_TEST, capital_bot=CAPITAL_TEST,
                        riesgo_max_usd=0)
    assert r["ok"], r
    assert r["margen_usd"] <= r["margen_objetivo_usd"]
    assert r["margen_pct_capital"] <= 5.0


def test_minimo_del_exchange_mayor_al_nocional_se_rechaza(sin_red):
    """
    Si el minimo del exchange supera el nocional que permite el 5%, no se
    opera. No se sube al minimo: el limite es el limite.
    """
    from signals import tamano
    # Con 1 USD de margen, el nocional es 3 USD: menos que 0,001 BTC.
    r = tamano.calcular(entrada=100_000.0, stop=98_000.0, symbol="BTCUSDT",
                        margen_usd=1.0, capital_bot=20.0, riesgo_max_usd=0)
    assert not r["ok"]
    assert "exchange" in r["motivo"]


def test_sin_capital_no_se_dimensiona(sin_red, monkeypatch):
    """
    Si no se pudo leer el equity, la senal se rechaza.

    El fallback obvio --usar el ultimo capital conocido-- abriria posiciones
    calculadas contra un equity que ya no existe, y eso es exactamente lo que
    no se quiere cuando la API del exchange esta rara.
    """
    from signals import capital, tamano
    monkeypatch.setattr(capital, "resumen",
                        lambda *a, **k: {"ok": False, "motivo": "API caida"})
    r = tamano.calcular(entrada=100.0, stop=98.0, symbol="BTCUSDT")
    assert not r["ok"]
    assert "sin capital" in r["motivo"]


def test_stop_pegado_a_la_entrada_no_da_tamano_infinito(sin_red):
    """Distancia cero al stop tiene que fallar, no dividir por cero."""
    from signals import tamano
    r = tamano.calcular(entrada=100.0, stop=100.0, symbol="BTCUSDT",
                        margen_usd=MARGEN_TEST, capital_bot=CAPITAL_TEST,
                        riesgo_max_usd=0)
    assert not r["ok"]


def test_el_capital_es_la_mitad_del_equity(monkeypatch):
    """Modo anterior (BOT_BASE_CAPITAL=equity_total): capital del bot = totalEquity x BOT_CAPITAL_PCT."""
    monkeypatch.setenv("BOT_BASE_CAPITAL", "equity_total")
    monkeypatch.setenv("BOT_CAPITAL_PCT", "0.50")
    monkeypatch.setenv("BOT_MARGEN_POR_TRADE_PCT", "0.05")
    import importlib
    from signals import bybit_auth, capital
    importlib.reload(capital)

    monkeypatch.setattr(bybit_auth, "saldo", lambda *a, **k: {
        "ok": True, "equity_total": 100_000.0, "monedas": {}})
    capital._CACHE.clear()

    assert capital.equity_total() == 100_000.0
    assert capital.capital_del_bot() == 50_000.0
    assert capital.margen_por_trade() == 2_500.0


def _recargar_capital(monkeypatch, **env):
    import importlib
    from signals import capital
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    importlib.reload(capital)
    capital._CACHE.clear()
    return capital


def _billetera(monkeypatch, usdt_saldo, usdt_equity=None, btc_usd=72_966.0, total=None):
    from signals import bybit_auth
    usdt_equity = usdt_saldo if usdt_equity is None else usdt_equity
    total = total if total is not None else usdt_equity + btc_usd + 2_000.0 + 50_000.0
    monkeypatch.setattr(bybit_auth, "saldo", lambda *a, **k: {
        "ok": True, "equity_total": total,
        "monedas": {"USDT": {"saldo": usdt_saldo, "equity": usdt_equity, "usd": usdt_saldo},
                    "BTC": {"saldo": 1.0, "equity": 1.0, "usd": btc_usd}}})


def test_el_capital_es_el_saldo_en_usdt_por_defecto(monkeypatch):
    """Desde la v6: capital = saldo en USDT (100%) y margen por trade = 10% de ese capital."""
    capital = _recargar_capital(monkeypatch)
    _billetera(monkeypatch, usdt_saldo=49_585.29)
    assert capital.BASE_CAPITAL == "usdt"
    assert capital.capital_del_bot() == pytest.approx(49_585.29)
    assert capital.margen_por_trade() == pytest.approx(4_958.529)


def test_el_precio_del_btc_no_cambia_el_capital_ni_el_tamano(monkeypatch):
    capital = _recargar_capital(monkeypatch)
    _billetera(monkeypatch, usdt_saldo=49_585.29, btc_usd=80_000.0)
    cap_alto, margen_alto = capital.capital_del_bot(), capital.margen_por_trade()
    capital._CACHE.clear()
    _billetera(monkeypatch, usdt_saldo=49_585.29, btc_usd=60_000.0)          # BTC cae 25%
    assert capital.capital_del_bot() == pytest.approx(cap_alto)
    assert capital.margen_por_trade() == pytest.approx(margen_alto)


def test_el_pnl_no_realizado_no_cambia_el_tamano(monkeypatch):
    """Con una posición abierta el equity en USDT se mueve cada tick; el saldo (walletBalance), no."""
    capital = _recargar_capital(monkeypatch)
    _billetera(monkeypatch, usdt_saldo=50_000.0, usdt_equity=50_800.0)
    assert capital.capital_del_bot() == pytest.approx(50_000.0)


def test_si_se_pierde_el_usdt_el_capital_baja(monkeypatch):
    capital = _recargar_capital(monkeypatch)
    _billetera(monkeypatch, usdt_saldo=49_000.0)
    assert capital.capital_del_bot() == pytest.approx(49_000.0)
    capital._CACHE.clear()
    _billetera(monkeypatch, usdt_saldo=48_000.0)
    assert capital.capital_del_bot() == pytest.approx(48_000.0)


def test_sin_usdt_legible_no_se_opera(monkeypatch):
    """Si no se puede leer el saldo en USDT no se inventa un capital: None = no se puede operar."""
    capital = _recargar_capital(monkeypatch)
    from signals import bybit_auth
    monkeypatch.setattr(bybit_auth, "saldo", lambda *a, **k: {"ok": True, "equity_total": 170_000.0, "monedas": {}})
    assert capital.capital_del_bot() is None
    assert capital.resumen()["ok"] is False


def test_una_base_de_capital_invalida_falla_al_arrancar(monkeypatch):
    import importlib
    from signals import capital
    monkeypatch.setenv("BOT_BASE_CAPITAL", "btc")
    with pytest.raises(ValueError):
        importlib.reload(capital)
    monkeypatch.undo()
    importlib.reload(capital)


def test_el_tamano_nuevo_respeta_el_tope_de_riesgo(monkeypatch):
    """Margen 4.958 a 3x = nocional de 14.876. Stop corto: manda el margen; stop ancho: manda el tope de 55 USD."""
    from signals import tamano
    corto = tamano.calcular(entrada=100.0, stop=99.8, symbol="BTCUSDT", margen_usd=4_958.53,
                            capital_bot=49_585.29, riesgo_max_usd=55.0)
    ancho = tamano.calcular(entrada=100.0, stop=99.0, symbol="BTCUSDT", margen_usd=4_958.53,
                            capital_bot=49_585.29, riesgo_max_usd=55.0)
    assert corto["ok"] and ancho["ok"]
    assert corto["riesgo_usd"] < 55.0 and not corto.get("tope_riesgo_aplicado")
    assert ancho["riesgo_usd"] == pytest.approx(55.0, abs=1.0) and ancho["tope_riesgo_aplicado"]


def test_sin_equity_el_capital_es_none(monkeypatch):
    import importlib
    from signals import bybit_auth, capital
    importlib.reload(capital)
    monkeypatch.setattr(bybit_auth, "saldo", lambda *a, **k: {
        "ok": False, "motivo": "API caida"})
    capital._CACHE.clear()
    assert capital.capital_del_bot() is None


# ── 2. Stop loss ───────────────────────────────────────────────────────────

def test_stop_mas_cerca_que_un_atr_se_aleja():
    from signals.volatilidad import stop_minimo
    # Long en 100 con ATR de 2: el mínimo está en 98.
    assert abs(stop_minimo(100.0, "long", 2.0) - 98.0) < 1e-9
    assert abs(stop_minimo(100.0, "short", 2.0) - 102.0) < 1e-9


def test_el_stop_va_del_lado_correcto():
    from signals.volatilidad import stop_minimo
    assert stop_minimo(100.0, "long", 2.0) < 100.0
    assert stop_minimo(100.0, "short", 2.0) > 100.0


def test_el_nivel_manda_si_esta_mas_lejos_que_el_atr():
    """
    Con un nivel barrido más lejano que 1 ATR, el stop va más allá del nivel.

    Gana el más lejano de los dos criterios: si el precio vuelve a cruzar el
    nivel, la tesis murió, y el stop tiene que estar del otro lado.
    """
    from signals.volatilidad import stop_minimo
    # Long en 100, ATR 1 (mínimo por ATR: 99), nivel en 95 → gana el nivel.
    s = stop_minimo(100.0, "long", 1.0, nivel=95.0)
    assert s < 95.0, f"el stop {s} tendría que estar por debajo del nivel"


def test_ajustar_stop_empeora_el_rr_y_lo_dice():
    """
    Alejar el stop baja el R:R, y el resultado tiene que reportarlo.

    Si el ajuste cambiara el stop sin recalcular el R:R, la señal se juzgaría
    con un R:R que ya no es cierto — y la regla de R:R ≥ 3 dejaría pasar
    operaciones que no lo cumplen.
    """
    from signals import volatilidad
    from signals.modelo import Signal

    s = Signal(symbol="BTCUSDT", setup="A", side="long",
               entry=100.0, entry_type="limit", stop=99.8,
               targets=[103.0], rr=16.0)
    r = volatilidad.ajustar_stop(s, atr_valor=2.0)

    assert r["ok"] and r["ajustado"]
    assert s.stop < 99.8
    assert s.rr < 16.0, "el R:R tenía que empeorar al alejar el stop"
    assert r["rr_final"] == pytest.approx(s.rr, rel=1e-6)


def test_stop_ya_lejano_no_se_toca():
    from signals import volatilidad
    from signals.modelo import Signal
    s = Signal(symbol="BTCUSDT", setup="A", side="long",
               entry=100.0, entry_type="limit", stop=95.0,
               targets=[115.0], rr=4.0)
    r = volatilidad.ajustar_stop(s, atr_valor=2.0)
    assert not r["ajustado"]
    assert s.stop == 95.0


# ── 2b. Piso del stop en porcentaje ────────────────────────────────────────
#
# El costo de operar es fijo en pb del nocional (~7,5 pb medidos), así que en R
# vale 7,5 pb / distancia al stop. El piso evita los stops donde ese costo se
# come más de ~0,2R.

def test_el_piso_en_porcentaje_manda_cuando_el_atr_es_chico():
    from signals import volatilidad as v
    # ATR de 0,1 -> piso por ATR en 99,9 (0,1%); el piso de 0,375% queda más lejos.
    s = v.stop_minimo(100.0, "long", 0.1)
    assert s == pytest.approx(100.0 * (1 - v.MIN_STOP_PCT / 100))
    assert v.stop_minimo(100.0, "short", 0.1) == pytest.approx(
        100.0 * (1 + v.MIN_STOP_PCT / 100))


def test_el_atr_manda_cuando_esta_mas_lejos_que_el_piso():
    from signals import volatilidad as v
    # ATR de 2 -> 98; el piso de 0,375% sólo llegaría a 99,625.
    assert v.stop_minimo(100.0, "long", 2.0) == pytest.approx(98.0)


def test_el_nivel_manda_cuando_esta_mas_lejos_que_el_piso():
    from signals import volatilidad as v
    s = v.stop_minimo(100.0, "long", 0.1, nivel=95.0)
    assert s < 95.0


def test_el_piso_se_puede_desactivar(monkeypatch):
    from signals import volatilidad as v
    monkeypatch.setattr(v, "MIN_STOP_PCT", 0.0)
    assert v.stop_minimo(100.0, "long", 0.1) == pytest.approx(99.9)


def test_ajustar_stop_aleja_un_stop_demasiado_angosto_y_recalcula_el_rr():
    """
    Un stop a 0,2% con R:R 6 pasa a 0,375% y el R:R baja a 3,2: sigue cumpliendo
    la regla de 3, y el R:R reportado es el corregido.
    """
    from signals import volatilidad as v
    from signals.modelo import Signal
    s = Signal(symbol="BTCUSDT", setup="A", side="long", entry=100.0,
               entry_type="limit", stop=99.8, targets=[101.2], rr=6.0)
    r = v.ajustar_stop(s, atr_valor=0.05)        # el ATR no ata: manda el piso
    assert r["ok"] and r["ajustado"]
    assert s.stop == pytest.approx(100.0 * (1 - v.MIN_STOP_PCT / 100))
    assert s.rr == pytest.approx(1.2 / (100.0 * v.MIN_STOP_PCT / 100), abs=0.01)
    assert s.rr >= 3.0
    assert r["piso_pct_aplicado"] is True
    assert "0.375" in r["motivo_ajuste"]


def test_ajustar_stop_deja_el_rr_por_debajo_de_3_si_el_objetivo_esta_cerca():
    """El piso puede convertir una señal en una que no vale la pena: lo dice el R:R."""
    from signals import volatilidad as v
    from signals.modelo import Signal
    # Objetivo a 1,0: con el stop en 0,375 el R:R es 2,67; con 1,2 daría 3,2.
    s = Signal(symbol="BTCUSDT", setup="A", side="short", entry=100.0,
               entry_type="limit", stop=100.2, targets=[99.0], rr=5.0)
    r = v.ajustar_stop(s, atr_valor=0.05)
    assert s.rr == pytest.approx(1.0 / 0.375, abs=0.01)   # el R:R se guarda con 2 decimales
    assert s.rr < 3.0                              # la regla de R:R la va a rechazar
    assert r["rr_original"] == pytest.approx(5.0)


def test_un_stop_que_ya_cumple_el_piso_no_se_toca():
    from signals import volatilidad as v
    from signals.modelo import Signal
    s = Signal(symbol="BTCUSDT", setup="A", side="long", entry=100.0,
               entry_type="limit", stop=99.0, targets=[104.0], rr=4.0)
    r = v.ajustar_stop(s, atr_valor=0.05)
    assert not r["ajustado"] and s.stop == 99.0


# ── 2c. Versión de la configuración ────────────────────────────────────────

def test_los_parametros_de_tamano_y_de_stop_estan_en_el_hash():
    """
    El tope de riesgo y el piso del stop cambian qué se opera y de qué tamaño.
    Si no entran en el hash, cambiarlos no genera versión nueva y el scorecard
    mezcla dos estrategias: es el problema que este mecanismo existe para evitar.
    """
    from execution import config_version as cv
    assert "BOT_RIESGO_MAX_USD" in cv.PARAMETROS
    assert "BOT_MIN_STOP_PCT" in cv.PARAMETROS


def test_cambiar_el_tope_o_el_piso_cambia_el_hash(monkeypatch):
    from execution import config_version as cv
    base = cv.hash_actual()
    monkeypatch.setenv("BOT_RIESGO_MAX_USD", "80")
    assert cv.hash_actual() != base
    monkeypatch.delenv("BOT_RIESGO_MAX_USD")
    assert cv.hash_actual() == base
    monkeypatch.setenv("BOT_MIN_STOP_PCT", "0.6")
    assert cv.hash_actual() != base


def test_la_version_de_la_logica_se_subio_a_4():
    from execution import config_version as cv
    assert int(cv.LOGICA_VERSION) >= 4


# ── 3. Kill switch ─────────────────────────────────────────────────────────

def test_kill_switch_arranca_apagado():
    from execution import kill_switch
    assert not kill_switch.activo()


def test_kill_switch_dispara_y_no_se_levanta_solo():
    from execution import kill_switch
    kill_switch.disparar("test")
    assert kill_switch.activo()
    # Una revisión nueva no lo baja, incluso si todo está bien.
    kill_switch.revisar(reconciliar=False, feed_edad_seg=1, equity_usd=1000)
    assert kill_switch.activo(), "el kill switch no se puede levantar solo"


def test_solo_reanudar_lo_levanta():
    from execution import kill_switch
    kill_switch.disparar("test")
    kill_switch.reanudar("test")
    assert not kill_switch.activo()


def test_el_primer_motivo_se_conserva():
    from execution import kill_switch
    kill_switch.disparar("el primero")
    kill_switch.disparar("el segundo")
    assert kill_switch.leer()["motivo"] == "el primero"


def test_tres_errores_seguidos_frenan():
    from execution import kill_switch
    kill_switch.registrar_error("uno")
    assert not kill_switch.activo()
    kill_switch.registrar_error("dos")
    assert not kill_switch.activo()
    kill_switch.registrar_error("tres")
    assert kill_switch.activo()


def test_un_exito_corta_la_racha():
    from execution import kill_switch
    kill_switch.registrar_error("uno")
    kill_switch.registrar_error("dos")
    kill_switch.limpiar_errores()
    kill_switch.registrar_error("tres")
    assert not kill_switch.activo(), "la racha se tenía que haber reiniciado"


def test_feed_viejo_frena(datos_aislados):
    from execution import kill_switch
    kill_switch.revisar(reconciliar=False, feed_edad_seg=600)
    assert kill_switch.activo()
    assert "atraso" in kill_switch.leer()["motivo"]


def test_equity_bajo_el_piso_frena():
    from execution import kill_switch
    kill_switch.revisar(reconciliar=False, feed_edad_seg=1, equity_usd=10.0)
    assert kill_switch.activo()
    assert "etapa micro" in kill_switch.leer()["motivo"]


def test_estado_ilegible_se_trata_como_frenado(datos_aislados):
    """
    Si el archivo de estado está corrupto, el bot está frenado.

    No saber si el bot está habilitado no es lo mismo que estar habilitado.
    """
    from execution import kill_switch
    (datos_aislados / "bot_kill_switch.json").write_text("{roto", encoding="utf-8")
    assert kill_switch.activo()


def test_pausa_por_perdida_diaria(datos_aislados):
    """
    2% de perdida en el dia pausa las entradas nuevas.

    Se mide en USD y no en R: con margen fijo cada trade tiene su propio valor
    de R, asi que sumar R no dice cuanta plata se perdio.
    """
    import importlib
    from execution import pausas
    importlib.reload(pausas)

    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (datos_aislados / "bot_trades.json").write_text(json.dumps({"trades": [
        {"estado": "cerrado", "pnl_usd": -1_200.0, "cerrado_at": ahora},
    ]}), encoding="utf-8")

    # 1.200 sobre 50.000 es 2,4%: pasa el tope de 2%.
    r = pausas.revisar(50_000.0)
    assert r["pausado"], r
    assert "diaria" in r["motivos"][0]


def test_perdida_chica_no_pausa(datos_aislados):
    import importlib
    from execution import pausas
    importlib.reload(pausas)

    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (datos_aislados / "bot_trades.json").write_text(json.dumps({"trades": [
        {"estado": "cerrado", "pnl_usd": -500.0, "cerrado_at": ahora},
    ]}), encoding="utf-8")
    assert not pausas.revisar(50_000.0)["pausado"]


def test_pausa_por_drawdown(datos_aislados):
    """10% de caida desde el maximo de capital pausa las entradas."""
    import importlib
    from execution import pausas
    importlib.reload(pausas)

    pausas.registrar_equity(50_000.0)       # el maximo
    r = pausas.revisar(44_000.0)            # -12%
    assert r["pausado"]
    assert any("drawdown" in m for m in r["motivos"])
    assert r["drawdown_pct"] == pytest.approx(12.0)


def test_el_maximo_de_capital_no_baja(datos_aislados):
    """
    El maximo es un techo historico: no se actualiza hacia abajo.

    Si bajara con el capital, el drawdown siempre seria cero y la condicion
    no podria dispararse nunca.
    """
    import importlib
    from execution import pausas
    importlib.reload(pausas)

    pausas.registrar_equity(50_000.0)
    pausas.registrar_equity(40_000.0)
    assert pausas._leer()["maximo_capital"] == 50_000.0

    pausas.registrar_equity(60_000.0)
    assert pausas._leer()["maximo_capital"] == 60_000.0


def test_la_pausa_se_levanta_sola(datos_aislados):
    """
    A diferencia del kill switch, la pausa no necesita intervencion.

    La asimetria es deliberada: las condiciones del kill switch dicen que el
    bot dejo de saber lo que hace; una perdida del 2% dice que el bot funciono
    y el dia salio mal. Exigir intervencion manual para eso entrenaria a
    levantar frenos sin leer.
    """
    import importlib
    from execution import pausas
    importlib.reload(pausas)

    pausas.registrar_equity(50_000.0)
    assert pausas.revisar(44_000.0)["pausado"]
    # El capital recupera y la pausa desaparece sin que nadie haga nada.
    assert not pausas.revisar(49_000.0)["pausado"]


def test_sin_capital_no_se_pausa_por_porcentaje(datos_aislados):
    """
    Sin capital no se puede calcular un porcentaje, asi que no se pausa.

    No deja al bot sin red: el kill switch tiene sus propias condiciones, y
    una se dispara justo cuando no se puede leer la cuenta.
    """
    import importlib
    from execution import pausas
    importlib.reload(pausas)
    r = pausas.revisar(None)
    assert not r["pausado"]
    assert r["sin_evaluar"]


def test_el_pnl_sale_de_r_cuando_no_hay_pnl_real(datos_aislados):
    """
    Sin `pnl_usd` del exchange, se reconstruye del R por el riesgo del trade.

    El orden importa: `pnl_usd` incluye comisiones y el reconstruido no, asi
    que el real tiene prioridad cuando esta.
    """
    import importlib
    from execution import pausas
    importlib.reload(pausas)

    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (datos_aislados / "bot_trades.json").write_text(json.dumps({"trades": [
        {"estado": "cerrado", "r_multiple": -1.0, "riesgo_usd": 150.0,
         "cerrado_at": ahora},
    ]}), encoding="utf-8")
    assert pausas._pnl_usd_desde(
        datetime(2000, 1, 1, tzinfo=timezone.utc)) == pytest.approx(-150.0)


# ── 4. Reglas duras ────────────────────────────────────────────────────────

def test_rr_bajo_se_rechaza():
    from signals import reglas
    from signals.modelo import Signal
    s = Signal(symbol="BTCUSDT", setup="A", side="long", entry=100,
               entry_type="limit", stop=99, targets=[101], rr=1.0)
    assert reglas.regla_rr(s) is not None


def test_limite_del_lado_equivocado_se_rechaza():
    """Una compra límite por encima del precio se ejecuta al instante."""
    from signals import reglas
    from signals.modelo import Signal
    s = Signal(symbol="BTCUSDT", setup="A", side="long", entry=105,
               entry_type="limit", stop=100, targets=[120], rr=3.0,
               context={"precio_actual": 100})
    assert reglas.regla_entrada_colocable(s) is not None


def test_btc_en_contra_rechaza_la_alt():
    from signals import reglas
    from signals.modelo import Signal
    s = Signal(symbol="SOLUSDT", setup="A", side="long", entry=100,
               entry_type="limit", stop=98, targets=[106], rr=3.0)
    assert reglas.regla_btc_no_en_contra(s, "bajista") is not None
    assert reglas.regla_btc_no_en_contra(s, "lateral") is None


def test_btc_en_contra_no_aplica_a_btc():
    from signals import reglas
    from signals.modelo import Signal
    s = Signal(symbol="BTCUSDT", setup="A", side="long", entry=100,
               entry_type="limit", stop=98, targets=[106], rr=3.0)
    assert reglas.regla_btc_no_en_contra(s, "bajista") is None


def test_tope_de_posiciones_simultaneas():
    from signals import reglas
    from signals.modelo import Signal
    s = Signal(symbol="SOLUSDT", setup="A", side="long", entry=100,
               entry_type="limit", stop=98, targets=[106], rr=3.0)
    abiertas = [{"symbol": "BTCUSDT", "side": "long"},
                {"symbol": "ETHUSDT", "side": "short"}]
    assert reglas.regla_max_posiciones(s, abiertas) is not None
    assert reglas.regla_max_posiciones(s, abiertas[:1]) is None


def test_tope_de_margen_total():
    """
    El margen total no puede pasar del capital del bot, que ahora es dinamico.

    El capital sale del mismo dict de tamano que calculo la senal, no de una
    consulta nueva: dos lecturas del equity en la misma evaluacion podrian dar
    numeros distintos y la regla compararia contra un limite que el
    dimensionamiento no uso.
    """
    from signals import reglas
    from signals.modelo import Signal
    s = Signal(symbol="SOLUSDT", setup="A", side="long", entry=100,
               entry_type="limit", stop=98, targets=[106], rr=3.0,
               context={"tamaño": {"margen_usd": 150,
                                    "capital_bot_usd": 200}})
    assert reglas.regla_margen_total(s, [{"margen_usd": 100}]) is not None
    assert reglas.regla_margen_total(s, [{"margen_usd": 20}]) is None


def test_sin_capital_el_tope_de_margen_no_opina():
    """Sin capital calculado, la regla no decide: lo valida el dimensionado."""
    from signals import reglas
    from signals.modelo import Signal
    s = Signal(symbol="SOLUSDT", setup="A", side="long", entry=100,
               entry_type="limit", stop=98, targets=[106], rr=3.0,
               context={"tamaño": {"margen_usd": 150}})
    assert reglas.regla_margen_total(s, [{"margen_usd": 100}]) is None


def test_nivel_estimado_se_rechaza():
    """Un nivel que viene de la zona estimada por volumen no se opera."""
    from signals import reglas
    from signals.modelo import Signal
    s = Signal(symbol="BTCUSDT", setup="A", side="long", entry=100,
               entry_type="limit", stop=98, targets=[106], rr=3.0,
               context={"nivel_medido": False})
    assert reglas.regla_nivel_medido(s) is not None


def test_todas_las_reglas_se_evaluan():
    """
    Una señal con tres problemas tiene que reportar los tres.

    Si se cortara en el primero, cada arreglo destaparía un rechazo nuevo y
    haría falta una corrida por problema para entender por qué no entró.
    """
    from signals import reglas
    from signals.modelo import Signal
    s = Signal(symbol="SOLUSDT", setup="A", side="long",
               entry=105, entry_type="limit", stop=104, targets=[106], rr=1.0,
               context={"precio_actual": 100, "nivel_medido": False})
    reglas.aplicar_todas(s, sesgo_btc="bajista", posiciones_abiertas=[],
                         saltear_horario=True)
    assert len(s.rechazos) >= 3, s.rechazos


# ── 5. Gating de LIVE ──────────────────────────────────────────────────────

def _escribir_scorecard(dir_datos: Path, veredicto: str, ic=(0.1, 0.9)):
    # A y B se miden con el scorecard v3 (scorecard_bot.json); ver signals/scorecard_fuente.py
    (dir_datos / "scorecard_bot.json").write_text(json.dumps({"veredictos": {
        "A": {"veredicto": veredicto, "n_efectivo": 120, "p_valor": 0.01,
              "expectativa_r": {"media": 0.5, "ic95": list(ic)}},
    }}), encoding="utf-8")


def test_sin_edge_probable_no_hay_live_en_mainnet(datos_aislados, monkeypatch):
    monkeypatch.setenv("BYBIT_ENV", "mainnet")
    import importlib
    from execution import modos
    importlib.reload(modos)

    _escribir_scorecard(datos_aislados, "sin_evidencia")
    r = modos.fijar_modo("A", "LIVE")
    assert not r["ok"], "sin evidencia no se puede ir a LIVE"
    assert modos.modo_de("A") != "LIVE"


def test_con_edge_probable_si():
    pass  # cubierto por el siguiente, que además verifica el IC


def test_ic_que_cruza_cero_bloquea_live(datos_aislados, monkeypatch):
    """
    Un p-valor bajo con expectativa que cruza el cero no habilita LIVE.

    Son dos preguntas distintas: "¿acierta más que el azar?" y "¿gana plata?".
    La segunda es la que importa para operar.
    """
    monkeypatch.setenv("BYBIT_ENV", "mainnet")
    import importlib
    from execution import modos
    importlib.reload(modos)

    _escribir_scorecard(datos_aislados, "edge_probable", ic=(-0.2, 0.9))
    r = modos.fijar_modo("A", "LIVE")
    assert not r["ok"]
    assert "cruza el cero" in r["motivo"]

    _escribir_scorecard(datos_aislados, "edge_probable", ic=(0.1, 0.9))
    assert modos.fijar_modo("A", "LIVE")["ok"]


def test_degradacion_automatica(datos_aislados, monkeypatch):
    """Un setup en LIVE que pierde el edge vuelve a PAPER solo."""
    monkeypatch.setenv("BYBIT_ENV", "mainnet")
    import importlib
    from execution import modos
    importlib.reload(modos)

    _escribir_scorecard(datos_aislados, "edge_probable")
    modos.fijar_modo("A", "LIVE")
    assert modos.modo_de("A") == "LIVE"

    _escribir_scorecard(datos_aislados, "sin_evidencia")
    cambios = modos.revisar_degradacion()
    assert cambios and cambios[0]["setup"] == "A"
    assert modos.modo_de("A") == "PAPER"


def test_en_demo_el_porton_no_aplica(datos_aislados, monkeypatch):
    monkeypatch.setenv("BYBIT_ENV", "demo")
    import importlib
    from execution import modos
    importlib.reload(modos)

    _escribir_scorecard(datos_aislados, "sin_evidencia")
    assert modos.fijar_modo("A", "LIVE")["ok"]
    assert modos.puede_ejecutar("A")["real"] is True


def test_off_no_ejecuta(datos_aislados, monkeypatch):
    monkeypatch.setenv("BYBIT_ENV", "demo")
    import importlib
    from execution import modos
    importlib.reload(modos)
    modos.fijar_modo("A", "OFF")
    assert not modos.puede_ejecutar("A")["ejecutar"]


# ── Idempotencia de órdenes ────────────────────────────────────────────────

def test_la_misma_señal_no_se_coloca_dos_veces(datos_aislados, monkeypatch):
    """
    Dos corridas del motor en la misma vela no abren dos posiciones.

    El id de orden se deriva de la señal más la vela de 15m, así que la
    segunda colocación se detecta como duplicada antes de llamar al exchange.
    """
    monkeypatch.setenv("BYBIT_ENV", "demo")
    import importlib
    from execution import modos, ordenes
    importlib.reload(modos)
    importlib.reload(ordenes)

    s = señal_falsa()
    permiso = {"ejecutar": True, "modo": "PAPER", "real": False}

    primera = ordenes.colocar(s, permiso)
    assert primera["ok"]

    segunda = ordenes.colocar(s, permiso)
    assert not segunda["ok"] and segunda["duplicada"]
    assert len(ordenes.abiertos()) == 1


def test_paper_no_llama_al_exchange(datos_aislados, monkeypatch):
    """En PAPER no se toca la red: si lo hiciera, este test fallaría."""
    monkeypatch.setenv("BYBIT_ENV", "demo")
    import importlib
    from execution import ordenes
    importlib.reload(ordenes)

    def explotar(*a, **k):
        raise AssertionError("PAPER no puede llamar al exchange")

    from signals import bybit_auth
    monkeypatch.setattr(bybit_auth, "post", explotar)

    r = ordenes.colocar(señal_falsa(), {"ejecutar": True, "modo": "PAPER",
                                        "real": False})
    assert r["ok"] and r["modo"] == "PAPER"


def test_el_trade_guarda_la_trazabilidad(datos_aislados, monkeypatch):
    """
    Cada trade registra con qué datos se tomó la decisión.

    Sin esto no se puede responder, tres semanas después, por qué el bot entró
    en una operación concreta — y el scorecard no puede separar resultados por
    régimen, ATR o confluencia.
    """
    monkeypatch.setenv("BYBIT_ENV", "demo")
    import importlib
    from execution import ordenes
    importlib.reload(ordenes)

    s = señal_falsa()
    s["context"]["volatilidad"] = {"atr_pct": 0.293, "stop_en_atr": 1.56}
    s["context"]["sesgo_btc"] = "lateral"
    s["context"]["scorecard"] = {"veredicto": "sin_evidencia", "n_efectivo": 29}

    ordenes.colocar(s, {"ejecutar": True, "modo": "PAPER", "real": False})
    t = ordenes.abiertos()[0]

    assert t["trazabilidad"]["atr"]["atr_pct"] == 0.293
    assert t["trazabilidad"]["sesgo_btc"] == "lateral"
    assert t["trazabilidad"]["scorecard"]["veredicto"] == "sin_evidencia"
    # Las claves de tamaño tienen que llegar al registro con el nombre real.
    # Un .get() con el nombre equivocado devuelve None sin avisar, y el trade
    # queda guardado sin cantidad ni riesgo — que es cómo el scorecard pierde
    # la mitad de sus datos sin que nadie lo note.
    assert t["qty"] == 0.005
    assert t["riesgo_usd"] == 1.88
    assert t["margen_usd"] == 137.52


# ── Alerta de sesgo direccional ────────────────────────────────────────────


def test_la_trazabilidad_guarda_sesgo_y_usa_los_nombres_que_escribe_el_motor(datos_aislados, monkeypatch):
    """
    El motor escribe regimen_btc, scorecard_setup, correlacionado_btc y sesgo;
    el registro leía otros nombres y quedaba en null. Ahora toma los reales.
    """
    monkeypatch.setenv("BYBIT_ENV", "demo")
    import importlib
    from execution import ordenes
    importlib.reload(ordenes)

    s = señal_falsa()
    s["context"]["regimen_btc"] = "bajista"
    s["context"]["scorecard_setup"] = {"veredicto": "sin_evidencia", "n_efectivo": 12}
    s["context"]["correlacionado_btc"] = False
    s["context"]["sesgo"] = {"symbol": {"1h": {"sesgo": "alcista", "dist_atr": 0.4},
                                         "4h": {"sesgo": "lateral", "dist_atr": 0.1}},
                             "btc": None, "variantes": {"V1": {"pasa": True}},
                             "activa": "V1", "pasa_activa": True}
    s["context"]["tamaño"] = {"capital_bot_usd": 1000.0, "riesgo_pct_capital": 0.05}

    ordenes.colocar(s, {"ejecutar": True, "modo": "PAPER", "real": False})
    tr = ordenes.abiertos()[0]["trazabilidad"]

    assert tr["sesgo_btc"] == "bajista"
    assert tr["scorecard"]["n_efectivo"] == 12
    assert tr["correlacion_btc"] is False
    assert tr["sesgo"]["symbol"]["1h"]["sesgo"] == "alcista"
    assert tr["tamano"]["capital_bot_usd"] == 1000.0


def test_el_historial_exporta_stop_objetivos_y_tamano(monkeypatch):
    """El panel recibe lo que el bot ya guardaba: stop, objetivos, cantidad, nocional y margen."""
    from execution import reporte
    monkeypatch.setattr(reporte, "PUBLICO", False)
    trade = {"order_link_id": "x", "estado": "cerrado", "symbol": "ETHUSDT", "setup": "A", "side": "short",
             "abierto_at": "2026-12-11T13:16:00Z", "cerrado_at": "2026-12-11T17:18:00Z",
             "entry": 1452.52, "stop": 1466.58, "targets": [1402.0], "qty": 3.9, "notional_usd": 5664.8,
             "margen_usd": 1888.27, "entry_type": "limit", "config_version": "v8", "model_version": "m1",
             "riesgo_usd": 54.8, "trazabilidad": {"sesgo": {"symbol": {}}, "tamano": {"x": 1}}}
    monkeypatch.setattr(reporte, "_trades", lambda: [trade])
    h = reporte.historial()[0]
    assert (h["stop"], h["objetivos"], h["cantidad"]) == (1466.58, [1402.0], 3.9)
    assert (h["nocional_usd"], h["margen_usd"]) == (5664.8, 1888.27)
    assert h["config_version"] == "v8"
    assert h["detalle"]["sesgo"] == {"symbol": {}} and h["detalle"]["tamano"] == {"x": 1}


def test_el_historial_oculta_stop_y_tamano_en_modo_publico(monkeypatch):
    from execution import reporte
    monkeypatch.setattr(reporte, "PUBLICO", True)
    trade = {"order_link_id": "x", "estado": "cerrado", "symbol": "ETHUSDT", "side": "short",
             "entry": 1452.52, "stop": 1466.58, "targets": [1402.0], "qty": 3.9, "notional_usd": 5664.8,
             "margen_usd": 1888.27, "trazabilidad": {}}
    monkeypatch.setattr(reporte, "_trades", lambda: [trade])
    h = reporte.historial()[0]
    assert h["stop"] is None and h["objetivos"] is None and h["nocional_usd"] is None and h["margen_usd"] is None

def test_siete_dias_del_mismo_lado_avisa(datos_aislados):
    from execution import resumen

    ahora = datetime.now(timezone.utc)
    trades = [{"side": "long", "estado": "cerrado",
               "abierto_at": (ahora - timedelta(days=i % 6)).strftime(
                   "%Y-%m-%dT%H:%M:%SZ")}
              for i in range(10)]
    (datos_aislados / "bot_trades.json").write_text(
        json.dumps({"trades": trades}), encoding="utf-8")

    s = resumen.revisar_sesgo_direccional()
    assert s and s["lado"] == "long" and s["n"] == 10


def test_con_los_dos_lados_no_avisa(datos_aislados):
    from execution import resumen
    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    trades = [{"side": "long" if i % 2 else "short", "abierto_at": ahora}
              for i in range(10)]
    (datos_aislados / "bot_trades.json").write_text(
        json.dumps({"trades": trades}), encoding="utf-8")
    assert resumen.revisar_sesgo_direccional() is None


def test_muestra_chica_no_avisa(datos_aislados):
    """
    Con 3 señales, que las 3 sean long pasa por azar una vez de cada ocho.

    Avisar ahí sería la misma falla que el proyecto evita en todo lo demás:
    leer un patrón en una muestra que no alcanza para tener uno.
    """
    from execution import resumen
    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (datos_aislados / "bot_trades.json").write_text(json.dumps({"trades": [
        {"side": "long", "abierto_at": ahora} for _ in range(3)
    ]}), encoding="utf-8")
    assert resumen.revisar_sesgo_direccional() is None


# ── Seguimiento y cierre ───────────────────────────────────────────────────

def _velas_falsas(serie):
    """
    Convierte (alto, bajo, cierre) en velas con el formato de Binance.

    Sólo se llenan los índices que usa el seguimiento: 0 (apertura), 2 (alto),
    3 (bajo), 4 (cierre).
    """
    base = int(datetime(2026, 10, 15, tzinfo=timezone.utc).timestamp() * 1000)
    out = []
    for i, (alto, bajo, cierre) in enumerate(serie):
        v = [0] * 6
        v[0] = base + i * 15 * 60 * 1000
        v[2], v[3], v[4] = str(alto), str(bajo), str(cierre)
        out.append(v)
    return out


@pytest.fixture
def trade_paper(datos_aislados, monkeypatch):
    """Un trade de paper ya registrado, listo para que el seguimiento lo cierre."""
    monkeypatch.setenv("BYBIT_ENV", "demo")
    import importlib
    from execution import ordenes, seguimiento
    importlib.reload(ordenes)
    importlib.reload(seguimiento)

    s = señal_falsa(symbol="BTCUSDT", side="long", entry=100.0, stop=98.0,
                    targets=[106.0], rr=3.0)
    s["context"]["precio_actual"] = 101.0
    ordenes.colocar(s, {"ejecutar": True, "modo": "PAPER", "real": False})

    # El trade se registra con la hora actual; las velas falsas arrancan en
    # una fecha fija, así que se alinea la apertura para que las vea.
    d = json.loads((datos_aislados / "bot_trades.json").read_text(encoding="utf-8"))
    d["trades"][0]["abierto_at"] = "2026-10-15T00:00:00Z"
    (datos_aislados / "bot_trades.json").write_text(json.dumps(d), encoding="utf-8")
    return seguimiento


def test_paper_cierra_en_el_stop(trade_paper, monkeypatch):
    seguimiento = trade_paper
    # Vela 1: toca la entrada (100). Vela 2: toca el stop (98).
    monkeypatch.setattr(seguimiento, "_velas", lambda *a, **k: _velas_falsas([
        (101, 99.5, 100.5),
        (99, 97.5, 98.0),
    ]))
    r = seguimiento.actualizar()
    assert r["cambios"], r
    c = r["cambios"][0]
    assert c["a"] == "cerrado"
    assert c["r_multiple"] == pytest.approx(-1.0 - 0.0375 - 0.03, abs=1e-3)   # R neto


def test_paper_cierra_en_el_objetivo(trade_paper, monkeypatch):
    seguimiento = trade_paper
    monkeypatch.setattr(seguimiento, "_velas", lambda *a, **k: _velas_falsas([
        (101, 99.5, 100.5),
        (107, 105, 106.5),
    ]))
    c = seguimiento.actualizar()["cambios"][0]
    assert c["a"] == "cerrado"
    # Entrada 100, stop 98 (R = 2), objetivo 106 → +3R.
    assert c["r_multiple"] == pytest.approx(3.0 - 0.0375, abs=1e-3)           # el objetivo no desliza


def test_el_empate_en_una_vela_cuenta_como_stop(trade_paper, monkeypatch):
    """
    Si una vela toca el stop y el objetivo, se cuenta como stop.

    No hay forma de saber cuál pasó primero con velas de 15m. El sesgo va
    hacia abajo a propósito: contar el objetivo inventaría ganancias que
    podrían no haber existido, y de los dos errores ése es el que lleva a
    operar algo que no funciona.
    """
    seguimiento = trade_paper
    monkeypatch.setattr(seguimiento, "_velas", lambda *a, **k: _velas_falsas([
        (107, 97, 100.0),   # llena, toca stop Y objetivo en la misma vela
    ]))
    c = seguimiento.actualizar()["cambios"][0]
    assert c["r_multiple"] == pytest.approx(-1.0 - 0.0375 - 0.03, abs=1e-3)
    assert "empate" in c["motivo"]


def test_entrada_que_no_se_llena_vence_sin_r(trade_paper, monkeypatch):
    """
    Una orden que nunca se llenó no es una operación: su R es None.

    Si entrara al scorecard con 0R, cada señal no ejecutada empujaría la
    expectativa hacia cero y haría falta el doble de operaciones reales para
    detectar cualquier edge.
    """
    seguimiento = trade_paper
    # El precio nunca baja a 100; 20 velas son 5 h, más que el vencimiento.
    monkeypatch.setattr(seguimiento, "_velas", lambda *a, **k: _velas_falsas(
        [(105, 103, 104)] * 20))
    c = seguimiento.actualizar()["cambios"][0]
    assert c["a"] == "cancelado"
    assert c["r_multiple"] is None


def test_el_trade_abierto_libera_el_lugar_al_cerrar(trade_paper, monkeypatch):
    """
    Cerrar un trade libera su lugar en el límite de exposición.

    Era el agujero real de la Fase 4: sin seguimiento, dos trades abiertos
    bloquean todas las señales siguientes con "ya hay 2 posiciones abiertas" y
    el bot deja de operar en silencio, sin un solo error en el log.
    """
    seguimiento = trade_paper
    from execution import ordenes
    assert len(ordenes.abiertos()) == 1

    monkeypatch.setattr(seguimiento, "_velas", lambda *a, **k: _velas_falsas([
        (101, 99.5, 100.5),
        (99, 97.5, 98.0),
    ]))
    seguimiento.actualizar()
    assert len(ordenes.abiertos()) == 0


def test_sin_velas_el_trade_queda_abierto(trade_paper, monkeypatch):
    """Sin datos no se decide nada: un trade sin velas sigue abierto."""
    seguimiento = trade_paper
    monkeypatch.setattr(seguimiento, "_velas", lambda *a, **k: [])
    assert seguimiento.actualizar()["cambios"] == []


# ── Régimen: fail-closed ───────────────────────────────────────────────────

def test_sesgo_desconocido_no_habilita_ningun_lado():
    """
    Sin sesgo calculable, no se abre nada.

    Es la diferencia entre "mire y no hay tendencia" (lateral, los dos lados)
    y "no pude mirar" (desconocido, ningun lado). Antes las dos cosas caian en
    el mismo camino: `sesgo_btc_4h` devolvia None al fallar, None llegaba a
    `direcciones_permitidas` y volvia ["long", "short"]. Una falla de la API
    de Binance abria el bot en las dos direcciones en vez de cerrarlo —
    fail-open en el unico filtro que decide la direccion de la operacion.
    """
    from signals import contexto

    assert contexto.direcciones_permitidas("lateral") == ["long", "short"]
    assert contexto.direcciones_permitidas("alcista") == ["long"]
    assert contexto.direcciones_permitidas("bajista") == ["short"]

    # Los tres caminos de "no se sabe" cierran.
    assert contexto.direcciones_permitidas(contexto.DESCONOCIDO) == []
    assert contexto.direcciones_permitidas(None) == []
    assert contexto.direcciones_permitidas("cualquier cosa") == []


def test_sin_klines_el_sesgo_es_desconocido_no_none(monkeypatch):
    """
    `sesgo_btc_4h` nunca devuelve None: devuelve DESCONOCIDO.

    Que sea un valor con nombre y no None es lo que impide confundirlo con
    "sin tendencia" por accidente en algun `if` futuro.
    """
    import requests
    from signals import contexto

    def explotar(*a, **k):
        raise requests.ConnectionError("simulado")

    monkeypatch.setattr(requests, "get", explotar)
    assert contexto.sesgo_btc_4h() == contexto.DESCONOCIDO


def test_klines_vacias_tambien_cierran(monkeypatch):
    """Una respuesta 200 con lista vacia no es un sesgo lateral."""
    import requests
    from signals import contexto

    class R:
        def raise_for_status(self): pass
        def json(self): return []

    monkeypatch.setattr(requests, "get", lambda *a, **k: R())
    assert contexto.sesgo_btc_4h() == contexto.DESCONOCIDO


def test_el_regimen_del_informe_lee_la_clave_anidada(tmp_path, monkeypatch):
    """
    El informe anida el valor bajo la MISMA clave que el bloque.

    {"regime": {"regime": "NEUTRAL", "note": "..."}} — buscar solo "label"
    devolvia None, y estuvo en None en las 251 decisiones registradas antes
    de arreglarlo. Un campo que siempre viene vacio es indistinguible de un
    campo que no se esta leyendo bien.
    """
    import importlib
    monkeypatch.setenv("LIQ_DATA_DIR", str(tmp_path))
    from signals import contexto
    importlib.reload(contexto)

    (tmp_path / "informe_data.json").write_text(json.dumps({
        "regime": {"regime": "NEUTRAL", "note": "sin combo completo"},
    }), encoding="utf-8")

    assert contexto.regimen_informe() == "NEUTRAL"


def test_el_regimen_del_informe_acepta_string_plano(tmp_path, monkeypatch):
    import importlib
    monkeypatch.setenv("LIQ_DATA_DIR", str(tmp_path))
    from signals import contexto
    importlib.reload(contexto)

    (tmp_path / "informe_data.json").write_text(
        json.dumps({"regimen": "RISK-ON"}), encoding="utf-8")
    assert contexto.regimen_informe() == "RISK-ON"


def test_sin_informe_el_regimen_es_none_y_no_cierra(tmp_path, monkeypatch):
    """
    El regimen del informe NO filtra, asi que su ausencia no cierra el bot.

    Es la asimetria correcta: el sesgo de BTC decide la direccion y su
    ausencia tiene que cerrar; el regimen del informe solo se registra para
    poder medir despues si filtrar por el habria mejorado algo.
    """
    import importlib
    monkeypatch.setenv("LIQ_DATA_DIR", str(tmp_path))
    from signals import contexto
    importlib.reload(contexto)

    assert contexto.regimen_informe() is None
    # Y el sesgo sigue mandando sobre las direcciones.
    assert contexto.direcciones_permitidas("lateral") == ["long", "short"]


# ── 6. Trades trabados: lo que dejó al bot seis días sin operar ────────────
#
# El 16/10 el bot registró dos señales VIRTUAL —las que la variante activa
# rechazó y se miden igual— y no volvió a tomar una sola operación hasta el
# 22/10. Tres fallas encadenadas, y ninguna loguea un error:
#
#   1. `seguimiento` despachaba por ESTADO. Al llenarse la entrada simulada,
#      un VIRTUAL pasa de "abierto_paper" a "abierto" y desde ahí se resolvía
#      contra el exchange, que no sabe nada de una orden que nunca se colocó.
#   2. Las VIRTUAL ocupaban lugar en el tope de exposición. Con el tope en 2,
#      dos trades que el bot decidió NO tomar le prohibieron tomar el resto.
#   3. La reconciliación —el chequeo que tendría que haberlo visto— leía un
#      archivo que ningún módulo escribe, así que informaba "0 posiciones"
#      mientras el gating rechazaba todo por tener 2.

def _trade_virtual(estado="abierto", **kw):
    """Un VIRTUAL como los que quedaron trabados, con la entrada ya llena."""
    base = {
        "modo": "VIRTUAL", "virtual": True, "estado": estado,
        "order_link_id": "liqtestv", "symbol": "LTCUSDT", "setup": "A",
        "side": "short", "entry": 61.08, "entry_type": "limit",
        "stop": 61.28, "targets": [59.49], "qty": 226.8, "riesgo_usd": 45.36,
        "margen_usd": 4617.65,
        "abierto_at": "2026-10-16T00:01:58Z",
        "llenado_at": "2026-10-16T00:15:00Z",
    }
    base.update(kw)
    return base


def test_un_virtual_llenado_se_sigue_resolviendo_con_velas(datos_aislados,
                                                           monkeypatch):
    """
    El despacho no puede depender del estado, porque el estado cambia.

    Con el bug, este trade iba a `_resolver_live`: el estado ya no era
    "abierto_paper" y el modo no era "PAPER". Nunca cerraba.
    """
    import importlib
    from execution import seguimiento
    importlib.reload(seguimiento)

    (datos_aislados / "bot_trades.json").write_text(
        json.dumps({"trades": [_trade_virtual()]}), encoding="utf-8")

    llamadas = []
    monkeypatch.setattr(seguimiento, "_resolver_live",
                        lambda t: llamadas.append("live"))
    # El stop de un short está arriba: una vela que lo toca lo cierra.
    monkeypatch.setattr(seguimiento, "_velas",
                        lambda s, d: [[1760572800000, "61.1", "61.4", "61.0",
                                       "61.3", "10"]])

    r = seguimiento.actualizar()
    assert llamadas == [], "un VIRTUAL no se le pregunta al exchange"
    assert [c["a"] for c in r["cambios"]] == ["cerrado"]


def test_un_virtual_abierto_no_ocupa_lugar(datos_aislados):
    """
    Una operación que el bot NO tomó no puede impedirle tomar las que sí.

    Es la diferencia entre medir y frenar: las VIRTUAL existen para comparar
    variantes sobre la misma muestra, no para consumir exposición.
    """
    import importlib
    from execution import ciclo, ordenes
    importlib.reload(ordenes)
    importlib.reload(ciclo)

    (datos_aislados / "bot_trades.json").write_text(json.dumps({"trades": [
        _trade_virtual(),
        _trade_virtual(symbol="ADAUSDT", order_link_id="liqtest2v"),
        # Una de paper SÍ ocupa: es la estrategia que se está operando.
        _trade_virtual(symbol="SOLUSDT", order_link_id="liqtest3",
                       modo="PAPER", virtual=False),
    ]}), encoding="utf-8")

    assert len(ordenes.abiertos()) == 3
    posiciones = ciclo._posiciones_para_el_motor()
    assert [p["symbol"] for p in posiciones] == ["SOLUSDT"]


def test_la_reconciliacion_ve_lo_que_el_bot_cree_tener(datos_aislados,
                                                       monkeypatch):
    """
    Sin esto el chequeo contestaba "0 y 0" sin comparar nada.

    Las de LIVE se comparan contra el exchange; las de paper y virtual no
    existen del otro lado y meterlas inventaría una fantasma por ciclo.
    """
    import importlib
    from signals import reconciliacion
    importlib.reload(reconciliacion)

    (datos_aislados / "bot_trades.json").write_text(json.dumps({"trades": [
        {"modo": "LIVE", "estado": "abierto", "symbol": "BTCUSDT",
         "side": "short", "qty": 0.5, "entry": 82000.0},
        _trade_virtual(),
        _trade_virtual(symbol="SOLUSDT", modo="PAPER", virtual=False),
        {"modo": "LIVE", "estado": "cerrado", "symbol": "ETHUSDT",
         "side": "long", "qty": 1.0},
    ]}), encoding="utf-8")

    locales = reconciliacion._estado_local()
    assert [p["symbol"] for p in locales] == ["BTCUSDT"]

    # El exchange no la tiene: eso es una fantasma y tiene que frenar.
    monkeypatch.setattr(reconciliacion, "_posiciones_exchange", lambda: [])
    monkeypatch.setattr(reconciliacion, "_ordenes_exchange", lambda: [])
    r = reconciliacion.reconciliar()
    assert r["posiciones_bot"] == 1
    assert [d["tipo"] for d in r["desacuerdos"]] == ["fantasma"]
    assert r["puede_operar"] is False


def test_una_limite_sin_llenar_no_es_fantasma(datos_aislados, monkeypatch):
    """
    Lo contrario del bug anterior: un chequeo que frena cuando no debe.

    "colocada" es el mismo estado para una orden esperando que el precio
    llegue y para una ya llena. Si no se mira el libro de órdenes del
    exchange, cada entrada límite frenaría el bot en el ciclo siguiente a
    colocarla.
    """
    import importlib
    from signals import reconciliacion
    importlib.reload(reconciliacion)

    (datos_aislados / "bot_trades.json").write_text(json.dumps({"trades": [
        {"modo": "LIVE", "estado": "colocada", "symbol": "BTCUSDT",
         "side": "short", "qty": 0.5, "entry": 82000.0},
    ]}), encoding="utf-8")

    monkeypatch.setattr(reconciliacion, "_posiciones_exchange", lambda: [])
    monkeypatch.setattr(reconciliacion, "_ordenes_exchange", lambda: [
        {"symbol": "BTCUSDT", "side": "short", "tipo": "Limit"},
    ])
    r = reconciliacion.reconciliar()
    assert r["desacuerdos"] == []
    assert r["puede_operar"] is True

    # Pero si la orden ya no está en el libro Y no hay posición, sí es un
    # desacuerdo: el bot cree que tiene algo vivo que no existe.
    monkeypatch.setattr(reconciliacion, "_ordenes_exchange", lambda: [])
    assert reconciliacion.reconciliar()["puede_operar"] is False


def test_un_registro_sin_entrada_se_cierra(datos_aislados, monkeypatch):
    """
    Un trade que no se puede reconstruir se cierra, no se traba.

    Sin esto queda tirando una excepción por ciclo y ocupando un lugar del
    tope para siempre, que es el mismo final del bug original.
    """
    import importlib
    from execution import seguimiento
    importlib.reload(seguimiento)

    (datos_aislados / "bot_trades.json").write_text(
        json.dumps({"trades": [_trade_virtual(entry=None)]}), encoding="utf-8")
    monkeypatch.setattr(seguimiento, "_velas", lambda s, d: [])

    r = seguimiento.actualizar()
    assert [c["a"] for c in r["cambios"]] == ["cerrado"]
    assert r["cambios"][0]["r_multiple"] is None


def test_un_trade_trabado_se_avisa_una_sola_vez(datos_aislados):
    """
    El chequeo por síntoma: un trade que lleva más abierto que el máximo.

    Es la red que faltó. Los tres bugs de arriba están arreglados, pero la
    forma de fallar —un trade que ningún camino puede cerrar— va a volver por
    otra causa, y lo único que importa es que no sea en silencio.
    """
    import importlib
    from execution import seguimiento
    importlib.reload(seguimiento)

    viejo = datetime.now(timezone.utc) - timedelta(hours=72)
    reciente = datetime.now(timezone.utc) - timedelta(hours=2)
    ts = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731

    (datos_aislados / "bot_trades.json").write_text(json.dumps({"trades": [
        _trade_virtual(llenado_at=ts(viejo), abierto_at=ts(viejo)),
        _trade_virtual(symbol="ADAUSDT", order_link_id="liqrecientev",
                       llenado_at=ts(reciente), abierto_at=ts(reciente)),
        _trade_virtual(symbol="XRPUSDT", order_link_id="liqcerradov",
                       estado="cerrado", llenado_at=ts(viejo),
                       abierto_at=ts(viejo)),
    ]}), encoding="utf-8")

    t = seguimiento.trabados()
    assert [x["symbol"] for x in t] == ["LTCUSDT"], "sólo el que pasó el tope"
    assert t[0]["ya_avisado"] is False
    assert t[0]["horas"] >= 72

    # El segundo chequeo lo sigue contando, pero ya no avisa: si no, serían
    # cuatro mensajes por hora hasta que alguien lo resuelva.
    t2 = seguimiento.trabados()
    assert [x["symbol"] for x in t2] == ["LTCUSDT"]
    assert t2[0]["ya_avisado"] is True


def test_una_virtual_no_frena_el_bot(datos_aislados):
    """
    Una señal que el bot NO tomó no puede pausarlo ni dispararle el freno.

    Cuatro VIRTUAL perdedoras sumaban -4R y el riesgo completo en USD: con el
    tope diario en 2% y el kill switch en R, el bot se frenaba por
    operaciones que nunca existieron. Y el kill switch no se levanta solo.
    """
    import importlib
    from execution import kill_switch, pausas
    importlib.reload(kill_switch)
    importlib.reload(pausas)

    ahora = datetime.now(timezone.utc)
    ts = ahora.strftime("%Y-%m-%dT%H:%M:%SZ")

    def cerrado(modo, r, riesgo, **kw):
        t = {"modo": modo, "estado": "cerrado", "cerrado_at": ts,
             "abierto_at": ts, "r_multiple": r, "riesgo_usd": riesgo,
             "symbol": "LTCUSDT", "side": "short", "setup": "A"}
        t.update(kw)
        return t

    (datos_aislados / "bot_trades.json").write_text(json.dumps({"trades": [
        cerrado("VIRTUAL", -1.0, 45.36, virtual=True),
        cerrado("VIRTUAL", -1.0, 50.89, virtual=True),
        cerrado("VIRTUAL", -1.0, 50.0, virtual=True),
        cerrado("VIRTUAL", -1.0, 50.0, virtual=True),
        # La de paper SÍ cuenta: es la estrategia que se está operando.
        cerrado("PAPER", -0.5, 40.0),
    ]}), encoding="utf-8")

    assert kill_switch.r_del_periodo(ahora - timedelta(days=7)) == -0.5
    assert pausas._pnl_usd_desde(ahora - timedelta(days=7)) == -20.0

    # Con el capital de la etapa, esas cuatro virtuales pasaban el tope
    # diario del 2% por sí solas. Ahora no pausan.
    estado = pausas.revisar(2000.0)
    assert estado["pausado"] is False, estado["motivos"]


def test_el_resumen_dice_cuando_el_bot_no_opera(datos_aislados):
    """
    Seis días sin tomar nada tienen que verse en el encabezado.

    El resumen del 16 al 22/10 decía "🟢 operando · ejecutadas hoy: 0 ·
    abiertas ahora: 2", con el tope de posiciones primero en la lista de por
    qué no entró. El dato estaba todos los días; lo que faltaba era que
    dijera que eso no es normal.
    """
    import importlib
    from execution import resumen
    importlib.reload(resumen)

    ts = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    ahora = datetime.now(timezone.utc)

    # Sólo virtuales, la última de hace seis días: el bot no operó.
    #
    # La virtual se ancla a AHORA y no a "hace 3 horas": `_trades_desde`
    # corta por medianoche UTC, así que un offset en horas hace que el test
    # pase o falle según la hora a la que se corra. Corriendo a las 02:33
    # UTC, "hace 3 horas" cae en el día anterior y `virtuales_hoy` daba 0.
    (datos_aislados / "bot_trades.json").write_text(json.dumps({"trades": [
        _trade_virtual(abierto_at=ts(ahora)),
        {"modo": "PAPER", "estado": "cerrado", "symbol": "LTCUSDT",
         "side": "short", "abierto_at": ts(ahora - timedelta(days=6))},
    ]}), encoding="utf-8")

    assert resumen._dias_sin_operar() == 6.0

    d = resumen.construir()
    assert d["dias_sin_operar"] == 6.0
    assert d["señales_hoy"] == 0, "una VIRTUAL no es una señal ejecutada"
    assert d["virtuales_hoy"] == 1

    texto = resumen.formatear(d)
    assert "🟢 operando" not in texto
    assert "sin operar hace 6 días" in texto
    assert "un trade que nadie cierra" in texto

    # Nunca haber tomado ninguna no es lo mismo que cero días: es peor.
    # Mientras el motor evalúe, el bot mira el mercado y no entra.
    (datos_aislados / "bot_trades.json").write_text(
        json.dumps({"trades": [_trade_virtual()]}), encoding="utf-8")
    (datos_aislados / "bot_signals.json").write_text(
        json.dumps({"resumen": {"evaluadas": 12, "validas": 0}}),
        encoding="utf-8")
    d3 = resumen.construir()
    assert d3["dias_sin_operar"] is None
    texto3 = resumen.formatear(d3)
    assert "🟢 operando" not in texto3
    assert "todavía no tomó ninguna operación" in texto3

    # Y con una operación de hoy, vuelve a verde.
    (datos_aislados / "bot_trades.json").write_text(json.dumps({"trades": [
        {"modo": "LIVE", "estado": "colocada", "symbol": "BTCUSDT",
         "side": "short", "abierto_at": ts(ahora - timedelta(hours=1))},
    ]}), encoding="utf-8")
    d2 = resumen.construir()
    assert d2["dias_sin_operar"] < 1
    assert "🟢 operando" in resumen.formatear(d2)


# ── 7. El PnL de una posición compartida no se cuenta dos veces ────────────
#
# El 23/10 el bot abrió dos shorts de LTC con 90 minutos de diferencia. El
# exchange los fusionó en UNA posición (modo one-way: mismo símbolo y lado
# suman tamaño y promedian entrada) y al cerrarse dejó UN registro en
# closed-pnl: -118,94 USD sobre 467,7 de tamaño, que es 234,0 + 233,7.
#
# `_resolver_live` filtraba closed-pnl por símbolo, lado y fecha y se
# quedaba con la primera fila: los DOS trades encontraban la misma y los
# dos se llevaban el PnL completo. Resultado, -2,541 R y -2,554 R cuando el
# máximo teórico es -1 R. No era slippage (la salida estuvo a 0,04 del
# stop) ni un R mal calculado: era el mismo PnL contado dos veces.

FILA_LTC = {
    "symbol": "LTCUSDT", "side": "Buy", "orderId": "9de164f0",
    "updatedTime": "1792719930481", "closedPnl": "-118.9371573",
    "openFee": "5.5085688", "closeFee": "15.2025885",
    "avgEntryPrice": "58.88998075", "avgExitPrice": "59.1",
    "qty": "467.7", "closedSize": "467.7",
}

LTC_1 = {"symbol": "LTCUSDT", "side": "short", "modo": "LIVE",
         "entry": 58.86, "qty": 234.0, "riesgo_usd": 46.80,
         "abierto_at": "2026-10-23T00:01:34Z", "estado": "abierto"}
LTC_2 = {"symbol": "LTCUSDT", "side": "short", "modo": "LIVE",
         "entry": 58.92, "qty": 233.7, "riesgo_usd": 46.57,
         "abierto_at": "2026-10-23T01:31:31Z", "estado": "abierto"}


def test_una_posicion_compartida_se_reparte(datos_aislados):
    """
    Las partes tienen que sumar el PnL del exchange, ni más ni menos.
    """
    import importlib
    from execution import seguimiento
    importlib.reload(seguimiento)

    p1 = seguimiento._reparto_del_cierre(LTC_1, FILA_LTC, [LTC_2])
    p2 = seguimiento._reparto_del_cierre(LTC_2, FILA_LTC, [LTC_1])

    assert p1["compartido"] and p2["compartido"]
    assert abs((p1["pnl"] + p2["pnl"]) - (-118.9371573)) < 1e-6, \
        "el reparto no conserva el PnL del exchange"

    # Cada uno con su propio entry: el que entró a 58,86 perdió más que el
    # que entró a 58,92, porque la salida fue la misma para los dos.
    assert p1["pnl"] < p2["pnl"]
    assert round(p1["pnl"] / LTC_1["riesgo_usd"], 3) == -1.421
    assert round(p2["pnl"] / LTC_2["riesgo_usd"], 3) == -1.126

    # Y ninguno se lleva el total, que era el bug.
    for p in (p1, p2):
        assert abs(p["pnl"]) < 118.0


def test_un_trade_solo_usa_el_pnl_del_exchange(datos_aislados):
    """
    Sin hermanos, el closedPnl del exchange se usa tal cual.

    Es la verdad: trae comisiones, slippage y funding. Reconstruirlo desde
    los precios cuando no hace falta sería cambiar un dato real por una
    cuenta.
    """
    import importlib
    from execution import seguimiento
    importlib.reload(seguimiento)

    fila = dict(FILA_LTC, closedSize="234.0", qty="234.0",
                closedPnl="-59.5", avgEntryPrice="58.86")
    p = seguimiento._reparto_del_cierre(LTC_1, fila, [])
    assert p["compartido"] is False
    assert p["pnl"] == -59.5


def test_un_cierre_que_no_cuadra_no_se_reparte(datos_aislados):
    """
    Si los tamaños no cierran, se deja sin resolver y se avisa.

    Inventar un reparto escribiría un número falso en el scorecard, que es
    peor que un trade abierto de más: el chequeo de trabados lo levanta a
    las 48 h, y un R inventado no lo levanta nadie.
    """
    import importlib
    from execution import seguimiento
    importlib.reload(seguimiento)

    # El exchange cerró 500 y los trades locales suman 467,7.
    fila = dict(FILA_LTC, closedSize="500.0")
    assert seguimiento._reparto_del_cierre(LTC_1, fila, [LTC_2]) is None

    # El entry promedio del exchange no coincide con el de los locales:
    # alguno de los dos no es el precio real de llenado.
    fila = dict(FILA_LTC, avgEntryPrice="57.10")
    assert seguimiento._reparto_del_cierre(LTC_1, fila, [LTC_2]) is None


def test_no_se_entra_dos_veces_al_mismo_simbolo():
    """
    Lo que dejó entrar el segundo LTC short: ninguna regla lo miraba.

    `regla_correlacion` mira el grupo y recién bloquea la tercera del mismo
    lado; `regla_max_posiciones` cuenta el total. Con el tope en 2 y una
    sola posición abierta, un segundo short del MISMO símbolo pasaba las
    dos.
    """
    from signals import reglas
    from signals.modelo import Signal
    s = Signal(symbol="LTCUSDT", setup="A", side="short", entry=58.92,
               entry_type="limit", stop=59.12, targets=[58.03], rr=4.47)

    abierta = [{"symbol": "LTCUSDT", "side": "short", "margen_usd": 4591.08}]
    assert reglas.regla_simbolo_repetido(s, abierta) is not None
    # Las dos reglas viejas la dejaban pasar: por eso hacía falta una nueva.
    assert reglas.regla_max_posiciones(s, abierta) is None
    assert reglas.regla_correlacion(s, abierta) is None

    # El mismo símbolo del otro lado no es la misma apuesta repetida.
    otro_lado = [{"symbol": "LTCUSDT", "side": "long"}]
    assert reglas.regla_simbolo_repetido(s, otro_lado) is None
    # Y otro símbolo tampoco.
    assert reglas.regla_simbolo_repetido(s, [{"symbol": "ADAUSDT",
                                              "side": "short"}]) is None


# ── 8. El día operativo no es el día UTC ───────────────────────────────────

def test_el_dia_operativo_sigue_la_zona_del_bot():
    """
    Tres operaciones cerraron a las 01:26-01:45 UTC del 23/10, que son las
    22:26-22:45 del 22/10 en Argentina. Con el corte en medianoche UTC esas
    pérdidas se cobraban contra el presupuesto del 23 y dejaban el bot
    frenado casi toda la jornada argentina siguiente, por algo que había
    pasado la noche anterior.
    """
    from execution import modos

    # 01:45 UTC del 23 = 22:45 del 22 en Buenos Aires.
    ahora = datetime(2026, 10, 23, 1, 45, tzinfo=timezone.utc)
    inicio = modos.inicio_del_dia(ahora)

    # El día operativo empezó a las 00:00 ART del 22, o sea 03:00 UTC del 22.
    assert inicio == datetime(2026, 10, 22, 3, 0, tzinfo=timezone.utc)
    # Y por lo tanto esas operaciones caen DENTRO del día que ya terminó.
    assert inicio < ahora


def test_a_media_jornada_el_dia_empezo_hoy():
    from execution import modos
    ahora = datetime(2026, 10, 23, 15, 0, tzinfo=timezone.utc)  # 12:00 ART
    assert modos.inicio_del_dia(ahora) == datetime(2026, 10, 23, 3, 0,
                                                   tzinfo=timezone.utc)


def test_los_tres_modulos_usan_el_mismo_dia(datos_aislados):
    """
    Estaba escrito tres veces: kill switch, pausas y resumen. Que uno
    quedara corrido de los otros significa frenar por un presupuesto y
    reportar contra otro.
    """
    import inspect
    from execution import kill_switch, pausas, resumen
    for mod in (kill_switch, pausas, resumen):
        fuente = inspect.getsource(mod)
        assert "inicio_del_dia" in fuente, f"{mod.__name__} no usa el día común"
        assert "replace(hour=0, minute=0, second=0, microsecond=0)" not in fuente, \
            f"{mod.__name__} todavía corta el día en UTC por su cuenta"


# ── 9. TP1 parcial y stop a break-even ─────────────────────────────────────

def _trade_cs(setup="C", **kw):
    """Un trade de C o S, con dos objetivos, ya llenado."""
    base = {"modo": "PAPER", "estado": "abierto", "setup": setup,
            "symbol": "BTCUSDT", "side": "long", "entry": 100.0,
            "stop": 99.0, "targets": [102.0, 106.0], "qty": 1.0,
            "riesgo_usd": 1.0, "order_link_id": "liqcs",
            "abierto_at": "2026-10-23T00:00:00Z",
            "llenado_at": "2026-10-23T00:00:00Z"}
    base.update(kw)
    return base


def _velas(*rangos):
    """Velas [t, open, high, low, close] a partir de pares (bajo, alto)."""
    return [[1792800000000 + i * 900000, str(b), str(a), str(b), str(a)]
            for i, (b, a) in enumerate(rangos)]


def test_tp1_cierra_la_mitad_y_mueve_el_stop(datos_aislados, monkeypatch):
    """
    Tocar TP1 no cierra la operación: cierra la mitad y el resto sigue con
    el stop en break-even.
    """
    import importlib
    from execution import seguimiento
    importlib.reload(seguimiento)

    trade = _trade_cs()
    # Una vela que toca 102 (TP1) y no llega a 106.
    monkeypatch.setattr(seguimiento, "_velas",
                        lambda s, d: _velas((101.0, 103.0)))
    r = seguimiento._resolver_paper(trade)

    assert r is None, "con TP1 tocado y sin TP2 ni stop, sigue abierta"
    assert trade["parcial_tp1_at"], "no anotó el parcial"
    assert trade["parcial_r"] == 2.0
    assert trade["stop"] == trade["entry"],         "en simulación el BE es la entrada: correrlo por comisiones que el "         "resolutor no modela inventaría una ganancia"


def test_despues_de_tp1_el_stop_no_pierde_1r(datos_aislados, monkeypatch):
    """
    Un trade que tocó TP1 y volvió NO vale -1R ni 0: vale la mitad de lo
    que ganó en TP1.
    """
    import importlib
    from execution import seguimiento
    importlib.reload(seguimiento)

    trade = _trade_cs(parcial_tp1_at="2026-10-23T01:00:00Z", parcial_r=2.0)
    # El precio vuelve al break-even.
    monkeypatch.setattr(seguimiento, "_velas",
                        lambda s, d: _velas((99.5, 101.0)))
    r = seguimiento._resolver_paper(trade)

    assert r["estado"] == "cerrado"
    assert "break-even" in r["motivo_cierre"]
    # 0,5 × 2R del primer tramo + 0,5 × 0 del segundo. Exacto, no aproximado:
    # si da 1,038 es que el BE se corrió por comisiones que nadie descontó.
    assert r["r_bruto"] == pytest.approx(1.0, abs=0.001)
    # R neto: las comisiones de ida y vuelta (0,075R), sin deslizamiento (el BE no es un stop completo)
    assert r["r_multiple"] == pytest.approx(1.0 - 0.075, abs=0.001)


def test_tp2_paga_el_promedio_de_los_dos_tramos(datos_aislados, monkeypatch):
    import importlib
    from execution import seguimiento
    importlib.reload(seguimiento)

    trade = _trade_cs(parcial_tp1_at="2026-10-23T01:00:00Z", parcial_r=2.0)
    monkeypatch.setattr(seguimiento, "_velas",
                        lambda s, d: _velas((105.0, 107.0)))
    r = seguimiento._resolver_paper(trade)

    # 0,5 × 2R + 0,5 × 6R = 4R
    assert r["r_bruto"] == pytest.approx(4.0, abs=0.01)
    assert r["r_multiple"] == pytest.approx(4.0 - 0.075, abs=0.01)


def test_a_y_b_no_cambian_de_gestion(datos_aislados, monkeypatch):
    """
    A y B vienen midiéndose con cierre entero en el objetivo. Cambiarles la
    gestión mezclaría dos estrategias en el mismo promedio y su veredicto
    dejaría de significar lo que dice.
    """
    import importlib
    from execution import seguimiento
    importlib.reload(seguimiento)

    trade = _trade_cs(setup="A")
    monkeypatch.setattr(seguimiento, "_velas",
                        lambda s, d: _velas((101.0, 103.0)))
    r = seguimiento._resolver_paper(trade)

    assert r["estado"] == "cerrado", "A tiene que cerrar entero en el objetivo"
    assert r["r_bruto"] == 2.0
    assert r["r_multiple"] == pytest.approx(2.0 - 0.075, abs=1e-3)
    assert "parcial_tp1_at" not in trade


def test_el_break_even_descuenta_comisiones(datos_aislados):
    """
    Un BE exacto al precio de entrada deja una pérdida chica: las
    comisiones ya se pagaron. El stop se corre para que BE sea cero.
    """
    import importlib
    from execution import seguimiento
    importlib.reload(seguimiento)

    largo = seguimiento.stop_a_be({"entry": 100.0, "side": "long"})
    corto = seguimiento.stop_a_be({"entry": 100.0, "side": "short"})
    assert largo > 100.0 and corto < 100.0
    assert largo == pytest.approx(100 * (1 + seguimiento.COMISION_IDA_VUELTA))
