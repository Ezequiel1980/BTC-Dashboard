"""Lecturas de Bitunix contra payloads REALES capturados el 14/12/2026 (prueba de un short mínimo de BTCUSDT a 1x)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from signals import bitunix_auth as A  # noqa: E402
from signals import bitunix_ordenes as O  # noqa: E402

TPSL_HIST = [
    {"id": "8433030597948568016", "positionId": "1989706123860448292", "symbol": "BTCUSDT", "tpPrice": "44960.9",
     "tpStopType": "LAST_PRICE", "slPrice": None, "slStopType": "LAST_PRICE", "tpOrderType": "MARKET", "slOrderType": None,
     "tpQty": "0.0001", "slQty": None, "status": "SYSTEM_CANCELED"},
    {"id": "2581563371669919441", "positionId": "1989706123860448292", "symbol": "BTCUSDT", "tpPrice": None,
     "tpStopType": "LAST_PRICE", "slPrice": "46102.1", "slStopType": "LAST_PRICE", "tpOrderType": None, "slOrderType": "MARKET",
     "tpQty": None, "slQty": "0.0001", "status": "SYSTEM_CANCELED"},
]
POS_HIST = {"total": "1", "positionList": [{
    "positionId": "1989706123860448292", "symbol": "BTCUSDT", "qty": "0.0001", "entryPrice": "45650.2", "closePrice": "45644",
    "side": "SELL", "leverage": "1", "fee": "0.002282355", "funding": "0", "realizedPNL": "-0.001662355",
    "ctime": "1797295976000", "mtime": "1797296040000"}]}
ORDEN_REAL = {"orderId": "2132640017364606976", "symbol": "BTCUSDT", "qty": "0.0001", "tradeQty": "0.0001",
              "positionMode": "HEDGE", "marginMode": "ISOLATION", "leverage": 1, "price": "MARKET", "avgPrice": "45650.2",
              "side": "SELL", "orderType": "MARKET", "effect": "IOC", "clientId": "prueba-1797295973-c504d549",
              "reduceOnly": False, "status": "FILLED", "fee": "0.001141255", "realizedPNL": "0", "tpPrice": None, "slPrice": None}


def test_tpsl_pendientes_normaliza_stop_y_objetivo_como_ordenes_separadas(monkeypatch):
    monkeypatch.setattr(A, "_get", lambda ruta, params=None: (
        None if ruta != A.RUTA_TPSL_PENDIENTES else {"ok": True, "data": [dict(x, status=None) for x in TPSL_HIST]}))
    r = A.tpsl_pendientes("BTCUSDT")
    assert r["ok"] and len(r["ordenes"]) == 2
    tp = next(o for o in r["ordenes"] if o["objetivo"])
    sl = next(o for o in r["ordenes"] if o["stop"])
    assert (tp["objetivo"], tp["objetivo_qty"], tp["stop"]) == (44960.9, 0.0001, None)
    assert (sl["stop"], sl["stop_qty"], sl["objetivo"], sl["disparo"]) == (46102.1, 0.0001, None, "LAST_PRICE")
    assert tp["position_id"] == sl["position_id"] == "1989706123860448292"


def test_sin_tpsl_la_lista_es_vacia(monkeypatch):
    monkeypatch.setattr(A, "_get", lambda ruta, params=None: {"ok": True, "data": []})
    assert A.tpsl_pendientes("BTCUSDT") == {"ok": True, "ordenes": [], "latencia_ms": None}


def test_historial_de_posiciones_el_pnl_ya_es_neto_de_comisiones(monkeypatch):
    monkeypatch.setattr(A, "_get", lambda ruta, params=None: {"ok": True, "data": POS_HIST})
    p = A.historial_posiciones("BTCUSDT")["posiciones"][0]
    assert (p["side"], p["entrada"], p["cierre"], p["comisiones"], p["pnl_neto"]) == ("short", 45650.2, 45644.0, 0.002282355, -0.001662355)
    bruto = (p["entrada"] - p["cierre"]) * p["qty"]            # short: entrada - cierre
    assert abs((bruto - p["comisiones"]) - p["pnl_neto"]) < 1e-9


def test_estado_orden_lee_el_precio_medio_real(monkeypatch):
    monkeypatch.setattr(A, "_get", lambda ruta, params=None: {"ok": True, "data": ORDEN_REAL})
    e = O.estado_orden("prueba-1797295973-c504d549")
    assert (e["estado"], e["precio_medio"], e["ejecutado"], e["fee"], e["lado"]) == ("FILLED", 45650.2, 0.0001, 0.001141255, "short")


def test_el_cuerpo_de_la_orden_probada_coincide_con_el_que_salio_bien():
    c = O.preparar_orden("BTCUSDT", "short", 0.0001, tipo="MARKET", sl=46102.1, tp=44960.9, client_id="prueba-1797295973-c504d549")
    assert c == {"symbol": "BTCUSDT", "qty": "0.0001", "side": "SELL", "orderType": "MARKET", "tradeSide": "OPEN",
                 "clientId": "prueba-1797295973-c504d549", "slPrice": "46102.1", "slOrderType": "MARKET",
                 "tpPrice": "44960.9", "tpOrderType": "MARKET"}
