"""
ciclo.correr() de punta a punta con todo lo externo reemplazado (sin red, sin Telegram, sin estado vivo).
Fija el orden y las decisiones del ciclo: qué corta, qué sigue, qué se coloca y qué solo se registra.
"""
import importlib

import pytest

from tests.test_bot import datos_aislados, señal_falsa  # noqa: F401

PERMITIDO = {"ejecutar": True, "modo": "LIVE", "real": True, "entorno": "demo"}


class Arnes:
    """Simula todo lo que el ciclo toca por fuera y anota en qué orden."""

    def __init__(self, mp):
        from execution import (ciclo, kill_switch, modos, ordenes, pausas, seguimiento,
                               avisos, variantes, config_version)
        from signals import motor, salud
        self.calls = []
        self.ciclo = ciclo
        # estado configurable por cada test
        self.salud = {"puede_operar": True, "problemas": [], "latencia_ms": 50}
        self.revision = {"disparado": False}
        self.pausa = {"pausado": False, "motivos": []}
        self.seg = {"revisado": 0, "cambios": []}
        self.trabados = []
        self.resultado = {"resumen": {"n": 0}, "señales": [], "rechazadas": []}
        self.permiso = dict(PERMITIDO)
        self.colocar_resp = {"ok": True, "modo": "LIVE", "orden_id": "OID"}
        self.capital = 50_000.0
        self.posiciones = [{"symbol": "SOLUSDT"}]
        self.feed = {"edad_seg": 30.0, "entregando": ["bybit"]}

        def reg(nombre, ret=None):
            def f(*a, **k):
                self.calls.append(nombre)
                return ret(*a, **k) if callable(ret) else ret
            return f

        mp.setattr(kill_switch, "activo", lambda: False)
        mp.setattr(kill_switch, "revisar", reg("kill_revisar", lambda **k: self.revision))
        mp.setattr(kill_switch, "leer", lambda: {"motivo": "m"})
        mp.setattr(salud, "revisar", reg("salud", lambda: self.salud))
        mp.setattr(ciclo, "_estado_del_feed", lambda: self.feed)
        mp.setattr(ciclo, "_capital", lambda: self.capital)
        mp.setattr(ciclo, "_composicion", lambda: None)
        mp.setattr(ciclo, "_anotar_equity", reg("equity"))
        mp.setattr(ciclo, "_posiciones_para_el_motor", lambda: self.posiciones)
        mp.setattr(ciclo, "publicar_estado", reg("publicar"))
        mp.setattr(pausas, "revisar", reg("pausas", lambda *a, **k: self.pausa))
        mp.setattr(config_version, "avisar_cambio", lambda: None)
        mp.setattr(modos, "revisar_degradacion", reg("degradacion", []))
        mp.setattr(modos, "puede_ejecutar", lambda setup: self.permiso)
        mp.setattr(seguimiento, "actualizar", reg("seguimiento", lambda: self.seg))
        mp.setattr(seguimiento, "trabados", lambda: self.trabados)
        mp.setattr(motor, "correr", reg("motor", lambda **k: (setattr(self, "motor_kw", k) or self.resultado)))
        mp.setattr(ordenes, "colocar", reg("colocar", lambda s, p: self.colocar_resp))
        mp.setattr(ordenes, "registrar_virtual", reg("virtual", lambda s, motivo_rechazo=None: {"ok": True, "variantes_que_entran": ["V3"]}))
        mp.setattr(variantes, "revisar_avisos", lambda: [])
        for n in ("señal_colocada", "trade_cerrado", "alarma", "kill_switch_disparo",
                  "degradacion", "pausa_por_perdida_una_vez", "olvidar_aviso"):
            mp.setattr(avisos, n, reg("aviso:" + n, True))

    def correr(self):
        return self.ciclo.correr()

    def hubo(self, nombre):
        return nombre in self.calls

    def orden(self, a, b):
        return self.calls.index(a) < self.calls.index(b)


@pytest.fixture
def a(datos_aislados, monkeypatch):  # noqa: F811
    from execution import ciclo
    importlib.reload(ciclo)
    return Arnes(monkeypatch)


def test_ciclo_normal_coloca_la_senal_valida_y_publica(a):
    a.resultado["señales"] = [señal_falsa()]
    out = a.correr()
    assert out["ejecutado"] is True and "pausado" not in out
    assert [c["symbol"] for c in out["colocadas"]] == ["BTCUSDT"]
    assert out["colocadas"][0]["orden_id"] == "OID"
    assert a.hubo("aviso:señal_colocada") and a.calls[-1] == "publicar"
    assert out["posiciones_abiertas"] == 1 and out["motor"] == {"n": 0}


