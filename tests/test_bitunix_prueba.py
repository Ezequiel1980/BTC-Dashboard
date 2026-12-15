"""Prueba manual de Bitunix (signals/bitunix_prueba.py): topes duros y que sin --confirmo + BITUNIX_ESCRITURA=1 no escriba nada."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from signals import bitunix_auth as A  # noqa: E402
from signals import bitunix_ordenes as O  # noqa: E402
from signals import bitunix_prueba as P  # noqa: E402


def plan(**kw):
    base = dict(symbol="BTCUSDT", lado="long", precio=50_000.0, min_qty=0.0001)
    base.update(kw)
    return P.armar_plan(base.pop("symbol"), base.pop("lado"), base.pop("precio"), base.pop("min_qty"), **base)


def test_plan_por_defecto_es_la_cantidad_minima_con_stop_y_objetivo():
    p = plan()
    assert p["qty"] == 0.0001 and p["nocional_usdt"] == 5.0 and p["margen_aprox_usdt"] == 5.0 and p["apalancamiento"] == 1
    assert p["stop"] == "49500" and p["objetivo"] == "50750"
    assert p["cuerpo"]["side"] == "BUY" and p["cuerpo"]["tradeSide"] == "OPEN" and p["cuerpo"]["orderType"] == "MARKET"
    assert p["perdida_max_aprox_usdt"] == 0.05


def test_short_invierte_stop_y_objetivo():
    p = plan(lado="short")
    assert p["stop"] == "50500" and p["objetivo"] == "49250" and p["cuerpo"]["side"] == "SELL"


@pytest.mark.parametrize("kw", [
    {"symbol": "SOLUSDT"}, {"lado": "arriba"}, {"qty": 0.002},          # 0.002 * 50000 = 100 > tope
    {"qty": 0.00001}, {"stop_pct": 0}, {"stop_pct": 6}, {"tp_pct": 5.1}, {"apalancamiento": 11}, {"apalancamiento": 0},
    {"precio": 0}, {"min_qty": 0},
])
def test_los_topes_duros_se_hacen_cumplir(kw):
    with pytest.raises(P.PruebaInvalida):
        plan(**kw)


def test_el_tope_de_nocional_es_inclusivo_en_el_limite():
    assert plan(qty=0.0012)["nocional_usdt"] == 60.0          # justo el tope
    with pytest.raises(P.PruebaInvalida):
        plan(qty=0.00121)


@pytest.fixture
def mundo(monkeypatch):
    class M:
        posiciones = []
        ordenes = []
        escrituras = []
        apal_ok = True
    monkeypatch.setattr(P, "precio_actual", lambda s: 50_000.0)
    monkeypatch.setattr(P, "_reglas", lambda s: {"min_qty": 0.0001, "decimales_precio": 1})
    monkeypatch.setattr(A, "posiciones", lambda s=None: {"ok": True, "posiciones": M.posiciones})
    monkeypatch.setattr(A, "ordenes_abiertas", lambda s=None, limite=100: {"ok": True, "ordenes": M.ordenes})
    monkeypatch.setattr(O, "fijar_margen_aislado", lambda s, m="USDT": M.escrituras.append("margen") or {"ok": True})
    monkeypatch.setattr(O, "fijar_apalancamiento", lambda s, a, m="USDT": M.escrituras.append("apal") or {"ok": M.apal_ok, "motivo": "x"})
    monkeypatch.setattr(O, "colocar_orden", lambda *a, **k: M.escrituras.append("orden") or {"ok": True, "orderId": "1"})
    monkeypatch.setattr(O, "estado_orden", lambda c: {"ok": True, "existe": True, "estado": "FILLED"})
    monkeypatch.setattr(O, "cerrar_posicion_ya", lambda pid: M.escrituras.append(f"cierre {pid}") or {"ok": True})
    monkeypatch.setattr(P.time, "sleep", lambda s: None)
    M.posiciones, M.ordenes, M.escrituras, M.apal_ok = [], [], [], True
    return M


def _abrir(*extra):
    return P.main(["abrir", "BTCUSDT", "long", *extra])


def test_sin_confirmo_no_escribe_aunque_este_prendida_la_variable(mundo, monkeypatch):
    monkeypatch.setenv("BITUNIX_ESCRITURA", "1")
    assert _abrir() == 2 and mundo.escrituras == []


def test_con_confirmo_pero_sin_variable_no_escribe(mundo, monkeypatch):
    monkeypatch.delenv("BITUNIX_ESCRITURA", raising=False)
    assert _abrir("--confirmo") == 2 and mundo.escrituras == []


def test_con_las_dos_cosas_configura_y_opera_en_orden(mundo, monkeypatch):
    monkeypatch.setenv("BITUNIX_ESCRITURA", "1")
    assert _abrir("--confirmo") == 0
    assert mundo.escrituras == ["margen", "apal", "orden"]


def test_se_niega_si_ya_hay_posicion_u_ordenes(mundo, monkeypatch):
    monkeypatch.setenv("BITUNIX_ESCRITURA", "1")
    mundo.posiciones = [{"id": "9"}]
    assert _abrir("--confirmo") == 1 and mundo.escrituras == []
    mundo.posiciones, mundo.ordenes = [], [{"id": "1"}]
    assert _abrir("--confirmo") == 1 and mundo.escrituras == []


def test_si_falla_el_apalancamiento_no_se_opera(mundo, monkeypatch):
    monkeypatch.setenv("BITUNIX_ESCRITURA", "1")
    mundo.apal_ok = False
    assert _abrir("--confirmo") == 1 and "orden" not in mundo.escrituras


def test_plan_no_escribe_nunca(mundo, monkeypatch):
    monkeypatch.setenv("BITUNIX_ESCRITURA", "1")
    assert P.main(["plan", "BTCUSDT", "short"]) == 0 and mundo.escrituras == []


def test_cerrar_exige_las_dos_cosas_y_cierra_cada_posicion(mundo, monkeypatch):
    mundo.posiciones = [{"id": "7"}, {"id": "8"}]
    monkeypatch.delenv("BITUNIX_ESCRITURA", raising=False)
    assert P.main(["cerrar", "BTCUSDT", "--confirmo"]) == 2 and mundo.escrituras == []
    monkeypatch.setenv("BITUNIX_ESCRITURA", "1")
    assert P.main(["cerrar", "BTCUSDT"]) == 2 and mundo.escrituras == []
    assert P.main(["cerrar", "BTCUSDT", "--confirmo"]) == 0
    assert mundo.escrituras == ["cierre 7", "cierre 8"]


def test_simbolo_fuera_de_la_lista_no_se_acepta():
    with pytest.raises(SystemExit):
        P.main(["abrir", "DOGEUSDT", "long", "--confirmo"])


def test_precio_ilegible_aborta_sin_operar(mundo, monkeypatch):
    monkeypatch.setenv("BITUNIX_ESCRITURA", "1")
    monkeypatch.setattr(P, "precio_actual", lambda s: (_ for _ in ()).throw(P.PruebaInvalida("sin precio")))
    assert _abrir("--confirmo") == 1 and mundo.escrituras == []


def test_precio_actual_lee_mark_price(monkeypatch):
    monkeypatch.setattr(A, "_get", lambda ruta, params=None: {"ok": True, "data": [{"symbol": "BTCUSDT", "markPrice": "123.5", "lastPrice": "9"}]})
    assert P.precio_actual("BTCUSDT") == 123.5
    monkeypatch.setattr(A, "_get", lambda ruta, params=None: {"ok": True, "data": [{"symbol": "ETHUSDT", "markPrice": "1"}]})
    with pytest.raises(P.PruebaInvalida):
        P.precio_actual("BTCUSDT")


def test_el_apalancamiento_por_defecto_es_1x_y_se_fija_explicito(mundo, monkeypatch):
    monkeypatch.setenv("BITUNIX_ESCRITURA", "1")
    pedidos = []
    monkeypatch.setattr(O, "fijar_apalancamiento", lambda s, a, m="USDT": pedidos.append(a) or {"ok": True})
    assert _abrir("--confirmo") == 0 and pedidos == [1]


def test_si_no_se_puede_leer_la_cuenta_no_se_opera(mundo, monkeypatch):
    monkeypatch.setenv("BITUNIX_ESCRITURA", "1")
    monkeypatch.setattr(A, "posiciones", lambda s=None: {"ok": False, "motivo": "sin respuesta"})
    assert _abrir("--confirmo") == 1 and mundo.escrituras == []
    monkeypatch.setattr(A, "posiciones", lambda s=None: {"ok": True, "posiciones": []})
    monkeypatch.setattr(A, "ordenes_abiertas", lambda s=None, limite=100: {"ok": False, "motivo": "x"})
    assert _abrir("--confirmo") == 1 and mundo.escrituras == []


def test_stop_y_objetivo_se_redondean_a_la_precision_del_par():
    p = plan(precio=45_760.4, dec_precio=1)
    assert p["stop"] == "45302.8" and p["objetivo"] == "46446.8"
    assert plan(symbol="ETHUSDT", precio=3_000.123, min_qty=0.003, dec_precio=2)["stop"] == "2970.12"


def test_si_el_redondeo_deja_stop_o_objetivo_pegados_al_precio_se_rechaza():
    with pytest.raises(P.PruebaInvalida):
        plan(precio=100.0, stop_pct=0.01, tp_pct=0.01, dec_precio=1)


def test_niveles_absolutos_mandan_sobre_los_porcentajes():
    p = plan(lado="short", precio=45_676.5, stop_precio=45_802.7, tp_precio=45_251.8, dec_precio=1)
    assert p["stop"] == "45802.7" and p["objetivo"] == "45251.8" and p["cuerpo"]["side"] == "SELL"


@pytest.mark.parametrize("lado,sl,tp", [("short", 45_600.0, 45_251.8),      # stop abajo del precio en un short
                                         ("short", 45_802.7, 45_700.0),      # objetivo arriba del precio
                                         ("long", 45_802.7, 46_000.0),       # stop arriba en un long
                                         ("short", 48_500.0, 45_251.8),      # stop a más de 5 %
                                         ("short", 45_802.7, 40_000.0)])     # objetivo a más de 5 %
def test_niveles_absolutos_invalidos_se_rechazan(lado, sl, tp):
    with pytest.raises(P.PruebaInvalida):
        plan(lado=lado, precio=45_676.5, stop_precio=sl, tp_precio=tp, dec_precio=1)
