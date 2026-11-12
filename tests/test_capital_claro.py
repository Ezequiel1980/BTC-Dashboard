"""
Capital que se explica solo: la billetera demo tiene 1 BTC y 1 ETH, así que el "capital del bot"
se mueve con el precio aunque el bot no opere. Lo que se mide acá:

  - la composición de la billetera (USDT vs. monedas que se revalúan);
  - que la pausa por drawdown mida lo que hace el bot (saldo en USDT) y no el precio del BTC;
  - que el historial explique el cambio de un día al otro;
  - que el P&L en USD no cuente los trades virtuales.
"""

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from execution import pausas  # noqa: E402
from signals import capital  # noqa: E402


# --- Composición de la billetera -------------------------------------------------------------

SALDO = {
    "ok": True, "equity_total": 174500.45,
    "monedas": {
        "USDC": {"saldo": 50000.0, "equity": 50000.0, "usd": 49987.95},
        "BTC": {"saldo": 1.0, "equity": 1.0, "usd": 72966.03},
        "ETH": {"saldo": 1.0, "equity": 1.0, "usd": 2024.60},
        "USDT": {"saldo": 49585.29, "equity": 49585.29, "usd": 49521.87},
    },
}


@pytest.fixture
def billetera(monkeypatch):
    from signals import bybit_auth
    capital._CACHE.clear()
    monkeypatch.setattr(bybit_auth, "saldo", lambda *a, **k: SALDO)
    yield
    capital._CACHE.clear()


def test_la_composicion_separa_el_usdt_de_lo_que_se_revalua(billetera):
    c = capital.composicion(forzar=True)
    assert c["usdt_equity"] == 49585.29
    por_moneda = {f["moneda"]: f for f in c["monedas"]}
    assert por_moneda["BTC"]["se_revalua"] and por_moneda["ETH"]["se_revalua"]
    assert not por_moneda["USDC"]["se_revalua"] and not por_moneda["USDT"]["se_revalua"]
    assert c["expuesto_a_precio_usd"] == pytest.approx(72966.03 + 2024.60)
    assert c["expuesto_a_precio_pct"] == pytest.approx(43.0, abs=0.1)


def test_el_capital_del_bot_cambia_con_el_precio_del_btc(billetera):
    c = capital.composicion(forzar=True)
    # 10% de BTC y ETH juntos: 7.499 USD de equity, la mitad (50%) es capital del bot
    assert c["capital_por_10pct"] == pytest.approx((72966.03 + 2024.60) * 0.10 * capital.CAPITAL_PCT, abs=0.01)


def test_ordena_de_mayor_a_menor_valor(billetera):
    usd = [f["usd"] for f in capital.composicion(forzar=True)["monedas"]]
    assert usd == sorted(usd, reverse=True)


def test_el_resumen_incluye_la_composicion(billetera):
    r = capital.resumen(forzar=True)
    assert r["ok"] and r["composicion"]["usdt_equity"] == 49585.29
    # desde la v6 el capital es el saldo en USDT, no el equity total
    assert r["base"] == "usdt" and r["base_usd"] == pytest.approx(49585.29)
    assert r["capital_bot"] == pytest.approx(49585.29 * capital.CAPITAL_PCT, abs=0.01)
    assert r["margen_por_trade"] == pytest.approx(r["capital_bot"] * capital.MARGEN_POR_TRADE_PCT, abs=0.01)
    assert r["equity_total"] == pytest.approx(174500.45)


def test_sin_saldo_no_hay_composicion(monkeypatch):
    from signals import bybit_auth
    capital._CACHE.clear()
    monkeypatch.setattr(bybit_auth, "saldo", lambda *a, **k: {"ok": False, "motivo": "sin red"})
    assert capital.composicion(forzar=True) is None
    capital._CACHE.clear()


# --- La pausa por drawdown mide lo que hace el bot -------------------------------------------------

@pytest.fixture
def aislado(tmp_path, monkeypatch):
    monkeypatch.setattr(pausas, "DATA_DIR", tmp_path)
    monkeypatch.setattr(pausas, "ESTADO_PATH", tmp_path / "bot_pausas.json")
    monkeypatch.setattr(pausas, "HISTORIAL_PATH", tmp_path / "bot_equity_historial.jsonl")
    return tmp_path


def test_una_caida_del_btc_no_pausa_al_bot(aislado):
    pausas.revisar(90000.0, 49585.0)                       # arranque: el máximo en USDT queda anotado
    r = pausas.revisar(79000.0, 49585.0)                   # el capital total cae 12%: sólo bajó el BTC
    assert not r["pausado"]
    assert r["drawdown_base"] == "usdt" and r["drawdown_pct"] == 0.0
    assert r["drawdown_capital_total_pct"] == pytest.approx(12.2, abs=0.1)     # sigue visible, sólo informativo


def test_una_perdida_real_si_pausa(aislado):
    pausas.revisar(90000.0, 49585.0)
    r = pausas.revisar(86000.0, 40000.0)                   # el saldo en USDT bajó 9.585 USD: 11% del capital
    assert r["pausado"]
    assert any("USDT" in m and "drawdown" in m for m in r["motivos"])
    assert r["drawdown_pct"] == pytest.approx(100 * 9585 / 86000, abs=0.01)


def test_el_maximo_en_usdt_solo_sube(aislado):
    pausas.revisar(90000.0, 49000.0)
    pausas.revisar(90000.0, 51000.0)
    pausas.revisar(90000.0, 50000.0)
    assert json.loads((aislado / "bot_pausas.json").read_text())["maximo_usdt"] == 51000.0


