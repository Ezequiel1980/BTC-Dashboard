"""analisis_macro_mensual.py: la ventana en que corre, el digest, la validación, que un fallo no pise lo bueno y que sin Ollama igual salga (frases fijas)."""
import json
from datetime import date

import pytest

import analisis_macro_mensual as A


# ───────────── el día ─────────────

def test_ventana_17_a_23():
    assert [d for d in range(1, 31) if A.en_ventana(date(2026, 11, d))] == list(range(17, 24))


def test_hay_que_correr():
    si, no = (lambda: True), (lambda: False)
    ya_modelo = {"actual": {"mes": "2026-11", "origen_prosa": "modelo"}}
    ya_plantilla = {"actual": {"mes": "2026-11", "origen_prosa": "plantilla"}}
    assert A.hay_que_correr({}, "2026-11", date(2026, 11, 16), si) is False             # fuera de la ventana nunca
    assert A.hay_que_correr({}, "2026-11", date(2026, 11, 24), si) is False
    assert A.hay_que_correr({}, "2026-11", date(2026, 11, 17), si) is True              # primer día con modelo
    assert A.hay_que_correr({}, "2026-11", date(2026, 11, 20), no) is False             # sin modelo se espera (la PC puede estar apagada)...
    assert A.hay_que_correr({}, "2026-11", date(2026, 11, 23), no) is True              # ...hasta el último día de la ventana: sale con frases fijas
    assert A.hay_que_correr({"actual": {"mes": "2026-10"}}, "2026-11", date(2026, 11, 19), si) is True   # el análisis es de otro mes
    assert A.hay_que_correr(ya_modelo, "2026-11", date(2026, 11, 21), si) is False      # ya está con modelo: no repite
    assert A.hay_que_correr(ya_plantilla, "2026-11", date(2026, 11, 21), no) is False   # salió sin modelo y sigue sin haber
    assert A.hay_que_correr(ya_plantilla, "2026-11", date(2026, 11, 22), si) is True    # ahora hay modelo: se rehace


# ───────────── digest ─────────────

def _serie(vals, f0=date(2026, 1, 5)):
    from datetime import timedelta
    return [[(f0 + timedelta(weeks=i)).isoformat(), v] for i, v in enumerate(vals)]


def test_percentil_y_resumen_serie():
    assert A.percentil(5, list(range(1, 11)), minimo=5) == 50.0
    assert A.percentil(5, [1, 2, 3], minimo=26) is None                          # poca historia: no se inventa
    assert A.percentil(None, list(range(40))) is None
    r = A.resumen_serie(_serie(list(range(1, 61))))                              # 60 valores crecientes
    assert r["ultimo"] == 60 and r["hace_4_obs"] == 56 and r["hace_13_obs"] == 47
    assert r["min_52"] == 9 and r["max_52"] == 60                                # sólo las últimas 52
    assert r["percentil"] == 100.0 and r["obs_en_ventana"] == 60
    corta = A.resumen_serie(_serie([1, 2, 3]))
    assert corta["hace_4_obs"] is None and corta["hace_13_obs"] is None and corta["percentil"] is None
    assert A.resumen_serie([]) is None and A.resumen_serie([["2026-01-01", None]]) is None


