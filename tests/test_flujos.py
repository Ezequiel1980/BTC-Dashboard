"""Colector de flujos on-chain: clasificación, decodificación, resumen de 24 h, dedupe y etiquetas."""
import json
import os
import time
from datetime import datetime, timedelta, timezone

import flujos_colector as F

BINANCE = "0x28c6c06298d514db089934071355e5743bf21d60"
COINBASE = "0x71660c4005ba85c37ccec55d0c4493e66fe775d3"
DESCONOCIDA = "0x1111111111111111111111111111111111111111"
ET = {BINANCE: ("Binance 14", "exchange"), COINBASE: ("Coinbase 1", "exchange"), **F.CONOCIDAS}
AHORA = datetime(2026, 11, 13, 12, 0, tzinfo=timezone.utc)


def _ev(de, a, usd=20e6, activo="USDC", minutos=10, idx=0):
    return F.evento("ethereum", activo, usd, usd, de, a, "0xtx", idx, AHORA - timedelta(minutes=minutos), ET)


def test_clasifica_los_tipos():
    assert _ev(DESCONOCIDA, BINANCE)["tipo"] == "entrada_exchange"
    assert _ev(BINANCE, DESCONOCIDA)["tipo"] == "salida_exchange"
    assert _ev(BINANCE, COINBASE)["tipo"] == "entre_exchanges"
    assert _ev(F.CERO, DESCONOCIDA)["tipo"] == "mint"
    assert _ev(DESCONOCIDA, F.CERO)["tipo"] == "burn"
    assert _ev(DESCONOCIDA, F.BRIDGE_HL)["tipo"] == "deposito_hyperliquid"
    assert _ev(F.BRIDGE_HL, DESCONOCIDA)["tipo"] == "retiro_hyperliquid"
    assert _ev(DESCONOCIDA, "0x2222222222222222222222222222222222222222")["tipo"] == "transferencia"


def test_las_etiquetas_se_muestran_y_lo_desconocido_queda_sin_nombre():
    e = _ev(DESCONOCIDA, BINANCE)
    assert e["a_nombre"] == "Binance 14" and e["de_nombre"] is None


def test_direccion_con_mayusculas_se_etiqueta():
    assert F.clasificar(DESCONOCIDA, BINANCE.upper().replace("0X", "0x"), "USDC", ET)["tipo"] == "entrada_exchange"


def test_decodifica_un_log_de_transfer():
    log = {"topics": [F.TRANSFER, "0x" + "0" * 24 + BINANCE[2:], "0x" + "0" * 24 + DESCONOCIDA[2:]],
           "data": hex(25_000_000 * 10 ** 6), "blockNumber": hex(123), "transactionHash": "0xabc", "logIndex": hex(7)}
    d = F.decodificar_log(log, 6)
    assert d["monto"] == 25_000_000 and d["de"] == BINANCE and d["a"] == DESCONOCIDA and d["bloque"] == 123 and d["idx"] == 7


def test_resumen_neto_por_clase_exchange_y_hyperliquid():
    evs = [_ev(DESCONOCIDA, BINANCE, 30e6), _ev(BINANCE, DESCONOCIDA, 10e6, idx=1), _ev(BINANCE, COINBASE, 5e6, idx=2),
           _ev(DESCONOCIDA, F.BRIDGE_HL, 2e6, idx=3), _ev(F.BRIDGE_HL, DESCONOCIDA, 0.5e6, idx=4),
           _ev(F.CERO, DESCONOCIDA, 100e6, idx=5), _ev(DESCONOCIDA, F.CERO, 40e6, idx=6),
           _ev(DESCONOCIDA, BINANCE, 1e9, minutos=60 * 30, idx=7)]            # fuera de las 24 h
    r = F.resumen_24h(evs, AHORA)
    assert r["eventos"] == 7
    s = r["por_clase"]["stable"]
    assert s["entradas_usd"] == 30e6 and s["salidas_usd"] == 10e6 and s["neto_usd"] == 20e6 and s["entre_exchanges_usd"] == 5e6
    assert r["por_exchange"]["Binance 14"]["neto_usd"] == 20e6
    assert r["hyperliquid"]["depositos_usd"] == 2e6 and r["hyperliquid"]["neto_usd"] == 1.5e6 and r["hyperliquid"]["n_retiros"] == 1
    assert r["emision_stablecoins"] == {"mint_usd": 100e6, "burn_usd": 40e6, "neto_usd": 60e6}


