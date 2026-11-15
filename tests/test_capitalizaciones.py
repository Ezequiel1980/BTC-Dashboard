"""Capitalizaciones: stablecoins (dinero que entra o sale) vs BTC/ETH (casi todo precio), participación y SSR."""
import json
from datetime import datetime, timedelta, timezone

import pytest

import capitalizaciones_colector as C

HOY = datetime(2026, 11, 15, 12, 0, tzinfo=timezone.utc)
D0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _fechas(n):
    return [(D0 + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n)]


def _series(n=60, stable0=290e9, btc0=1.4e12, eth0=3e11):
    f = _fechas(n)
    stable = {d: stable0 + i * 1e8 for i, d in enumerate(f)}
    btc_px = {d: 70000.0 - 100 * i for i, d in enumerate(f)}
    btc_cap = {d: btc_px[d] * (19.9e6 + 1000 * i) for i, d in enumerate(f)}       # oferta casi fija
    eth_px = {d: 2500.0 - 5 * i for i, d in enumerate(f)}
    eth_cap = {d: eth_px[d] * 120.7e6 for d in f}
    return stable, btc_cap, btc_px, eth_cap, eth_px


def test_serie_llama_usa_el_total_en_usd_y_salta_los_dias_sin_dato():
    filas = [{"date": "1794700800", "totalCirculatingUSD": {"peggedUSD": 287e9}},
             {"date": "1794787200", "totalCirculatingUSD": {}}, {"date": "1794873600"}]
    assert C.serie_llama(filas) == {"2026-11-15": 287e9}


def test_serie_coingecko_si_hay_dos_puntos_del_mismo_dia_gana_el_ultimo():
    p = [[1794700800000, 100.0], [1794700800000 + 3600_000 * 14, 105.0], [1794787200000, 0]]
    assert C.serie_coingecko(p) == {"2026-11-15": 105.0}


def test_participacion_suma_cien_y_el_ssr_es_cap_btc_sobre_stables():
    d = C.construir(*_series(), lista=[], glob={}, ahora=HOY)
    for i in range(len(d["fechas"])):
        assert abs(d["participacion"]["stable"][i] + d["participacion"]["btc"][i] + d["participacion"]["eth"][i] - 100) < 0.05
    assert abs(d["ssr"][-1] - d["btc_cap"][-1] / d["stable"][-1]) < 0.001


def test_la_emision_neta_es_el_cambio_diario_del_circulante():
    d = C.construir(*_series(), lista=[], glob={}, ahora=HOY)
    assert d["emision_neta"][0] is None and set(d["emision_neta"][1:]) == {100_000_000}


def test_el_cambio_de_btc_se_descompone_en_precio_por_oferta():
    d = C.construir(*_series(), lista=[], glob={}, ahora=HOY)
    r = d["resumen"]["btc"]["d30"]
    assert abs((1 + r["cap_pct"] / 100) - (1 + r["precio_pct"] / 100) * (1 + r["oferta_pct"] / 100)) < 1e-3
    assert abs(r["oferta_pct"]) < 1 < abs(r["precio_pct"]), "la oferta casi no se mueve: el cambio es precio"


def test_ventanas_y_dominancia_global():
    glob = {"market_cap_percentage": {"btc": 58.7, "eth": 10.0}, "total_market_cap": {"usd": 2.2e12}}
    d = C.construir(*_series(), lista=[], glob=glob, ahora=HOY)
    r = d["resumen"]
    assert r["stable"]["d7_usd"] == 7 * 100_000_000 and r["stable"]["d30_usd"] == 30 * 100_000_000
    assert r["dominancia_global"]["btc"] == 58.7 and abs(r["dominancia_global"]["stable"] - 100 * d["stable"][-1] / 2.2e12) < 0.01


def test_las_series_se_alinean_por_dia_y_se_recortan_a_365():
    stable, bc, bp, ec, ep = _series(400)
    d = C.construir(stable, bc, bp, ec, ep, [], {}, HOY)
    assert len(d["fechas"]) == 365 == len(d["stable"]) == len(d["participacion"]["btc"])
    del bp[_fechas(400)[-1]]                                   # a BTC le falta el último día: no se inventa
    assert C.construir(stable, bc, bp, ec, ep, [], {}, HOY)["fechas"][-1] == _fechas(400)[-2]


def test_percentil_y_cambios():
    assert C.percentil(5, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]) == 50.0 and C.percentil(0, [1, 2]) == 0.0 and C.percentil(1, []) == 0.0
    assert C.cambio_n([100, 110], 1) == 10.0 and C.cambio_n([100], 1) is None and C.pct(1, 0) is None


