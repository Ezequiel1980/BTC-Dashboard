"""
Fase 20: el reproductor de V4 (break-even con costos tras 4 cierres de 15m en ganancia) tiene que contar bien antes de que sus números decidan algo.
Todo sobre velas sintéticas con la respuesta conocida, más la comprobación de que B0 es EXACTAMENTE el reproductor de la Fase 8.
"""
import gzip
import json
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import gestion_salidas_test as G  # noqa: E402
import gestion_salidas_v4 as V  # noqa: E402

LONG = {"symbol": "BTCUSDT", "side": "long", "ts": 0, "entry": 100.0, "stop": 99.5, "target": 101.5}       # stop 0,5%, R:R 3
SHORT = {"symbol": "BTCUSDT", "side": "short", "ts": 0, "entry": 100.0, "stop": 100.5, "target": 98.5}
COSTO_R = 7.5 / 1e4 / 0.005          # 0,15R con stop de 0,5%
BE_LONG = 100.0 * 1.00075
BE_SHORT = 100.0 * (1 - 0.00075)


def v(t, hi, lo, cl=None):
    return [t, (hi + lo) / 2, hi, lo, cl if cl is not None else (hi + lo) / 2]


def cuarto(t0, cierre, hi=None, lo=None, plano=None):
    """Una vela de 15m (3 de 5m) que arranca en t0 (múltiplo de 900) y cierra en `cierre`."""
    hi = hi if hi is not None else max(cierre, 100.2) + 0.05
    lo = lo if lo is not None else min(cierre, 100.2) - 0.05
    return [v(t0, hi, lo), v(t0 + 300, hi, lo), v(t0 + 600, hi, lo, cl=cierre)]


def lleno_long():
    """Velas que llenan el long en la primera vela de 5m (t=0) y completan la vela de 15m del llenado."""
    return [v(0, 100.3, 99.9), v(300, 100.3, 99.9), v(600, 100.3, 99.9, cl=100.1)]


# --- B0 es la regla de hoy -------------------------------------------------

def test_b0_da_exactamente_lo_mismo_que_el_reproductor_de_la_fase_8():
    rng = random.Random(7)
    for lado in ("long", "short"):
        for _ in range(150):
            p, velas = 100.0, []
            for i in range(900):
                p *= 1 + rng.gauss(0, 0.0012)
                velas.append(v(300 * i, p * 1.0006, p * 0.9994, cl=p))
            sg = {"symbol": "X", "side": lado, "ts": 0, "entry": 100.0,
                  "stop": 99.5 if lado == "long" else 100.5, "target": 101.5 if lado == "long" else 98.5}
            a, b = G.simular(sg, velas, "B0"), V.simular(sg, velas, "B0")
            assert a["llenado"] == b["llenado"]
            assert a["r"] == pytest.approx(b["r"], abs=1e-12)


# --- V4: la racha ----------------------------------------------------------

def test_cuatro_cierres_en_ganancia_arman_el_break_even_y_sale_en_cero_neto():
    velas = lleno_long()
    for k in range(4):
        velas += cuarto(900 * (k + 1), 100.4)
    velas += [v(900 * 5, 100.4, 100.0)]                    # vuelve a la entrada: salta el stop de break-even
    r = V.simular(LONG, velas, "V4")
    assert r["motivo"] == "break-even" and r["armado"]
    assert r["r"] == pytest.approx(0.0, abs=1e-9)          # +0,15R de precio - 0,15R de costos


def test_tres_cierres_no_alcanzan():
    velas = lleno_long()
    for k in range(3):
        velas += cuarto(900 * (k + 1), 100.4)
    velas += [v(900 * 4, 100.3, 99.4)]                      # cae hasta el stop original
    r = V.simular(LONG, velas, "V4")
    assert r["motivo"] == "stop" and not r["armado"]
    assert r["r"] == pytest.approx(-1 - COSTO_R, abs=1e-9)


