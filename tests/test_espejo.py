"""El real copia las órdenes del demo (signals/espejo.py): mismo precio, tamaño propio, exposición propia."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from tests.test_bot import datos_aislados  # noqa: F401
from signals import espejo, motor, tamano, bybit, universo

AHORA = datetime(2026, 12, 15, 2, 31, 30, tzinfo=timezone.utc)


def _fecha(minutos_atras):
    return (AHORA - timedelta(minutes=minutos_atras)).strftime("%Y-%m-%dT%H:%M:%SZ")


def trade_demo(**kw):
    t = {"order_link_id": "liqdemo1", "modo": "LIVE", "estado": "colocada", "abierto_at": _fecha(1),
         "symbol": "ETHUSDT", "setup": "A", "side": "short", "entry": 1393.11, "entry_type": "limit", "stop": 1399.63,
         "targets": [1367.47], "rr_planeado": 3.93, "model_version": "m1", "variantes": {"V1": True, "V3": True},
         "trazabilidad": {"atr": {"x": 1}, "sesgo": {"activa": "V3"}, "basis": 0.0002, "confluencias": ["pared"]}}
    t.update(kw)
    return t


@pytest.fixture
def demo(tmp_path, monkeypatch):
    carpeta = tmp_path / "demo"
    carpeta.mkdir()
    monkeypatch.setenv("BOT_ESPEJO_DEMO_DIR", str(carpeta))

    def escribir(*trades):
        (carpeta / "bot_trades.json").write_text(json.dumps({"trades": list(trades)}), encoding="utf-8")
    return escribir


@pytest.fixture
def precio(monkeypatch):
    estado = {"p": 1390.0}
    monkeypatch.setattr(bybit, "precio_bybit", lambda s, testnet=False: estado["p"])

    def dimensionar(s):
        s.context["tamaño"] = {"ok": True, "cantidad": 0.087, "riesgo_usd": 0.51, "notional_usd": 121.3, "margen_usd": 12.1}
    monkeypatch.setattr(tamano, "dimensionar", dimensionar)
    estado["whitelist"] = "operable"
    monkeypatch.setattr(universo, "estado_de", lambda sym, con_liquidez=True: {"estado": estado["whitelist"], "motivo": "x"})
    return estado


# --- qué se copia --------------------------------------------------------------------------------------------------

def test_sin_la_variable_no_esta_activo(monkeypatch):
    monkeypatch.delenv("BOT_ESPEJO_DEMO_DIR", raising=False)
    assert espejo.activo() is False and espejo.candidatas(AHORA) == []


def test_copia_una_orden_live_reciente_con_el_mismo_precio_exacto(demo):
    demo(trade_demo())
    c = espejo.candidatas(AHORA)
    assert [t["order_link_id"] for t in c] == ["liqdemo1"]
    s = espejo.a_senal(c[0])
    assert (s.entry, s.stop, s.targets, s.rr, s.side, s.entry_type) == (1393.11, 1399.63, [1367.47], 3.93, "short", "limit")
    assert s.context["espejo_de"] == "liqdemo1" and s.context["variantes"] == {"V1": True, "V3": True}
    assert s.context["basis"] == 0.0002 and s.confluences == ["pared"]


@pytest.mark.parametrize("cambio", [
    {"modo": "PAPER"}, {"virtual": True}, {"estado": "cerrado"}, {"estado": "cancelado"}, {"estado": "abierto_paper"},
    {"abierto_at": None}, {"abierto_at": "basura"},
])
def test_no_copia_lo_que_no_es_una_orden_live_viva(demo, cambio):
    demo(trade_demo(**cambio))
    assert espejo.candidatas(AHORA) == []


def test_las_ordenes_viejas_no_se_copian_porque_el_precio_ya_no_es_el_de_la_decision(demo):
    demo(trade_demo(abierto_at=_fecha(21)))
    assert espejo.candidatas(AHORA) == []
    demo(trade_demo(abierto_at=_fecha(19)))
    assert len(espejo.candidatas(AHORA)) == 1


def test_un_trade_con_hora_futura_no_se_copia(demo):
    demo(trade_demo(abierto_at=_fecha(-5)))
    assert espejo.candidatas(AHORA) == []


def test_una_orden_ya_copiada_no_se_vuelve_a_copiar(demo):
    from execution import ordenes
    demo(trade_demo())
    ordenes._guardar_trade({"order_link_id": "liqpropio", "espejo_de": "liqdemo1", "symbol": "ETHUSDT", "estado": "colocada"})
    assert espejo.candidatas(AHORA) == []


def test_archivo_del_demo_ilegible_o_ausente_no_copia_ni_levanta(demo, tmp_path):
    assert espejo.candidatas(AHORA) == []                                    # ausente
    (tmp_path / "demo" / "bot_trades.json").write_text("{roto", encoding="utf-8")
    assert espejo.candidatas(AHORA) == []                                    # ilegible
    (tmp_path / "demo" / "bot_trades.json").write_text(json.dumps({"trades": "no-es-lista"}), encoding="utf-8")
    assert espejo.candidatas(AHORA) == []


def test_nunca_escribe_en_la_carpeta_del_demo(demo, precio, tmp_path):
    demo(trade_demo())
    antes = (tmp_path / "demo" / "bot_trades.json").read_bytes()
    espejo.evaluar("ETHUSDT", [])
    assert (tmp_path / "demo" / "bot_trades.json").read_bytes() == antes
    assert sorted(p.name for p in (tmp_path / "demo").iterdir()) == ["bot_trades.json"]


# --- qué se juzga con la cuenta real -------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _fecha_fija(monkeypatch):
    class D(datetime):
        @classmethod
        def now(cls, tz=None):
            return AHORA if tz else AHORA.replace(tzinfo=None)
    monkeypatch.setattr(espejo, "datetime", D)


def test_una_orden_valida_sale_con_tamano_propio_y_sin_rechazos(demo, precio):
    demo(trade_demo())
    (s,) = espejo.evaluar("ETHUSDT", [])
    assert s.valida and s.entry == 1393.11 and s.context["tamaño"]["riesgo_usd"] == 0.51


def test_no_se_juzga_de_nuevo_la_estrategia_aunque_el_rr_no_cierre(demo, precio):
    demo(trade_demo(rr_planeado=1.2))                                        # el demo ya decidió; el real no lo revisa
    (s,) = espejo.evaluar("ETHUSDT", [])
    assert s.valida


def test_venta_limite_por_debajo_del_precio_no_se_coloca(demo, precio):
    demo(trade_demo())
    precio["p"] = 1395.0                                                      # el precio ya pasó la entrada (1393,11)
    (s,) = espejo.evaluar("ETHUSDT", [])
    assert not s.valida and "al instante" in s.rechazos[0]


def test_compra_limite_por_encima_del_precio_no_se_coloca(demo, precio):
    demo(trade_demo(side="long", entry=1400.0, stop=1390.0, targets=[1430.0]))
    precio["p"] = 1395.0
    (s,) = espejo.evaluar("ETHUSDT", [])
    assert not s.valida and "al instante" in s.rechazos[0]


def test_sin_precio_actual_falla_cerrado(demo, precio):
    demo(trade_demo())
    precio["p"] = None
    (s,) = espejo.evaluar("ETHUSDT", [])
    assert not s.valida and "sin precio actual" in s.rechazos[0]


def test_la_exposicion_se_mide_contra_las_posiciones_del_real(demo, precio):
    demo(trade_demo())
    (s,) = espejo.evaluar("ETHUSDT", [{"symbol": "ETHUSDT", "side": "short"}])
    assert not s.valida
    (s2,) = espejo.evaluar("ETHUSDT", [{"symbol": "BTCUSDT", "side": "long"}, {"symbol": "SOLUSDT", "side": "long"}])
    assert not s2.valida                                                      # tope de posiciones


def test_si_el_tamano_no_entra_se_rechaza(demo, monkeypatch, precio):
    def dimensionar(s):
        s.context["tamaño"] = {"ok": False}
        s.rechazar("tamaño: el mínimo del exchange supera el nocional")
    monkeypatch.setattr(tamano, "dimensionar", dimensionar)
    demo(trade_demo())
    (s,) = espejo.evaluar("ETHUSDT", [])
    assert not s.valida


def test_un_simbolo_fuera_de_la_whitelist_del_real_no_se_copia(demo, precio):
    demo(trade_demo())
    precio["whitelist"] = "fuera_de_whitelist"
    (s,) = espejo.evaluar("ETHUSDT", [])
    assert not s.valida and "whitelist" in s.rechazos[0]


def test_solo_el_simbolo_pedido(demo, precio):
    demo(trade_demo(), trade_demo(order_link_id="liqbtc", symbol="BTCUSDT", entry=45000.0, stop=45200.0, targets=[44400.0]))
    assert [s.symbol for s in espejo.evaluar("BTCUSDT", [])] == ["BTCUSDT"]


def test_orden_del_demo_sin_stop_se_descarta_sin_tumbar(demo, precio):
    demo(trade_demo(stop=None))
    assert espejo.evaluar("ETHUSDT", []) == []


# --- el motor y el registro ----------------------------------------------------------------------------------------

def _motor_aislado(monkeypatch, tmp_path):
    from signals import contexto
    monkeypatch.setattr(motor, "SALIDA", tmp_path / "bot_signals.json")
    monkeypatch.setattr(motor, "DECISIONES", tmp_path / "bot_decisiones.jsonl")
    monkeypatch.setattr(contexto, "sesgo_btc_4h", lambda: "alcista")
    monkeypatch.setattr(contexto, "direcciones_permitidas", lambda s: ["long", "short"])
    monkeypatch.setattr(motor, "_universo", lambda: ["ETHUSDT"])
    monkeypatch.setattr(motor, "_version_modelo", lambda: "m")


def test_el_motor_en_modo_espejo_no_recalcula_senales_propias(demo, precio, monkeypatch, tmp_path):
    _motor_aislado(monkeypatch, tmp_path)
    monkeypatch.setattr(motor, "evaluar", lambda *a, **k: pytest.fail("el motor no debe recalcular en modo espejo"))
    from signals import sesgo
    monkeypatch.setattr(sesgo, "contexto_de", lambda *a, **k: pytest.fail("no se re-juzga con la variante"))
    demo(trade_demo())
    r = motor.correr(posiciones=[])
    assert [s["entry"] for s in r["señales"]] == [1393.11] and r["resumen"]["validas"] == 1


def test_el_motor_sin_espejo_sigue_calculando_como_siempre(monkeypatch, tmp_path):
    monkeypatch.delenv("BOT_ESPEJO_DEMO_DIR", raising=False)
    _motor_aislado(monkeypatch, tmp_path)
    llamadas = []
    monkeypatch.setattr(motor, "evaluar", lambda *a, **k: llamadas.append(a) or [])
    motor.correr(posiciones=[])
    assert len(llamadas) == 1


def test_el_trade_del_real_guarda_de_cual_orden_del_demo_viene(demo, precio, monkeypatch, tmp_path):
    from execution import ordenes
    demo(trade_demo())
    (s,) = espejo.evaluar("ETHUSDT", [])
    r = ordenes.colocar(s.to_dict(), {"ejecutar": True, "modo": "PAPER", "real": False})
    assert r["ok"]
    (t,) = [t for t in ordenes._leer_trades()["trades"]]
    assert t["espejo_de"] == "liqdemo1" and t["entry"] == 1393.11
    assert espejo.candidatas(AHORA) == []                                    # y por eso no se vuelve a copiar


def test_el_registro_del_demo_no_gana_ninguna_clave_nueva(precio):
    from execution import ordenes
    from tests.test_bot import señal_falsa
    ordenes.colocar(señal_falsa(), {"ejecutar": True, "modo": "PAPER", "real": False})
    (t,) = ordenes._leer_trades()["trades"]
    assert "espejo_de" not in t