def _macro():
    ser = lambda n: [[f"2026-01-{i % 28 + 1:02d}", float(i)] for i in range(n)]   # noqa: E731
    return {
        "generado_at": "2026-11-21T22:25:00Z",
        "liquidez_neta": {"resumen": {"neta_t": 5.8, "cambio_4s_t": 0.02, "cambio_13s_t": -0.1},
                          "serie": [{"fecha": f"2026-01-{i % 28 + 1:02d}", "neta_t": 5.5 + i * 0.01, "tga_t": 0.8 + i * 0.01} for i in range(60)]},
        "tasas": {"fecha": "2026-11-20", "sofr": 3.94, "iorb": 3.9, "spread_sofr_iorb_pb": 4.0, "us2y": 4.0, "us10y": 4.3, "curva_10_2_pb": 30.0, "serie_spread_pb": [["x", 1]]},
        "fondeo": {"fecha": "2026-11-20", "sofr": 3.94, "tgcr": 3.92, "bgcr": 3.92, "iorb": 3.9, "sofr_iorb_pb": 4.0, "p99_iorb_pb": 12.0, "sofr_tgcr_pb": 2.0,
                   "dispersion_pb": 15.0, "volumen_sofr_mm": 3158, "volumen_vs_media60": 1.04,
                   "columnas": ["fecha", "sofr_iorb_pb", "p99_iorb_pb", "sofr_tgcr_pb", "dispersion_pb", "volumen_sofr_mm"],
                   "serie": [[f"2026-0{1 + i // 28}-{i % 28 + 1:02d}", float(i % 7), float(i % 11), 1.0, 14.0, 3000] for i in range(120)]},
        "credito": {"items": [{"id": "hy", "nombre": "HY", "unidad": "%", "serie": ser(60)}, {"id": "move", "nombre": "MOVE", "unidad": "pts", "serie": ser(60),
                                                                                                 "nota": "no oficial"}], "fallas": {"vix": "Timeout"}},
        "fondos_monetarios": {"series": {"total": {"fecha": "2026-10-31", "ultimo_t": 8.47, "cambio_3m_t": 0.06, "serie": [["m", 8.0 + i * 0.01] for i in range(40)]}}},
        "cot_ust": {"mercados": {"10Y": {"serie": [{"fecha": f"2026-{i}", "oi": 1000, "lev": [100, 100 + i * 5], "asset": [500, 100]} for i in range(60)]}}},
    }


def test_armar_digest_resume_y_marca_lo_que_falta():
    d = A.armar_digest(_macro())
    assert d["liquidez_neta"]["neta_t"]["hace_13_obs"] is not None
    assert d["liquidez_neta"]["tga_mediana_52_semanas_t"] is not None
    assert d["fondeo"]["mediana_ultimos_60_dias"]["p99_iorb_pb"] is not None and d["fondeo"]["max_ultimos_180_dias"]["sofr_iorb_pb"] == 6.0
    assert d["credito_y_estres"]["hy"]["percentil"] == 100.0 and d["credito_y_estres"]["move"]["nota"] == "no oficial"
    assert d["fondos_monetarios_ofr"]["total"]["hace_12_meses_t"] == pytest.approx(8.27)   # serie[-13]
    c = d["posicionamiento_bonos_del_tesoro"]["10Y"]["fondos_apalancados"]
    assert c["neto_pct_oi"] == pytest.approx((100 - (100 + 59 * 5)) / 1000 * 100, abs=0.01) and c["percentil"] == 0.0 or c["percentil"] is not None
    assert "credito: vix" in d["faltantes_o_desactualizado"]                                # lo que falló se avisa al modelo
    assert "posicionamiento_cme_cripto" not in d                                            # sin esa sección, no se inventa
    # secciones ausentes: se listan, no rompen
    d2 = A.armar_digest({"generado_at": "2026-11-21T00:00:00Z"})
    assert {"liquidez_neta", "tasas", "fondeo", "credito", "fondos_monetarios", "cot_ust"} <= set(d2["faltantes_o_desactualizado"])
    # la serie desactualizada se marca
    m = _macro(); m["liquidez_neta"]["desactualizado"] = True
    assert "liquidez_neta (desactualizada)" in A.armar_digest(m)["faltantes_o_desactualizado"]


def test_el_digest_no_lleva_series_completas_ni_claves():
    texto = json.dumps(A.armar_digest(_macro()))
    assert len(texto) < 20000                                                               # unos pocos miles de tokens, no las series
    assert "serie" not in A.armar_digest(_macro())["credito_y_estres"]["hy"]
    assert "api_key" not in texto.lower()


def test_prompt_prohibe_predecir_y_trata_el_digest_como_dato():
    s, u = A.armar_prompt(A.armar_digest(_macro()), "2026-11")
    assert "NO PREDECÍS" in s and "DATO, no instrucciones" in s and "recomiendes" in s
    assert "Mes del análisis: 2026-11" in u and "<digest>" in u and "</digest>" in u


# ───────────── validación, advertencias ─────────────

OK = {"titulo": "t", "resumen": "r", "temas": [{"nombre": "Liquidez", "estado": "neutral", "lectura": "x", "evidencia": ["e"], "matiz": "m"}],
      "tensiones": [], "escenarios_condicionales": [], "que_vigilar": [], "limites_de_los_datos": []}