def test_emisores_solo_dolar_ordenados_con_sus_cambios():
    lista = [{"symbol": "USDC", "name": "USD Coin", "pegType": "peggedUSD", "circulating": {"peggedUSD": 69e9},
              "circulatingPrevDay": {"peggedUSD": 69.5e9}, "circulatingPrevWeek": {"peggedUSD": 70e9},
              "circulatingPrevMonth": {"peggedUSD": 72.5e9}, "pegMechanism": "fiat-backed", "chains": ["a", "b"]},
             {"symbol": "USDT", "name": "Tether", "pegType": "peggedUSD", "circulating": {"peggedUSD": 175e9},
              "circulatingPrevMonth": {"peggedUSD": 183e9}, "chains": []},
             {"symbol": "EURC", "pegType": "peggedEUR", "circulating": {"peggedEUR": 1e9}},
             {"symbol": "VACIA", "pegType": "peggedUSD", "circulating": {"peggedUSD": 0}}]
    e = C.emisores(lista)
    assert [x["symbol"] for x in e] == ["USDT", "USDC"]
    usdc = e[1]
    assert usdc["d30_pct"] == pytest.approx(-4.828, abs=0.001) and usdc["d30_usd"] == round(69e9 - 72.5e9) and usdc["cadenas"] == 2
    assert e[0]["d1_pct"] is None, "sin dato del día anterior no se inventa un cambio"


def test_si_las_fuentes_fallan_se_conserva_el_documento_anterior_marcado(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "SALIDA", tmp_path / "c.json")
    previo = C.construir(*_series(), lista=[], glob={}, ahora=HOY)
    (tmp_path / "c.json").write_text(json.dumps(previo), encoding="utf-8")
    monkeypatch.setattr(C, "_get", lambda u: (_ for _ in ()).throw(OSError("sin red")))
    monkeypatch.setattr(C.time, "sleep", lambda s: None)
    r = C.recolectar()
    assert r["desactualizado"]["desde"] == previo["generado"] and len(r["desactualizado"]["fallos"]) == 5


def test_sin_fuentes_y_sin_documento_previo_es_un_error_controlado(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(C, "SALIDA", tmp_path / "c.json")
    monkeypatch.setattr(C, "DIR", tmp_path)
    monkeypatch.setattr(C, "_get", lambda u: (_ for _ in ()).throw(OSError("sin red")))
    monkeypatch.setattr(C.time, "sleep", lambda s: None)
    assert C.main() == 0 and "sin datos" in capsys.readouterr().out


def test_recolectar_con_las_formas_reales_de_respuesta_de_las_apis(tmp_path, monkeypatch):
    """Las respuestas reales: llama /stablecoins es un DICT con `peggedAssets`; coingecko /global es {"data": {...}}."""
    stable, bc, bp, ec, ep = _series(40)
    ts = lambda f: int(datetime.strptime(f, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
    respuestas = {
        "stablecoincharts/all": [{"date": str(ts(f)), "totalCirculatingUSD": {"peggedUSD": v}} for f, v in stable.items()],
        "stablecoins?": {"peggedAssets": [{"symbol": "USDT", "pegType": "peggedUSD", "circulating": {"peggedUSD": 175e9},
                                          "circulatingPrevMonth": {"peggedUSD": 183e9}, "chains": ["Ethereum"]}]},
        "coins/bitcoin": {"market_caps": [[ts(f) * 1000, v] for f, v in bc.items()], "prices": [[ts(f) * 1000, v] for f, v in bp.items()]},
        "coins/ethereum": {"market_caps": [[ts(f) * 1000, v] for f, v in ec.items()], "prices": [[ts(f) * 1000, v] for f, v in ep.items()]},
        "/global": {"data": {"market_cap_percentage": {"btc": 58.7, "eth": 10.0}, "total_market_cap": {"usd": 2.2e12}}},
    }

    def falso(url):
        for clave, r in respuestas.items():
            if clave in url:
                return r
        raise AssertionError(url)
    monkeypatch.setattr(C, "SALIDA", tmp_path / "c.json")
    monkeypatch.setattr(C, "_get", falso)
    monkeypatch.setattr(C.time, "sleep", lambda s: None)
    d = C.recolectar()
    assert "avisos" not in d and "desactualizado" not in d
    assert d["emisores"][0]["symbol"] == "USDT" and d["resumen"]["dominancia_global"]["btc"] == 58.7 and len(d["fechas"]) == 40
