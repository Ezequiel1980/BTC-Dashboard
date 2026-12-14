"""bot_trades.json roto no es lo mismo que vacío: no se opera, no se pisa, queda copia."""
import importlib
import json
import pytest

from tests.test_bot import señal_falsa, datos_aislados  # noqa: F401


@pytest.fixture
def mods(datos_aislados, monkeypatch):
    monkeypatch.setenv("BYBIT_ENV", "demo")
    from execution import ordenes, seguimiento
    importlib.reload(ordenes)
    importlib.reload(seguimiento)
    return ordenes, seguimiento


def _romper(ordenes, contenido="{ esto no es json"):
    ordenes.TRADES.write_text(contenido, encoding="utf-8")


def test_sin_archivo_es_vacio(mods):
    ordenes, seg = mods
    assert not ordenes.TRADES.exists()
    assert ordenes._leer_trades() == {"trades": []}
    assert seg._leer() == {"trades": []}


@pytest.mark.parametrize("contenido", ["{ roto", "", "[]", '{"trades": 5}', "null"])
def test_archivo_roto_levanta_y_deja_copia(mods, contenido):
    from execution.bloqueo import TradesIlegibles
    ordenes, seg = mods
    _romper(ordenes, contenido)
    with pytest.raises(TradesIlegibles):
        ordenes._leer_trades()
    with pytest.raises(TradesIlegibles):
        seg._leer()
    copia = ordenes.TRADES.with_name(ordenes.TRADES.name + ".ilegible")
    assert copia.read_text(encoding="utf-8") == contenido


def test_guardar_sobre_archivo_roto_no_lo_pisa(mods):
    from execution.bloqueo import TradesIlegibles
    ordenes, _ = mods
    _romper(ordenes, "{ roto")
    with pytest.raises(TradesIlegibles):
        ordenes._guardar_trade({"order_link_id": "x"})
    assert ordenes.TRADES.read_text(encoding="utf-8") == "{ roto"


def test_archivo_sano_se_lee_igual(mods):
    ordenes, _ = mods
    ordenes._guardar_trade({"order_link_id": "a", "estado": "colocada"})
    assert [t["order_link_id"] for t in ordenes._leer_trades()["trades"]] == ["a"]
    assert not ordenes.TRADES.with_name(ordenes.TRADES.name + ".ilegible").exists()


def test_orden_real_aceptada_pero_no_registrable_frena_el_bot(mods, monkeypatch):
    """Bybit la aceptó y el registro falla: queda en el log y el kill switch dispara."""
    ordenes, _ = mods
    from signals import bybit_auth
    from execution import kill_switch
    disparos = []
    monkeypatch.setattr(kill_switch, "disparar", lambda m, d=None: disparos.append(m))
    monkeypatch.setattr(kill_switch, "limpiar_errores", lambda: None)
    monkeypatch.setattr(bybit_auth, "post",
                        lambda *a, **k: {"ok": True, "result": {"orderId": "OK1"}})
    def romper(_): raise OSError("disco lleno")
    monkeypatch.setattr(ordenes, "_guardar_trade", romper)
    r = ordenes.colocar(señal_falsa(), {"ejecutar": True, "modo": "LIVE", "real": True, "entorno": "demo"})
    assert r["sin_registrar"] and r["orden_id"] == "OK1"
    assert len(disparos) == 1 and "no se pudo registrar" in disparos[0]


def test_el_ciclo_se_pausa_si_el_registro_esta_roto(mods, monkeypatch):
    ordenes, _ = mods
    from execution import ciclo, kill_switch, avisos
    from signals import salud
    _romper(ordenes)
    monkeypatch.setattr(kill_switch, "activo", lambda: False)
    monkeypatch.setattr(salud, "revisar", lambda: {"puede_operar": True, "problemas": [], "latencia_ms": 1})
    monkeypatch.setattr(ciclo, "_publicar_sin_romper", lambda out: None)
    def no_debe(*a, **k): raise AssertionError("no debía seguir con el registro roto")
    monkeypatch.setattr(kill_switch, "revisar", no_debe)
    out = ciclo.correr()
    assert out["ejecutado"] is False and out["pausado"] is True
    assert "no se puede leer" in out["motivo"]
