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


def _sin_posicion(monkeypatch, ok=True, size="0"):
    """Lo que dice el exchange sobre la posición del símbolo tras cancelar: ninguna, o una con tamaño."""
    from signals import bybit_auth     # el módulo real: parchear el proxy de signals.exchange deja un atributo permanente
    lista = [{"size": size}] if size != "0" else []
    monkeypatch.setattr(bybit_auth, "posiciones", lambda s: {"ok": ok, "result": {"list": lista}})


def _seguimiento(datos_aislados, trades):
    from execution import seguimiento
    importlib.reload(seguimiento)
    (datos_aislados / "bot_trades.json").write_text(json.dumps({"trades": trades}), encoding="utf-8")
    return seguimiento


def test_cancela_la_entrada_pendiente_si_bybit_confirma(datos_aislados, monkeypatch):
    seg = _seguimiento(datos_aislados, [_trade("colocada")])
    monkeypatch.setattr(seg, "_cancelar_orden", lambda t: True)
    _sin_posicion(monkeypatch)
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
    _sin_posicion(monkeypatch)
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
    _sin_posicion(monkeypatch)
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
    _sin_posicion(monkeypatch)
    seg.cancelar_entradas_pendientes("pérdida diaria -4.1R", origen="la pausa por pérdida")
    t = json.loads((datos_aislados / "bot_trades.json").read_text(encoding="utf-8"))["trades"][0]
    assert t["motivo_cierre"] == "cancelada por la pausa por pérdida: pérdida diaria -4.1R"


def test_orden_llena_a_medias_no_se_marca_cancelada(datos_aislados, monkeypatch):
    """Cancelar el resto de una orden parcialmente llena deja una posición real: marcarla "cancelado" la escondería de la
    exposición y de las pérdidas medidas. Se deja como está y el seguimiento la pasa a "abierto"."""
    seg = _seguimiento(datos_aislados, [_trade("colocada")])
    monkeypatch.setattr(seg, "_cancelar_orden", lambda t: True)
    _sin_posicion(monkeypatch, size="0.1")
    assert seg.cancelar_entradas_pendientes("x") == []
    t = json.loads((datos_aislados / "bot_trades.json").read_text(encoding="utf-8"))["trades"][0]
    assert t["estado"] == "colocada"


def test_si_no_se_puede_consultar_la_posicion_no_se_marca_cancelada(datos_aislados, monkeypatch):
    seg = _seguimiento(datos_aislados, [_trade("colocada")])
    monkeypatch.setattr(seg, "_cancelar_orden", lambda t: True)
    _sin_posicion(monkeypatch, ok=False)
    assert seg.cancelar_entradas_pendientes("x") == []
    t = json.loads((datos_aislados / "bot_trades.json").read_text(encoding="utf-8"))["trades"][0]
    assert t["estado"] == "colocada"


def test_una_cancelacion_que_falla_deja_un_warning(datos_aislados, monkeypatch, caplog):
    import logging
    seg = _seguimiento(datos_aislados, [_trade("colocada")])
    monkeypatch.setattr(seg, "_cancelar_orden", lambda t: False)
    with caplog.at_level(logging.WARNING):
        seg.cancelar_entradas_pendientes("x", origen="la pausa por pérdida")
    assert any("no se confirmó la cancelación" in r.message and r.levelno >= logging.WARNING for r in caplog.records)


def test_si_closed_pnl_falla_el_trade_queda_sin_resolver_y_no_como_abierto(datos_aislados, monkeypatch):
    """Antes `_resolver_live` devolvía None y `actualizar` lo contaba como "sigue abierto": un cierre que el exchange no
    quiso contestar quedaba fuera del R que mide la pausa."""
    from signals import bybit_auth
    seg = _seguimiento(datos_aislados, [_trade("colocada")])
    monkeypatch.setattr(bybit_auth, "get", lambda *a, **k: {"ok": False, "motivo": "timeout"})
    r = seg.actualizar()
    assert r["cambios"] == []
    assert [(x["symbol"], x["estado"]) for x in r["sin_resolver"]] == [("ETHUSDT", "colocada")]
    assert "timeout" in r["sin_resolver"][0]["motivo"]


def test_una_excepcion_en_un_trade_live_lo_deja_sin_resolver_pero_no_a_un_virtual(datos_aislados, monkeypatch):
    seg = _seguimiento(datos_aislados, [_trade("abierto", symbol="BTCUSDT"), _trade("abierto", modo="VIRTUAL", symbol="SOLUSDT")])
    monkeypatch.setattr(seg, "_resolver_live", lambda t, h: (_ for _ in ()).throw(OSError("sin red")))
    monkeypatch.setattr(seg, "_resolver_paper", lambda t: (_ for _ in ()).throw(ValueError("sin velas")))
    r = seg.actualizar()
    assert [x["symbol"] for x in r["sin_resolver"]] == ["BTCUSDT"]


def test_un_trade_que_sigue_abierto_sin_error_no_cuenta_como_sin_resolver(datos_aislados, monkeypatch):
    seg = _seguimiento(datos_aislados, [_trade("abierto")])
    monkeypatch.setattr(seg, "_resolver_live", lambda t, h: None)
    assert seg.actualizar()["sin_resolver"] == []


def _fila_cierre(size="0.5", symbol="BTCUSDT"):
    # un cierre de OTRO trade del mismo símbolo y lado (long: el cierre es una venta), posterior a la orden
    return {"side": "Sell", "closedSize": size, "avgExitPrice": "100", "avgEntryPrice": "101", "closedPnl": "-1",
            "openFee": "0", "closeFee": "0", "updatedTime": "4102444800000", "orderId": "x", "symbol": symbol}


def test_una_orden_sin_llenar_no_queda_sin_resolver_por_el_cierre_de_otro_trade(datos_aislados, monkeypatch):
    """Regresión de la re-auditoría: una orden `colocada` con cantidad distinta que topa con la fila de otro trade daba
    ConsultaFallida y pausaba todos los ciclos para siempre. Debe quedar como siempre (None; lo vigila `trabados`)."""
    from signals import bybit_auth
    t = _trade("colocada", symbol="BTCUSDT", side="long", qty=0.2, entry=101.0)
    seg = _seguimiento(datos_aislados, [t])
    monkeypatch.setattr(bybit_auth, "get", lambda *a, **k: {"ok": True, "result": {"list": [_fila_cierre()]}})
    r = seg.actualizar()
    assert r["sin_resolver"] == [] and r["cambios"] == []


def test_un_trade_ya_llenado_con_un_cierre_imposible_de_repartir_si_queda_sin_resolver(datos_aislados, monkeypatch):
    from signals import bybit_auth
    t = _trade("abierto", symbol="BTCUSDT", side="long", qty=0.2, entry=101.0)
    seg = _seguimiento(datos_aislados, [t])
    monkeypatch.setattr(bybit_auth, "get", lambda *a, **k: {"ok": True, "result": {"list": [_fila_cierre()]}})
    r = seg.actualizar()
    assert [x["symbol"] for x in r["sin_resolver"]] == ["BTCUSDT"]
