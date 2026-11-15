"""Rescates de stablecoins con historia: fechado por bloques, agregación diaria, incremental y publicación."""
from datetime import date, datetime, timezone

import rescates_colector as R

T0 = int(datetime(2023, 1, 1, tzinfo=timezone.utc).timestamp())


def _log(bloque, usd, decimales=6):
    return {"blockNumber": hex(bloque), "data": hex(int(usd * 10 ** decimales)), "transactionHash": f"0x{bloque:x}", "topics": []}


def test_interpola_entre_bloques_de_referencia_y_extrapola_en_los_bordes():
    anclas = {1000: T0, 2000: T0 + 12_000}
    assert R.ts_de_bloque(1500, anclas) == T0 + 6000 and R.ts_de_bloque(1000, anclas) == T0
    assert R.ts_de_bloque(2100, anclas) == T0 + 12_000 + 1200       # después de la última: 12 s por bloque
    assert R.ts_de_bloque(900, anclas) == T0 - 1200


def test_agrega_por_dia_la_cantidad_y_el_monto():
    anclas = {0: T0, 100_000: T0 + 100_000 * 12}                      # ~13,9 días
    dias = {}
    n = R.agregar_por_dia([_log(10, 1_000_000), _log(20, 2_500_000), _log(90_000, 500_000)], anclas, dias)
    assert n == 3 and dias["2023-01-01"] == [3_500_000.0, 2] and dias["2023-01-13"] == [500_000.0, 1]


def test_la_consulta_de_usdc_filtra_quemas_de_circle_y_no_de_los_puentes(monkeypatch):
    pedidos = []
    monkeypatch.setattr(R, "rpc", lambda m, p: pedidos.append((m, p)) or [])
    R.logs_rescates_usdc(18_000_000, 18_100_000)
    filtro = pedidos[0][1][0]
    assert filtro["topics"][0] == R.TRANSFER and filtro["topics"][2] == R.CERO
    assert len(filtro["topics"][1]) == 3 and all(len(t) == 66 for t in filtro["topics"][1])
    assert "0x" + "0" * 24 + "c4922d64a24675e16e1586e3e3aa56c06fabe907" not in filtro["topics"][1], "los puentes (CCTP) no son rescates"
    assert "0x" + "0" * 24 + "55fe002aeff02f77364de339a1292923a15844b8" in filtro["topics"][1]


def test_si_la_fuente_rechaza_un_rango_grande_se_parte_a_la_mitad(monkeypatch):
    rangos = []

    def rpc(m, p):
        a, b = int(p[0]["fromBlock"], 16), int(p[0]["toBlock"], 16)
        rangos.append((a, b))
        if b - a > 300_000:
            raise R.ErrorFuente("demasiado grande")
        return [_log(a, 1)]
    monkeypatch.setattr(R, "rpc", rpc)
    out = R.logs_rescates_usdc(0, 1_000_000)
    assert len(out) == 4 and rangos[0] == (0, 1_000_000)


def test_el_incremental_continua_desde_el_ultimo_bloque_y_no_repite(monkeypatch, tmp_path):
    monkeypatch.setattr(R, "ESTADO", tmp_path / "e.json")
    monkeypatch.setattr(R, "CHUNK_USDC", 1000)
    monkeypatch.setattr(R, "PASO_ANCLAS", 500)
    monkeypatch.setattr(R, "BLOQUE_INICIO_USDC", 0)
    consultados = []

    def rpc(m, p):
        if m == "eth_getBlockByNumber":
            return {"timestamp": hex(T0 + int(p[0], 16) * 12)}
        consultados.append((int(p[0]["fromBlock"], 16), int(p[0]["toBlock"], 16)))
        return [_log(int(p[0]["fromBlock"], 16) + 5, 1_000_000)]
    monkeypatch.setattr(R, "rpc", rpc)
    estado = {}
    assert R.actualizar_usdc(estado, tip=2064 + R.MARGEN_REORG) == 3 and estado["usdc"]["ultimo_bloque"] == 2064
    consultados.clear()
    assert R.actualizar_usdc(estado, tip=3064 + R.MARGEN_REORG) == 1 and consultados == [(2065, 3064)]
    assert R.actualizar_usdc(estado, tip=3064 + R.MARGEN_REORG) == 0 and len(consultados) == 1


