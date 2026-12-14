"""Un modo que no es OFF/PAPER/LIVE no puede terminar operando con plata real (antes caía en la rama de LIVE)."""
import importlib
import json

import pytest


def _recargar(monkeypatch, tmp_path, **env):
    monkeypatch.setenv("LIQ_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("BOT_GATING_OVERRIDE", raising=False)
    monkeypatch.delenv("BOT_MODO_DEFECTO", raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    return importlib.reload(importlib.import_module("execution.modos"))


def _guardar(tmp_path, setups):
    (tmp_path / "bot_modos.json").write_text(json.dumps({"setups": setups}), encoding="utf-8")


@pytest.fixture(autouse=True)
def _restaurar(monkeypatch):
    yield
    monkeypatch.undo()
    importlib.reload(importlib.import_module("execution.modos"))


@pytest.mark.parametrize("raro", ["PAPPER", "LIV", "live!", "", "1", "true", "OFFF"])
def test_modo_guardado_invalido_no_opera(monkeypatch, tmp_path, raro):
    m = _recargar(monkeypatch, tmp_path, BYBIT_ENV="demo")
    _guardar(tmp_path, {"A": raro})
    assert m.modo_de("A") == "OFF"
    r = m.puede_ejecutar("A")
    assert r["ejecutar"] is False and r.get("real") is not True


@pytest.mark.parametrize("env", ["demo", "mainnet"])
def test_modo_invalido_no_manda_ordenes_reales_ni_con_el_porton_anulado(monkeypatch, tmp_path, env):
    m = _recargar(monkeypatch, tmp_path, BYBIT_ENV=env, BOT_GATING_OVERRIDE="1")
    _guardar(tmp_path, {"A": "LIVEE"})
    assert m.puede_ejecutar("A")["ejecutar"] is False


def test_mayusculas_y_espacios_se_toleran(monkeypatch, tmp_path):
    m = _recargar(monkeypatch, tmp_path, BYBIT_ENV="demo")
    _guardar(tmp_path, {"A": " paper ", "B": "live"})
    assert m.modo_de("A") == "PAPER" and m.modo_de("B") == "LIVE"
    assert m.puede_ejecutar("A") == {"ejecutar": True, "modo": "PAPER", "real": False}


def test_un_live_escrito_en_minuscula_igual_pasa_por_la_degradacion(monkeypatch, tmp_path):
    # Antes 'live' != 'LIVE' saltaba revisar_degradacion y, a la vez, puede_ejecutar lo trataba como LIVE.
    m = _recargar(monkeypatch, tmp_path, BYBIT_ENV="mainnet")
    _guardar(tmp_path, {"A": "live"})
    monkeypatch.setattr(m, "puede_ir_live", lambda s: {"ok": False, "motivo": "sin edge"})
    cambios = m.revisar_degradacion()
    assert [c["setup"] for c in cambios] == ["A"]
    assert m.modo_de("A") == "PAPER"


@pytest.mark.parametrize("valor,esperado", [(None, "PAPER"), ("PAPER", "PAPER"), ("paper", "PAPER"), ("OFF", "OFF"),
                                            ("LIVE", "OFF"), ("PAPPER", "OFF"), ("", "OFF"), ("true", "OFF")])
def test_modo_por_defecto_solo_puede_ser_off_o_paper(monkeypatch, tmp_path, valor, esperado):
    env = {} if valor is None else {"BOT_MODO_DEFECTO": valor}
    m = _recargar(monkeypatch, tmp_path, BYBIT_ENV="demo", **env)
    assert m.MODO_DEFECTO == esperado
    assert m.modo_de("A") == esperado             # A no tiene modo guardado
    assert m.modo_de("C") == "OFF"                # C y S arrancan en OFF siempre


def test_con_el_por_defecto_en_live_un_setup_sin_modo_no_opera(monkeypatch, tmp_path):
    m = _recargar(monkeypatch, tmp_path, BYBIT_ENV="mainnet", BOT_GATING_OVERRIDE="1", BOT_MODO_DEFECTO="LIVE")
    r = m.puede_ejecutar("A")
    assert r["ejecutar"] is False


def test_fijar_modo_rechaza_modo_inexistente_y_subir_un_setup_inexistente_a_live(monkeypatch, tmp_path):
    m = _recargar(monkeypatch, tmp_path, BYBIT_ENV="demo")
    assert m.fijar_modo("Z", "LIVE")["ok"] is False
    assert m.fijar_modo("A", "PAPPER")["ok"] is False
    assert not (tmp_path / "bot_modos.json").exists()           # nada se guardó
    assert m.fijar_modo("A", " live ", "prueba")["ok"] is True   # demo: no hay portón
    assert m.modo_de("A") == "LIVE"


def test_el_historial_registra_el_modo_anterior_real(monkeypatch, tmp_path):
    m = _recargar(monkeypatch, tmp_path, BYBIT_ENV="demo")
    m.fijar_modo("C", "PAPER", "prueba")                         # C arrancaba en OFF, no en el MODO_DEFECTO
    assert m.resumen()["ultimos_cambios"][-1]["de"] == "OFF"


def test_el_demo_actual_no_cambia(monkeypatch, tmp_path):
    # El estado real del demo: A y B en LIVE, sin BOT_MODO_DEFECTO.
    m = _recargar(monkeypatch, tmp_path, BYBIT_ENV="demo")
    _guardar(tmp_path, {"A": "LIVE", "B": "LIVE"})
    assert m.puede_ejecutar("A") == {"ejecutar": True, "modo": "LIVE", "real": True, "entorno": "demo"}
    assert m.resumen()["modos"] == {"A": "LIVE", "B": "LIVE", "C": "OFF", "S": "OFF"}


def test_bajar_nunca_se_rechaza_ni_con_un_nombre_de_setup_raro(monkeypatch, tmp_path):
    m = _recargar(monkeypatch, tmp_path, BYBIT_ENV="demo")
    _guardar(tmp_path, {"Z": "LIVE"})                       # un setup viejo que quedó guardado
    assert m.fijar_modo("Z", "OFF", "frenar")["ok"] is True
    assert m.modo_de("Z") == "OFF"
