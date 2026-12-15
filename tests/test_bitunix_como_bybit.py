"""
Bitunix con la interfaz de Bybit (signals/bitunix_como_bybit.py + signals/exchange.py), con los payloads REALES capturados el 14/12/2026.
Lo central: el bot (órdenes, seguimiento, reconciliación) funciona igual con el traductor, y con Bybit no cambia nada.
"""
import importlib
import json
from datetime import datetime, timezone

import pytest

from tests.test_bot import señal_falsa, datos_aislados  # noqa: F401
from signals import bitunix_auth as A
from signals import bitunix_ordenes as O
from signals import bitunix_como_bybit as B
from signals import exchange

PERMISO = {"ejecutar": True, "modo": "LIVE", "real": True, "entorno": "mainnet"}
POS_ID = "1989706123860448292"

POSICION_REAL = {"positionId": POS_ID, "symbol": "BTCUSDT", "qty": "0.0001", "side": "SELL", "avgOpenPrice": "45650.2",
                 "leverage": 1, "marginMode": "ISOLATION", "liqPrice": "-1", "unrealizedPNL": "0.0011", "ctime": "1797295976000"}
TPSL = [{"id": "1", "positionId": POS_ID, "symbol": "BTCUSDT", "tpPrice": "44960.9", "tpStopType": "LAST_PRICE", "slPrice": None,
         "slStopType": "LAST_PRICE", "tpQty": "0.0001", "slQty": None},
        {"id": "2", "positionId": POS_ID, "symbol": "BTCUSDT", "tpPrice": None, "tpStopType": "LAST_PRICE", "slPrice": "46102.1",
         "slStopType": "LAST_PRICE", "tpQty": None, "slQty": "0.0001"}]
HIST_POS = {"total": "1", "positionList": [{
    "positionId": POS_ID, "symbol": "BTCUSDT", "qty": "0.0001", "entryPrice": "45650.2", "closePrice": "45644", "side": "SELL",
    "leverage": "1", "fee": "0.002282355", "funding": "0", "realizedPNL": "-0.001662355", "ctime": "1797295976000", "mtime": "1797296040000"}]}
HIST_ORD = {"total": "2", "orderList": [
    {"orderId": "9", "symbol": "BTCUSDT", "qty": "0.0001", "tradeQty": "0.0001", "price": "MARKET", "avgPrice": "45644", "side": "BUY",
     "orderType": "MARKET", "clientId": "2132640282915094530", "reduceOnly": True, "status": "FILLED", "fee": "0.0011411",
     "realizedPNL": "0.00062", "ctime": "1797296040652", "mtime": "1797296040728"},
    {"orderId": "8", "symbol": "BTCUSDT", "qty": "0.0001", "tradeQty": "0.0001", "price": "MARKET", "avgPrice": "45650.2", "side": "SELL",
     "orderType": "MARKET", "clientId": "liqabc", "reduceOnly": False, "status": "FILLED", "fee": "0.001141255",
     "realizedPNL": "0", "ctime": "1797295977338", "mtime": "1797295977417"}]}


@pytest.fixture
def bx(monkeypatch):
    """BOT_EXCHANGE=bitunix, credenciales falsas, escritura prendida; lecturas por ruta y POST capturados."""
    monkeypatch.setenv("BOT_EXCHANGE", "bitunix")
    monkeypatch.setenv("BITUNIX_ESCRITURA", "1")
    monkeypatch.setenv("BITUNIX_API_KEY", "k" * 20)
    monkeypatch.setenv("BITUNIX_API_SECRET", "s" * 20)

    class M:
        rutas = {}
        posts = []
        post_resp = []
        errores = []

    def get(ruta, params=None):
        x = M.rutas.get(ruta)
        if callable(x):
            return x(params)
        return x if x is not None else {"ok": False, "código": None, "motivo": f"sin simular {ruta}"}

    class R:
        def __init__(self, c, status=200):
            self.c, self.status_code = c, status

        def json(self):
            return self.c

    def post(url, data=None, headers=None, timeout=None):
        M.posts.append((url, json.loads(data)))
        x = M.post_resp.pop(0)
        if isinstance(x, Exception):
            raise x
        return x

    monkeypatch.setattr(A, "_get", get)
    monkeypatch.setattr(O.requests, "post", post)
    M.rutas, M.posts, M.post_resp, M.errores, M.R = {}, [], [], [], R
    M.rutas[A.RUTA_POSICIONES] = {"ok": True, "data": [POSICION_REAL]}
    M.rutas[A.RUTA_TPSL_PENDIENTES] = {"ok": True, "data": TPSL}
    M.rutas[A.RUTA_HIST_POSICIONES] = {"ok": True, "data": HIST_POS}
    M.rutas[A.RUTA_HIST_ORDENES] = {"ok": True, "data": HIST_ORD}
    M.rutas[A.RUTA_ORDENES] = {"ok": True, "data": {"orderList": [], "total": 0}}
    return M


