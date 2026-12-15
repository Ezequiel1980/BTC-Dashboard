"""
Bitunix etapa 2a: escritura de órdenes (signals/bitunix_ordenes.py). Sin red: requests y las lecturas están simuladas.
Lo central: apagado por defecto, stop obligatorio, lado correcto en HEDGE, firma sobre el cuerpo exacto, y que una respuesta
incierta se confirme por consulta antes de reintentar (reenviar a ciegas duplicaría la posición).
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from signals import bitunix_auth as A  # noqa: E402
from signals import bitunix_ordenes as O  # noqa: E402


class Resp:
    def __init__(self, cuerpo=None, status=200, json_ok=True):
        self._c, self.status_code, self._ok = cuerpo, status, json_ok

    def json(self):
        if not self._ok:
            raise ValueError("no json")
        return self._c


@pytest.fixture
def red(monkeypatch):
    """Escritura prendida, credenciales falsas y requests.post/_get simulados. `red.envios` guarda lo que salió."""
    monkeypatch.setenv("BITUNIX_ESCRITURA", "1")
    monkeypatch.setenv("BITUNIX_API_KEY", "k" * 20)
    monkeypatch.setenv("BITUNIX_API_SECRET", "s" * 20)

    class R:
        envios = []
        respuestas = []
        lecturas = []

    def post(url, data=None, headers=None, timeout=None):
        R.envios.append({"url": url, "data": data, "headers": headers})
        x = R.respuestas.pop(0)
        if isinstance(x, Exception):
            raise x
        return x

    def get(ruta, params=None):
        R.lecturas.append((ruta, params))
        return R.lectura(ruta, params) if hasattr(R, "lectura") else {"ok": False, "motivo": "sin lectura"}

    monkeypatch.setattr(O.requests, "post", post)
    monkeypatch.setattr(A, "_get", get)
    R.envios, R.respuestas, R.lecturas = [], [], []
    return R


def _ok(data=None):
    return Resp({"code": 0, "msg": "Success", "data": data})


def _err(code, msg="x"):
    return Resp({"code": code, "msg": msg, "data": None})


ABRIR = dict(tipo="LIMIT", precio=100.0, sl=98.0, tp=104.0, client_id="liq-1")


# --- apagado por defecto -----------------------------------------------------------------------------------

def test_sin_la_variable_no_toca_la_red(monkeypatch):
    monkeypatch.delenv("BITUNIX_ESCRITURA", raising=False)
    monkeypatch.setenv("BITUNIX_API_KEY", "k" * 20)
    monkeypatch.setenv("BITUNIX_API_SECRET", "s" * 20)
    monkeypatch.setattr(O.requests, "post", lambda *a, **k: pytest.fail("salió una orden con la escritura apagada"))
    for r in (O.colocar_orden("BTCUSDT", "long", 0.01, **ABRIR), O.cancelar_orden("BTCUSDT", "x"),
              O.fijar_apalancamiento("BTCUSDT", 5), O.fijar_margen_aislado("BTCUSDT"), O.cerrar_posicion_ya("1"),
              O.mover_stop_posicion("BTCUSDT", "1", 99.0)):
        assert r["ok"] is False and "desactivada" in r["motivo"]


@pytest.mark.parametrize("valor", ["", "0", "true", "yes", " 2 "])
def test_solo_el_valor_exacto_1_prende_la_escritura(monkeypatch, valor):
    monkeypatch.setenv("BITUNIX_ESCRITURA", valor)
    assert O.escritura_habilitada() is False


def test_sin_credenciales_no_sale(monkeypatch):
    monkeypatch.setenv("BITUNIX_ESCRITURA", "1")
    monkeypatch.delenv("BITUNIX_API_KEY", raising=False)
    monkeypatch.setattr(O.requests, "post", lambda *a, **k: pytest.fail("salió sin credenciales"))
    assert "credenciales" in O.cancelar_orden("BTCUSDT", "x")["motivo"]


# --- armado del cuerpo -------------------------------------------------------------------------------------

def test_abrir_long_en_hedge():
    c = O.preparar_orden("BTCUSDT", "long", 0.01, **ABRIR)
    assert (c["side"], c["tradeSide"]) == ("BUY", "OPEN")
    assert c["slPrice"] == "98" and c["tpPrice"] == "104" and c["price"] == "100" and c["clientId"] == "liq-1"


def test_abrir_short_en_hedge():
    c = O.preparar_orden("BTCUSDT", "short", 0.01, tipo="LIMIT", precio=100.0, sl=102.0, tp=96.0, client_id="a")
    assert (c["side"], c["tradeSide"]) == ("SELL", "OPEN")


def test_cerrar_long_vende_y_exige_position_id():
    c = O.preparar_orden("BTCUSDT", "long", 0.01, abrir=False, position_id="77")
    assert (c["side"], c["tradeSide"], c["positionId"], c["reduceOnly"]) == ("SELL", "CLOSE", "77", True)
    with pytest.raises(O.OrdenInvalida):
        O.preparar_orden("BTCUSDT", "long", 0.01, abrir=False)


def test_cerrar_short_compra():
    assert O.preparar_orden("BTCUSDT", "short", 0.01, abrir=False, position_id="1")["side"] == "BUY"


def test_en_one_way_no_se_manda_tradeside():
    c = O.preparar_orden("BTCUSDT", "long", 0.01, modo_posicion="ONE_WAY", **ABRIR)
    assert "tradeSide" not in c
    assert "tradeSide" not in O.preparar_orden("BTCUSDT", "long", 0.01, modo_posicion="ONE_WAY", abrir=False)


def test_no_se_mandan_los_tipos_de_disparo_ambiguos():
    c = O.preparar_orden("BTCUSDT", "long", 0.01, **ABRIR)
    assert "slStopType" not in c and "tpStopType" not in c


def test_la_cantidad_se_manda_como_texto_sin_notacion_cientifica():
    assert O.preparar_orden("BTCUSDT", "long", 0.0001, **ABRIR)["qty"] == "0.0001"
    assert O.preparar_orden("BTCUSDT", "long", 1e-05, **ABRIR)["qty"] == "0.00001"
    assert O.preparar_orden("BTCUSDT", "long", 2.50, **ABRIR)["qty"] == "2.5"


@pytest.mark.parametrize("kw,cambio", [
    ({}, {"sl": None}),                       # sin stop
    ({}, {"sl": 0}),
    ({}, {"client_id": None}),                # sin clientId
    ({}, {"client_id": "con espacio"}),
    ({}, {"client_id": "x" * 37}),
    ({}, {"sl": 101.0}),                      # long con stop arriba del precio
    ({}, {"tp": 99.0}),                       # long con objetivo abajo
    ({}, {"tipo": "LIMIT", "precio": None}),  # limit sin precio
    ({}, {"tipo": "STOP"}),
    ({}, {"reduce_only": True}),
])
def test_ordenes_invalidas_se_rechazan_antes_de_la_red(kw, cambio):
    args = {**ABRIR, **cambio}
    with pytest.raises(O.OrdenInvalida):
        O.preparar_orden("BTCUSDT", "long", 0.01, **args)


@pytest.mark.parametrize("qty", [0, -1, float("nan"), float("inf"), "abc", None])
def test_cantidades_invalidas(qty):
    with pytest.raises(O.OrdenInvalida):
        O.preparar_orden("BTCUSDT", "long", qty, **ABRIR)


def test_short_con_stop_abajo_se_rechaza():
    with pytest.raises(O.OrdenInvalida):
        O.preparar_orden("BTCUSDT", "short", 0.01, tipo="LIMIT", precio=100.0, sl=98.0, client_id="a")


def test_market_sin_precio_valida_objetivo_contra_stop():
    with pytest.raises(O.OrdenInvalida):
        O.preparar_orden("BTCUSDT", "long", 0.01, sl=98.0, tp=97.0, client_id="a")
    assert O.preparar_orden("BTCUSDT", "long", 0.01, sl=98.0, tp=104.0, client_id="a")["orderType"] == "MARKET"


def test_orden_invalida_via_colocar_no_levanta_ni_sale(red):
    r = O.colocar_orden("BTCUSDT", "long", 0.01, **{**ABRIR, "sl": None})
    assert r["ok"] is False and r["invalida"] is True and not red.envios


# --- firma y envío -----------------------------------------------------------------------------------------

def test_la_firma_cubre_el_cuerpo_exacto_que_viaja(red):
    red.respuestas.append(_ok({"orderId": "9", "clientId": "liq-1"}))
    O.colocar_orden("BTCUSDT", "long", 0.01, **ABRIR)
    e = red.envios[0]
    h = e["headers"]
    esperado = A.firmar(h["api-key"], "s" * 20, h["nonce"], h["timestamp"], None, e["data"].decode())
    assert h["sign"] == esperado
    otra = A.firmar(h["api-key"], "s" * 20, h["nonce"], h["timestamp"], None, "{}")
    assert h["sign"] != otra
    assert e["url"].endswith("/api/v1/futures/trade/place_order")
    assert json.loads(e["data"])["slPrice"] == "98"


def test_el_cuerpo_va_compacto(red):
    red.respuestas.append(_ok({"orderId": "9"}))
    O.colocar_orden("BTCUSDT", "long", 0.01, **ABRIR)
    assert b'", "' not in red.envios[0]["data"] and b'": ' not in red.envios[0]["data"]


def test_exito_devuelve_ids(red):
    red.respuestas.append(_ok({"orderId": "9", "clientId": "liq-1"}))
    r = O.colocar_orden("BTCUSDT", "long", 0.01, **ABRIR)
    assert r["ok"] and r["orderId"] == "9" and r["clientId"] == "liq-1"


def test_rechazo_claro_no_es_incierto_y_no_consulta(red):
    red.respuestas.append(_err(20003, "Insufficient"))
    r = O.colocar_orden("BTCUSDT", "long", 0.01, **ABRIR)
    assert r["ok"] is False and r["incierta"] is False and "saldo" in r["motivo"] and not red.lecturas


# --- respuesta incierta: se confirma por consulta ------------------------------------------------------------

def _detalle(existe, estado="NEW"):
    def lectura(ruta, params):
        assert ruta == O.RUTA_DETALLE and params == {"clientId": "liq-1"}
        if not existe:
            return {"ok": False, "código": 20007, "motivo": "orden no encontrada"}
        return {"ok": True, "data": {"orderId": "55", "status": estado, "qty": "0.01", "tradeQty": "0", "side": "BUY"}}
    return lectura


@pytest.mark.parametrize("fallo", [Exception("timeout"), Resp(json_ok=False), Resp(status=502, json_ok=False)])
def test_timeout_con_orden_existente_se_confirma_por_consulta(red, fallo):
    if isinstance(fallo, Exception):
        fallo = type("Timeout", (Exception,), {})("t")
    red.respuestas.append(fallo)
    red.lectura = _detalle(True)
    r = O.colocar_orden("BTCUSDT", "long", 0.01, **ABRIR)
    assert r["ok"] and r["confirmada_por_consulta"] and r["orderId"] == "55" and len(red.envios) == 1


def test_timeout_con_orden_inexistente_dice_que_es_seguro_reintentar(red):
    red.respuestas.append(type("Timeout", (Exception,), {})("t"))
    red.lectura = _detalle(False)
    r = O.colocar_orden("BTCUSDT", "long", 0.01, **ABRIR)
    assert r["ok"] is False and r["incierta"] is False


def test_timeout_y_consulta_fallida_queda_incierto(red):
    red.respuestas.append(type("Timeout", (Exception,), {})("t"))
    red.lectura = lambda ruta, params: {"ok": False, "código": None, "motivo": "sin respuesta"}
    r = O.colocar_orden("BTCUSDT", "long", 0.01, **ABRIR)
    assert r["ok"] is False and r["incierta"] is True


def test_clientid_duplicado_30042_se_resuelve_consultando(red):
    red.respuestas.append(_err(30042, "Client ID duplicate"))
    red.lectura = _detalle(True, "FILLED")
    r = O.colocar_orden("BTCUSDT", "long", 0.01, **ABRIR)
    assert r["ok"] and r["confirmada_por_consulta"] and r["estado"] == "FILLED"


def test_nunca_se_reenvia_solo(red):
    red.respuestas.append(type("Timeout", (Exception,), {})("t"))
    red.lectura = _detalle(False)
    O.colocar_orden("BTCUSDT", "long", 0.01, **ABRIR)
    assert len(red.envios) == 1


# --- cancelar, apalancamiento, cierre ------------------------------------------------------------------------

def test_cancelar_ok_solo_si_esta_en_success_list(red):
    red.respuestas.append(_ok({"successList": [{"clientId": "liq-1"}], "failureList": []}))
    assert O.cancelar_orden("BTCUSDT", "liq-1") == {"ok": True}
    assert json.loads(red.envios[0]["data"]) == {"symbol": "BTCUSDT", "orderList": [{"clientId": "liq-1"}]}


def test_cancelar_con_fallo_en_la_lista_no_es_ok(red):
    red.respuestas.append(_ok({"successList": [], "failureList": [{"clientId": "liq-1", "errorCode": 10013, "errorMsg": "Order status error"}]}))
    r = O.cancelar_orden("BTCUSDT", "liq-1")
    assert r["ok"] is False and r["código"] == 10013


def test_cancelar_con_data_vacia_no_se_da_por_hecho(red):
    red.respuestas.append(_ok({}))
    assert O.cancelar_orden("BTCUSDT", "liq-1")["ok"] is False


@pytest.mark.parametrize("apal", [0, -3, 126, 5.0, "10", True, None])
def test_apalancamiento_invalido_no_sale(red, apal):
    assert O.fijar_apalancamiento("BTCUSDT", apal)["ok"] is False and not red.envios


def test_apalancamiento_y_margen_aislado(red):
    red.respuestas += [_ok([{"leverage": 5}]), _ok({})]
    assert O.fijar_apalancamiento("BTCUSDT", 5)["ok"]
    assert O.fijar_margen_aislado("BTCUSDT")["ok"]
    assert json.loads(red.envios[0]["data"]) == {"symbol": "BTCUSDT", "marginCoin": "USDT", "leverage": 5}
    assert json.loads(red.envios[1]["data"])["marginMode"] == "ISOLATION"


def test_cierre_de_emergencia_manda_solo_el_position_id(red):
    red.respuestas.append(_ok({"positionId": "77"}))
    assert O.cerrar_posicion_ya(77)["ok"]
    assert json.loads(red.envios[0]["data"]) == {"positionId": "77"}
    assert O.cerrar_posicion_ya("")["ok"] is False


def test_mover_stop(red):
    red.respuestas.append(_ok({"orderId": "1"}))
    assert O.mover_stop_posicion("BTCUSDT", "77", 99.5)["ok"]
    assert json.loads(red.envios[0]["data"]) == {"symbol": "BTCUSDT", "positionId": "77", "slPrice": "99.5"}
    assert O.mover_stop_posicion("BTCUSDT", "77", 0)["ok"] is False


# --- estado_orden --------------------------------------------------------------------------------------------

def test_estado_orden_lee_los_campos_documentados(red):
    red.lectura = lambda ruta, params: {"ok": True, "data": {
        "orderId": "5", "status": "FILLED", "qty": "0.01", "tradeQty": "0.01", "fee": "0.02", "realizedPNL": "1.5",
        "side": "SELL", "price": "100", "slPrice": "102", "tpPrice": "96"}}
    e = O.estado_orden("liq-1")
    assert (e["estado"], e["ejecutado"], e["fee"], e["pnl"], e["lado"], e["sl"]) == ("FILLED", 0.01, 0.02, 1.5, "short", 102.0)


def test_el_modulo_de_lectura_sigue_sin_escritura():
    fuente = (Path(A.__file__)).read_text(encoding="utf-8")
    assert "requests.post" not in fuente


def test_un_5xx_con_cuerpo_json_tambien_es_incierto_y_se_consulta(red):
    red.respuestas.append(Resp({"code": 99999, "msg": "internal"}, status=503))
    red.lectura = _detalle(True)
    r = O.colocar_orden("BTCUSDT", "long", 0.01, **ABRIR)
    assert r["ok"] and r["confirmada_por_consulta"] and red.lecturas


def test_un_4xx_con_json_es_rechazo_claro(red):
    red.respuestas.append(Resp({"code": 10002, "msg": "Parameter Error"}, status=400))
    r = O.colocar_orden("BTCUSDT", "long", 0.01, **ABRIR)
    assert r["ok"] is False and r["incierta"] is False and not red.lecturas