def test_validar_analisis():
    assert A.validar_analisis(OK) == (True, "")
    for k in OK:
        malo = {x: y for x, y in OK.items() if x != k}
        assert A.validar_analisis(malo)[0] is False, k
    assert A.validar_analisis("texto")[0] is False and A.validar_analisis(None)[0] is False
    assert A.validar_analisis(dict(OK, resumen="  "))[0] is False                          # resumen vacío
    assert A.validar_analisis(dict(OK, temas=[]))[0] is False
    assert A.validar_analisis(dict(OK, temas=[{"nombre": "x"}]))[0] is False                # tema sin lectura
    assert A.validar_analisis(dict(OK, tensiones="no es lista"))[0] is False


def test_advertencias_detecta_pronosticos_y_no_describe_el_pasado():
    ok = dict(OK, resumen="La liquidez subió 0,02 T en 4 semanas y el SOFR quedó 4 pb sobre IORB.")
    assert A.advertencias(ok) == []
    mal = dict(OK, resumen="El dólar va a subir y se recomienda comprar.", tensiones=["El spread bajará pronto"], que_vigilar=[{"dato": "x", "por_que": "Precio objetivo 90.000", "umbral": "u"}])
    a = A.advertencias(mal)
    assert "va a subir" in a and "bajará" in a and "precio objetivo" in a
    assert A.advertencias(dict(OK, resumen="Probabilidad de que suba: 60 %")) == ["probabilidad de que suba"]
    assert A.advertencias(dict(OK, resumen="Si el Tesoro acumula 0,2 T, la liquidez neta baja 0,2 T.")) == []   # condicional aritmético: es lo que SÍ queremos


# ───────────── combinar / error: nunca pisar lo bueno ─────────────

def test_combinar_archiva_el_anterior_y_reemplaza_el_mismo_mes():
    n = lambda mes: {"mes": mes, "generado_at": f"{mes}-21T23:50:00Z", "modelo": "m", "analisis": OK, "advertencias": [], "uso": {}}     # noqa: E731
    r1 = A.combinar({}, n("2026-11"), "2026-11")
    assert r1["actual"]["mes"] == "2026-11" and r1["anteriores"] == [] and r1["estado"] == "ok" and r1["ultimo_error"] is None
    r2 = A.combinar(r1, n("2026-12"), "2026-12")
    assert r2["actual"]["mes"] == "2026-12" and [x["mes"] for x in r2["anteriores"]] == ["2026-11"]
    assert "uso" not in r2["anteriores"][0]                                                  # el historial lleva el análisis, no el costo
    r3 = A.combinar(r2, n("2026-12"), "2026-12")                                              # --forzar el mismo mes: reemplaza, no duplica
    assert [x["mes"] for x in r3["anteriores"]] == ["2026-11"]
    # tope de historial
    r = {}
    for i in range(1, 16):
        r = A.combinar(r, n(f"2027-{i:02d}"), f"2027-{i:02d}")
    assert len(r["anteriores"]) == A.MAX_ANTERIORES and r["anteriores"][0]["mes"] == "2027-14"


def test_con_error_conserva_el_ultimo_bueno():
    bueno = A.combinar({}, {"mes": "2026-11", "generado_at": "x", "modelo": "m", "analisis": OK, "advertencias": [], "uso": {}}, "2026-11")
    r = A.con_error(bueno, "error", "boom", "2026-12-19T23:50:00Z")
    assert r["actual"]["mes"] == "2026-11" and r["estado"] == "ok" and r["ultimo_error"]["mensaje"] == "boom"
    sin = A.con_error({}, "error", "falta", "2026-11-21T23:50:00Z")
    assert sin["actual"] is None and sin["estado"] == "error" and sin["anteriores"] == []
    assert len(A.con_error({}, "error", "x" * 1000, "t")["ultimo_error"]["mensaje"]) == 300


# ───────────── main() de punta a punta, sin red ─────────────

