"""brief_importar.py: extrae el JSON del artefacto, lo valida, conserva el historial y nunca pisa lo bueno con algo roto. No usa ninguna API."""
import json
import os

import pytest

import brief_importar as B


def _brief(fecha="2026-12-02", **kw):
    b = {"fecha_iso": fecha, "dia": "Miércoles", "fecha": "02-dic-2026", "veredicto": {"regimen": "Risk-OFF", "conviccion": "media", "texto": "t", "clases": []},
         "noticias": {"global": [{"titulo": "a"}], "argentina": []}, "calendario": [], "earnings": [], "tablero": [], "oportunidades": [], "implicancias": [],
         "riesgos": [], "fuentes": []}
    b.update(kw)
    return b


def _html(b):
    return f'<html><head></head><body><script>var x=1</script><script type="application/json" id="brief-data">\n{json.dumps(b, ensure_ascii=False)}\n</script></body></html>'


def _entorno(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "DATA_DIR", tmp_path / "d")
    monkeypatch.setattr(B, "ARCHIVO_DIR", tmp_path / "a")
    (tmp_path / "d").mkdir()


def _salida(tmp_path):
    return json.loads((tmp_path / "d" / "brief_diario.json").read_text(encoding="utf-8"))


def test_extrae_el_json_del_html_del_artefacto_y_tambien_json_suelto():
    assert B.extraer_brief(_html(_brief()))["fecha_iso"] == "2026-12-02"
    assert B.extraer_brief(json.dumps(_brief()))["fecha_iso"] == "2026-12-02"
    for malo in ("", "<html>sin bloque</html>", '<script id="brief-data">{roto</script>'):
        with pytest.raises(ValueError):
            B.extraer_brief(malo)


def test_el_bloque_correcto_se_elige_por_id_y_no_por_ser_el_primer_script():
    html = '<script type="application/json" id="otro">{"x": 1}</script>' + _html(_brief("2026-12-03"))
    assert B.extraer_brief(html)["fecha_iso"] == "2026-12-03"


def test_validar():
    assert B.validar_brief(_brief())[0] is True
    assert B.validar_brief([])[0] is False
    assert B.validar_brief(_brief(fecha_iso="02/12/2026"))[0] is False
    assert B.validar_brief(_brief(veredicto={"regimen": " "}))[0] is False
    assert B.validar_brief(_brief(noticias={}, calendario=[], tablero=[]))[0] is False
    assert B.validar_brief(_brief(riesgos="no es lista"))[0] is False


def test_importar_escribe_el_actual_y_la_copia_del_dia(tmp_path, monkeypatch):
    _entorno(tmp_path, monkeypatch)
    p = tmp_path / "b.html"
    p.write_text(_html(_brief()), encoding="utf-8")
    assert B.main(["--archivo", str(p)]) == 0
    s = _salida(tmp_path)
    assert s["estado"] == "ok" and s["actual"]["fecha"] == "2026-12-02" and s["anteriores"] == []
    assert json.loads((tmp_path / "a" / "2026-12-02.json").read_text(encoding="utf-8"))["brief"]["fecha_iso"] == "2026-12-02"


def test_historial_ordenado_reemplazo_del_mismo_dia_y_dia_viejo_no_pisa_al_nuevo(tmp_path, monkeypatch):
    _entorno(tmp_path, monkeypatch)
    for f in ("2026-12-01", "2026-12-03", "2026-12-02"):                 # llegan desordenados
        p = tmp_path / f"{f}.json"
        p.write_text(json.dumps(_brief(f)), encoding="utf-8")
        assert B.main(["--archivo", str(p)]) == 0
    s = _salida(tmp_path)
    assert s["actual"]["fecha"] == "2026-12-03" and [x["fecha"] for x in s["anteriores"]] == ["2026-12-02", "2026-12-01"]
    p = tmp_path / "repetido.json"
    p.write_text(json.dumps(_brief("2026-12-03", aviso="corregido")), encoding="utf-8")
    B.main(["--archivo", str(p)])
    s = _salida(tmp_path)
    assert s["actual"]["brief"]["aviso"] == "corregido" and len(s["anteriores"]) == 2


def test_el_historial_se_acota(tmp_path, monkeypatch):
    _entorno(tmp_path, monkeypatch)
    previo = {}
    for d in range(1, 41):
        previo = B.combinar(previo, _brief(f"2027-01-{d:02d}") if d <= 31 else _brief(f"2027-02-{d - 31:02d}"), "t")
    assert len(previo["anteriores"]) == B.MAX_ANTERIORES and previo["actual"]["fecha"] == "2027-02-09"


def test_una_entrada_rota_no_toca_lo_bueno(tmp_path, monkeypatch, capsys):
    _entorno(tmp_path, monkeypatch)
    ok = tmp_path / "ok.json"
    ok.write_text(json.dumps(_brief()), encoding="utf-8")
    B.main(["--archivo", str(ok)])
    antes = (tmp_path / "d" / "brief_diario.json").read_bytes()
    for contenido in ("basura", json.dumps(_brief(veredicto={})), json.dumps(_brief("2026-12-09", tablero=5)), "x" * (B.MAX_BYTES + 1)):
        p = tmp_path / "mal.json"
        p.write_text(contenido, encoding="utf-8")
        assert B.main(["--archivo", str(p)]) == 2
    assert (tmp_path / "d" / "brief_diario.json").read_bytes() == antes
    assert B.main(["--archivo", str(tmp_path / "no_existe.json")]) == 2


def test_no_importa_ninguna_libreria_de_api():
    fuente = open(B.__file__, encoding="utf-8").read()
    assert "import anthropic" not in fuente and "ANTHROPIC_API_KEY" not in fuente
