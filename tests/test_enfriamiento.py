"""Enfriamiento tras un stop (sólo el bot real lo configura)."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from execution import enfriamiento

AHORA = datetime(2026, 12, 15, 18, 0, 0, tzinfo=timezone.utc)


def _t(cerrado_h_atras, motivo="stop loss (SL)", r=-1.1, symbol="BTCUSDT", modo="LIVE"):
    c = (AHORA - timedelta(hours=cerrado_h_atras)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"estado": "cerrado", "cerrado_at": c, "motivo_cierre": motivo, "r_multiple": r, "symbol": symbol, "modo": modo}


def _dir(tmp_path, trades):
    (tmp_path / "bot_trades.json").write_text(json.dumps({"trades": trades}), encoding="utf-8")
    return tmp_path


@pytest.fixture(autouse=True)
def _horas(monkeypatch):
    monkeypatch.setenv("BOT_ENFRIAMIENTO_TRAS_STOP_H", "4")


def test_sin_configurar_no_hace_nada(tmp_path, monkeypatch):
    monkeypatch.delenv("BOT_ENFRIAMIENTO_TRAS_STOP_H")
    assert enfriamiento.vigente(AHORA, _dir(tmp_path, [_t(0.1)])) is None


def test_valor_roto_no_bloquea(tmp_path, monkeypatch):
    monkeypatch.setenv("BOT_ENFRIAMIENTO_TRAS_STOP_H", "cuatro")
    assert enfriamiento.vigente(AHORA, _dir(tmp_path, [_t(0.1)])) is None


def test_un_stop_reciente_enfria_hasta_cumplir_las_horas(tmp_path):
    r = enfriamiento.vigente(AHORA, _dir(tmp_path, [_t(1.0)]))
    assert r and r["hasta"] == (AHORA + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ") and r["horas"] == 4.0


def test_pasadas_las_horas_ya_no_enfria(tmp_path):
    assert enfriamiento.vigente(AHORA, _dir(tmp_path, [_t(4.5)])) is None


def test_cuenta_el_ultimo_stop_no_el_primero(tmp_path):
    r = enfriamiento.vigente(AHORA, _dir(tmp_path, [_t(10), _t(2, symbol="ETHUSDT")]))
    assert r and r["symbol"] == "ETHUSDT"


@pytest.mark.parametrize("trade", [
    _t(0.5, motivo="objetivo (TP)", r=2.0),
    _t(0.5, motivo="tiempo (24 h)", r=-0.4),
    _t(0.5, motivo="stop loss (SL)", r=0.0),      # stop en break-even
    _t(0.5, motivo="stop loss (SL)", r=0.3),      # stop con ganancia
    _t(0.5, modo="VIRTUAL"),                      # virtual: no es del bot
    {"estado": "colocada", "motivo_cierre": "stop loss (SL)", "r_multiple": -1, "cerrado_at": "2026-12-15T17:30:00Z"},
])
def test_no_cuentan_cierres_que_no_son_un_stop_con_perdida(tmp_path, trade):
    assert enfriamiento.vigente(AHORA, _dir(tmp_path, [trade])) is None


def test_stop_por_empate_con_el_objetivo_cuenta(tmp_path):
    assert enfriamiento.vigente(AHORA, _dir(tmp_path, [_t(0.5, motivo="stop (empate con el objetivo en la misma vela)")]))


def test_registro_ilegible_no_bloquea(tmp_path):
    (tmp_path / "bot_trades.json").write_text("{roto", encoding="utf-8")
    assert enfriamiento.vigente(AHORA, tmp_path) is None