def test_el_orden_del_ciclo(a):
    """Salud → seguimiento (registra cierres) → kill switch (reconcilia) → pausas → motor → colocar → publicar."""
    a.resultado["señales"] = [señal_falsa()]
    a.correr()
    for antes, despues in [("salud", "seguimiento"), ("seguimiento", "kill_revisar"), ("kill_revisar", "pausas"),
                           ("pausas", "motor"), ("motor", "colocar"), ("colocar", "publicar")]:
        assert a.orden(antes, despues), f"{antes} debía ir antes que {despues}"


def test_el_cierre_se_registra_antes_de_reconciliar(a):
    """Un TP/SL nativo que cerró entre dos ciclos no debe verse como 'fantasma' en la reconciliación del mismo ciclo."""
    a.correr()
    assert a.orden("seguimiento", "kill_revisar")


def test_el_motor_recibe_las_posiciones_reales(a):
    a.correr()
    assert a.motor_kw["posiciones"] == [{"symbol": "SOLUSDT"}]


def test_sin_permiso_del_modo_no_se_coloca(a):
    a.resultado["señales"] = [señal_falsa()]
    a.permiso = {"ejecutar": False, "modo": "OFF", "motivo": "apagado"}
    out = a.correr()
    assert not a.hubo("colocar") and out["colocadas"] == [] and out["ejecutado"] is True


def test_una_colocacion_duplicada_o_fallida_no_figura_ni_avisa(a):
    a.resultado["señales"] = [señal_falsa()]
    for resp in ({"ok": False, "duplicada": True, "motivo": "ya"}, {"ok": False, "motivo": "saldo"}):
        a.calls.clear()
        a.colocar_resp = resp
        out = a.correr()
        assert out["colocadas"] == [] and not a.hubo("aviso:señal_colocada")


def test_con_pausa_las_senales_se_generan_pero_no_se_colocan(a):
    a.resultado["señales"] = [señal_falsa(), señal_falsa(symbol="ETHUSDT")]
    a.pausa = {"pausado": True, "motivos": ["pérdida diaria 3.1R"]}
    out = a.correr()
    assert a.hubo("motor") and a.hubo("seguimiento") and not a.hubo("colocar")
    assert out["pausado"] is True and out["colocadas"] == [] and out["no_colocadas_por_pausa"] == 2
    assert "entradas pausadas" in out["motivo"] and "pérdida diaria" in out["motivo"]
    assert a.hubo("aviso:pausa_por_perdida_una_vez") and a.calls[-1] == "publicar"


def test_sin_pausa_se_olvida_el_aviso_para_el_proximo_episodio(a):
    a.correr()
    assert a.hubo("aviso:olvidar_aviso") and not a.hubo("aviso:pausa_por_perdida_una_vez")


def test_si_el_kill_switch_dispara_no_se_genera_nada(a):
    a.revision = {"disparado": True}
    out = a.correr()
    assert out["ejecutado"] is False and "kill switch" in out["motivo"]
    assert a.hubo("aviso:kill_switch_disparo") and not a.hubo("motor") and not a.hubo("colocar")


def test_salud_mala_pausa_sin_frenar(a):
    a.salud = {"puede_operar": False, "problemas": ["latencia alta: 5654 ms"], "latencia_ms": 5654}
    out = a.correr()
    assert out["ejecutado"] is False and out["pausado"] is True and "latencia alta" in out["motivo"]
    assert not a.hubo("kill_revisar") and not a.hubo("motor") and a.hubo("publicar")


def test_si_la_salud_no_se_puede_chequear_se_pausa(a, monkeypatch):
    from signals import salud
    def mal():
        raise RuntimeError("sin red")
    monkeypatch.setattr(salud, "revisar", mal)
    out = a.correr()
    assert out["ejecutado"] is False and out["pausado"] is True and not a.hubo("motor")


def test_lo_que_no_se_pudo_verificar_queda_anotado(a):
    a.capital = None
    a.feed = {"edad_seg": None, "motivo": "sin heartbeat"}
    out = a.correr()
    sv = out["revision"]["sin_verificar"]
    assert any("frescura del feed" in x for x in sv) and any("capital" in x for x in sv)
    assert out["ejecutado"] is True        # no poder verificar no frena


def test_un_trade_cerrado_en_el_seguimiento_se_avisa(a):
    a.seg = {"revisado": 2, "cambios": [{"a": "cerrado", "symbol": "ETHUSDT"}, {"a": "abierto", "symbol": "BTCUSDT"}]}
    a.correr()
    assert a.calls.count("aviso:trade_cerrado") == 1


def test_los_trabados_se_avisan_una_sola_vez(a):
    t = {"symbol": "ETHUSDT", "side": "long", "modo": "LIVE", "horas": 30.0}
    a.trabados = [dict(t, ya_avisado=True)]
    out = a.correr()
    assert out["trabados"] and not a.hubo("aviso:alarma")
    a.trabados = [dict(t)]
    a.correr()
    assert a.hubo("aviso:alarma")