# --- selector de exchange ------------------------------------------------------------------------------------

def test_por_defecto_es_bybit_y_el_proxy_devuelve_el_modulo_de_siempre(monkeypatch):
    monkeypatch.delenv("BOT_EXCHANGE", raising=False)
    from signals import bybit_auth
    assert exchange.cliente() is bybit_auth
    assert exchange.bybit_auth.post is bybit_auth.post and exchange.es_bitunix() is False


def test_bitunix_devuelve_el_traductor(monkeypatch):
    monkeypatch.setenv("BOT_EXCHANGE", " Bitunix ")
    assert exchange.cliente() is B and exchange.bybit_auth.posiciones is B.posiciones


@pytest.mark.parametrize("valor", ["bitunx", "binance", "demo"])
def test_un_valor_desconocido_falla_fuerte(monkeypatch, valor):
    monkeypatch.setenv("BOT_EXCHANGE", valor)
    with pytest.raises(ValueError):
        exchange.cliente()


# --- lecturas ------------------------------------------------------------------------------------------------

def test_posicion_corta_con_stop_y_objetivo_unidos_por_position_id(bx):
    f = B.posiciones("BTCUSDT")["result"]["list"][0]
    assert (f["side"], f["size"], f["avgPrice"], f["stopLoss"], f["takeProfit"]) == ("Sell", "0.0001", "45650.2", "46102.1", "44960.9")
    assert f["liqPrice"] == "" and f["leverage"] == "1"                  # liqPrice -1 = sin liquidación


def test_si_no_se_pueden_leer_los_stops_no_se_informa_la_posicion(bx):
    bx.rutas[A.RUTA_TPSL_PENDIENTES] = {"ok": False, "código": None, "motivo": "sin respuesta"}
    r = B.posiciones("BTCUSDT")
    assert r["ok"] is False and "result" not in r


def test_sin_posiciones_no_consulta_los_stops(bx):
    bx.rutas[A.RUTA_POSICIONES] = {"ok": True, "data": []}
    bx.rutas[A.RUTA_TPSL_PENDIENTES] = lambda p: pytest.fail("no hacía falta")
    assert B.posiciones()["result"]["list"] == []


def test_posicion_sin_stop_aparece_sin_stop(bx):
    bx.rutas[A.RUTA_TPSL_PENDIENTES] = {"ok": True, "data": [TPSL[0]]}     # sólo el objetivo
    f = B.posiciones("BTCUSDT")["result"]["list"][0]
    assert f["stopLoss"] == "" and f["takeProfit"] == "44960.9"


def test_closed_pnl_el_lado_es_el_del_cierre_y_el_pnl_neto(bx):
    f = B.get("/v5/position/closed-pnl", {"symbol": "BTCUSDT"})["result"]["list"][0]
    assert (f["side"], f["closedSize"], f["avgEntryPrice"], f["avgExitPrice"], f["closedPnl"]) == ("Buy", "0.0001", "45650.2", "45644.0", "-0.001662355")
    assert float(f["openFee"]) + float(f["closeFee"]) == pytest.approx(0.002282355)


def test_historial_de_ordenes_tiene_el_formato_de_bybit(bx):
    o = B.get("/v5/order/history", {"symbol": "BTCUSDT", "limit": 50})["result"]["list"]
    entrada = next(x for x in o if x["orderLinkId"] == "liqabc")
    assert (entrada["orderStatus"], entrada["cumExecQty"], entrada["reduceOnly"], entrada["side"]) == ("Filled", "0.0001", False, "Sell")
    assert float(entrada["cumExecValue"]) == pytest.approx(4.56502)
    salida = next(x for x in o if x["reduceOnly"])
    assert salida["side"] == "Buy"


