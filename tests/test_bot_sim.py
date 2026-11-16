"""bot_sim: el simulador único del bot LIVE (límite 4 h, llena sólo si ATRAVIESA, stop primero, SIN cierre por tiempo, R neto con costos_r)."""
import pytest

import bot_sim as B
from signals import costos_r

T0 = 1_700_000_000 // 60 * 60 + 30            # una orden colocada a mitad de un minuto


def _v(minuto, hi, lo):
    t = T0 // 60 * 60 + minuto * 60
    return [t, (hi + lo) / 2, hi, lo, (hi + lo) / 2]


def _serie(n, base=(100.0, 99.0), cambios=None):
    cambios = cambios or {}
    return [_v(m, *cambios.get(m, base)) for m in range(n)]


def _sg(side="short", entry=101.0, stop=102.0, target=98.0):
    return {"symbol": "X", "side": side, "ts": T0, "entry": entry, "stop": stop, "target": target}


def test_un_corto_se_llena_solo_si_el_precio_atraviesa_el_nivel_no_si_lo_toca():
    solo_toca = _serie(30, cambios={5: (101.0, 99.0)})                    # el máximo es EXACTAMENTE la entrada
    assert B.simular(_sg(), solo_toca, ahora=T0 + 3600)["estado"] == "pendiente_entrada"
    atraviesa = _serie(30, cambios={5: (101.01, 99.0)})
    assert B.simular(_sg(), atraviesa, ahora=T0 + 3600)["estado"] == "abierta"


def test_un_largo_se_llena_solo_si_el_minimo_es_menor_a_la_entrada():
    sg = _sg("long", entry=99.0, stop=98.0, target=102.0)
    assert B.simular(sg, _serie(30, cambios={5: (100.0, 99.0)}), T0 + 3600)["estado"] == "pendiente_entrada"
    assert B.simular(sg, _serie(30, cambios={5: (100.0, 98.99)}), T0 + 3600)["estado"] == "abierta"


def test_la_vela_en_la_que_se_coloco_la_orden_cuenta():
    # la orden se coloca a los 30 s del minuto 0; el máximo de ese minuto ya cruza la entrada
    r = B.simular(_sg(), _serie(30, cambios={0: (101.5, 99.0)}), T0 + 3600)
    assert r["estado"] == "abierta" and r["t_fill"] == T0 // 60 * 60


def test_la_orden_vence_a_las_4_horas_y_queda_no_llenada():
    velas = _serie(5 * 60, cambios={})                                    # nunca cruza
    assert B.simular(_sg(), velas, T0 + 5 * 3600)["estado"] == "no_llenada"
    tarde = _serie(5 * 60, cambios={4 * 60 + 10: (102.0, 99.0)})          # cruza 10 min DESPUÉS de vencer
    assert B.simular(_sg(), tarde, T0 + 5 * 3600)["estado"] == "no_llenada"


def test_stop_primero_dentro_de_una_misma_vela_y_r_neto_con_la_definicion_del_bot():
    velas = _serie(40, cambios={5: (101.5, 99.0), 6: (102.5, 97.0)})     # llena en el minuto 5; en el 6 toca stop y objetivo
    r = B.simular(_sg(), velas, T0 + 7200)
    assert r["estado"] == "cerrada" and r["salida"] == "stop" and r["r_bruto"] == pytest.approx(-1.0)
    esperado = costos_r.a_neto(-1.0, 101.0, 102.0, 1.0)["r_multiple"]
    assert r["r_neto"] == pytest.approx(esperado) and r["r_neto"] < -1.0


def test_el_objetivo_paga_comisiones_pero_no_deslizamiento():
    velas = _serie(40, cambios={5: (101.5, 99.0), 8: (100.0, 97.9)})
    r = B.simular(_sg(), velas, T0 + 7200)
    assert r["salida"] == "objetivo" and r["r_bruto"] == pytest.approx(3.0)
    assert r["r_neto"] == pytest.approx(costos_r.a_neto(3.0, 101.0, 102.0, 0.0)["r_multiple"])


def test_sin_cierre_por_tiempo_una_posicion_abierta_queda_abierta_para_siempre():
    velas = _serie(60 * 24 * 10, cambios={5: (101.5, 99.0)})              # 10 días entre el stop y el objetivo, sin tocar ninguno
    r = B.simular(_sg(), velas, T0 + 11 * 86400)
    assert r["estado"] == "abierta" and "r_neto" not in r                  # pendiente: no cuenta


def test_solo_usa_velas_cerradas():
    velas = _serie(30, cambios={29: (101.5, 99.0)})                        # la vela 29 todavía no cerró a las T0+29min
    assert B.simular(_sg(), velas, T0 + 29 * 60)["estado"] == "pendiente_entrada"


def test_sin_velas_no_inventa():
    assert B.simular(_sg(), [], T0 + 3600)["estado"] == "sin_velas"


def test_la_validez_y_el_paso_son_los_del_bot_y_de_velas_de_un_minuto():
    assert B.VALIDEZ_H == 4 and B.PASO_S == 60
