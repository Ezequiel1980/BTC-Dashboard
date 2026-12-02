"""analisis_macro_plantilla: el código decide estados, cifras, tensiones y escenarios; el modelo sólo redacta y su prosa se valida."""
import copy
import json
from pathlib import Path

import pytest

import analisis_macro_mensual as A
import analisis_macro_plantilla as T

_FIXTURE = Path(__file__).parent / "fixtures" / "digest_macro_2026-12-02.json"
if not _FIXTURE.exists():                      # en la VM no se suben las fixtures
    pytest.skip("falta la fixture del digest", allow_module_level=True)
DIGEST = json.loads(_FIXTURE.read_text(encoding="utf-8"))


VENTANAS = {2.0, 3.0, 4.0, 5.0, 10.0, 12.0, 13.0, 52.0, 60.0, 75.0, 180.0}      # ventanas, tramos de bonos (2Y, 5Y, 10Y) y el umbral del criterio (75)


def _numeros(o, out=None):
    out = [] if out is None else out
    if isinstance(o, bool):
        return out
    if isinstance(o, (int, float)):
        out.append(float(o))
    elif isinstance(o, dict):
        for v in o.values():
            _numeros(v, out)
    elif isinstance(o, list):
        for v in o:
            _numeros(v, out)
    return out


def _estados(d):
    a, _ = T.armar(d)
    return {t["nombre"]: t["estado"] for t in a["temas"]}


def test_estructura_valida_y_completa():
    a, inf = T.armar(DIGEST)
    ok, motivo = A.validar_analisis(a)
    assert ok, motivo
    assert set(a) == set(A.ESQUEMA["required"])
    assert 4 <= len(a["temas"]) <= 7 and [t["nombre"] for t in a["temas"]] == ["Liquidez", "Fondeo", "Crédito y volatilidad", "Dólar", "Fondos monetarios", "Apalancamiento"]
    for t in a["temas"]:
        assert set(t) == {"nombre", "estado", "lectura", "evidencia", "matiz"} and t["estado"] in A.ESQUEMA["properties"]["temas"]["items"]["properties"]["estado"]["enum"]
        assert t["evidencia"] and "Criterio del estado" in t["matiz"]
    for e in a["escenarios_condicionales"]:
        assert set(e) == {"condicion", "efecto", "tipo", "limite"} and e["tipo"] in ("aritmetico", "umbral")
        assert not e["condicion"].lower().startswith(("si ", "entonces")) and not e["efecto"].lower().startswith(("si ", "entonces"))
    for v in a["que_vigilar"]:
        assert set(v) == {"dato", "por_que", "umbral"}
    assert all(v["origen"] == "plantilla" for v in inf["temas"].values()) and inf["resumen"]["origen"] == "plantilla"


def test_estados_del_digest_real():
    assert _estados(DIGEST) == {"Liquidez": "favorable", "Fondeo": "mixto", "Crédito y volatilidad": "adverso", "Dólar": "adverso", "Fondos monetarios": "neutral", "Apalancamiento": "mixto"}


def test_fondeo_fin_de_mes_no_pasa_de_mixto_pero_en_otra_fecha_si():
    d = copy.deepcopy(DIGEST)
    d["fondeo"]["fecha"] = "2026-11-10"
    assert _estados(d)["Fondeo"] == "adverso"
    d["fondeo"]["sofr_iorb_pb"] = 6.0
    assert _estados(d)["Fondeo"] == "mixto"
    d["fondeo"]["sofr_iorb_pb"] = 0.0
    assert _estados(d)["Fondeo"] == "neutral"


def test_liquidez_y_credito_responden_a_los_datos():
    d = copy.deepcopy(DIGEST)
    d["liquidez_neta"]["resumen"]["en_rango_sano"] = False
    assert _estados(d)["Liquidez"] == "adverso"
    d["liquidez_neta"]["resumen"].update(en_rango_sano=True, direccion_4s="contrayendo")
    assert _estados(d)["Liquidez"] == "neutral"
    for k in ("hy", "ig", "vix", "stlfsi"):
        d["credito_y_estres"][k]["percentil"] = 30.0
    assert _estados(d)["Crédito y volatilidad"] == "favorable"
    d["credito_y_estres"]["vix"]["percentil"] = 60.0
    assert _estados(d)["Crédito y volatilidad"] == "neutral"
    d["credito_y_estres"]["hy"]["percentil"] = 90.0
    assert _estados(d)["Crédito y volatilidad"] == "mixto"
    d["credito_y_estres"]["dolar"]["percentil"] = 10.0
    assert _estados(d)["Dólar"] == "favorable"