def test_virtuales_solo_las_rechazadas_unicamente_por_variante(a):
    solo_variante = señal_falsa(rechazos=["V3: el sesgo no coincide"])
    regla_dura = señal_falsa(symbol="ETHUSDT", rechazos=["V3: x", "R:R insuficiente"])
    sin_motivo = señal_falsa(symbol="SOLUSDT", rechazos=[])
    a.resultado["rechazadas"] = [solo_variante, regla_dura, sin_motivo]
    out = a.correr()
    assert a.calls.count("virtual") == 1
    assert [v["symbol"] for v in out["virtuales"]] == ["BTCUSDT"]


def test_registro_ilegible_corta_antes_de_tocar_nada(a):
    from execution import ordenes
    (ordenes.TRADES).write_text("{ roto", encoding="utf-8")
    out = a.correr()
    assert out["pausado"] is True and "no se puede leer" in out["motivo"]
    assert not a.hubo("kill_revisar") and not a.hubo("motor") and not a.hubo("colocar")


def test_la_pausa_ve_los_cierres_de_este_ciclo(a, monkeypatch):
    """15/12/2026: el tope diario miraba el R del ciclo anterior. Las pausas se revisan DESPUÉS de registrar los cierres,
    así que lo que cerró entre dos ciclos ya cuenta cuando se decide si se coloca algo."""
    from execution import pausas, seguimiento
    registrado = {"cierres": False}
    monkeypatch.setattr(seguimiento, "actualizar", lambda: registrado.update(cierres=True) or a.seg)

    def revisar(*args, **kw):
        a.calls.append("pausas")
        return {"pausado": registrado["cierres"], "motivos": ["pérdida diaria -4.1R"]}
    monkeypatch.setattr(pausas, "revisar", revisar)
    monkeypatch.setattr(seguimiento, "cancelar_entradas_pendientes", lambda *x, **k: [])
    a.resultado["señales"] = [señal_falsa()]
    out = a.correr()
    assert out["pausado"] is True and out["colocadas"] == []
    assert not a.hubo("colocar")


def test_con_pausa_se_cancelan_las_entradas_pendientes(a, monkeypatch):
    from execution import seguimiento
    llamadas = []
    cancelada = {"symbol": "BTCUSDT", "setup": "A", "side": "short", "a": "cancelado"}

    def cancelar(motivo, origen="el kill switch"):
        llamadas.append((motivo, origen))
        return [cancelada]
    monkeypatch.setattr(seguimiento, "cancelar_entradas_pendientes", cancelar)
    a.pausa = {"pausado": True, "motivos": ["pérdida diaria -4.1R"]}
    out = a.correr()
    assert llamadas == [("pérdida diaria -4.1R", "la pausa por pérdida")]
    assert out["entradas_canceladas"] == [cancelada]
    # sin mensaje propio: la pausa ya avisa una vez por episodio
    assert not a.hubo("aviso:alarma")


def test_sin_pausa_no_se_cancela_nada(a, monkeypatch):
    from execution import seguimiento
    monkeypatch.setattr(seguimiento, "cancelar_entradas_pendientes",
                        lambda *x, **k: (_ for _ in ()).throw(AssertionError("no debía cancelar")))
    out = a.correr()
    assert "entradas_canceladas" not in out


def test_un_error_al_cancelar_con_pausa_no_rompe_el_ciclo(a, monkeypatch):
    from execution import seguimiento
    monkeypatch.setattr(seguimiento, "cancelar_entradas_pendientes",
                        lambda *x, **k: (_ for _ in ()).throw(OSError("sin red")))
    a.pausa = {"pausado": True, "motivos": ["x"]}
    out = a.correr()
    assert out["pausado"] is True and a.calls[-1] == "publicar"


def test_un_cierre_sin_resolver_pausa_el_ciclo_sin_pausa_por_perdida(a, monkeypatch):
    """Si el exchange no contestó por un cierre, el R medido no lo incluye: no se coloca nada este ciclo, se cancelan las
    pendientes y NO se manda el aviso de pérdida (no es una pérdida)."""
    from execution import seguimiento
    a.seg = {"revisado": 1, "cambios": [], "sin_resolver": [{"symbol": "BTCUSDT", "side": "short", "estado": "colocada",
                                                              "motivo": "closed-pnl: timeout"}]}
    cancel = []
    monkeypatch.setattr(seguimiento, "cancelar_entradas_pendientes", lambda m, origen="": cancel.append(m) or [])
    a.resultado["señales"] = [señal_falsa()]
    out = a.correr()
    assert out["pausado"] is True and out["colocadas"] == [] and not a.hubo("colocar")
    assert "no se pueden medir las pérdidas" in out["motivo"] and "BTCUSDT" in out["motivo"]
    assert len(cancel) == 1
    assert not a.hubo("aviso:pausa_por_perdida_una_vez")