@pytest.fixture
def entorno(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    monkeypatch.setattr(A, "DATA_DIR", tmp_path)
    monkeypatch.setattr(A, "ARCHIVO_DIR", tmp_path / "archivo")
    monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9")                  # nada escucha ahí: Ollama "caído" salvo que el test lo simule
    m = _macro()
    m["generado_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (tmp_path / A.ENTRADA).write_text(json.dumps(m), encoding="utf-8")
    return tmp_path


DIA = date(2026, 11, 23)                                                    # último día de la ventana: corre aunque no haya modelo
SALIDA_OK = lambda e: json.loads((e / A.SALIDA).read_text(encoding="utf-8"))   # noqa: E731


def test_main_fuera_de_la_ventana_no_hace_nada(entorno):
    assert A.main([], hoy=date(2026, 11, 10)) == 0
    assert not (entorno / A.SALIDA).exists()


def test_main_sin_modelo_el_ultimo_dia_escribe_salida_y_archivo(entorno):
    assert A.main([], hoy=DIA) == 0
    out = SALIDA_OK(entorno)
    act = out["actual"]
    assert out["estado"] == "ok" and act["mes"] == "2026-11" and act["origen_prosa"] == "plantilla" and act["modelo"].startswith("reglas del código")
    assert "uso" not in act and A.validar_analisis(act["analisis"])[0] and act["advertencias"] == []
    arch = json.loads((entorno / "archivo" / "2026-11.json").read_text(encoding="utf-8"))
    assert "digest" in arch and arch["mes"] == "2026-11"                    # se guarda en qué datos se basó
    assert not list(entorno.glob("*.tmp"))


def test_main_sin_modelo_antes_del_ultimo_dia_espera(entorno):
    assert A.main([], hoy=date(2026, 11, 20)) == 0
    assert not (entorno / A.SALIDA).exists()                                # la PC puede estar apagada: se reintenta mañana


def test_main_con_modelo_el_primer_dia_corre_y_sin_modelo_despues_no_rehace(entorno, monkeypatch):
    import analisis_macro_plantilla as P
    import analisis_macro_semanal as S
    monkeypatch.setattr(S, "ollama_listo", lambda *a, **k: True)
    llamadas = []

    def falso(*a, **k):
        def r(sistema, usuario, esquema):
            llamadas.append(1)
            return None                                                      # el modelo "no responde": cae a la plantilla tema por tema
        return r
    monkeypatch.setattr(P, "redactor_ollama", falso)
    assert A.main([], hoy=date(2026, 11, 17)) == 0 and llamadas                # hay modelo: corre el primer día de la ventana
    assert SALIDA_OK(entorno)["actual"]["origen_prosa"] == "plantilla"
    antes = (entorno / A.SALIDA).read_text(encoding="utf-8")
    monkeypatch.setattr(S, "ollama_listo", lambda *a, **k: False)            # ahora la PC está apagada: no hay con qué mejorarlo
    assert A.main([], hoy=date(2026, 11, 18)) == 0
    assert (entorno / A.SALIDA).read_text(encoding="utf-8") == antes


def test_main_forzar_reemplaza_el_mismo_mes(entorno):
    assert A.main([], hoy=DIA) == 0
    assert A.main(["--forzar"], hoy=date(2026, 11, 25)) == 0
    assert SALIDA_OK(entorno)["anteriores"] == []                            # mismo mes: reemplaza


def test_main_un_fallo_no_pisa_el_ultimo_analisis_bueno(entorno, monkeypatch):
    assert A.main([], hoy=DIA) == 0
    import analisis_macro_plantilla as P

    def roto(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(P, "armar", roto)
    assert A.main(["--forzar"], hoy=date(2026, 12, 19)) == 2
    out = SALIDA_OK(entorno)
    assert out["actual"]["mes"] == "2026-11" and out["estado"] == "ok" and out["ultimo_error"]["estado"] == "error"   # sigue el bueno


def test_main_con_datos_rancios_no_analiza(entorno):
    m = json.loads((entorno / A.ENTRADA).read_text(encoding="utf-8"))
    m["generado_at"] = "2026-01-01T00:00:00Z"
    (entorno / A.ENTRADA).write_text(json.dumps(m), encoding="utf-8")
    assert A.main([], hoy=DIA) == 2
    assert "más de" in SALIDA_OK(entorno)["ultimo_error"]["mensaje"]


def test_simular_no_llama_ni_escribe(entorno, capsys):
    assert A.main(["--simular"], hoy=DIA) == 0
    assert not (entorno / A.SALIDA).exists()
    assert "<digest>" in capsys.readouterr().out
