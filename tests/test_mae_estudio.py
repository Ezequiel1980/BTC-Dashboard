"""Fase 16, parte B: el MAE se mide sólo con desarrollo, desde el llenado, con el extremo adverso de cada vela, y no inventa nada."""
import pytest

import mae_estudio as M

H = 3600
T0 = 1_700_000_000 // 300 * 300


def _velas(trazos, ini=T0, horas=80):
    """Velas de 5 min con [alto, bajo] por tramo {hora: (alto, bajo)}; el resto, quieto en 99,5."""
    out = []
    for k in range(horas * 12):
        t = ini + k * 300
        hi, lo = trazos.get(k // 12, (99.6, 99.4))
        out.append([t, (hi + lo) / 2, hi, lo, (hi + lo) / 2])
    return out


def _ev(side="short", entry=100.0, target=95.0, atr=0.01, ts=T0):
    return {"symbol": "X", "side": side, "ts": ts, "entry": entry, "stop": entry * 1.01, "target": target, "atr_pct": atr}


def test_el_mae_de_un_corto_es_el_maximo_por_encima_de_la_entrada_hasta_tocar_el_pool():
    # se llena en la hora 1 (alto 100), sube a 102 en la hora 2 (MAE 2%), toca 94,9 en la hora 6
    velas = _velas({1: (100.0, 99.6), 2: (102.0, 100.5), 6: (99.0, 94.9)})
    t = M.trayectoria(_ev(), velas, ahora=T0 + 100 * H)
    assert t["llego"] is True and t["mae_pct"] == pytest.approx(2.0) and t["mae_atr"] == pytest.approx(2.0)
    assert t["horas_hasta_toque"] == pytest.approx(6 - 1, abs=0.1)


def test_lo_que_pasa_despues_de_tocar_el_pool_no_cuenta():
    velas = _velas({1: (100.0, 99.6), 3: (99.0, 94.9), 5: (110.0, 100.0)})       # el 10% de la hora 5 es posterior al toque
    assert M.trayectoria(_ev(), velas, ahora=T0 + 100 * H)["mae_pct"] == pytest.approx(0.0)


def test_si_no_llega_al_pool_el_mae_abarca_las_72_horas():
    velas = _velas({1: (100.0, 99.6), 40: (103.0, 100.0)})
    t = M.trayectoria(_ev(), velas, ahora=T0 + 100 * H)
    assert t["llego"] is False and t["mae_pct"] == pytest.approx(3.0) and t["horas_hasta_toque"] is None


def test_un_largo_mide_hacia_abajo():
    velas = _velas({1: (100.4, 100.0), 2: (99.0, 97.0), 4: (106.0, 100.0)})
    t = M.trayectoria(_ev(side="long", entry=100.0, target=105.0), velas, ahora=T0 + 100 * H)
    assert t["llego"] is True and t["mae_pct"] == pytest.approx(3.0)


def test_sin_llenado_o_con_las_72_horas_incompletas_no_se_mide():
    assert M.trayectoria(_ev(), _velas({}), ahora=T0 + 100 * H) is None                       # nunca tocó 100
    velas = _velas({1: (100.0, 99.6)})
    assert M.trayectoria(_ev(), velas, ahora=T0 + 30 * H) == {"en_curso": True}               # hace 30 h: faltan 72


def test_percentiles_con_interpolacion_y_vacio():
    assert M.percentil([1, 2, 3, 4, 5], 50) == 3 and M.percentil([1, 2, 3, 4, 5], 90) == pytest.approx(4.6)
    assert M.percentil([], 50) is None


def test_el_funding_del_corto_cobra_si_la_tasa_es_positiva():
    tasas = [[T0 + 1 * H, 0.0001], [T0 + 9 * H, 0.0002], [T0 + 100 * H, 0.5]]              # la última cae fuera de la ventana
    assert M.funding_pb(tasas, T0, T0 + 72 * H, "short") == pytest.approx(-3.0)             # cobra 3 pb
    assert M.funding_pb(tasas, T0, T0 + 72 * H, "long") == pytest.approx(3.0)               # paga 3 pb


def test_resumen_separa_llegaron_de_no_llegaron_y_reporta_n():
    ms = [{"llego": True, "mae_pct": x, "mae_atr": x, "horas_hasta_toque": 5, "dist_pool_pct": 3} for x in (1, 2, 3, 4)] + \
         [{"llego": False, "mae_pct": 6.0, "mae_atr": 6.0, "horas_hasta_toque": None, "dist_pool_pct": 3}]
    r = M.resumen(ms)
    assert r["llegaron_al_pool"] == 4 and r["no_llegaron"] == 1 and r["tasa_de_llegada_a_72h"] == 0.8
    assert r["mae_pct"]["llegaron"]["n"] == 4 and r["mae_pct"]["llegaron"]["p50"] == pytest.approx(2.5)
    assert r["mae_pct"]["no_llegaron"]["p95"] == pytest.approx(6.0)
    assert r["fraccion_barrida_por_un_stop_en_cada_percentil"]["stop_en_p95_de_los_que_llegaron"]["fraccion_de_todos_los_eventos_con_mae_mayor"] == pytest.approx(0.4)   # el de MAE 4 y el que no llegó (6)


def test_costos_en_r_dividen_los_pb_por_la_distancia_del_stop():
    ms = [{"llego": True, "mae_pct": 2.0, "mae_atr": 2, "horas_hasta_toque": 5, "dist_pool_pct": 3}] * 4
    c = M.costos_en_r(ms, [-2.0, 4.0, 6.0])
    p = c["por_percentil_de_stop"]["p80"]
    assert p["stop_pct"] == 2.0 and p["comisiones_r"] == pytest.approx(7.5 / 200, abs=1e-3) and p["funding_r_mediano"] == pytest.approx(4.0 / 200, abs=1e-3)
    assert c["funding_72h_pb"]["mediana"] == 4.0


def test_la_reserva_no_se_mide():
    def fila(ts, sym="X"):
        return {"symbol": sym, "ts": ts, "setup": "A", "side": "short", "entry": 100.0, "stop": 101.0, "targets": [95.0], "rr": 5.0,
                "entry_type": "limit", "rechazos": [], "context": {"variantes": {"V1": True}, "nivel_objetivo": 95.0,
                                                                   "volatilidad": {"atr_pct": 0.5}}}
    filas = [fila("2026-11-12T10:00:00Z"), fila("2026-11-13T00:00:00Z", "Y"), fila("2026-11-14T10:00:00Z")]
    r = M.senales_de_desarrollo(filas)
    assert [s["symbol"] for s in r["senales"]] == ["X"] and r["filas_reserva_sin_abrir"] == 2
    assert r["senales"][0]["atr_pct"] == pytest.approx(0.005)
    filas[0]["rechazos"] = ["liquidez: spread"]
    assert M.senales_de_desarrollo(filas)["senales"] == []