def test_si_el_seguimiento_falla_el_ciclo_pausa_y_cancela_en_vez_de_morir(a, monkeypatch):
    from execution import seguimiento
    monkeypatch.setattr(seguimiento, "actualizar", lambda: (_ for _ in ()).throw(OSError("disco")))
    cancel = []
    monkeypatch.setattr(seguimiento, "cancelar_entradas_pendientes", lambda m, origen="": cancel.append(m) or [])
    a.resultado["señales"] = [señal_falsa()]
    out = a.correr()
    assert out["pausado"] is True and out["colocadas"] == [] and not a.hubo("colocar")
    assert len(cancel) == 1 and a.calls[-1] == "publicar"


def test_si_el_aviso_de_pausa_falla_igual_se_cancela_y_el_ciclo_sigue(a, monkeypatch):
    from execution import avisos, seguimiento
    orden = []
    monkeypatch.setattr(seguimiento, "cancelar_entradas_pendientes", lambda m, origen="": orden.append("cancelar") or [])
    monkeypatch.setattr(avisos, "pausa_por_perdida_una_vez", lambda p: (_ for _ in ()).throw(OSError("avisos corrupto")))
    a.pausa = {"pausado": True, "motivos": ["pérdida diaria -4.1R"]}
    out = a.correr()
    assert orden == ["cancelar"]
    assert out["pausado"] is True and a.calls[-1] == "publicar"


def test_pausa_por_perdida_cancela_antes_de_avisar(a, monkeypatch):
    from execution import seguimiento
    monkeypatch.setattr(seguimiento, "cancelar_entradas_pendientes", lambda m, origen="": a.calls.append("cancelar") or [])
    a.pausa = {"pausado": True, "motivos": ["x"]}
    a.correr()
    assert a.orden("cancelar", "aviso:pausa_por_perdida_una_vez")


def test_el_freno_a_mitad_de_la_colocacion_detiene_las_que_faltan(a, monkeypatch):
    """Antes el kill switch sólo se miraba al principio: un freno que ocurría entre dos órdenes no detenía la segunda."""
    from execution import kill_switch
    monkeypatch.setattr(kill_switch, "activo", lambda: a.calls.count("colocar") >= 1)   # se frena justo después de la 1.ª
    a.resultado["señales"] = [señal_falsa(), señal_falsa()]
    out = a.correr()
    assert a.calls.count("colocar") == 1
    assert len(out["colocadas"]) == 1 and out.get("frenado_durante_la_colocacion") is True


def test_si_no_se_puede_leer_el_kill_switch_no_se_coloca(a, monkeypatch):
    from execution import kill_switch
    n = {"v": 0}

    def activo():
        n["v"] += 1
        if n["v"] > 1:
            raise OSError("disco")
        return False
    monkeypatch.setattr(kill_switch, "activo", activo)
    a.resultado["señales"] = [señal_falsa()]
    out = a.correr()
    assert not a.hubo("colocar") and out.get("frenado_durante_la_colocacion") is True


def test_enfriamiento_vigente_registra_pero_no_coloca_ni_avisa(a, monkeypatch):
    from execution import enfriamiento
    monkeypatch.setattr(enfriamiento, "vigente", lambda *x, **k: {"hasta": "2026-12-15T20:00:00Z", "ultimo_stop": "2026-12-15T16:00:00Z",
                                                                  "symbol": "BTCUSDT", "horas": 4.0})
    a.resultado["señales"] = [señal_falsa(), señal_falsa()]
    out = a.correr()
    assert not a.hubo("colocar") and out["colocadas"] == []
    assert out["no_colocadas_por_enfriamiento"] == 2 and out["enfriamiento"]["symbol"] == "BTCUSDT"
    assert not a.hubo("aviso:pausa_por_perdida_una_vez")


def test_sin_enfriamiento_el_ciclo_coloca_como_siempre(a, monkeypatch):
    from execution import enfriamiento
    monkeypatch.setattr(enfriamiento, "vigente", lambda *x, **k: None)
    a.resultado["señales"] = [señal_falsa()]
    out = a.correr()
    assert a.calls.count("colocar") == 1 and "enfriamiento" not in out


def test_si_el_enfriamiento_falla_no_bloquea_la_colocacion(a, monkeypatch):
    from execution import enfriamiento
    monkeypatch.setattr(enfriamiento, "vigente", lambda *x, **k: (_ for _ in ()).throw(RuntimeError("x")))
    a.resultado["señales"] = [señal_falsa()]
    a.correr()
    assert a.calls.count("colocar") == 1
