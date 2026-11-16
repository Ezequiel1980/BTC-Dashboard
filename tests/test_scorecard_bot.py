"""Scorecard v3: eventos simulados con el bot LIVE; sólo cuenta lo posterior al preregistro; los pendientes no cuentan; el gating sigue bloqueado."""
import json
from datetime import datetime, timezone

import pytest

import scorecard_bot as SB

HORA = 3600
T = SB.CORTE + 2 * HORA


def _velas(ini, minutos, trazos=None, base=(100.0, 99.0)):
    trazos = trazos or {}
    out = []
    for m in range(minutos):
        hi, lo = trazos.get(m, base)
        out.append([ini + m * 60, (hi + lo) / 2, hi, lo, (hi + lo) / 2])
    return out


def _sg(ts, entry=101.0, stop=102.0, target=98.0, sym="BTCUSDT", side="short"):
    return {"symbol": sym, "side": side, "ts": ts, "entry": entry, "stop": stop, "target": target}


def _fila(ts, sym="BTCUSDT", nivel=98.0):
    return {"symbol": sym, "ts": datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "setup": "A", "side": "short", "entry": 101.0,
            "stop": 102.0, "targets": [nivel], "rr": 3.0, "entry_type": "limit", "rechazos": [],
            "context": {"variantes": {"V1": True}, "nivel_objetivo": nivel}}


def test_el_corte_es_el_commit_del_preregistro_y_el_universo_es_btc_y_eth():
    assert SB.CORTE == 1794840620 and SB.SIMBOLOS == ("BTCUSDT", "ETHUSDT") and SB.SETUP == "A"


def test_un_evento_llenado_dura_hasta_que_cierra_y_las_reemisiones_no_cuentan():
    # llena 5 min después de la señal, toca el objetivo a los 70 min: el evento ocupa hasta el 60; una señal en el 30 es re-emisión, una en el 90 abre otro
    velas = _velas(T - 600, 60 * 6, {15: (101.5, 99.0), 80: (100.0, 97.9)})
    sg = [_sg(T), _sg(T + 20 * 60), _sg(T + 3 * HORA)]
    ev = SB.eventos(sg, {"BTCUSDT": velas}, ahora=T + 6 * HORA)
    assert [e["estado"] for e in ev] == ["cerrada", "cerrada"] or [e["estado"] for e in ev][0] == "cerrada"
    assert ev[0]["reemisiones"] == 1 and ev[0]["sim"]["salida"] == "objetivo"
    assert len(ev) == 2 and ev[1]["t0"] == T + 3 * HORA


def test_sin_llenado_en_4_horas_el_evento_termina_y_el_lado_queda_libre():
    velas = _velas(T - 600, 60 * 10)                                             # nunca cruza
    sg = [_sg(T), _sg(T + 2 * HORA), _sg(T + 4 * HORA + 60)]
    ev = SB.eventos(sg, {"BTCUSDT": velas}, ahora=T + 9 * HORA)
    assert [e["estado"] for e in ev] == ["no_llenada", "no_llenada"] and ev[0]["reemisiones"] == 1 and ev[1]["t0"] == T + 4 * HORA + 60


def test_una_posicion_abierta_es_pendiente_no_cuenta_y_bloquea_al_mismo_lado():
    velas = _velas(T - 600, 60 * 30, {15: (101.5, 99.0)})                        # llena y queda entre stop y objetivo
    sg = [_sg(T), _sg(T + 20 * HORA)]                                              # la 2ª llega con la primera todavía abierta
    ev = SB.eventos(sg, {"BTCUSDT": velas}, ahora=T + 29 * HORA)
    assert len(ev) == 1 and ev[0]["estado"] == "abierta" and ev[0]["reemisiones"] == 1
    r = SB.resumen(ev)
    assert r["pendientes"] == 1 and r["cerrados"] == 0 and r["n"] == 0 and r["llenados"] == 1


