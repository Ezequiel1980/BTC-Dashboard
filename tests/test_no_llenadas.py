"""Fase 16 parte A: registra lo que no se llenó con su resultado hipotético a mercado, sin tocar el paper ni el bot."""
import json

import pytest

import no_llenadas as N

H = 3600
T0 = 1_700_000_000 // 300 * 300


def _velas(trazos, ini=T0, horas=90, base=(100.2, 99.8)):
    out = []
    for k in range(horas * 12):
        hi, lo = trazos.get(k // 12, base)
        out.append([ini + k * 300, (hi + lo) / 2, hi, lo, (hi + lo) / 2])
    return out


def _sg(side="short", entry=100.0, stop=101.0, target=96.0):
    return {"symbol": "X", "side": side, "ts": T0, "entry": entry, "stop": stop, "target": target}


def test_si_el_precio_se_fue_al_objetivo_sin_tocar_la_entrada_el_hipotetico_a_mercado_gana():
    # señal corta con límite en 103 (arriba): el precio baja a 96 sin tocarlo. Entrando a mercado a ~100 (con stop 105 y objetivo 96) gana.
    velas = _velas({2: (100.0, 95.5)}, base=(100.1, 99.9))
    r = N.hipotetico_a_mercado(_sg(entry=103.0, stop=105.0, target=96.0), velas, ahora=T0 + 100 * H)
    assert r["estado"] == "resuelta" and r["salida"] == "objetivo" and r["r_hipotetico"] > 0 and r["entrada_mercado"] == pytest.approx(100.0)


def test_si_el_stop_se_toca_primero_pierde_y_el_costo_de_taker_se_suma():
    velas = _velas({1: (106.0, 99.9)}, base=(100.1, 99.9))
    r = N.hipotetico_a_mercado(_sg(entry=103.0, stop=105.0, target=96.0), velas, ahora=T0 + 100 * H)
    assert r["estado"] == "resuelta" and r["salida"] == "stop" and r["r_hipotetico"] < -1.0


def test_si_al_abrir_el_precio_ya_estaba_mas_alla_del_stop_es_invalida_y_no_inventa():
    velas = _velas({}, base=(106.1, 105.9))
    assert N.hipotetico_a_mercado(_sg(entry=103.0, stop=105.0, target=96.0), velas, ahora=T0 + 100 * H)["estado"] == "invalida"


def test_antes_de_las_72_horas_no_se_resuelve():
    velas = _velas({}, horas=40)
    assert N.hipotetico_a_mercado(_sg(entry=103.0, stop=105.0, target=96.0), velas, ahora=T0 + 40 * H)["estado"] == "en_curso"


def test_las_del_bot_son_las_canceladas_con_niveles():
    trades = [{"estado": "cancelado", "setup": "A", "symbol": "ETHUSDT", "side": "short", "modo": "LIVE", "entry": 1823.19, "stop": 1831.18,
               "targets": [1796.9], "abierto_at": "2026-11-16T07:46:14Z", "motivo_cierre": "no se llenó"},
              {"estado": "cerrado", "setup": "A", "symbol": "ETHUSDT", "side": "short", "modo": "LIVE", "entry": 1, "stop": 2, "targets": [0.5],
               "abierto_at": "2026-11-16T07:46:14Z"},
              {"estado": "cancelado", "setup": "A", "symbol": "ETHUSDT", "side": "short", "modo": "LIVE", "entry": None, "stop": 1, "targets": [], "abierto_at": "x"}]
    r = N.no_llenadas_del_bot(trades)
    assert len(r) == 1 and r[0]["target"] == 1796.9 and r[0]["modo"] == "LIVE"


def test_pendientes_b_que_desaparecen_sin_abrir_un_b_son_confirmaciones_vencidas():
    foto = [{"side": "long", "liq_price": 100.0, "detected_at": "2026-11-16T01:00:00Z", "confirm_by": "x"},
            {"side": "short", "liq_price": 110.0, "detected_at": "2026-11-16T02:00:00Z", "confirm_by": "x"},
            {"side": "long", "liq_price": 90.0, "detected_at": "2026-11-16T03:00:00Z", "confirm_by": "x"}]
    paper = {"pending_b": [foto[2]], "open": {"B": {"context": {"liq_price": 110.0}}}, "closed_trades": []}
    r = N.pendientes_b_vencidos(paper, foto, ahora=T0)
    assert [v["liq_price"] for v in r["vencidas"]] == [100.0]         # 110 confirmó (abrió un B), 90 sigue pendiente
    assert r["vencidas"][0]["resultado_hipotetico"] is None and len(r["foto"]) == 1


def test_tasas_de_llenado_por_setup_son_solo_conteos():
    trades = [{"modo": "LIVE", "setup": "A", "estado": "cerrado"}, {"modo": "LIVE", "setup": "A", "estado": "cerrado"},
              {"modo": "LIVE", "setup": "A", "estado": "cancelado"}, {"modo": "VIRTUAL", "setup": "A", "estado": "cancelado"}]
    paper = {"closed_trades": [{"setup": "A"}, {"setup": "B"}, {"setup": "B"}], "open": {}}
    t = N.tasas(trades, paper, vencidas_b=2)
    assert t["A (bot, LIVE)"] == {"llenadas": 2, "no_llenadas": 1, "tasa_llenado": 0.667}
    assert t["B (paper, confirmación)"]["tasa_llenado"] == 0.5 and t["A (paper)"]["tasa_llenado"] is None
    assert N.tasas(trades, paper, vencidas_b=0)["B (paper, confirmación)"]["tasa_llenado"] is None      # sin historial no hay tasa
    assert "r_" not in json.dumps(t)


def test_registrar_es_idempotente_y_no_toca_las_fuentes(tmp_path, monkeypatch):
    monkeypatch.setattr(N, "DATA_DIR", tmp_path)
    monkeypatch.setattr(N, "DIR_INV", tmp_path / "inv")
    monkeypatch.setattr(N, "REGISTRO", tmp_path / "inv" / "no_llenadas.jsonl")
    monkeypatch.setattr(N, "SNAP_PENDIENTES", tmp_path / "inv" / "snap.json")
    bt = {"trades": [{"estado": "cancelado", "setup": "A", "symbol": "X", "side": "short", "modo": "LIVE", "entry": 103.0, "stop": 105.0,
                      "targets": [96.0], "abierto_at": "2023-11-14T22:13:20Z"}]}
    (tmp_path / "bot_trades.json").write_text(json.dumps(bt))
    (tmp_path / "paper_state.json").write_text(json.dumps({"open": {}, "pending_b": [], "closed_trades": []}))
    antes = (tmp_path / "bot_trades.json").read_bytes()
    ts = N._ts("2023-11-14T22:13:20Z")
    velas = lambda por, ahora: {"X": _velas({2: (100.0, 95.5)}, ini=ts // 300 * 300 + 300, base=(100.1, 99.9))}
    ahora = ts + 120 * H
    assert N.registrar(ahora, velas) == {"agregadas": 1}
    assert N.registrar(ahora, velas) == {"agregadas": 0}
    fila = json.loads((tmp_path / "inv" / "no_llenadas.jsonl").read_text().splitlines()[0])
    assert fila["resultado_hipotetico"]["estado"] == "resuelta" and (tmp_path / "bot_trades.json").read_bytes() == antes