def test_secciones_que_faltan_quedan_sin_dato_sin_romper():
    d = {"datos_generados_at": "2026-12-02T06:23:01Z", "faltantes_o_desactualizado": ["liquidez_neta", "fondeo"]}
    a, _ = T.armar(d)
    assert {t["estado"] for t in a["temas"]} == {"sin-dato"}
    assert A.validar_analisis(a)[0] and a["escenarios_condicionales"] == [] and a["que_vigilar"] == []
    assert any("Faltan o están desactualizados" in x for x in a["limites_de_los_datos"])


def test_toda_cifra_de_la_evidencia_sale_del_digest():
    a, _ = T.armar(DIGEST)
    base = _numeros(DIGEST)
    sin = []
    for t in a["temas"]:
        for e in t["evidencia"]:
            for v, dec in T.cifras(e):
                if dec == 0 and v in VENTANAS:                   # rótulos de ventana ("52 semanas", "60 días"), no datos
                    continue
                if not any(abs(round(b, dec) - v) < 1e-9 for b in base):
                    sin.append((t["nombre"], v, e[:60]))
    assert sin == []


def test_escenario_aritmetico_es_aritmetica():
    a, _ = T.armar(DIGEST)
    esc = next(e for e in a["escenarios_condicionales"] if e["tipo"] == "aritmetico")
    liq = DIGEST["liquidez_neta"]
    nueva = liq["resumen"]["neta_t"] + (liq["resumen"]["componentes"]["tga_t"] - liq["tga_mediana_52_semanas_t"])
    assert T.fmt(nueva, 4) in esc["efecto"] and "neta = balance de la Fed − TGA − reverse repo" in esc["efecto"]


def test_las_tensiones_se_detectan_por_reglas():
    a, _ = T.armar(DIGEST)
    txt = " ".join(a["tensiones"])
    assert "no acompaña a la liquidez" in txt and "extremo de su historia" in txt and "volatilidad de acciones está alta" in txt   # VIX percentil 77 con MOVE percentil 31
    d = copy.deepcopy(DIGEST)
    d["credito_y_estres"]["vix"]["percentil"] = 10.0
    d["credito_y_estres"]["hy"]["percentil"] = 10.0
    d["credito_y_estres"]["ig"]["percentil"] = 10.0
    d["credito_y_estres"]["stlfsi"]["percentil"] = 10.0
    assert not any("no acompaña" in x for x in T.armar(d)[0]["tensiones"])


def test_nada_de_lo_que_arma_el_codigo_suena_a_pronostico():
    a, _ = T.armar(DIGEST)
    textos = A._textos(a)
    malos = [t for t in textos if T.PATRON_PRONOSTICO.search(t)]
    assert malos == []


def test_no_modifica_el_digest():
    d = copy.deepcopy(DIGEST)
    T.armar(d)
    assert d == DIGEST


HECHOS = ["Liquidez neta: 5,8297 T USD (2026-11-25); hace 4 semanas 5,7457; cambio en 4 semanas +0,084 T.", "Percentil 17,5 de su historia."]


@pytest.mark.parametrize("texto,ok", [
    ("La liquidez neta está en 5,8297 T USD y subió 0,084 T en 4 semanas.", True),
    ("La liquidez neta está en 5,8297 T USD y se espera que siga subiendo.", False),          # pronóstico
    ("La liquidez neta está en 6,1 T USD.", False),                                           # cifra inventada
    ("No hay datos de liquidez.", False),                                                      # falso faltante
    ("x" * 500, False),                                                                        # largo
    ("Una. Dos. Tres. Cuatro.", False),                                                        # demasiadas oraciones
    ("", False), (None, False),
    ("Está en el percentil 17,5 de su historia, probablemente bajo.", False),
])
def test_validar_prosa(texto, ok):
    assert T.validar_prosa(texto, HECHOS, "favorable")[0] is ok