def test_consulta_por_link_id_existente_e_inexistente(bx):
    bx.rutas[O.RUTA_DETALLE] = {"ok": True, "data": {"orderId": "8", "status": "FILLED", "qty": "0.0001", "tradeQty": "0.0001",
                                                      "side": "SELL", "price": "MARKET", "avgPrice": "45650.2", "fee": "0.0011"}}
    assert B.get("/v5/order/realtime", {"symbol": "BTCUSDT", "orderLinkId": "liqabc"})["result"]["list"][0]["orderLinkId"] == "liqabc"
    bx.rutas[O.RUTA_DETALLE] = {"ok": False, "código": 20007, "motivo": "no encontrada"}
    r = B.get("/v5/order/history", {"symbol": "BTCUSDT", "orderLinkId": "liqabc"})
    assert r["ok"] is True and r["result"]["list"] == []                  # confirmado: no existe
    bx.rutas[O.RUTA_DETALLE] = {"ok": False, "código": None, "motivo": "sin respuesta"}
    assert B.get("/v5/order/history", {"symbol": "BTCUSDT", "orderLinkId": "liqabc"})["ok"] is False   # no se pudo saber


def test_saldo_con_la_forma_de_bybit(bx):
    bx.rutas[A.RUTA_CUENTA] = {"ok": True, "data": {"available": "400", "margin": "50", "frozen": "30", "crossUnrealizedPNL": "2",
                                                     "isolationUnrealizedPNL": "0", "positionMode": "HEDGE"}}
    s = B.saldo()
    assert s["ok"] and s["equity_total"] == 482 and s["saldo"] == 480 and s["monedas"]["USDT"]["equity"] == 482


def test_ruta_desconocida_no_se_inventa(bx):
    assert B.get("/v5/account/transaction-log", {})["ok"] is False


def test_instrumentos_con_el_formato_de_bybit(bx, monkeypatch):
    monkeypatch.setattr(B, "_INSTRUMENTOS", {})
    bx.rutas[A.RUTA_PARES] = {"ok": True, "data": [
        {"symbol": "BTCUSDT", "minTradeVolume": "0.0001", "basePrecision": 4, "quotePrecision": 1, "maxLeverage": 200,
         "symbolStatus": "OPEN", "isApiSupported": True},
        {"symbol": "ETHUSDT", "minTradeVolume": "0.003", "basePrecision": 3, "quotePrecision": 2, "maxLeverage": 200,
         "symbolStatus": "OPEN", "isApiSupported": True}]}
    i = B.instrumentos()
    assert (i["BTCUSDT"]["tick_size"], i["BTCUSDT"]["qty_step"], i["BTCUSDT"]["min_qty"], i["BTCUSDT"]["estado"]) == (0.1, 0.0001, 0.0001, "Trading")
    assert (i["ETHUSDT"]["tick_size"], i["ETHUSDT"]["qty_step"]) == (0.01, 0.001)
    from signals import bybit
    assert bybit.instrumentos() is B._INSTRUMENTOS or bybit.instrumentos() == i      # bybit.instrumentos delega


# --- el bot de punta a punta sobre Bitunix ---------------------------------------------------------------------

def test_reconciliacion_ve_la_posicion_con_su_stop(bx, datos_aislados):
    from signals import reconciliacion
    importlib.reload(reconciliacion)
    p = reconciliacion._posiciones_exchange()
    assert p and p[0]["side"] == "short" and p[0]["stop_loss"] == 46102.1 and p[0]["take_profit"] == 44960.9
    bx.rutas[A.RUTA_TPSL_PENDIENTES] = {"ok": True, "data": []}
    assert reconciliacion._posiciones_exchange()[0]["stop_loss"] is None      # -> el bot la marca "sin_proteger"