def test_un_cierre_fuera_de_ganancia_pone_la_cuenta_en_cero():
    velas = lleno_long()
    for k, c in enumerate((100.4, 100.4, 100.4, 99.9, 100.4, 100.4, 100.4)):     # tres, uno en contra, tres
        velas += cuarto(900 * (k + 1), c)
    velas += [v(900 * 8, 100.3, 99.4)]
    r = V.simular(LONG, velas, "V4")
    assert not r["armado"] and r["motivo"] == "stop"


def test_la_vela_de_15m_donde_se_llena_no_cuenta():
    # llena en la segunda vela de 5m (t=300) de la vela de 15m [0, 900): esa vela de 15m NO entra en la cuenta
    velas = [v(0, 100.6, 100.4), v(300, 100.3, 99.9), v(600, 100.3, 99.9, cl=100.4)]
    for k in range(3):
        velas += cuarto(900 * (k + 1), 100.4)
    velas += [v(900 * 4, 100.3, 99.4)]
    r = V.simular(LONG, velas, "V4")
    assert r["llenado"] and not r["armado"] and r["motivo"] == "stop"      # con 4 contadas se habría armado


def test_no_se_arma_si_el_cierre_esta_antes_del_nivel_de_break_even():
    velas = lleno_long()
    for k in range(4):
        velas += cuarto(900 * (k + 1), 100.04)             # en ganancia (> 100) pero por debajo de 100,075
    velas += [v(900 * 5, 100.3, 99.4)]
    r = V.simular(LONG, velas, "V4")
    assert not r["armado"] and r["motivo"] == "stop"
    # si el quinto cierre sí supera el nivel, la racha sigue y se arma en ese
    velas2 = lleno_long()
    for k, c in enumerate((100.04, 100.04, 100.04, 100.04, 100.2)):
        velas2 += cuarto(900 * (k + 1), c)
    velas2 += [v(900 * 6, 100.3, 99.9)]
    r2 = V.simular(LONG, velas2, "V4")
    assert r2["armado"] and r2["motivo"] == "break-even"


def test_el_stop_nuevo_rige_desde_la_vela_siguiente_a_la_que_completo_la_racha():
    velas = lleno_long()
    for k in range(3):
        velas += cuarto(900 * (k + 1), 100.4)
    # la cuarta vela de 15m cierra en ganancia, pero su última vela de 5m perfora 100,075 hacia abajo (sin tocar el stop original)
    velas += [v(3600, 100.5, 100.2), v(3900, 100.5, 100.2), v(4200, 100.5, 99.8, cl=100.4)]
    velas += [v(4500, 100.3, 100.2)]                         # y la siguiente ya tiene el stop nuevo: low 100,2 > 100,075, no salta
    velas += [v(4800, 100.3, 100.0)]                         # ésta sí
    r = V.simular(LONG, velas, "V4")
    assert r["armado"] and r["motivo"] == "break-even" and r["t_salida"] == 4800


def test_despues_de_armar_el_objetivo_sigue_valiendo():
    velas = lleno_long()
    for k in range(4):
        velas += cuarto(900 * (k + 1), 100.4)
    velas += [v(900 * 5, 101.6, 100.3)]
    r = V.simular(LONG, velas, "V4")
    assert r["motivo"] == "objetivo" and r["r"] == pytest.approx(3 - COSTO_R, abs=1e-9)


def test_stop_y_objetivo_en_la_misma_vela_cuenta_el_stop_primero_tambien_con_v4():
    velas = lleno_long()
    for k in range(4):
        velas += cuarto(900 * (k + 1), 100.4)
    velas += [v(900 * 5, 101.6, 99.9)]                      # toca el stop de break-even y el objetivo a la vez
    r = V.simular(LONG, velas, "V4")
    assert r["motivo"] == "break-even"


