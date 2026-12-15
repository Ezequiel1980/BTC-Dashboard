"""
Un bot frenado por el kill switch no genera ni coloca nada, pero sigue registrando lo que existe, cancela las
entradas pendientes y publica el estado del panel. (13-15/11/2026: el ciclo cortaba en el freno sin publicar y sin
vencer las órdenes: el panel mostraba "operando" y una orden de ETH vivía 47 h en Bybit mientras Telegram decía FRENADO.)
"""
import importlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# El aislamiento de datos (autouse) vive en test_bot.py: sin él estos tests escribirían en el ~/liq-collector real.
from tests.test_bot import datos_aislados  # noqa: E402,F401


def _trade(estado, modo="LIVE", symbol="ETHUSDT", **extra):
    return {"symbol": symbol, "setup": "A", "side": "short", "modo": modo, "estado": estado,
            "order_link_id": f"liq-{symbol}-{estado}-{modo}", "abierto_at": "2026-11-13T13:46:14Z", **extra}


def _seguimiento(datos_aislados, trades):
    from execution import seguimiento
    importlib.reload(seguimiento)
    (datos_aislados / "bot_trades.json").write_text(json.dumps({"trades": trades}), encoding="utf-8")
    return seguimiento


def test_cancela_la_entrada_pendiente_si_bybit_confirma(datos_aislados, monkeypatch):
    seg = _seguimiento(datos_aislados, [_trade("colocada")])
    monkeypatch.setattr(seg, "_cancelar_orden", lambda t: True)
    r = seg.cancelar_entradas_pendientes("pérdida diaria -3.48R")
    assert [(c["symbol"], c["a"]) for c in r] == [("ETHUSDT", "cancelado")]
    t = json.loads((datos_aislados / "bot_trades.json").read_text(encoding="utf-8"))["trades"][0]
    assert t["estado"] == "cancelado" and "kill switch" in t["motivo_cierre"] and t["r_multiple"] is None


def test_si_bybit_no_confirma_no_se_inventa_una_cancelacion(datos_aislados, monkeypatch):
    # puede haberse llenado justo antes: el seguimiento del ciclo siguiente le pregunta al exchange
    seg = _seguimiento(datos_aislados, [_trade("colocada")])
    monkeypatch.setattr(seg, "_cancelar_orden", lambda t: False)
    assert seg.cancelar_entradas_pendientes("x") == []
    t = json.loads((datos_aislados / "bot_trades.json").read_text(encoding="utf-8"))["trades"][0]
    assert t["estado"] == "colocada"


def test_no_toca_posiciones_abiertas_ni_virtuales(datos_aislados, monkeypatch):
    seg = _seguimiento(datos_aislados, [_trade("abierto"), _trade("abierto", symbol="BTCUSDT"),
                                        _trade("colocada", modo="VIRTUAL", symbol="SOLUSDT"),
                                        _trade("pendiente", modo="PAPER", symbol="ARBUSDT")])
    llamadas = []
    monkeypatch.setattr(seg, "_cancelar_orden", lambda t: llamadas.append(t["symbol"]) or True)
    assert seg.cancelar_entradas_pendientes("x") == [] and llamadas == []


def test_un_error_al_cancelar_no_rompe_y_sigue_con_las_demas(datos_aislados, monkeypatch):
    seg = _seguimiento(datos_aislados, [_trade("colocada", symbol="ETHUSDT"), _trade("pendiente", symbol="BTCUSDT")])

    def cancelar(t):
        if t["symbol"] == "ETHUSDT":
            raise OSError("sin red")
        return True
    monkeypatch.setattr(seg, "_cancelar_orden", cancelar)
    assert [c["symbol"] for c in seg.cancelar_entradas_pendientes("x")] == ["BTCUSDT"]


def _ciclo_con_freno(datos_aislados, monkeypatch, trades):
    """Corre ciclo.correr() con el kill switch activo y todo lo externo reemplazado. Devuelve (resultado, llamadas)."""
    from execution import ciclo, kill_switch, seguimiento
    importlib.reload(seguimiento)
    (datos_aislados / "bot_trades.json").write_text(json.dumps({"trades": trades}), encoding="utf-8")
    llamadas = []
    monkeypatch.setattr(kill_switch, "activo", lambda: True)
    monkeypatch.setattr(kill_switch, "leer", lambda: {"motivo": "pérdida diaria -3.48R (tope -3.0R)"})
    monkeypatch.setattr(seguimiento, "actualizar", lambda: llamadas.append("seguimiento") or {"revisado": 1, "cambios": []})
    monkeypatch.setattr(seguimiento, "_cancelar_orden", lambda t: llamadas.append("cancelar:" + t["symbol"]) or True)
    monkeypatch.setattr(ciclo, "publicar_estado", lambda out=None: llamadas.append("publicar"))
    import signals.motor as motor
    monkeypatch.setattr(motor, "correr", lambda **k: llamadas.append("MOTOR") or {})
    from execution import avisos
    monkeypatch.setattr(avisos, "alarma", lambda t, c: llamadas.append("aviso"))
    return ciclo.correr(), llamadas


