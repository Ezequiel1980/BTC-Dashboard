"""Una respuesta incierta al crear una orden real no puede dejar una posición sin seguir."""
import importlib
import pytest

from tests.test_bot import señal_falsa, datos_aislados  # noqa: F401


@pytest.fixture
def ordenes_real(datos_aislados, monkeypatch):
    monkeypatch.setenv("BYBIT_ENV", "demo")
    from execution import ordenes, kill_switch
    importlib.reload(ordenes)
    errores = []
    monkeypatch.setattr(kill_switch, "registrar_error", lambda d: errores.append(d))
    monkeypatch.setattr(kill_switch, "limpiar_errores", lambda: None)
    return ordenes, errores


def _colocar(ordenes, monkeypatch, post, get):
    from signals import bybit_auth
    monkeypatch.setattr(bybit_auth, "post", post)
    monkeypatch.setattr(bybit_auth, "get", get)
    return ordenes.colocar(señal_falsa(), {"ejecutar": True, "modo": "LIVE", "real": True, "entorno": "demo"})


TIMEOUT = {"ok": False, "motivo": "sin respuesta: ReadTimeout"}


def test_timeout_pero_el_exchange_la_tiene_queda_colocada(ordenes_real, monkeypatch):
    ordenes, errores = ordenes_real
    def get(ruta, params=None):
        return {"ok": True, "result": {"list": [{"orderLinkId": params["orderLinkId"], "orderId": "X1"}]}}
    r = _colocar(ordenes, monkeypatch, lambda *a, **k: TIMEOUT, get)
    assert r["ok"] and r["orden_id"] == "X1"
    t = ordenes._leer_trades()["trades"][0]
    assert t["estado"] == "colocada" and t["order_id"] == "X1" and t["confirmada_tras_incierto"]
    assert errores == []


def test_timeout_y_el_exchange_no_la_tiene_es_fallida(ordenes_real, monkeypatch):
    ordenes, errores = ordenes_real
    r = _colocar(ordenes, monkeypatch, lambda *a, **k: TIMEOUT,
                 lambda ruta, params=None: {"ok": True, "result": {"list": []}})
    assert not r["ok"] and not r.get("sin_confirmar")
    assert ordenes._leer_trades()["trades"][0]["estado"] == "fallida"
    assert len(errores) == 1


def test_timeout_y_la_consulta_tambien_falla_no_se_marca_fallida(ordenes_real, monkeypatch):
    ordenes, errores = ordenes_real
    r = _colocar(ordenes, monkeypatch, lambda *a, **k: TIMEOUT,
                 lambda ruta, params=None: {"ok": False, "motivo": "sin respuesta"})
    assert not r["ok"] and r["sin_confirmar"]
    t = ordenes._leer_trades()["trades"][0]
    assert t["estado"] == "colocada" and t["sin_confirmar"]
    assert len(errores) == 1
    assert ordenes.abiertos()  # el bot sigue contándola como viva


def test_rechazo_explicito_no_consulta_al_exchange(ordenes_real, monkeypatch):
    ordenes, errores = ordenes_real
    def get(*a, **k):
        raise AssertionError("un rechazo claro no necesita consulta")
    r = _colocar(ordenes, monkeypatch,
                 lambda *a, **k: {"ok": False, "http": 200, "código": 110007, "motivo": "saldo insuficiente"}, get)
    assert not r["ok"]
    assert ordenes._leer_trades()["trades"][0]["estado"] == "fallida"
    assert len(errores) == 1


def test_http_5xx_se_trata_como_incierto(ordenes_real, monkeypatch):
    ordenes, _ = ordenes_real
    llamadas = []
    def get(ruta, params=None):
        llamadas.append(ruta)
        return {"ok": True, "result": {"list": []}}
    _colocar(ordenes, monkeypatch, lambda *a, **k: {"ok": False, "http": 503, "motivo": "HTTP 503"}, get)
    assert llamadas == ["/v5/order/realtime", "/v5/order/history"]


def test_sin_credenciales_no_consulta(ordenes_real, monkeypatch):
    ordenes, _ = ordenes_real
    def get(*a, **k):
        raise AssertionError("no se mandó nada")
    _colocar(ordenes, monkeypatch, lambda *a, **k: {"ok": False, "motivo": "sin credenciales (BYBIT_API_KEY/SECRET)"}, get)
    assert ordenes._leer_trades()["trades"][0]["estado"] == "fallida"