def test_short_es_el_espejo():
    velas = [v(0, 100.1, 99.7), v(300, 100.1, 99.7), v(600, 100.1, 99.7, cl=99.9)]
    for k in range(4):
        velas += cuarto(900 * (k + 1), 99.6, hi=99.8, lo=99.5)
    velas += [v(900 * 5, 100.0, 99.6)]                      # sube a la entrada: salta el stop de break-even
    r = V.simular(SHORT, velas, "V4")
    assert r["armado"] and r["motivo"] == "break-even"
    assert r["r"] == pytest.approx(0.0, abs=1e-9)


def test_b0_y_v4_coinciden_si_la_racha_nunca_se_completa():
    velas = lleno_long() + [v(900, 100.2, 100.1), v(1200, 100.2, 99.4)]
    assert V.simular(LONG, velas, "B0")["r"] == pytest.approx(V.simular(LONG, velas, "V4")["r"], abs=1e-12)


def test_regla_desconocida_y_orden_sin_llenar():
    with pytest.raises(ValueError):
        V.simular(LONG, lleno_long(), "M15")
    assert V.simular(LONG, [v(0, 101, 100.5)] * 5, "V4")["motivo"] == "no se llenó"


# --- evaluación y datos ----------------------------------------------------

def test_las_cinco_condiciones():
    dias = [f"2026-11-{d:02d}" for d in range(1, 31) for _ in range(2)]
    base = [-0.1] * len(dias)
    mejor = [x + 0.3 for x in base]
    ev = V.evaluar({"B0": base, "V4": mejor}, [x - 0.05 for x in mejor], dias)
    assert ev["pasa"] and ev["dif_media"] == pytest.approx(0.3)
    peor = V.evaluar({"B0": base, "V4": [x + 0.02 for x in base]}, [x for x in base], dias)
    assert not peor["pasa"] and not peor["condiciones"]["1_dif>=+0.15R"]


def test_costo_doble_tiene_que_seguir_siendo_positivo():
    dias = [f"2026-11-{d:02d}" for d in range(1, 31) for _ in range(2)]
    base = [-0.5] * len(dias)
    v4 = [x + 0.6 for x in base]                              # +0,1 neto
    ev = V.evaluar({"B0": base, "V4": v4}, [-0.02] * len(dias), dias)
    assert not ev["condiciones"]["5_r_medio>0_con_costo_x2"] and not ev["pasa"]


def test_leer_decisiones_une_archivos_y_quita_duplicados(tmp_path):
    fila = {"ts": "2026-11-01T00:00:00Z", "symbol": "BTCUSDT", "side": "long", "setup": "A", "entry": 1.0, "stop": 0.9, "rr": 3}
    otra = dict(fila, ts="2026-11-02T00:00:00Z")
    (tmp_path / "a.jsonl").write_text(json.dumps(fila) + "\n" + json.dumps(otra) + "\n", encoding="utf-8")
    with gzip.open(tmp_path / "b.jsonl.gz", "wt", encoding="utf-8") as fh:
        fh.write(json.dumps(fila) + "\n")
    assert len(V.leer_decisiones([tmp_path / "a.jsonl", tmp_path / "b.jsonl.gz"])) == 2


# --- Fase 20b: la misma regla con velas de 5 minutos ------------------------

def lleno_5m(cierre=100.1):
    return [v(0, 100.3, 99.9, cl=cierre)]                          # se llena en la primera vela de 5m


def test_5m_cuatro_cierres_en_ganancia_arman_y_salen_en_cero_neto():
    velas = lleno_5m() + [v(300 * k, 100.5, 100.2, cl=100.4) for k in range(1, 5)]
    velas += [v(1500, 100.4, 100.0)]                               # vuelve a la entrada
    r = V.simular(LONG, velas, "V4_5m")
    assert r["armado"] and r["motivo"] == "break-even" and r["t_salida"] == 1500 and r["t_armado"] == 1500
    assert r["r"] == pytest.approx(0.0, abs=1e-9)