def test_reconciliacion_sin_poder_leer_los_stops_devuelve_none(bx, datos_aislados):
    from signals import reconciliacion
    importlib.reload(reconciliacion)
    bx.rutas[A.RUTA_TPSL_PENDIENTES] = {"ok": False, "código": None, "motivo": "x"}
    assert reconciliacion._posiciones_exchange() is None                      # "no se pudo consultar": no opera


@pytest.fixture
def ordenes(bx, datos_aislados, monkeypatch):
    from execution import ordenes as mod, kill_switch
    importlib.reload(mod)
    monkeypatch.setattr(kill_switch, "registrar_error", lambda d: bx.errores.append(d))
    monkeypatch.setattr(kill_switch, "limpiar_errores", lambda: None)
    bx.rutas[A.RUTA_PARES] = {"ok": True, "data": []}
    return mod


def test_orden_limit_corta_sale_a_bitunix_con_stop_y_objetivo(ordenes, bx):
    bx.post_resp.append(bx.R({"code": 0, "data": {"orderId": "55", "clientId": "x"}}))
    r = ordenes.colocar(señal_falsa(), PERMISO)
    assert r["ok"] and r["orden_id"] == "55"
    url, c = bx.posts[0]
    assert url.endswith("/trade/place_order")
    assert (c["side"], c["tradeSide"], c["orderType"], c["price"], c["qty"]) == ("SELL", "OPEN", "LIMIT", "82514.7", "0.005")
    assert c["slPrice"] == "82891.7" and c["tpPrice"] == "81163.7" and c["clientId"] == r["order_link_id"]


def test_entrada_stop_se_rechaza_y_nunca_sale_a_mercado(ordenes, bx):
    r = ordenes.colocar(señal_falsa(entry_type="stop"), PERMISO)
    assert r["ok"] is False and "disparo por precio" in r["motivo"] and bx.posts == []


def test_escritura_apagada_no_envia_y_se_anota_como_rechazo(ordenes, bx, monkeypatch):
    monkeypatch.delenv("BITUNIX_ESCRITURA")
    r = ordenes.colocar(señal_falsa(), PERMISO)
    assert r["ok"] is False and "desactivada" in r["motivo"] and bx.posts == []


def test_timeout_con_la_orden_existente_se_confirma_por_consulta(ordenes, bx):
    bx.post_resp.append(type("Timeout", (Exception,), {})("t"))
    bx.rutas[O.RUTA_DETALLE] = {"ok": True, "data": {"orderId": "77", "status": "NEW", "qty": "0.005", "tradeQty": "0",
                                                      "side": "SELL", "price": "82514.7", "fee": "0"}}
    r = ordenes.colocar(señal_falsa(), PERMISO)
    assert r["ok"] and r["orden_id"] == "77" and len(bx.posts) == 1


def test_timeout_sin_poder_consultar_queda_sin_confirmar_y_no_se_reenvia(ordenes, bx):
    bx.post_resp.append(type("Timeout", (Exception,), {})("t"))
    bx.rutas[O.RUTA_DETALLE] = {"ok": False, "código": None, "motivo": "sin respuesta"}
    r = ordenes.colocar(señal_falsa(), PERMISO)
    assert r["ok"] is False and r.get("sin_confirmar") is True and len(bx.posts) == 1


def test_cancelar_una_entrada_vencida(bx, datos_aislados):
    from execution import seguimiento
    importlib.reload(seguimiento)
    bx.post_resp.append(bx.R({"code": 0, "data": {"successList": [{"clientId": "liqabc"}], "failureList": []}}))
    assert seguimiento._cancelar_orden({"symbol": "BTCUSDT", "order_link_id": "liqabc"}) is True
    bx.post_resp.append(bx.R({"code": 0, "data": {"successList": [], "failureList": [{"clientId": "liqabc", "errorCode": 10013}]}}))
    assert seguimiento._cancelar_orden({"symbol": "BTCUSDT", "order_link_id": "liqabc"}) is False


