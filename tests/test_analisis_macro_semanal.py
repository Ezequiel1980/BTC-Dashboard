"""analisis_macro_semanal: complemento semanal sin costo (código decide, modelo local redacta); robusto a Ollama caído y a la IP cambiante."""
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

import analisis_macro_mensual as M
import analisis_macro_semanal as S

_FIXTURE = Path(__file__).parent / "fixtures" / "digest_macro_2026-12-02.json"
if not _FIXTURE.exists():                      # en la VM no se suben las fixtures
    pytest.skip("falta la fixture del digest", allow_module_level=True)
DIGEST = json.loads(_FIXTURE.read_text(encoding="utf-8"))

# Tabla de /proc/net/route de la VM: la puerta por defecto 172.26.176.1 es 0x01B01AAC en little endian.
RUTA = ("Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
        "eth0\t00000000\t01B01AAC\t0003\t0\t0\t0\t00000000\t0\t0\t0\n"
        "docker0\t000011AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0\n")


def test_semana_iso_une_sabado_y_domingo():
    assert S.semana_iso(date(2026, 12, 5)) == S.semana_iso(date(2026, 12, 6)) == "2026-W49"
    assert S.semana_iso(date(2026, 12, 7)) == "2026-W50"
    assert S.semana_iso(date(2027, 1, 1)) == "2026-W53"            # el año ISO no es el calendario


def test_gateway_por_defecto_lee_la_tabla():
    assert S.gateway_por_defecto(RUTA) == "172.26.176.1"
    assert S.gateway_por_defecto("Iface\tDestination\tGateway\n") is None
    assert S.gateway_por_defecto("") is None
    assert S.gateway_por_defecto("Iface\nx\t00000000\tZZZZ\n") is None          # basura: no revienta


def test_url_ollama_prefiere_el_entorno_y_si_no_la_puerta_de_enlace():
    assert S.url_ollama({"OLLAMA_URL": "http://otra:11434/"}, gateway="1.2.3.4") == "http://otra:11434"
    assert S.url_ollama({}, gateway="172.26.176.1") == "http://172.26.176.1:11434"
    assert S.url_ollama({}, gateway="") is None


def test_ollama_listo_sin_red_es_falso():
    assert S.ollama_listo(None, "qwen2.5:7b") is False
    assert S.ollama_listo("http://127.0.0.1:9", "qwen2.5:7b", timeout=1) is False       # puerto cerrado


def _actual(semana, origen):
    return {"actual": {"semana": semana, "origen_prosa": origen}}


def test_hay_que_correr():
    nunca = lambda: pytest.fail("no debía consultar Ollama")           # noqa: E731
    assert S.hay_que_correr({}, "2026-W49", nunca) is True                                  # nada previo
    assert S.hay_que_correr(_actual("2026-W48", "modelo"), "2026-W49", nunca) is True       # otra semana
    assert S.hay_que_correr(_actual("2026-W49", "modelo"), "2026-W49", nunca) is False      # ya está y fue con modelo
    assert S.hay_que_correr(_actual("2026-W49", "plantilla"), "2026-W49", lambda: False) is False       # sin modelo y sigue sin haber
    assert S.hay_que_correr(_actual("2026-W49", "plantilla"), "2026-W49", lambda: True) is True         # ahora sí hay modelo: se mejora


def test_combinar_archiva_la_semana_anterior_y_reemplaza_la_misma():
    a = {"semana": "2026-W48", "generado_at": "x", "modelo": "m", "origen_prosa": "modelo", "analisis": {}, "advertencias": [], "informe": {"i": 1}}
    b = {"semana": "2026-W49", "analisis": {}}
    r = S.combinar({"actual": a, "anteriores": []}, b, "2026-W49")
    assert r["actual"] == b and [x["semana"] for x in r["anteriores"]] == ["2026-W48"]
    assert "informe" not in r["anteriores"][0], "las anteriores no cargan el informe"
    r2 = S.combinar(r, {"semana": "2026-W49", "analisis": {"nuevo": 1}}, "2026-W49")      # misma semana: reemplaza, no duplica
    assert [x["semana"] for x in r2["anteriores"]] == ["2026-W48"] and r2["actual"]["analisis"] == {"nuevo": 1}


