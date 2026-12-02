"""brief_desde_html.py: el HTML estático de la «Mesa» (artefacto de Claude web) se convierte al JSON del brief sin API ni red."""
import json
from pathlib import Path

import pytest

import brief_desde_html as H
import brief_importar as B

_FIX = Path(__file__).parent / "fixtures" / "mesa_2026-12-01.html"
if not _FIX.exists():                                  # en la VM sólo se despliegan los test_*.py, no los HTML de ejemplo
    pytest.skip("falta el HTML de ejemplo de la Mesa (sólo está en el repo)", allow_module_level=True)
MESA = _FIX.read_text(encoding="utf-8")


def test_convierte_la_mesa_real():
    b = H.convertir(MESA)
    assert (b["fecha_iso"], b["dia"], b["generado"]) == ("2026-12-01", "Martes", "11:00 ART")
    v = b["veredicto"]
    assert (v["regimen"], v["conviccion"]) == ("Risk-OFF táctico", "media")
    assert v["texto"].startswith("Rebote débil")
    assert [(c["clase"], c["sesgo"]) for c in v["clases"]] == [("Acciones EE.UU.", "neutral"), ("Cripto", "bajista"), ("Materias primas", "neutral"), ("Argentina", "bajista")]
    assert b["proximo_paso"].startswith("Validar el short BTC")


def test_oportunidades_con_sus_niveles():
    o = H.convertir(MESA)["oportunidades"]
    assert [x["activo"] for x in o] == ["BTC perpetuo", "WTI perpetuo", "Nasdaq / QQQ", "GD35"]
    btc = o[0]
    assert (btc["direccion"], btc["condicional"]) == ("short", True)
    assert (btc["entrada"], btc["invalidacion"], btc["rr"]) == ("62.300", "63.200", "3R")
    assert btc["objetivo"] == "TP1 59.600 (3R)" and "12.940" in btc["como"] and "≈" in btc["como"]
    assert o[1]["horizonte"] == "Short del rebote" and o[1]["rr"] == "2,3"
    assert (o[3]["direccion"], o[3]["entrada"], o[3]["invalidacion"]) == ("long", "1.050 pb", "1.150 pb")


def test_tablero_agenda_y_noticias():
    b = H.convertir(MESA)
    assert [x["bloque"] for x in b["tablero"]] == ["Cripto", "Global", "Materias primas", "Argentina"]
    items = {i["n"]: i for x in b["tablero"] for i in x["items"]}
    assert items["BTC"]["d"] == "up" and items["VIX (pre)"]["d"] == "down" and items["UST 10Y"]["c"] == ""
    assert items["ETF BTC spot 30-nov"]["d"] == "down" and items["Merval"]["v"] == "s/d"
    cal = b["calendario"]
    assert [c["evento"] for c in cal if c["hoy"]] == ["ISM Manufacturero", "JOLTS oct."]
    ism = cal[0]
    assert (ism["hora"], ism["previo"], ism["consenso"], ism["impacto"]) == ("12:00", "55,5", "55,2", "alto")
    assert [e["empresas"] for e in b["earnings"]][0].startswith("Marvell")
    assert b["calendario_nota"].startswith("Datos fuertes") and not b["calendario_nota"].endswith("No abrir trades nuevos:")
    assert any(i["titulo"] == "No abrir trades nuevos" for i in b["implicancias"])
    n = b["noticias"]
    assert len(n["global"]) == 4 and len(n["argentina"]) == 1 and n["argentina"][0]["url"].startswith("https://infobae.com")
    assert [r["titulo"] for r in b["riesgos"]][0] == "Fed +50 pb"
    assert any(f["nombre"] == "Reuters" and f["url"].startswith("https://") for f in b["fuentes"]) and any(f["url"] == "" for f in b["fuentes"])


def test_el_importador_acepta_el_html_de_la_mesa_y_valida(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "DATA_DIR", tmp_path / "d")
    monkeypatch.setattr(B, "ARCHIVO_DIR", tmp_path / "a")
    (tmp_path / "d").mkdir()
    f = tmp_path / "mesa.html"
    f.write_text(MESA, encoding="utf-8")
    assert B.main(["--archivo", str(f)]) == 0
    out = json.loads((tmp_path / "d" / "brief_diario.json").read_text(encoding="utf-8"))
    assert out["actual"]["fecha"] == "2026-12-01" and out["actual"]["brief"]["oportunidades"]


def test_un_html_sin_la_mesa_no_se_importa(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "DATA_DIR", tmp_path / "d")
    monkeypatch.setattr(B, "ARCHIVO_DIR", tmp_path / "a")
    (tmp_path / "d").mkdir()
    f = tmp_path / "otro.html"
    f.write_text("<html><body><h1>Martes 01-DIC-2026</h1><p>nada</p></body></html>", encoding="utf-8")
    assert B.main(["--archivo", str(f)]) == 2
    assert not (tmp_path / "d" / "brief_diario.json").exists()
    with pytest.raises(ValueError):
        H.convertir("<html><body>sin fecha</body></html>")