def test_tron_pagina_con_fingerprint_y_no_duplica(monkeypatch):
    paginas = {
        "Issue": [{"data": [{"transaction_id": "a", "block_timestamp": 1_700_000_000_000, "result": {"amount": "1000000000000"}}],
                   "meta": {"fingerprint": "fp1"}},
                  {"data": [{"transaction_id": "b", "block_timestamp": 1_700_000_100_000, "result": {"amount": "2000000000000"}}], "meta": {}}],
        "Redeem": [{"data": [{"transaction_id": "c", "block_timestamp": 1_700_000_200_000, "result": {"amount": "4000000000000"}}], "meta": {}}],
    }
    cont = {"Issue": 0, "Redeem": 0}

    def get(url):
        nombre = "Issue" if "event_name=Issue" in url else "Redeem"
        i = cont[nombre]
        cont[nombre] += 1
        return paginas[nombre][i]
    monkeypatch.setattr(R, "_get", get)
    monkeypatch.setattr(R.time, "sleep", lambda s: None)
    estado = {}
    assert R.actualizar_tron(estado) == 3
    assert sorted((e["tipo"], e["usd"]) for e in estado["tron"]["eventos"]) == [("issue", 1e6), ("issue", 2e6), ("redeem", 4e6)]
    assert estado["tron"]["ultimo_ts"] == 1_700_000_200_000
    cont.update({"Issue": 0, "Redeem": 0})                                 # segunda corrida: las mismas páginas no duplican
    assert R.actualizar_tron(estado) == 0 and len(estado["tron"]["eventos"]) == 3


def test_las_referencias_se_piden_de_a_una_y_se_completan_sin_repetir(monkeypatch):
    pedidos = []
    monkeypatch.setattr(R, "PASO_ANCLAS", 1000)
    monkeypatch.setattr(R, "rpc", lambda m, p: pedidos.append(int(p[0], 16)) or {"timestamp": hex(T0 + int(p[0], 16) * 12)})
    anclas = {}
    R.completar_anclas(anclas, 2500, 4200)
    assert sorted(anclas) == [2000, 3000, 4000, 5000, 4200] or sorted(anclas) == [2000, 3000, 4000, 4200, 5000]
    n = len(pedidos)
    R.completar_anclas(anclas, 2500, 4200)
    assert len(pedidos) == n, "las que ya están no se vuelven a pedir"


def test_construir_arma_series_densas_ventanas_y_resumen_de_usdt():
    estado = {"usdc": {"ultimo_bloque": 99, "dias": {"2026-11-14": [200e6, 5], "2026-11-15": [100e6, 3], "2026-10-20": [50e6, 1]}},
              "usdt_eth": {"eventos": [{"t": "2026-06-01T00:00:00Z", "cadena": "ethereum", "tipo": "redeem", "usd": 3e9, "tx": "0x1"},
                                       {"t": "2020-01-01T00:00:00Z", "cadena": "ethereum", "tipo": "issue", "usd": 1e9, "tx": "0x2"}]},
              "tron": {"eventos": [{"t": "2026-09-01T00:00:00Z", "cadena": "tron", "tipo": "issue", "usd": 1e9, "tx": "t1"}]}}
    d = R.construir(estado, {"2026-11-15": 65000.0}, hoy=date(2026, 11, 15), generado=datetime(2026, 11, 15, tzinfo=timezone.utc))
    assert d["fechas"][0] == "2018-09-01" and d["fechas"][-1] == "2026-11-15" and len(d["fechas"]) == len(d["usdc_redeem"]) == len(d["btc_cierre"])
    assert d["usdc_redeem"][-1] == 100_000_000 and d["usdc_redeem"][-2] == 200_000_000 and d["usdc_eventos"][-2] == 5
    assert d["btc_cierre"][-1] == 65000.0 and d["btc_cierre"][-2] is None, "sin dato no se inventa"
    r = d["resumen"]["usdc"]
    assert r["d30"]["usd"] == 350e6 and r["mayor_dia"] == {"fecha": "2026-11-14", "usd": 200_000_000} and r["total"] == 350e6
    assert r["d30"]["anterior_usd"] == 0 and r["d30"]["cambio_pct"] is None
    u = d["resumen"]["usdt"]
    assert u["ethereum"]["redeem_365d"] == 3e9 and u["ethereum"]["issue_365d"] == 0 and u["ethereum"]["issue_total"] == 1e9 and u["tron"]["issue_365d"] == 1e9
    assert [e["t"][:4] for e in d["usdt_eventos"]] == ["2026", "2026", "2020"], "los más nuevos primero"


def test_main_sin_red_ni_datos_es_un_error_controlado(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(R, "DIR", tmp_path)
    monkeypatch.setattr(R, "ESTADO", tmp_path / "e.json")
    monkeypatch.setattr(R, "SALIDA", tmp_path / "s.json")
    monkeypatch.setattr(R, "_post", lambda *a, **k: (_ for _ in ()).throw(R.ErrorFuente("sin red")))
    monkeypatch.setattr(R, "_get", lambda *a, **k: (_ for _ in ()).throw(R.ErrorFuente("sin red")))
    assert R.main() == 0 and "sin datos todavía" in capsys.readouterr().out