def test_5m_arma_antes_que_la_de_15m():
    velas = lleno_5m() + [v(300 * k, 100.5, 100.2, cl=100.4) for k in range(1, 5)] + [v(1500, 100.4, 100.0)]
    assert V.simular(LONG, velas, "V4_5m")["motivo"] == "break-even"
    assert V.simular(LONG, velas, "V4")["motivo"] != "break-even"        # a los 20 min la de 15m todavía no tiene 4 cuartos de hora


def test_5m_tres_no_alcanzan_y_un_cierre_en_contra_reinicia():
    velas = lleno_5m() + [v(300 * k, 100.5, 100.2, cl=100.4) for k in range(1, 4)] + [v(1200, 100.4, 99.8, cl=99.9)]
    velas += [v(300 * k, 100.5, 100.2, cl=100.4) for k in range(5, 8)] + [v(2400, 100.3, 99.4)]
    r = V.simular(LONG, velas, "V4_5m")
    assert not r["armado"] and r["motivo"] == "stop"


def test_5m_la_vela_del_llenado_no_cuenta():
    velas = lleno_5m(cierre=100.4) + [v(300 * k, 100.5, 100.2, cl=100.4) for k in range(1, 4)] + [v(1200, 100.3, 99.4)]
    r = V.simular(LONG, velas, "V4_5m")                               # con la del llenado serían 4; sin ella, 3
    assert r["llenado"] and not r["armado"] and r["motivo"] == "stop"


def test_5m_no_se_arma_si_el_cierre_esta_antes_del_nivel():
    velas = lleno_5m() + [v(300 * k, 100.1, 100.0, cl=100.04) for k in range(1, 6)] + [v(1800, 100.3, 99.4)]
    r = V.simular(LONG, velas, "V4_5m")
    assert not r["armado"] and r["motivo"] == "stop"


def test_5m_el_stop_nuevo_rige_desde_la_vela_siguiente():
    velas = lleno_5m() + [v(300 * k, 100.5, 100.2, cl=100.4) for k in range(1, 4)]
    velas += [v(1200, 100.5, 99.8, cl=100.4)]                         # completa la racha; su mínimo 99,8 no toca el stop original (99,5)
    velas += [v(1500, 100.3, 100.2), v(1800, 100.3, 100.0)]
    r = V.simular(LONG, velas, "V4_5m")
    assert r["armado"] and r["motivo"] == "break-even" and r["t_salida"] == 1800


def test_5m_short_es_el_espejo():
    velas = [v(0, 100.1, 99.7, cl=99.9)] + [v(300 * k, 99.8, 99.5, cl=99.6) for k in range(1, 5)] + [v(1500, 100.0, 99.6)]
    r = V.simular(SHORT, velas, "V4_5m")
    assert r["armado"] and r["motivo"] == "break-even" and r["r"] == pytest.approx(0.0, abs=1e-9)


def test_regla_5m_sin_racha_coincide_con_b0():
    velas = lleno_5m() + [v(300, 100.2, 100.1), v(600, 100.2, 99.4)]
    assert V.simular(LONG, velas, "B0")["r"] == pytest.approx(V.simular(LONG, velas, "V4_5m")["r"], abs=1e-12)


# --- Fase 20c: break-even por excursión a favor (en R) ----------------------
# LONG: entrada 100, stop 99,5 (riesgo 0,5), objetivo 101,5. K1.0 arma al llegar a 100,5; el stop nuevo es 100,075.

def test_k_arma_al_alcanzar_la_excursion_y_sale_en_cero_neto():
    velas = [v(0, 100.3, 99.9), v(300, 100.6, 100.2, cl=100.3), v(600, 100.4, 100.0)]
    r = V.simular(LONG, velas, "K1.0")
    assert r["armado"] and r["motivo"] == "break-even" and r["t_salida"] == 600
    assert r["r"] == pytest.approx(0.0, abs=1e-9)