def test_seguimiento_resuelve_el_cierre_de_la_prueba_real(bx, datos_aislados):
    from execution import seguimiento
    importlib.reload(seguimiento)
    abierto = datetime(2026, 12, 15, 0, 52, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    # abierta_ms 1797295976000 = 2026-12-15T00:52:56Z
    trade = {"symbol": "BTCUSDT", "side": "short", "estado": "abierto", "qty": 0.0001, "entry": 45650.2, "stop": 46102.1,
             "targets": [44960.9], "riesgo_usd": 0.0452, "abierto_at": abierto, "order_link_id": "liqabc", "modo": "LIVE"}
    r = seguimiento._resolver_live(trade, [])
    assert r["estado"] == "cerrado" and r["qty_cerrada"] == pytest.approx(0.0001) and r["salida"] == 45644.0
    assert r["pnl_usd"] == pytest.approx(-0.001662, abs=5e-5)             # neto de comisiones, como el closedPnl de Bybit
    assert r["r_multiple"] == pytest.approx(-0.001662355 / 0.0452, abs=0.02)


def test_cada_stop_se_une_a_su_propia_posicion(bx):
    otra = dict(POSICION_REAL, positionId="999", symbol="ETHUSDT", side="BUY", qty="0.003", avgOpenPrice="3000")
    bx.rutas[A.RUTA_POSICIONES] = {"ok": True, "data": [otra, POSICION_REAL]}
    bx.rutas[A.RUTA_TPSL_PENDIENTES] = {"ok": True, "data": TPSL + [
        {"id": "3", "positionId": "999", "symbol": "ETHUSDT", "slPrice": "2900", "slQty": "0.003", "tpPrice": None, "tpQty": None}]}
    filas = {f["symbol"]: f for f in B.posiciones()["result"]["list"]}
    assert (filas["ETHUSDT"]["side"], float(filas["ETHUSDT"]["stopLoss"]), filas["ETHUSDT"]["takeProfit"]) == ("Buy", 2900.0, "")
    assert (float(filas["BTCUSDT"]["stopLoss"]), float(filas["BTCUSDT"]["takeProfit"])) == (46102.1, 44960.9)


def test_las_ordenes_reduce_only_no_salen(bx):
    r = B.post("/v5/order/create", {"symbol": "BTCUSDT", "side": "Buy", "orderType": "Market", "qty": "0.0001", "reduceOnly": True,
                                    "orderLinkId": "x", "stopLoss": "1", "takeProfit": "2"})
    assert r["ok"] is False and bx.posts == []


def test_el_apalancamiento_lo_manda_el_entorno_no_el_bot(bx, monkeypatch):
    bx.post_resp += [bx.R({"code": 0, "data": [{"leverage": 1}]}), bx.R({"code": 0, "data": [{"leverage": 2}]})]
    assert B.post("/v5/position/set-leverage", {"symbol": "BTCUSDT", "buyLeverage": "3", "sellLeverage": "3"})["ok"]
    assert bx.posts[0][1]["leverage"] == 1                                     # defecto: 1x aunque el bot pida 3
    monkeypatch.setenv("BITUNIX_APALANCAMIENTO", "2")
    B.post("/v5/position/set-leverage", {"symbol": "BTCUSDT", "buyLeverage": "3"})
    assert bx.posts[1][1]["leverage"] == 2


def test_la_salud_con_bitunix_prueba_la_clave_de_bitunix_y_no_pide_las_de_bybit(bx, monkeypatch):
    from signals import salud
    monkeypatch.setattr(salud, "API_KEY", "")
    monkeypatch.setattr(salud, "API_SECRET", "")
    bx.rutas[A.RUTA_CUENTA] = {"ok": True, "latencia_ms": 120, "data": {"available": "1", "margin": "0", "frozen": "0",
                                                                          "crossUnrealizedPNL": "0", "isolationUnrealizedPNL": "0"}}
    assert salud.probar_auth() == {"ok": True, "código": 0, "latencia_ms": 120}
    bx.rutas[A.RUTA_CUENTA] = {"ok": False, "código": 10004, "motivo": "la IP no está en la lista blanca"}
    r = salud.probar_auth()
    assert r["ok"] is False and r["código"] == 10004 and "lista blanca" in r["motivo"]


def test_la_salud_con_bybit_sigue_pidiendo_credenciales(monkeypatch):
    from signals import salud
    monkeypatch.delenv("BOT_EXCHANGE", raising=False)
    monkeypatch.setattr(salud, "API_KEY", "")
    assert salud.probar_auth()["motivo"] == "sin credenciales configuradas"