def test_el_modelo_se_usa_si_pasa_y_se_descarta_si_no():
    def bueno(sistema, usuario, esquema):
        return {"texto": "La liquidez neta está en 5,8297 T USD (2026-11-25)."} if "Tema: Liquidez" in usuario else None

    a, inf = T.armar(DIGEST, bueno)
    assert inf["temas"]["Liquidez"]["origen"] == "modelo" and a["temas"][0]["lectura"].startswith("La liquidez neta está en 5,8297")
    assert inf["temas"]["Fondeo"] == {"origen": "plantilla", "rechazo": "sin respuesta"}

    def malo(sistema, usuario, esquema):
        return {"texto": "Se espera que el spread suba a 99,9 pb."}

    a2, inf2 = T.armar(DIGEST, malo)
    assert all(v["origen"] == "plantilla" for v in inf2["temas"].values()) and inf2["resumen"]["origen"] == "plantilla"
    assert not any(T.PATRON_PRONOSTICO.search(t["lectura"]) for t in a2["temas"])
    assert A.validar_analisis(a2)[0]


def test_la_prosa_no_puede_contradecir_el_estado_decidido():
    ok, motivo = T.validar_prosa("La liquidez neta está en 5,8297 T USD, por eso el estado es adverso.", HECHOS, "favorable")
    assert not ok and "adverso" in motivo
    assert T.validar_prosa("La liquidez neta está en 5,8297 T USD, por eso el estado es favorable.", HECHOS, "favorable")[0]
    assert not T.validar_prosa("Hay 2 temas adversos y la liquidez está en 5,8297 T USD.", HECHOS, "favorable", sin_estados=True)[0]


def test_el_conteo_de_estados_del_resumen_lo_escribe_siempre_el_codigo():
    def redactor(sistema, usuario, esquema):
        # el resumen del modelo sólo ve las tensiones; si intentara contar estados se rechaza
        if "Tensiones detectadas" in usuario:
            return {"texto": "El high yield está en el percentil 94,3 y el VIX en el 77,3, así que el estrés no acompaña a la liquidez."}
        return None

    a, inf = T.armar(DIGEST, redactor)
    assert inf["resumen"]["origen"] == "modelo"
    assert a["resumen"].startswith("Según las reglas de esta pantalla, los temas quedan así: 2 adversos (Crédito y volatilidad, Dólar); 2 mixtos (Fondeo, Apalancamiento); "
                                   "1 neutral (Fondos monetarios); 1 favorable (Liquidez).")
    a2, inf2 = T.armar(DIGEST, lambda s, u, e: {"texto": "Hay 2 temas adversos y 2 neutrales."} if "Tensiones detectadas" in u else None)
    assert inf2["resumen"]["origen"] == "plantilla" and "estado" in inf2["resumen"]["rechazo"]


def test_valoraciones_se_rechazan_y_los_anios_no_cuentan_como_cifra():
    assert not T.validar_prosa("Los posicionamientos extremos son preocupantes, con 5,8297 T USD.", HECHOS, "favorable")[0]
    assert T.validar_prosa("En octubre de 2026 la liquidez neta estaba en 5,8297 T USD.", HECHOS, "favorable")[0]


def test_el_conteo_de_indicadores_del_modelo_se_verifica_contra_el_codigo():
    t = T.tema_credito(DIGEST)
    assert any("4 de 4" in e for e in t["evidencia"])
    assert t["verificar"]("Hay 4 indicadores en el percentil 75 o más.") is None
    assert t["verificar"]("3 indicadores están en el percentil 75 o más.") is not None

    def redactor(sistema, usuario, esquema):
        if "Tema: Crédito" in usuario:
            return {"texto": "3 indicadores están en el percentil 75 o más, entre ellos el high yield (94,3)."}
        return None

    _, inf = T.armar(DIGEST, redactor)
    assert inf["temas"]["Crédito y volatilidad"]["origen"] == "plantilla" and "indicadores" in inf["temas"]["Crédito y volatilidad"]["rechazo"]


def test_apalancamiento_le_pasa_al_modelo_solo_las_series_en_un_extremo():
    t = T.tema_apalancamiento(DIGEST)
    clave = t["hechos_clave"]
    assert len(clave) < len(t["evidencia"])
    assert any("percentil 100,0" in x for x in clave) and any("percentil 98,4" in x for x in clave) and not any("bonos del Tesoro a 2Y, fondos apalancados" in x for x in clave)
    assert "no están en un extremo" in clave[-1]
