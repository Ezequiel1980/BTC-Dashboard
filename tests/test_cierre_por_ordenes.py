"""
Cierre reconstruido desde el historial de órdenes cuando closed-pnl no tiene la fila (caso real: short de ETH del 20/11/2026,
entrada 1755,91, objetivo ejecutado a 1716,12; Bybit demo no generó closed-pnl ni ejecuciones).
"""
import importlib

import pytest

from tests.test_bot import datos_aislados  # noqa: F401  (fixture)

TRADE = {"symbol": "ETHUSDT", "side": "short", "modo": "LIVE", "estado": "abierto", "qty": 5.5, "entry": 1755.91, "riesgo_usd": 55.0,
         "order_link_id": "liq2d1ab20f994046e31d8c64bc", "abierto_at": "2026-11-20T11:16:11Z"}

ENTRADA = {"orderId": "f566334d", "orderLinkId": "liq2d1ab20f994046e31d8c64bc", "side": "Sell", "qty": "5.5", "cumExecQty": "5.5",
           "avgPrice": "1755.91", "cumExecFee": "2.1246511", "cumExecValue": "9657.505", "orderStatus": "Filled", "stopOrderType": "",
           "reduceOnly": False, "updatedTime": "1795182633837"}
TP = {"orderId": "a53e3fe0", "orderLinkId": "", "side": "Buy", "qty": "5.5", "cumExecQty": "5.5", "avgPrice": "1716.12",
      "cumExecFee": "5.7103893", "cumExecValue": "9438.66", "orderStatus": "Filled", "stopOrderType": "TakeProfit", "reduceOnly": True,
      "updatedTime": "1795187414416"}
SL_CANCELADO = {"orderId": "0184ea89", "orderLinkId": "", "side": "Buy", "qty": "5.5", "cumExecQty": "0", "cumExecValue": "0", "cumExecFee": "0",
                "orderStatus": "Deactivated", "stopOrderType": "StopLoss", "reduceOnly": True, "updatedTime": "1795187414416"}


@pytest.fixture
def seg(datos_aislados, monkeypatch):  # noqa: F811
    from execution import seguimiento
    importlib.reload(seguimiento)
    from signals import bybit_auth

    def usar(ordenes, ok=True):
        monkeypatch.setattr(bybit_auth, "get", lambda ruta, params=None: {"ok": ok, "result": {"list": ordenes}})
    return seguimiento, usar


def test_el_caso_real_se_resuelve_como_ganancia(seg):
    seguimiento, usar = seg
    usar([TP, SL_CANCELADO, ENTRADA])
    r = seguimiento._cierre_por_ordenes(TRADE, [])
    assert r["estado"] == "cerrado"
    assert r["salida"] == 1716.12
    assert abs(r["pnl_usd"] - 211.0100) < 1e-3          # (9657,505 - 9438,66) - (2,1246511 + 5,7103893)
    assert r["r_multiple"] == 3.837
    assert r["cierre_por_ordenes"] and r["pnl_sin_funding"]
    assert r["cerrado_at"] == "2026-11-20T15:10:14Z"


def test_un_long_con_stop_pierde(seg):
    seguimiento, usar = seg
    trade = dict(TRADE, side="long")
    entrada = dict(ENTRADA, side="Buy", cumExecValue="9000", cumExecFee="2")
    salida = dict(TP, side="Sell", cumExecValue="8945", cumExecFee="5", stopOrderType="StopLoss")
    usar([salida, entrada])
    r = seguimiento._cierre_por_ordenes(trade, [])
    assert abs(r["pnl_usd"] - (-55 - 7)) < 1e-9


@pytest.mark.parametrize("mutar", ["sin_entrada", "entrada_parcial", "salida_parcial", "sin_salida", "salida_anterior", "lado_equivocado"])
def test_ante_cualquier_duda_no_resuelve(seg, mutar):
    seguimiento, usar = seg
    entrada, tp = dict(ENTRADA), dict(TP)
    if mutar == "sin_entrada":
        entrada["orderLinkId"] = "otra"
    if mutar == "entrada_parcial":
        entrada["cumExecQty"] = "3"
    if mutar == "salida_parcial":
        tp["cumExecQty"] = "2"
    if mutar == "salida_anterior":
        tp["updatedTime"] = "1795100000000"           # antes de que se llenara la entrada
    if mutar == "lado_equivocado":
        tp["side"] = "Sell"
    usar([] if mutar == "sin_salida" else [tp, entrada])
    assert seguimiento._cierre_por_ordenes(TRADE, []) is None


def test_con_hermanos_no_se_mete(seg):
    seguimiento, usar = seg
    usar([TP, ENTRADA])
    assert seguimiento._cierre_por_ordenes(TRADE, [dict(TRADE)]) is None


def test_si_el_exchange_no_responde_no_inventa(seg):
    seguimiento, usar = seg
    usar([TP, ENTRADA], ok=False)
    assert seguimiento._cierre_por_ordenes(TRADE, []) is None


def test_resolver_live_usa_el_respaldo_y_closed_pnl_tiene_prioridad(seg, monkeypatch):
    seguimiento, usar = seg
    from signals import bybit_auth

    def get(ruta, params=None):
        if ruta == "/v5/position/closed-pnl":
            return {"ok": True, "result": {"list": []}}
        return {"ok": True, "result": {"list": [TP, ENTRADA]}}
    monkeypatch.setattr(bybit_auth, "get", get)
    assert seguimiento._resolver_live(TRADE)["cierre_por_ordenes"] is True

    fila = {"side": "Buy", "updatedTime": "1795187414416", "closedPnl": "-1.0", "closedSize": "5.5", "avgExitPrice": "1760",
            "avgEntryPrice": "1755.91", "openFee": "1", "closeFee": "1"}
    monkeypatch.setattr(bybit_auth, "get", lambda ruta, params=None: {"ok": True, "result": {"list": [fila] if "closed-pnl" in ruta else [TP, ENTRADA]}})
    r = seguimiento._resolver_live(TRADE)
    assert r["pnl_usd"] == -1.0 and "cierre_por_ordenes" not in r


def test_el_motivo_dice_sl_o_tp(seg):
    seguimiento, usar = seg
    # por el tipo de orden que informa Bybit
    usar([TP, SL_CANCELADO, ENTRADA])
    assert seguimiento._cierre_por_ordenes(TRADE, [])["motivo_cierre"] == "objetivo (TP)"
    sl = dict(TP, stopOrderType="StopLoss", cumExecValue="9700", cumExecFee="5")
    usar([sl, ENTRADA])
    assert seguimiento._cierre_por_ordenes(TRADE, [])["motivo_cierre"] == "stop loss (SL)"
    # por cercanía cuando no hay tipo (closed-pnl): short entrada 1755,91, stop 1765,91, objetivo 1717,64
    t = dict(TRADE, stop=1765.91, targets=[1717.64])
    assert seguimiento.motivo_de_salida(t, 1761.17) == "stop loss (SL)"
    assert seguimiento.motivo_de_salida(t, 1716.12) == "objetivo (TP)"
    assert seguimiento.motivo_de_salida(dict(t, stop=1755.9), 1755.4) == "stop loss (SL)"      # stop movido a break-even
    assert seguimiento.motivo_de_salida({"symbol": "X"}, 100) == "cerrado en el exchange"        # sin datos no inventa
