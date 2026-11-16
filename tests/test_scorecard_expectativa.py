"""Scorecard v2 (preregistrado en docs/BOT.md): el veredicto sale de E[R neto] > 0, no del acierto contra 0,5."""
import random
from datetime import date, timedelta

import pytest

import signal_scorecard as S


def _eventos(n_dias, media_r, sd=1.5, semilla=1, por_dia=1):
    rng = random.Random(semilla)
    out = []
    for i in range(n_dias):
        f = (date(2026, 1, 1) + timedelta(days=i)).isoformat()
        for _ in range(por_dia):
            r = rng.gauss(media_r, sd)
            out.append({"acierto": r > 0, "direccion": "short", "fecha": f, "r": r, "k": 3.0, "c": 0.16})
    return out


def test_acierto_de_equilibrio_es_1mas_c_sobre_1mas_k():
    assert S.acierto_equilibrio(3.0, 0.19) == pytest.approx(0.2975)       # el 29,8% de docs/BOT.md
    assert S.acierto_equilibrio(3.0, 0.16) == pytest.approx(0.29)


def test_detecta_una_expectativa_positiva_sembrada():
    r = S.evaluar_expectativa(_eventos(150, 0.6))
    assert r["veredicto"] == "edge_probable" and r["p_valor"] < 0.05 and r["criterio"] == "expectativa_r_neto"


def test_sin_ventaja_no_da_edge_y_la_nula_rechaza_poco():
    falsos = sum(S.evaluar_expectativa(_eventos(150, 0.0, semilla=s), repeticiones=2000)["veredicto"] == "edge_probable"
                 for s in range(40))
    assert falsos <= 5                                                    # alfa 0,05 de 40 corridas, con holgura


def test_una_expectativa_negativa_nunca_es_edge():
    r = S.evaluar_expectativa(_eventos(150, -0.6))
    assert r["veredicto"] == "sin_edge" and r["p_valor"] > 0.9


def test_con_n_efectivo_menor_a_100_es_sin_evidencia_aunque_gane():
    r = S.evaluar_expectativa(_eventos(60, 2.0))
    assert r["veredicto"] == "sin_evidencia" and r["n_efectivo"] == 60


def test_un_setup_que_gana_con_33_por_ciento_de_aciertos_ya_no_se_castiga():
    """R:R 3 y 33% de aciertos: sobre el equilibrio (29%), el viejo test contra 0,5 lo daba 'peor que el azar'."""
    rng = random.Random(3)
    ev = []
    for i in range(300):
        gana = rng.random() < 0.40
        ev.append({"acierto": gana, "direccion": "short", "fecha": (date(2025, 1, 1) + timedelta(days=i)).isoformat(),
                   "r": 2.84 if gana else -1.16, "k": 3.0, "c": 0.16})
    r = S.evaluar_expectativa(ev)
    assert r["acierto"] < 0.5 and r["expectativa_r"]["media"] > 0 and r["veredicto"] == "edge_probable"
    assert r["acierto_equilibrio"] == pytest.approx(0.29)
    assert r["p_acierto_vs_050"] < 0.05                                   # el criterio viejo lo veía como "peor que 0,5"


def test_los_trades_del_mismo_dia_y_lado_cuentan_como_un_cluster():
    """Cada día tiene un choque común: 200 trades son en realidad 20 observaciones. Tratarlos como independientes
    daría un p mucho más chico (falsa seguridad); por cluster el p es más grande."""
    rng = random.Random(5)
    ev = []
    for d in range(20):
        choque = rng.gauss(0.3, 1.5)
        for _ in range(10):
            r = choque + rng.gauss(0, 0.1)
            ev.append({"acierto": r > 0, "direccion": "short", "fecha": f"2026-02-{d + 1:02d}", "r": r})
    por_cluster = S.p_expectativa_positiva(ev, 4000)
    independientes = S.p_expectativa_positiva([dict(e, fecha=str(i)) for i, e in enumerate(ev)], 4000)
    assert por_cluster > 5 * independientes


def test_es_determinista():
    ev = _eventos(80, 0.3)
    assert S.p_expectativa_positiva(ev, 3000) == S.p_expectativa_positiva(ev, 3000)


def test_muestra_chica_o_vacia_no_rompe():
    assert S.p_expectativa_positiva([]) is None
    assert S.evaluar_expectativa([])["veredicto"] == "sin_evidencia"
    assert S.evaluar_expectativa(_eventos(1, 1.0))["p_valor"] is None


def test_el_gating_sigue_bloqueando_con_el_scorecard_nuevo(tmp_path, monkeypatch):
    import json
    from execution import modos
    ev = S.evaluar_expectativa(_eventos(60, 2.0))                          # gana, pero n efectivo 60 < 100
    (tmp_path / "scorecard_bot.json").write_text(json.dumps({"veredictos": {"A": ev}}), encoding="utf-8")
    monkeypatch.setattr(modos, "DATA_DIR", tmp_path)
    r = modos.puede_ir_live("A")
    assert r["ok"] is False


def test_el_tracker_arma_k_y_c_desde_el_trade():
    import signal_tracker as T
    t = {"entry_price": 100.0, "stop": 101.0, "target": 97.0}
    assert T._multiplo_objetivo(t) == pytest.approx(3.0)
    assert T._multiplo_objetivo({"entry_price": 100.0, "stop": 100.0, "target": 97.0}) is None
    assert T._multiplo_objetivo({}) is None
    state = {"closed_trades": [dict(t, direction="short", setup="A", r_multiple=-1.2, r_definicion="neto",
                                    costo_comisiones_r=0.15, costo_deslizamiento_r=0.03,
                                    exit_at=f"2026-11-{d:02d}T10:00:00Z") for d in range(1, 6)]}
    a = T.evaluar_setups(state)["A"]
    assert a["criterio"] == "expectativa_r_neto" and a["acierto_equilibrio"] == pytest.approx((1 + 0.18) / 4, abs=1e-3)