def test_k_no_arma_si_no_llega_a_la_excursion():
    velas = [v(0, 100.3, 99.9), v(300, 100.45, 100.2, cl=100.4), v(600, 100.4, 99.4)]
    r = V.simular(LONG, velas, "K1.0")
    assert not r["armado"] and r["motivo"] == "stop"
    assert r["r"] == pytest.approx(-1 - COSTO_R, abs=1e-9)


def test_k_no_coloca_un_stop_del_lado_equivocado():
    # llega a 100,6 (> 100,5) pero CIERRA en 100,0, por debajo del nivel 100,075: no se arma en esa vela; sí en la primera que cierre más allá
    velas = [v(0, 100.3, 99.9), v(300, 100.6, 100.0, cl=100.0), v(600, 100.3, 100.1, cl=100.2), v(900, 100.2, 100.0)]
    r = V.simular(LONG, velas, "K1.0")
    assert r["armado"] and r["t_armado"] == 900 and r["motivo"] == "break-even" and r["t_salida"] == 900


def test_k_el_stop_nuevo_rige_desde_la_vela_siguiente_y_el_objetivo_sigue_valiendo():
    velas = [v(0, 100.3, 99.9), v(300, 100.6, 99.8, cl=100.4), v(600, 101.6, 100.3)]       # el 99,8 no toca el stop original (99,5)
    r = V.simular(LONG, velas, "K1.0")
    assert r["armado"] and r["motivo"] == "objetivo" and r["r"] == pytest.approx(3 - COSTO_R, abs=1e-9)


def test_k_stop_primero_en_la_misma_vela():
    velas = [v(0, 100.3, 99.9), v(300, 100.6, 100.2, cl=100.3), v(600, 101.6, 100.0)]     # toca el stop nuevo y el objetivo a la vez
    assert V.simular(LONG, velas, "K1.0")["motivo"] == "break-even"


def test_k_short_es_el_espejo():
    velas = [v(0, 100.1, 99.7), v(300, 99.8, 99.4, cl=99.7), v(600, 100.0, 99.6)]         # llega a 99,5 (1R) y vuelve a 100,0
    r = V.simular(SHORT, velas, "K1.0")
    assert r["armado"] and r["motivo"] == "break-even" and r["r"] == pytest.approx(0.0, abs=1e-9)


def test_k_mas_alto_cuesta_menos_pero_protege_menos():
    velas = [v(0, 100.3, 99.9), v(300, 100.6, 100.2, cl=100.3), v(600, 100.4, 100.0), v(900, 100.3, 99.4)]
    assert V.simular(LONG, velas, "K0.5")["motivo"] == "break-even"
    assert V.simular(LONG, velas, "K1.0")["motivo"] == "break-even"
    assert V.simular(LONG, velas, "K1.5")["motivo"] == "stop"                               # nunca llegó a 1,5R: sigue con el stop original


def test_mfe_y_horas():
    velas = [v(0, 100.3, 99.9), v(300, 100.5, 100.2), v(600, 100.9, 100.3), v(900, 100.4, 99.4)]
    r = V.simular(LONG, velas, "B0")
    assert r["motivo"] == "stop" and r["mfe_R"] == pytest.approx(1.8, abs=1e-9)           # 100,9 = +1,8R; la vela del stop no cuenta
    assert r["horas"] == pytest.approx(900 / 3600)
    rt = V.simular(LONG, [v(0, 100.3, 99.9), v(300, 101.6, 100.2)], "B0")
    assert rt["motivo"] == "objetivo" and rt["mfe_R"] == pytest.approx(3.0, abs=1e-9)


def test_k_con_valor_invalido_y_b0_igual_que_antes():
    with pytest.raises(ValueError):
        V.simular(LONG, lleno_long(), "Kxx")
    assert V.k_de("K1.5") == 1.5 and V.k_de("V4") is None and V.k_de("B0") is None
