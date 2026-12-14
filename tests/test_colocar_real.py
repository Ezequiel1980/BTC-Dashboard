"""
_colocar_real: lo que se le manda a Bybit y lo que se anota. Es lo único que mueve dinero.
Sin red: se captura el cuerpo del POST.
"""
import importlib

import pytest

from tests.test_bot import señal_falsa, datos_aislados  # noqa: F401

PERMISO = {"ejecutar": True, "modo": "LIVE", "real": True, "entorno": "demo"}


@pytest.fixture
def ctx(datos_aislados, monkeypatch):
    monkeypatch.setenv("BYBIT_ENV", "demo")
    from execution import ordenes, kill_switch
    from signals import bybit_auth
    importlib.reload(ordenes)
    est = {"posts": [], "errores": [], "limpiezas": 0,
           "resp": {"ok": True, "result": {"orderId": "OID-1"}}}
    def post(ruta, cuerpo=None):
        est["posts"].append((ruta, dict(cuerpo or {})))
        return est["resp"]
    monkeypatch.setattr(bybit_auth, "post", post)
    monkeypatch.setattr(bybit_auth, "get", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("un rechazo claro o un éxito no consultan")))
    monkeypatch.setattr(kill_switch, "registrar_error", lambda d: est["errores"].append(d))
    monkeypatch.setattr(kill_switch, "limpiar_errores",
                        lambda: est.__setitem__("limpiezas", est["limpiezas"] + 1))
    return ordenes, est


def _cuerpo(est):
    assert len(est["posts"]) == 1
    ruta, cuerpo = est["posts"][0]
    assert ruta == "/v5/order/create"
    return cuerpo


def test_orden_limit_corta_va_en_una_sola_llamada_con_stop_y_tp(ctx):
    ordenes, est = ctx
    r = ordenes.colocar(señal_falsa(), PERMISO)
    c = _cuerpo(est)
    assert (c["side"], c["orderType"], c["symbol"], c["category"]) == ("Sell", "Limit", "BTCUSDT", "linear")
    assert c["price"] == "82514.7" and c["qty"] == "0.005"
    # La posición nace protegida: stop y TP viajan en la misma llamada.
    assert c["stopLoss"] == "82891.7" and c["takeProfit"] == "81163.7"
    assert c["slTriggerBy"] == "MarkPrice" and c["tpTriggerBy"] == "MarkPrice"
    assert c["reduceOnly"] is False and c["positionIdx"] == 0 and c["timeInForce"] == "GTC"
    assert r["ok"] and r["orden_id"] == "OID-1" and r["real"] is True


def test_largo_es_buy(ctx):
    ordenes, est = ctx
    ordenes.colocar(señal_falsa(side="long", stop=81000.0, targets=[84000.0]), PERMISO)
    assert _cuerpo(est)["side"] == "Buy"


def test_entrada_stop_es_market_condicional(ctx):
    ordenes, est = ctx
    ordenes.colocar(señal_falsa(entry_type="stop"), PERMISO)
    c = _cuerpo(est)
    assert c["orderType"] == "Market" and "price" not in c
    assert c["triggerPrice"] == "82514.7" and c["triggerBy"] == "LastPrice"
    assert c["triggerDirection"] == 2          # corto: dispara al cruzar hacia abajo


def test_entrada_stop_larga_dispara_hacia_arriba(ctx):
    ordenes, est = ctx
    ordenes.colocar(señal_falsa(side="long", entry_type="stop"), PERMISO)
    assert _cuerpo(est)["triggerDirection"] == 1


def test_sin_targets_no_manda_take_profit_pero_si_stop(ctx):
    ordenes, est = ctx
    ordenes.colocar(señal_falsa(targets=[]), PERMISO)
    c = _cuerpo(est)
    assert "takeProfit" not in c and "tpTriggerBy" not in c and c["stopLoss"] == "82891.7"


def test_exito_anota_colocada_con_order_id_y_limpia_errores(ctx):
    ordenes, est = ctx
    r = ordenes.colocar(señal_falsa(), PERMISO)
    (t,) = ordenes._leer_trades()["trades"]
    assert t["estado"] == "colocada" and t["order_id"] == "OID-1" and t["modo"] == "LIVE"
    assert t["order_link_id"] == r["order_link_id"] == _cuerpo(est)["orderLinkId"]
    assert t["qty"] == 0.005 and t["stop"] == 82891.7
    assert est["limpiezas"] == 1 and est["errores"] == []
    assert len(r["order_link_id"]) <= 36        # límite de Bybit


def test_rechazo_de_bybit_es_fallida_y_cuenta_como_error(ctx):
    ordenes, est = ctx
    est["resp"] = {"ok": False, "http": 200, "código": 110007, "motivo": "saldo insuficiente"}
    r = ordenes.colocar(señal_falsa(), PERMISO)
    assert not r["ok"] and r["código"] == 110007 and "saldo" in r["motivo"]
    (t,) = ordenes._leer_trades()["trades"]
    assert t["estado"] == "fallida" and t["error"] == "saldo insuficiente"
    assert len(est["errores"]) == 1 and est["limpiezas"] == 0
    assert ordenes.abiertos() == []             # una fallida no cuenta como viva


def test_sin_cantidad_no_manda_nada(ctx):
    ordenes, est = ctx
    s = señal_falsa()
    s["context"]["tamaño"] = {"ok": False}
    r = ordenes.colocar(s, PERMISO)
    assert not r["ok"] and "tamaño" in r["motivo"]
    assert est["posts"] == [] and ordenes._leer_trades()["trades"] == []


def test_misma_senal_en_la_misma_vela_no_se_manda_dos_veces(ctx):
    ordenes, est = ctx
    s = señal_falsa()
    primera = ordenes.colocar(s, PERMISO)
    segunda = ordenes.colocar(s, PERMISO)
    assert primera["ok"] and not segunda["ok"] and segunda["duplicada"]
    assert len(est["posts"]) == 1 and len(ordenes._leer_trades()["trades"]) == 1


def test_sin_permiso_no_llama_al_exchange(ctx):
    ordenes, est = ctx
    r = ordenes.colocar(señal_falsa(), {"ejecutar": False, "modo": "OFF", "motivo": "apagado"})
    assert not r["ok"] and est["posts"] == []


def test_el_id_cambia_con_la_senal(ctx):
    ordenes, _ = ctx
    a = ordenes._id_orden(señal_falsa())
    assert a == ordenes._id_orden(señal_falsa())
    assert a != ordenes._id_orden(señal_falsa(entry=82600.0))
    assert a != ordenes._id_orden(señal_falsa(side="long"))
    assert a != ordenes._id_orden(señal_falsa(setup="B"))
