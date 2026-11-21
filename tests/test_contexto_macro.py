"""contexto_macro.py: unidades, alineación por fecha, fechas futuras de IORB y conservar lo bueno si una fuente falla."""
import json

import pytest

import contexto_macro as M


def test_liquidez_neta_unidades_y_alineacion():
    # WALCL y WTREGEN en MILLONES; RRPONTSYD en MILES DE MILLONES. 6.741.452 − 916.613 millones = 5,824839 billones; RRP 0,401 mil millones = 0,000401 billones
    walcl = [("2026-11-04", 6_700_000.0), ("2026-11-11", 6_720_000.0), ("2026-11-18", 6_741_452.0)]
    tga = [("2026-11-04", 900_000.0), ("2026-11-11", 910_000.0), ("2026-11-18", 916_613.0)]
    rrp = [("2026-11-03", 5.0), ("2026-11-10", 2.0), ("2026-11-17", 0.5), ("2026-11-20", 0.401)]
    f = M.liquidez_neta(walcl, tga, rrp)
    assert [x["fecha"] for x in f] == ["2026-11-04", "2026-11-11", "2026-11-18"]
    u = f[-1]
    assert u["neta_t"] == pytest.approx(6.741452 - 0.916613 - 0.0005, abs=1e-4)
    # el RRP es el vigente EN la fecha de WALCL (17/11), no el de hoy (20/11)
    assert u["rrp_fecha"] == "2026-11-17" and u["rrp_t"] == pytest.approx(0.0005)
    assert f[0]["rrp_t"] == pytest.approx(0.005) and f[0]["rrp_fecha"] == "2026-11-03"


def test_liquidez_neta_descarta_filas_sin_par():
    walcl = [("2026-11-04", 6_700_000.0), ("2026-11-11", 6_720_000.0)]
    assert M.liquidez_neta(walcl, [("2026-11-04", 900_000.0)], [("2026-11-03", 1.0)])[0]["fecha"] == "2026-11-04"   # sin WTREGEN del 11/11
    assert len(M.liquidez_neta(walcl, [("2026-11-04", 900_000.0)], [("2026-11-03", 1.0)])) == 1
    assert M.liquidez_neta(walcl, [("2026-11-04", 900_000.0)], [("2026-12-01", 1.0)]) == []                          # RRP sólo posterior: no se mezcla
    assert M.liquidez_neta([], [], []) == []


def test_resumen_liquidez():
    filas = [{"fecha": f"2026-0{i}-01", "neta_t": 5.0 + i * 0.1, "walcl_t": 1, "tga_t": 1, "rrp_t": 0, "rrp_fecha": f"2026-0{i}-01"} for i in range(1, 7)]
    r = M.resumen_liquidez(filas)
    assert r["neta_t"] == pytest.approx(5.6) and r["cambio_4s_t"] == pytest.approx(0.4) and r["direccion_4s"] == "expandiendo"
    assert r["cambio_13s_t"] is None                                        # no hay 13 semanas: no se inventa
    assert r["en_rango_sano"] is True
    filas[-1]["neta_t"] = 50.0
    assert M.resumen_liquidez(filas)["en_rango_sano"] is False              # un cambio de unidades se nota
    assert M.resumen_liquidez([]) is None


def test_tasas_descarta_fechas_futuras_de_iorb():
    sofr = [("2026-11-18", 3.90), ("2026-11-19", 3.91)]
    iorb = [("2026-11-18", 3.90), ("2026-11-19", 3.90), ("2026-11-23", 3.65)]       # la del 23 es futura
    t = M.tasas(sofr, iorb, [("2026-11-19", 4.76)], [("2026-11-19", 5.04)], hoy="2026-11-21")
    assert t["iorb"] == 3.90 and t["spread_sofr_iorb_pb"] == 1.0                    # (3,91 − 3,90) × 100
    assert t["curva_10_2_pb"] == pytest.approx(28.0)
    assert t["serie_spread_pb"] == [["2026-11-18", 0.0], ["2026-11-19", 1.0]]
    # cada protección se prueba sola: el filtro por `hoy` descarta un SOFR futuro y _vigente nunca mira hacia adelante
    t2 = M.tasas(sofr + [("2026-11-25", 9.9)], iorb, [], [], hoy="2026-11-21")
    assert t2["fecha"] == "2026-11-19" and t2["sofr"] == 3.91
    assert M._vigente([("2026-11-01", 1.0), ("2026-11-23", 3.0)], "2026-11-10") == 1.0
    assert M._vigente([("2026-11-23", 3.0)], "2026-11-10") is None
    assert M.tasas([], iorb, [], [], hoy="2026-11-21") is None
    # sin bonos: el resto sigue valiendo y la curva queda en None
    assert M.tasas(sofr, iorb, [], [], hoy="2026-11-21")["curva_10_2_pb"] is None