def test_el_bot_frenado_registra_cancela_y_publica_pero_no_genera_senales(datos_aislados, monkeypatch):
    r, llamadas = _ciclo_con_freno(datos_aislados, monkeypatch, [_trade("colocada")])
    assert r["ejecutado"] is False and "kill switch activo" in r["motivo"]
    assert "seguimiento" in llamadas and "cancelar:ETHUSDT" in llamadas and "publicar" in llamadas
    assert "MOTOR" not in llamadas, "un bot frenado no genera ni coloca nada"
    assert [c["symbol"] for c in r["entradas_canceladas"]] == ["ETHUSDT"] and "aviso" in llamadas


def test_el_aviso_de_cancelacion_solo_sale_cuando_hubo_algo_que_cancelar(datos_aislados, monkeypatch):
    r, llamadas = _ciclo_con_freno(datos_aislados, monkeypatch, [_trade("abierto")])
    assert "entradas_canceladas" not in r and "aviso" not in llamadas and "publicar" in llamadas


def test_si_publicar_falla_el_ciclo_igual_devuelve_el_motivo(datos_aislados, monkeypatch):
    from execution import ciclo, kill_switch, seguimiento
    importlib.reload(seguimiento)
    monkeypatch.setattr(kill_switch, "activo", lambda: True)
    monkeypatch.setattr(kill_switch, "leer", lambda: {"motivo": "m"})
    monkeypatch.setattr(seguimiento, "actualizar", lambda: {"revisado": 0, "cambios": []})
    monkeypatch.setattr(seguimiento, "cancelar_entradas_pendientes", lambda m: [])

    def mal(out=None):
        raise RuntimeError("bybit caído")
    monkeypatch.setattr(ciclo, "publicar_estado", mal)
    assert "kill switch activo" in ciclo.correr()["motivo"]


def test_el_bot_frenado_sigue_anotando_el_saldo_cada_hora(datos_aislados, monkeypatch):
    from execution import ciclo, pausas
    anotados = []
    monkeypatch.setattr(pausas, "anotar_historial", lambda d: anotados.append(d) or True)
    monkeypatch.setattr(ciclo, "_composicion", lambda: {"equity_total": 170000.0, "usdt_equity": 49573.02,
                                                        "expuesto_a_precio_usd": 120000.0, "btc_usd": 65000.0})
    monkeypatch.setattr(ciclo, "_capital", lambda: 49573.02)
    _ciclo_con_freno(datos_aislados, monkeypatch, [])
    assert len(anotados) == 1 and anotados[0]["usdt"] == 49573.02 and anotados[0]["capital_bot"] == 49573.02


def test_si_no_se_puede_leer_la_cuenta_no_se_anota_nada_ni_se_rompe(datos_aislados, monkeypatch):
    from execution import ciclo, pausas
    anotados = []
    monkeypatch.setattr(pausas, "anotar_historial", lambda d: anotados.append(d))
    monkeypatch.setattr(ciclo, "_composicion", lambda: None)
    monkeypatch.setattr(ciclo, "_capital", lambda: None)
    r, _ = _ciclo_con_freno(datos_aislados, monkeypatch, [])
    assert anotados == [] and r["ejecutado"] is False


def test_el_motivo_dice_quien_cancelo(datos_aislados, monkeypatch):
    seg = _seguimiento(datos_aislados, [_trade("colocada")])
    monkeypatch.setattr(seg, "_cancelar_orden", lambda t: True)
    seg.cancelar_entradas_pendientes("pérdida diaria -4.1R", origen="la pausa por pérdida")
    t = json.loads((datos_aislados / "bot_trades.json").read_text(encoding="utf-8"))["trades"][0]
    assert t["motivo_cierre"] == "cancelada por la pausa por pérdida: pérdida diaria -4.1R"