def test_agregar_no_duplica(tmp_path):
    ruta = tmp_path / "e.jsonl"
    e = _ev(DESCONOCIDA, BINANCE)
    assert len(F.agregar([e], ruta)) == 1
    assert F.agregar([e], ruta) == []
    assert len(F.leer_eventos(ruta)) == 1


def test_leer_eventos_ignora_lineas_rotas(tmp_path):
    ruta = tmp_path / "e.jsonl"
    ruta.write_text(json.dumps(_ev(DESCONOCIDA, BINANCE)) + "\n{basura\n", encoding="utf-8")
    assert len(F.leer_eventos(ruta)) == 1


def test_publicar_deja_los_mas_nuevos_primero(tmp_path):
    ruta = tmp_path / "e.jsonl"
    F.agregar([_ev(DESCONOCIDA, BINANCE, minutos=50, idx=1), _ev(DESCONOCIDA, BINANCE, minutos=5, idx=2)], ruta)
    doc = F.publicar(ET, AHORA, tmp_path / "f.json", ruta)
    assert [e["id"].split(":")[-1] for e in doc["eventos"]] == ["2", "1"]
    assert json.loads((tmp_path / "f.json").read_text(encoding="utf-8"))["cobertura"]["direcciones_etiquetadas"] == len(ET)


def test_etiquetas_filtra_exchanges_y_agrega_las_conocidas(tmp_path):
    crudo = {BINANCE: {"name": "Binance 14", "labels": ["binance"]}, "0xabc": {"name": "Balancer", "labels": ["balancer"]},
             COINBASE: {"name": "", "labels": ["coinbase", "fiat-gateway"]}}
    d = F.cargar_etiquetas(tmp_path / "et.json", AHORA, bajar=lambda: crudo)
    assert d[BINANCE] == ("Binance 14", "exchange") and d[COINBASE][1] == "exchange" and "0xabc" not in d
    assert F.BRIDGE_HL.lower() in d


def test_etiquetas_no_se_vuelven_a_bajar_si_son_recientes(tmp_path):
    ruta = tmp_path / "et.json"
    F.cargar_etiquetas(ruta, AHORA, bajar=lambda: {BINANCE: {"name": "Binance 14", "labels": ["binance"]}})
    ahora = datetime.fromtimestamp(os.path.getmtime(ruta) + 3600, timezone.utc)
    llamadas = []
    F.cargar_etiquetas(ruta, ahora, bajar=lambda: llamadas.append(1) or {})
    assert llamadas == []


def test_si_falla_la_descarga_se_sigue_con_lo_que_hay(tmp_path):
    def mal():
        raise OSError("sin red")
    d = F.cargar_etiquetas(tmp_path / "no_existe.json", AHORA, bajar=mal)
    assert F.BRIDGE_HL.lower() in d


def test_rango_salta_el_hueco_y_respeta_el_margen():
    assert F._rango({}, "x", 1000, 600) == (699, 998)
    assert F._rango({"x": 990}, "x", 1000, 600) == (991, 998)
    assert F._rango({"x": 998}, "x", 1000, 600) is None
    assert F._rango({"x": 100}, "x", 10_000, 600)[0] == 9998 - 600


def test_la_pagina_trae_las_ultimas_48_horas_y_no_mas(tmp_path):
    ruta = tmp_path / "e.jsonl"
    F.agregar([_ev(DESCONOCIDA, BINANCE, minutos=30, idx=1), _ev(DESCONOCIDA, BINANCE, minutos=47 * 60, idx=2),
               _ev(DESCONOCIDA, BINANCE, minutos=49 * 60, idx=3)], ruta)
    doc = F.publicar(ET, AHORA, tmp_path / "f.json", ruta)
    assert sorted(e["id"].split(":")[-1] for e in doc["eventos"]) == ["1", "2"] and doc["horas_en_pagina"] == 48
    assert doc["resumen_24h"]["eventos"] == 1            # el resumen sigue siendo de 24 h sobre TODO lo guardado


def test_la_pagina_tiene_un_tope_de_eventos(tmp_path, monkeypatch):
    monkeypatch.setattr(F, "MAX_EVENTOS_EN_PAGINA", 3)
    ruta = tmp_path / "e.jsonl"
    F.agregar([_ev(DESCONOCIDA, BINANCE, minutos=i, idx=i) for i in range(10)], ruta)
    assert len(F.publicar(ET, AHORA, tmp_path / "f.json", ruta)["eventos"]) == 3
