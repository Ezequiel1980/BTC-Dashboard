"""contexto_macro.py: unidades, alineación por fecha, fechas futuras de IORB y conservar lo bueno si una fuente falla."""
import json

import pytest

import contexto_macro as M


@pytest.fixture(autouse=True)
def _sin_red_nueva(monkeypatch):
    """Los tests de main() no deben tocar la red: NY Fed, OFR y Yahoo fallan como si no hubiera conexión."""
    def sin_red(*a, **k):
        raise RuntimeError("sin red")
    for nombre in ("nyfed_filas", "ofr_serie", "move_semanal"):
        monkeypatch.setattr(M, nombre, sin_red)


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


# ───────────── fondeo, crédito, fondos monetarios ─────────────

def _fila_ny(f, tasa, p1, p99, vol=3000):
    return {"effectiveDate": f, "percentRate": tasa, "percentPercentile1": p1, "percentPercentile99": p99, "volumeInBillions": vol}


def test_muestreo_semanal_una_por_semana_y_tope():
    # 17/11 (lun) a 23/11 (dom) es una semana ISO: queda la última (21/11); la siguiente tiene una sola
    s = [("2026-11-17", 1.0), ("2026-11-19", 2.0), ("2026-11-21", 3.0), ("2026-11-24", 4.0)]
    assert M.muestreo_semanal(s, 10) == [["2026-11-21", 3.0], ["2026-11-24", 4.0]]
    assert M.muestreo_semanal(s, 1) == [["2026-11-24", 4.0]]                       # el tope se queda con las más nuevas
    assert M.muestreo_semanal([], 5) == []
    # desordenadas: se ordenan antes
    assert M.muestreo_semanal([("2026-11-24", 4.0), ("2026-11-17", 1.0)], 5) == [["2026-11-17", 1.0], ["2026-11-24", 4.0]]


def test_item_serie_cambio_a_cuatro_observaciones():
    sem = [[f"2026-10-{d:02d}", float(d)] for d in (1, 8, 15, 22, 29)]
    it = M.item_serie("x", "X", "%", sem)
    assert it["ultimo"] == 29.0 and it["cambio_4"] == 28.0 and it["fecha"] == "2026-10-29"      # 29 - 1
    assert M.item_serie("x", "X", "%", sem[:4])["cambio_4"] is None                              # con 4 puntos no hay 4 atrás: no se inventa
    assert M.item_serie("x", "X", "%", []) is None
    assert M.item_serie("x", "X", "%", sem, nota="n")["nota"] == "n"


def test_armar_fondeo_friccion_y_descarte_de_futuro():
    iorb = [("2026-11-01", 3.90), ("2026-11-25", 3.65)]                              # el 25 es futuro respecto de hoy=2026-11-24
    sofr = [_fila_ny("2026-11-23", 3.90, 3.82, 3.99, 3100), _fila_ny("2026-11-24", 3.94, 3.87, 4.02, 3158), _fila_ny("2026-11-30", 9.0, 1, 9, 1)]
    tgcr = [_fila_ny("2026-11-23", 3.90, 3.82, 3.95), _fila_ny("2026-11-24", 3.92, 3.84, 3.95)]
    bgcr = [_fila_ny("2026-11-24", 3.92, 3.84, 3.98, 1271)]
    f = M.armar_fondeo(sofr, bgcr, tgcr, iorb, hoy="2026-11-24")
    assert f["fecha"] == "2026-11-24" and f["iorb"] == 3.90
    assert f["sofr_iorb_pb"] == 4.0 and f["p99_iorb_pb"] == 12.0                     # (3,94-3,90)*100 ; (4,02-3,90)*100
    assert f["sofr_tgcr_pb"] == 2.0 and f["dispersion_pb"] == 15.0                  # (3,94-3,92)*100 ; (4,02-3,87)*100
    assert f["bgcr"] == 3.92 and f["volumen_bgcr_mm"] == 1271
    assert f["volumen_vs_media60"] == pytest.approx(3158 / 3100, abs=1e-3)           # contra los días ANTERIORES, no contra sí mismo
    assert len(f["serie"]) == 2 and f["serie"][-1][1] == 4.0
    assert len(f["serie"][0]) == len(f["columnas"])
    # un SOFR futuro no se cuela como "último"
    assert M.armar_fondeo(sofr, bgcr, tgcr, iorb, hoy="2026-11-24")["sofr"] == 3.94
    # sin IORB o sin días en común: None
    assert M.armar_fondeo(sofr, bgcr, tgcr, [], hoy="2026-11-24") is None
    assert M.armar_fondeo(sofr, bgcr, [_fila_ny("2026-10-01", 3.9, 3.8, 4.0)], iorb, hoy="2026-11-24") is None
    # BGCR faltante: el resto sigue
    assert M.armar_fondeo(sofr, [], tgcr, iorb, hoy="2026-11-24")["bgcr"] is None


def test_armar_ofr_a_billones_y_cambio_trimestral():
    mmf = [["2026-07-31", 8.0e12], ["2026-08-31", 8.5e12], ["2026-09-30", 8.4e12], ["2026-10-31", 8.6e12]]
    r = M.armar_ofr({"total": mmf, "tesoros": [], "repos": [["2026-10-31", None]]})
    assert set(r["series"]) == {"total"}                                              # las vacías o de puros None se ignoran
    t = r["series"]["total"]
    assert t["ultimo_t"] == 8.6 and t["cambio_3m_t"] == pytest.approx(0.6) and t["fecha"] == "2026-10-31"
    assert M.armar_ofr({"total": mmf[:3]})["series"]["total"]["cambio_3m_t"] is None  # con 3 meses no hay 3 atrás
    assert M.armar_ofr({}) is None
