"""Cliente de Bitunix de solo lectura: firma, errores de negocio, normalización y garantía de que no puede operar."""
import hashlib
import importlib
import inspect

import pytest
import requests

from signals import bitunix_auth as bx

KEY, SECRET = "k" * 20, "s3cr3t-de-prueba"


@pytest.fixture(autouse=True)
def creds(monkeypatch):
    monkeypatch.setenv("BITUNIX_API_KEY", KEY)
    monkeypatch.setenv("BITUNIX_API_SECRET", SECRET)


class Resp:
    def __init__(self, cuerpo, status=200, json_ok=True):
        self._c, self.status_code, self._j = cuerpo, status, json_ok

    def json(self):
        if not self._j:
            raise ValueError("no es json")
        return self._c


def _red(monkeypatch, respuestas):
    """Reemplaza requests.get; `respuestas` es una función (url, params, headers) -> Resp o lanza."""
    llamadas = []
    def get(url, params=None, headers=None, timeout=None):
        llamadas.append({"url": url, "params": params, "headers": headers})
        return respuestas(url, params, headers)
    monkeypatch.setattr(requests, "get", get)
    return llamadas


def ok(data):
    return Resp({"code": 0, "msg": "Success", "data": data})


# ── firma ──────────────────────────────────────────────────────────────────

def test_firma_conocida_segun_la_documentacion():
    """Mismos valores del ejemplo de la doc, calculada acá con hashlib a mano (dos vueltas, la segunda con el secret)."""
    nonce, ts, key, secret = "123456", "20241120123045", "yourApiKey", "yourSecretKey"
    body = '{"uid":"2899","arr":[{"id":1,"name":"maple"},{"id":2,"name":"lily"}]}'
    digest = hashlib.sha256((nonce + ts + key + "id1uid200" + body).encode()).hexdigest()
    esperada = hashlib.sha256((digest + secret).encode()).hexdigest()
    assert bx.firmar(key, secret, nonce, ts, {"uid": "200", "id": "1"}, body) == esperada


def test_los_parametros_se_ordenan_por_clave_sin_separadores():
    a = bx.firmar("k", "s", "n", "t", {"b": "2", "a": "1"})
    b = bx.firmar("k", "s", "n", "t", {"a": "1", "b": "2"})
    assert a == b
    digest = hashlib.sha256(b"ntka1b2").hexdigest()
    assert a == hashlib.sha256((digest + "s").encode()).hexdigest()


def test_la_firma_cambia_con_el_secret_y_con_los_parametros():
    base = bx.firmar("k", "s", "n", "t", {"a": "1"})
    assert base != bx.firmar("k", "otro", "n", "t", {"a": "1"})
    assert base != bx.firmar("k", "s", "n", "t", {"a": "2"})


def test_los_headers_llevan_la_firma_y_nunca_el_secret(monkeypatch):
    llamadas = _red(monkeypatch, lambda *a: ok([{"marginCoin": "USDT", "available": "1"}]))
    bx.saldo()
    h = llamadas[0]["headers"]
    assert h["api-key"] == KEY and len(h["nonce"]) == 32 and h["timestamp"].isdigit()
    assert SECRET not in "".join(str(v) for v in h.values())
    esperada = bx.firmar(KEY, SECRET, h["nonce"], h["timestamp"], llamadas[0]["params"])
    assert h["sign"] == esperada


def test_los_valores_viajan_como_texto_y_los_none_se_descartan(monkeypatch):
    llamadas = _red(monkeypatch, lambda *a: ok({"orderList": [], "total": 0}))
    bx.ordenes_abiertas(None, limite=50)
    assert llamadas[0]["params"] == {"limit": "50"}


# ── errores ────────────────────────────────────────────────────────────────

def test_sin_credenciales_no_toca_la_red(monkeypatch):
    monkeypatch.delenv("BITUNIX_API_KEY")
    _red(monkeypatch, lambda *a: (_ for _ in ()).throw(AssertionError("no debe llamar")))
    r = bx.saldo()
    assert not r["ok"] and "sin credenciales" in r["motivo"]


def test_http_200_con_code_distinto_de_cero_es_error(monkeypatch):
    _red(monkeypatch, lambda *a: Resp({"code": 10004, "msg": "ip", "data": None}))
    r = bx.posiciones()
    assert not r["ok"] and r["código"] == 10004 and "lista blanca" in r["motivo"]


def test_firma_invalida_se_explica(monkeypatch):
    _red(monkeypatch, lambda *a: Resp({"code": 10007, "msg": "Sign signature error"}))
    assert "firma inválida" in bx.saldo()["motivo"]


def test_codigo_desconocido_usa_el_mensaje_del_exchange(monkeypatch):
    _red(monkeypatch, lambda *a: Resp({"code": 99999, "msg": "algo raro"}))
    r = bx.saldo()
    assert not r["ok"] and r["motivo"] == "algo raro"