def test_el_gating_cuenta_solo_lo_posterior_al_corte_y_la_referencia_va_aparte():
    ini = SB.CORTE - 3 * HORA
    velas = _velas(ini - 600, 60 * 12, {15: (101.5, 99.0), 30: (100.0, 97.9)})       # un evento antes del corte (cierra por objetivo)
    velas2 = _velas(SB.CORTE + HORA, 60 * 6, {15: (101.5, 99.0), 30: (102.5, 99.0)})   # otro después (cierra por stop)
    filas = [_fila(ini), _fila(SB.CORTE + HORA, nivel=97.0)]          # otro nivel: si no, la extracción de la Fase 8 las junta (hueco de 12 h)
    doc = SB.calcular(filas, {"BTCUSDT": velas + velas2}, ahora=SB.CORTE + 8 * HORA)
    assert doc["referencia"]["eventos"] >= 1 and "no decide" in doc["referencia"]["nota"]
    assert doc["decide"]["eventos"] == 1
    assert doc["corte_gating"] == "2026-11-16T14:50:20Z"
    assert doc["veredictos"]["A"] == doc["decide"] and doc["veredictos"]["B"]["veredicto"] == "sin_evidencia"


def test_con_pocos_eventos_el_veredicto_es_sin_evidencia_y_el_gating_sigue_bloqueado(tmp_path, monkeypatch):
    doc = SB.calcular([], {}, ahora=SB.CORTE + HORA, paper={"A": {"n": 36, "n_efectivo": 29, "veredicto": "sin_evidencia"}})
    assert doc["decide"]["eventos"] == 0 and doc["decide"]["veredicto"] in (None, "sin_evidencia")
    assert doc["viejo_paper"]["A"]["n"] == 36 and "Otra estrategia" in doc["viejo_paper"]["rotulo"]
    (tmp_path / "scorecard_bot.json").write_text(json.dumps(doc), encoding="utf-8")
    from execution import modos
    monkeypatch.setattr(modos, "DATA_DIR", tmp_path)
    r = modos.puede_ir_live("A")
    assert r["ok"] is False


def test_el_gating_de_a_y_b_lee_el_scorecard_nuevo_y_el_de_c_sigue_con_su_paper(tmp_path):
    from signals import scorecard_fuente as F
    (tmp_path / "scorecard_bot.json").write_text(json.dumps({"veredictos": {"A": {"veredicto": "nuevo"}}}))
    (tmp_path / "paper_trades.json").write_text(json.dumps({"veredictos": {"A": {"veredicto": "viejo"}, "C": {"veredicto": "c"}}}))
    assert F.leer("A", tmp_path) == ({"veredicto": "nuevo"}, "scorecard_bot.json")
    assert F.leer("C", tmp_path) == ({"veredicto": "c"}, "paper_trades.json")
    assert F.leer("B", tmp_path)[0] is None


def test_las_velas_de_un_minuto_se_cachean_y_despues_solo_se_pide_lo_nuevo(tmp_path, monkeypatch):
    monkeypatch.setattr(SB, "CACHE", tmp_path / "c")
    pedidos = []

    def bajar(sym, ini, fin):
        pedidos.append((ini, fin))
        return [[t, 1, 2, 0.5, 1] for t in range(ini // 60 * 60, fin, 60)]
    a = SB.velas_1m("BTCUSDT", 6000, 12000, bajar)
    b = SB.velas_1m("BTCUSDT", 6000, 12600, bajar)
    assert pedidos[0] == (6000, 12000) and pedidos[1][0] == a[-1][0] - 180 and len(b) > len(a)
    assert [v[0] for v in b] == sorted({v[0] for v in b})                      # sin duplicados


def test_el_resultado_es_en_r_neto_del_bot():
    velas = _velas(T - 600, 60 * 6, {15: (101.5, 99.0), 16: (102.5, 99.0)})      # stop
    ev = SB.eventos([_sg(T)], {"BTCUSDT": velas}, T + 6 * HORA)
    assert ev[0]["sim"]["salida"] == "stop" and ev[0]["sim"]["r_neto"] < -1.0
    r = SB.resumen(ev)
    assert r["cerrados"] == 1 and r["n"] == 1 and r["criterio"] == "expectativa_r_neto"