def test_sin_el_saldo_en_usdt_usa_el_capital_total(aislado):
    pausas.revisar(100000.0)
    r = pausas.revisar(85000.0)                            # comportamiento anterior, para no dejar el bot sin tope
    assert r["drawdown_base"] == "capital_total" and r["pausado"]


def test_la_perdida_diaria_y_semanal_siguen_midiendo_trades(aislado):
    ahora = datetime.now(timezone.utc)
    (aislado / "bot_trades.json").write_text(json.dumps({"trades": [
        {"estado": "cerrado", "modo": "LIVE", "cerrado_at": ahora.strftime("%Y-%m-%dT%H:%M:%SZ"),
         "pnl_usd": -2500.0, "r_multiple": -1.2, "riesgo_usd": 2000.0},
    ]}))
    pausas.revisar(100000.0, 49000.0)
    r = pausas.revisar(100000.0, 49000.0)
    assert r["pausado"] and any("diaria" in m for m in r["motivos"])


def test_los_trades_virtuales_no_cuentan_para_pausar(aislado):
    ahora = datetime.now(timezone.utc)
    (aislado / "bot_trades.json").write_text(json.dumps({"trades": [
        {"estado": "cerrado", "modo": "VIRTUAL", "virtual": True, "cerrado_at": ahora.strftime("%Y-%m-%dT%H:%M:%SZ"),
         "r_multiple": -1.0, "riesgo_usd": 50000.0},
    ]}))
    assert not pausas.revisar(100000.0, 49000.0)["pausado"]


# --- Historial: de dónde sale el cambio ------------------------------------------------------------

def _linea(ts, total, usdt):
    return json.dumps({"ts": ts.strftime("%Y-%m-%dT%H:%M:%SZ"), "equity_total": total, "usdt": usdt}) + "\n"


def test_el_historial_se_anota_una_vez_por_hora(aislado):
    assert pausas.anotar_historial({"equity_total": 1, "usdt": 1}) is True
    assert pausas.anotar_historial({"equity_total": 2, "usdt": 1}) is False
    assert len((aislado / "bot_equity_historial.jsonl").read_text().splitlines()) == 1


def test_el_cambio_separa_lo_que_hizo_el_bot_del_precio(aislado):
    ahora = datetime(2026, 11, 12, 12, 0, tzinfo=timezone.utc)
    (aislado / "bot_equity_historial.jsonl").write_text(
        _linea(ahora - timedelta(hours=24), 179770.0, 49585.0) + _linea(ahora - timedelta(hours=2), 175000.0, 49585.0))
    c = pausas.cambio_desde(24, {"equity_total": 174500.0, "usdt": 49585.0}, ahora=ahora)
    assert c["total"] == pytest.approx(-5270.0)
    assert c["bot_usdt"] == 0.0                              # el bot no hizo nada
    assert c["precio_y_otros"] == pytest.approx(-5270.0)     # todo fue precio


def test_el_cambio_atribuye_al_bot_lo_que_se_movio_en_usdt(aislado):
    ahora = datetime(2026, 11, 12, 12, 0, tzinfo=timezone.utc)
    (aislado / "bot_equity_historial.jsonl").write_text(_linea(ahora - timedelta(hours=24), 100000.0, 50000.0))
    c = pausas.cambio_desde(24, {"equity_total": 99700.0, "usdt": 49800.0}, ahora=ahora)
    assert c["total"] == pytest.approx(-300.0) and c["bot_usdt"] == pytest.approx(-200.0)
    assert c["precio_y_otros"] == pytest.approx(-100.0)


def test_sin_historial_viejo_no_se_inventa_el_cambio(aislado):
    ahora = datetime(2026, 11, 12, 12, 0, tzinfo=timezone.utc)
    assert pausas.cambio_desde(24, {"equity_total": 1.0, "usdt": 1.0}, ahora=ahora) is None
    (aislado / "bot_equity_historial.jsonl").write_text(_linea(ahora - timedelta(hours=3), 1.0, 1.0))
    assert pausas.cambio_desde(24, {"equity_total": 1.0, "usdt": 1.0}, ahora=ahora) is None   # sólo hay uno de hace 3 h


# --- El P&L del panel no cuenta los virtuales ---------------------------------------------------------

def test_el_pnl_en_usd_sale_solo_de_trades_reales(monkeypatch):
    from execution import ciclo, reporte
    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    trades = [
        {"estado": "cerrado", "modo": "LIVE", "cerrado_at": ahora, "r_multiple": -1.18, "pnl_usd": -59.21, "riesgo_usd": 50.0},
        {"estado": "cerrado", "modo": "LIVE", "cerrado_at": ahora, "r_multiple": -1.34, "pnl_usd": -67.32, "riesgo_usd": 50.0},
        {"estado": "cerrado", "modo": "VIRTUAL", "virtual": True, "cerrado_at": ahora, "r_multiple": 3.0, "riesgo_usd": 50.0},
        {"estado": "cerrado", "modo": "VIRTUAL", "virtual": True, "cerrado_at": ahora, "r_multiple": 3.0, "riesgo_usd": 50.0},
    ]
    monkeypatch.setattr(reporte, "_trades", lambda: trades)
    monkeypatch.setattr(ciclo, "capital_completo", lambda: {"ok": True, "equity_total": 1.0})
    monkeypatch.setattr(reporte, "_comisiones_y_funding", lambda: {"ok": False})
    r = reporte.resumen()
    assert r["pnl"]["total"]["usd"] == pytest.approx(-126.53)                 # sin los +300 teóricos de los virtuales
    assert r["pnl"]["total"]["n"] == 2
    assert r["estadisticas"]["trades"] == 2 and r["estadisticas"]["acierto_pct"] == 0.0
    assert r["virtuales"]["n"] == 2 and r["virtuales"]["r"] == pytest.approx(6.0)