def test_timeout_no_levanta(monkeypatch):
    def mal(*a):
        raise requests.Timeout()
    _red(monkeypatch, mal)
    r = bx.saldo()
    assert not r["ok"] and "sin respuesta: Timeout" in r["motivo"]


def test_respuesta_que_no_es_json(monkeypatch):
    _red(monkeypatch, lambda *a: Resp(None, status=502, json_ok=False))
    r = bx.saldo()
    assert not r["ok"] and r["http"] == 502


# ── lecturas normalizadas ──────────────────────────────────────────────────

CUENTA = {"marginCoin": "USDT", "available": "1000", "frozen": "5", "margin": "10", "positionMode": "ONE_WAY",
          "crossUnrealizedPNL": "2", "isolationUnrealizedPNL": "-1"}


@pytest.mark.parametrize("data", [[CUENTA], CUENTA])
def test_saldo_acepta_lista_u_objeto_y_calcula_el_equity(monkeypatch, data):
    _red(monkeypatch, lambda *a: ok(data))
    r = bx.saldo()
    assert r["ok"] and r["disponible"] == 1000.0 and r["modo_posicion"] == "ONE_WAY"
    assert r["equity_usdt"] == pytest.approx(1000 + 10 + 5 + 2 - 1)
    assert r["pnl_no_realizado"] == pytest.approx(1.0)


def test_saldo_sin_datos_es_error(monkeypatch):
    _red(monkeypatch, lambda *a: ok([]))
    assert not bx.saldo()["ok"]


def test_posiciones_normaliza_al_vocabulario_del_bot(monkeypatch):
    _red(monkeypatch, lambda *a: ok([
        {"positionId": "1", "symbol": "BTCUSDT", "qty": "0.5", "side": "LONG", "avgOpenPrice": "60000",
         "leverage": 3, "marginMode": "ISOLATION", "liqPrice": "40000", "unrealizedPNL": "1.5", "ctime": 1},
        {"positionId": "2", "symbol": "ETHUSDT", "qty": "2", "side": "SHORT", "avgOpenPrice": "3000",
         "leverage": 3, "marginMode": "CROSS", "liqPrice": "-1", "unrealizedPNL": "0"},
    ]))
    r = bx.posiciones()
    a, b = r["posiciones"]
    assert (a["side"], a["qty"], a["entrada"], a["liquidacion"]) == ("long", 0.5, 60000.0, 40000.0)
    assert b["side"] == "short" and b["liquidacion"] is None      # liqPrice <= 0 = sin precio de liquidación


def test_posiciones_vacias(monkeypatch):
    _red(monkeypatch, lambda *a: ok([]))
    r = bx.posiciones()
    assert r["ok"] and r["posiciones"] == []


def test_ordenes_abiertas_trae_stop_y_take_profit(monkeypatch):
    _red(monkeypatch, lambda *a: ok({"total": 1, "orderList": [
        {"orderId": "9", "clientId": "liqabc", "symbol": "BTCUSDT", "side": "SELL", "orderType": "LIMIT", "qty": "0.1",
         "tradeQty": "0", "price": "61000", "status": "NEW", "reduceOnly": False, "slPrice": "61500", "tpPrice": "59000"}]}))
    r = bx.ordenes_abiertas("BTCUSDT")
    (o,) = r["ordenes"]
    assert o["side"] == "short" and o["stop"] == 61500.0 and o["take_profit"] == 59000.0 and o["client_id"] == "liqabc"
    assert r["total"] == 1


def test_instrumentos(monkeypatch):
    _red(monkeypatch, lambda *a: ok([{"symbol": "BTCUSDT", "minTradeVolume": "0.0001", "basePrecision": 4,
                                      "quotePrecision": 1, "maxLeverage": 125, "symbolStatus": "OPEN",
                                      "isApiSupported": True}]))
    r = bx.instrumentos("BTCUSDT")
    assert r["instrumentos"]["BTCUSDT"] == {"min_qty": 0.0001, "decimales_qty": 4, "decimales_precio": 1,
                                            "apalancamiento_max": 125, "estado": "OPEN", "api_habilitada": True}


# ── diagnóstico ────────────────────────────────────────────────────────────

def _router(extra=None):
    def f(url, params, headers):
        if url.endswith("/account"):
            return ok([CUENTA])
        if url.endswith("get_pending_positions"):
            return ok([])
        if url.endswith("get_pending_orders"):
            return ok({"orderList": [], "total": 0})
        if url.endswith("trading_pairs"):
            return ok([{"symbol": "BTCUSDT", "minTradeVolume": "0.0001", "symbolStatus": "OPEN", "isApiSupported": True}])
        raise AssertionError(url)
    return f