FILA = {"report_date_as_yyyy_mm_dd": "2026-11-17T00:00:00.000", "open_interest_all": "19257", "dealer_positions_long_all": "5008",
        "dealer_positions_short_all": "5511", "asset_mgr_positions_long": "3901", "asset_mgr_positions_short": "1616",
        "lev_money_positions_long": "6264", "lev_money_positions_short": "7475", "other_rept_positions_long": "98",
        "other_rept_positions_short": "575", "nonrept_positions_long_all": "935", "nonrept_positions_short_all": "1029",
        "contract_units": "(5 Bitcoins)"}


def test_cot_por_categoria_y_orden():
    antigua = dict(FILA, report_date_as_yyyy_mm_dd="2026-11-10T00:00:00.000", open_interest_all="19000")
    m = M.armar_cot([FILA, antigua])                                        # la CFTC devuelve de más nueva a más vieja
    assert [x["fecha"] for x in m["serie"]] == ["2026-11-10", "2026-11-17"]
    u = m["serie"][-1]
    assert u["lev"] == [6264, 7475] and u["dealer"] == [5008, 5511] and u["asset"] == [3901, 1616]
    assert u["oi"] == 19257 and m["contrato"] == "(5 Bitcoins)" and m["ultima_fecha"] == "2026-11-17"
    assert M.armar_cot([]) is None


def test_main_conserva_la_seccion_anterior_si_una_fuente_falla(tmp_path, monkeypatch):
    monkeypatch.setattr(M, "DATA_DIR", tmp_path)
    monkeypatch.setenv("FRED_API_KEY", "clave-de-prueba")
    previo = {"cot": {"mercados": {"BTC": {"ultima_fecha": "2026-11-10", "serie": []}}}, "liquidez_neta": {"resumen": {"neta_t": 5.5}, "serie": []}}
    (tmp_path / M.SALIDA).write_text(json.dumps(previo), encoding="utf-8")

    def fred(serie, clave, desde):
        if serie == "WALCL":
            raise RuntimeError("HTTP 500 con la clave-de-prueba")
        return [("2026-11-19", 3.9)]
    monkeypatch.setattr(M, "fred_obs", fred)
    monkeypatch.setattr(M, "cftc_filas", lambda mercado, n: [FILA])
    assert M.main() == 2                                                    # hubo un error, pero se escribió
    out = json.loads((tmp_path / M.SALIDA).read_text(encoding="utf-8"))
    assert out["liquidez_neta"]["desactualizado"] is True and out["liquidez_neta"]["resumen"]["neta_t"] == 5.5
    assert out["cot"]["mercados"]["BTC"]["ultima_fecha"] == "2026-11-17"    # el COT sí se actualizó
    assert "clave-de-prueba" not in json.dumps(out)                         # la clave no se filtra al archivo
    assert out["aviso"].startswith("Contexto, no señal")
    assert not list(tmp_path.glob("*.tmp"))


def test_main_sin_nada_no_pisa_el_archivo(tmp_path, monkeypatch):
    monkeypatch.setattr(M, "DATA_DIR", tmp_path)
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    monkeypatch.setattr(M, "ENV_FILE", tmp_path / "no-existe.env")
    (tmp_path / M.SALIDA).write_text('{"bueno": true}', encoding="utf-8")
    monkeypatch.setattr(M, "cftc_filas", lambda m, n: (_ for _ in ()).throw(RuntimeError("sin red")))
    assert M.main() == 1
    assert json.loads((tmp_path / M.SALIDA).read_text(encoding="utf-8")) == {"bueno": True}