def test_combinar_limita_el_historial():
    previo = {"actual": {"semana": "2030-W01"}, "anteriores": [{"semana": f"2029-W{i:02d}"} for i in range(1, 40)]}
    assert len(S.combinar(previo, {"semana": "2030-W02"}, "2030-W02")["anteriores"]) == S.MAX_ANTERIORES


def test_con_error_conserva_lo_bueno():
    previo = {"actual": {"semana": "2026-W48"}, "anteriores": []}
    r = S.con_error(previo, "boom", "2026-12-05T10:00:00Z")
    assert r["estado"] == "ok" and r["actual"]["semana"] == "2026-W48" and r["ultimo_error"]["mensaje"] == "boom"
    assert S.con_error({}, "boom", "t")["estado"] == "error"


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "DATA_DIR", tmp_path)
    monkeypatch.setattr(S, "ARCHIVO_DIR", tmp_path / "archivo")
    monkeypatch.setattr(M, "armar_digest", lambda macro: DIGEST)
    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (tmp_path / M.ENTRADA).write_text(json.dumps({"generado_at": ahora}), encoding="utf-8")
    return tmp_path


def test_main_sin_modelo_escribe_el_analisis_completo_y_lo_archiva(entorno):
    assert S.main(["--sin-modelo"], hoy=date(2026, 12, 5)) == 0
    j = json.loads((entorno / S.SALIDA).read_text(encoding="utf-8"))
    act = j["actual"]
    assert act["semana"] == "2026-W49" and act["origen_prosa"] == "plantilla" and act["modelo"].startswith("reglas del código")
    assert {t["nombre"] for t in act["analisis"]["temas"]} >= {"Liquidez", "Fondeo"} or len(act["analisis"]["temas"]) >= 4
    assert M.validar_analisis(act["analisis"])[0]
    arch = json.loads((entorno / "archivo" / "2026-W49.json").read_text(encoding="utf-8"))
    assert arch["digest"] == DIGEST and arch["semana"] == "2026-W49"
    # segunda corrida el mismo día, sin modelo disponible: no rehace
    antes = (entorno / S.SALIDA).read_text(encoding="utf-8")
    assert S.main(["--sin-modelo"], hoy=date(2026, 12, 6)) == 0
    assert (entorno / S.SALIDA).read_text(encoding="utf-8") == antes


def test_main_con_ollama_caido_igual_escribe(entorno, monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9")
    assert S.main([], hoy=date(2026, 12, 5)) == 0
    assert json.loads((entorno / S.SALIDA).read_text(encoding="utf-8"))["actual"]["origen_prosa"] == "plantilla"


def test_main_con_datos_rancios_no_pisa_lo_bueno(entorno):
    S.main(["--sin-modelo"], hoy=date(2026, 12, 5))
    (entorno / M.ENTRADA).write_text(json.dumps({"generado_at": "2020-01-01T00:00:00Z"}), encoding="utf-8")
    assert S.main(["--forzar", "--sin-modelo"], hoy=date(2026, 12, 12)) == 2
    j = json.loads((entorno / S.SALIDA).read_text(encoding="utf-8"))
    assert j["actual"]["semana"] == "2026-W49" and j["ultimo_error"]["estado"] == "error"


def test_main_con_modelo_simulado_marca_origen_modelo(entorno, monkeypatch):
    monkeypatch.setattr(S, "ollama_listo", lambda *a, **k: True)
    import analisis_macro_plantilla as P

    def falso(*a, **k):
        def r(sistema, usuario, esquema):
            return None                                   # el modelo "no responde": cae a la plantilla tema por tema
        return r
    monkeypatch.setattr(P, "redactor_ollama", falso)
    assert S.main([], hoy=date(2026, 12, 5)) == 0
    assert json.loads((entorno / S.SALIDA).read_text(encoding="utf-8"))["actual"]["origen_prosa"] == "plantilla"