def test_verificar_todo_ok_y_no_expone_la_clave(monkeypatch):
    _red(monkeypatch, _router())
    r = bx.verificar(("BTCUSDT", "ETHUSDT"))
    assert r["ok"] is True and r["clave"] == "kkkk…kkkk"
    assert r["pasos"]["instrumentos"]["pares"]["ETHUSDT"] == "no existe"
    assert KEY not in str(r) and SECRET not in str(r)


def test_verificar_falla_y_dice_por_que(monkeypatch):
    _red(monkeypatch, lambda *a: Resp({"code": 10004, "msg": "x"}))
    r = bx.verificar()
    assert r["ok"] is False and all("lista blanca" in p["motivo"] for p in r["pasos"].values())


def test_enmascarar():
    assert bx.enmascarar("") == "(vacía)" and bx.enmascarar("abc") == "…"
    assert bx.enmascarar("abcdefghijklmnop") == "abcd…mnop"


# ── garantía: no puede operar ──────────────────────────────────────────────

def test_el_modulo_no_tiene_ninguna_ruta_de_escritura():
    importlib.reload(bx)
    fuente = inspect.getsource(bx)
    codigo = "\n".join(l for l in fuente.splitlines() if not l.strip().startswith(("#", '"', "'")))
    # sin métodos de escritura HTTP
    for prohibido in ("requests.post", "requests.put", "requests.delete", "requests.patch", ".post(", ".put(",
                      ".delete(", ".patch(", "requests.request(", "requests.Session"):
        assert prohibido not in codigo, prohibido
    # ni rutas de órdenes/tp-sl/cambios de cuenta
    for r in [v for k, v in vars(bx).items() if k.startswith("RUTA_")]:
        assert not any(x in r for x in ("place", "cancel", "modify", "close", "change", "adjust", "batch", "tp_sl", "transfer")), r
    # ni funciones públicas cuyo nombre sugiera operar
    publicas = [n for n, v in vars(bx).items() if callable(v) and not n.startswith("_")]
    assert not [n for n in publicas if any(x in n.lower() for x in ("orden_nueva", "colocar", "place", "cancel", "cerrar", "post", "mandar", "enviar"))]


# ── Formato REAL observado el 14/12/2026 (posición corta mínima abierta a mano en BTCUSDT) ──

POSICION_REAL = {
    "positionId": "2808096119597876592", "symbol": "BTCUSDT", "marginCoin": None, "qty": "0.0001",
    "entryValue": "4.55943", "side": "SELL", "marginMode": "ISOLATION", "positionMode": "HEDGE", "leverage": 1,
    "fee": "-0.0011398575", "funding": "0", "realizedPNL": "-0.0011398575", "margin": "4.5648999485128718",
    "unrealizedPNL": "-0.00395", "liqPrice": "91083.7", "avgOpenPrice": "45594.3", "marginRate": "0.0031",
    "ctime": "1797291249000", "mtime": "1797291249000", "subAccountId": "413452651"}


def test_posicion_real_con_side_sell_es_corto(monkeypatch):
    _red(monkeypatch, lambda *a: ok([POSICION_REAL]))
    (p,) = bx.posiciones()["posiciones"]
    assert p["side"] == "short" and p["qty"] == 0.0001 and p["entrada"] == 45594.3
    assert p["liquidacion"] == 91083.7 and p["id"] == "2808096119597876592" and p["apalancamiento"] == 1


@pytest.mark.parametrize("valor,esperado", [("LONG", "long"), ("BUY", "long"), ("buy", "long"), ("SHORT", "short"),
                                            ("SELL", "short"), (" sell ", "short"), ("", None), (None, None),
                                            ("OTRA_COSA", None)])
def test_el_lado_acepta_las_dos_formas_y_no_adivina(valor, esperado):
    assert bx._lado(valor) == esperado


def test_una_posicion_con_side_buy_es_larga(monkeypatch):
    """El caso que el código viejo leía al revés: sólo LONG era largo, así que BUY salía 'short'."""
    _red(monkeypatch, lambda *a: ok([dict(POSICION_REAL, side="BUY"), dict(POSICION_REAL, positionId="2", side="LONG")]))
    a, b = bx.posiciones()["posiciones"]
    assert a["side"] == "long" and b["side"] == "long"


def test_una_posicion_con_lado_desconocido_queda_sin_sentido(monkeypatch):
    _red(monkeypatch, lambda *a: ok([dict(POSICION_REAL, side="RARO")]))
    assert bx.posiciones()["posiciones"][0]["side"] is None


def test_una_orden_sell_es_corta_y_buy_larga(monkeypatch):
    _red(monkeypatch, lambda *a: ok({"total": 2, "orderList": [
        {"orderId": "1", "symbol": "BTCUSDT", "side": "SELL", "qty": "0.1", "status": "NEW"},
        {"orderId": "2", "symbol": "BTCUSDT", "side": "BUY", "qty": "0.1", "status": "NEW"}]}))
    a, b = bx.ordenes_abiertas()["ordenes"]
    assert (a["side"], b["side"]) == ("short", "long")
