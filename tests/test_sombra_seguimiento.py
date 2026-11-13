"""Seguimiento de cada operación virtual de la sombra: estados, R actual/final y trayectoria."""
import sombra_seguimiento as S

T0 = 1_800_000_000
PASO = 300


def _velas(precios, t0=T0):
    """Velas de 5 min con open=close anterior y mechas mínimas, a partir de una lista de cierres."""
    out, prev = [], precios[0]
    for i, p in enumerate(precios):
        out.append([t0 + i * PASO, prev, max(prev, p), min(prev, p), p])
        prev = p
    return out


def _senal(side="long", entry=100.0, stop=99.0, target=103.0):
    return {"symbol": "SOLUSDT", "side": side, "ts": T0, "entry": entry, "stop": stop, "target": target}


def _hasta(velas, n):
    """`ahora` justo cuando terminó la vela n-1."""
    return velas[n - 1][0] + PASO


def test_esperando_entrada_mientras_la_orden_vale():
    v = _velas([101.0] * 20)
    r = S.seguir(_senal(), v, _hasta(v, 20))
    assert r["estado"] == "esperando_entrada" and r["r"] is None


def test_no_lleno_cuando_vence_la_ventana():
    v = _velas([101.0] * 60)                       # 5 h sin tocar 100
    r = S.seguir(_senal(), v, T0 + 5 * 3600)
    assert r["estado"] == "no_lleno" and r["r"] == 0.0


def test_objetivo_cierra_con_mas_de_dos_r_neto_de_costos():
    v = _velas([100.5, 100.0, 101.0, 102.0, 103.5, 103.0])
    r = S.seguir(_senal(), v, _hasta(v, 6))
    assert r["estado"] == "cerrada" and r["resultado"] == "objetivo"
    assert 2.5 < r["r"] < 3.0                       # +3R menos costos
    assert r["mfe_r"] >= 3.0 and r["t_cierre"] is not None


def test_stop_cierra_cerca_de_menos_uno():
    v = _velas([100.5, 100.0, 99.5, 98.9, 99.0])
    r = S.seguir(_senal(), v, _hasta(v, 5))
    assert r["estado"] == "cerrada" and r["resultado"] == "stop"
    assert -1.3 < r["r"] < -1.0 and r["mae_r"] <= -1.0


def test_en_curso_muestra_el_r_de_mercado_y_no_cierra():
    v = _velas([100.5, 100.0, 100.5, 101.0, 101.5])
    r = S.seguir(_senal(), v, _hasta(v, 5))
    assert r["estado"] == "en_curso" and r["resultado"] is None and r["t_cierre"] is None
    assert 1.0 < r["r"] < 1.6                       # ~+1,5R antes de costos
    assert r["trayectoria"][-1][1] > 1.0 and r["detalle"]


def test_la_vela_en_formacion_no_cuenta():
    v = _velas([100.5, 100.0, 101.0, 105.0])        # la última vela todavía no cerró
    r = S.seguir(_senal(), v, v[-1][0] + 60)
    assert r["resultado"] != "objetivo"


def test_short_simetrico():
    v = _velas([99.5, 100.0, 99.0, 98.0, 96.5])
    r = S.seguir(_senal("short", 100.0, 101.0, 97.0), v, _hasta(v, 5))
    assert r["estado"] == "cerrada" and r["resultado"] == "objetivo" and r["r"] > 2.5


def test_cierra_por_tiempo_al_cumplirse_el_horizonte():
    n = 72 * 12 + 20
    v = _velas([100.5, 100.0] + [100.4] * (n - 2))
    r = S.seguir(_senal(), v, _hasta(v, n))
    assert r["estado"] == "cerrada" and r["resultado"] == "tiempo"


def test_senal_invalida_se_descarta_con_motivo():
    v = _velas([100.0] * 10)
    r = S.seguir(_senal(target=99.0), v, _hasta(v, 10))
    assert r["estado"] == "descartada" and "inválida" in r["detalle"]


def test_trayectoria_empieza_en_cero_y_sube_en_el_tiempo():
    v = _velas([100.5, 100.0] + [100.0 + 0.01 * i for i in range(1, 200)])
    r = S.seguir(_senal(), v, _hasta(v, 201))
    horas = [p[0] for p in r["trayectoria"]]
    assert horas[0] == 0.0 and horas == sorted(horas) and len(horas) <= S.PUNTOS_MAX + 1


def test_los_costos_extra_restan_r():
    v = _velas([100.5, 100.0, 101.0, 103.5, 103.0])
    sin = S.seguir(_senal(), v, _hasta(v, 5))["r"]
    con = S.seguir(_senal(), v, _hasta(v, 5), {"extra_salida_pb": 30.0})["r"]
    assert con < sin


def test_seguir_todas_ordena_lo_mas_nuevo_primero():
    v = _velas([100.5, 100.0, 101.0])
    a, b = _senal(), dict(_senal(), ts=T0 + 600, symbol="ZECUSDT")
    out = S.seguir_todas([a, b], {"SOLUSDT": v, "ZECUSDT": v}, _hasta(v, 3), lambda s: {})
    assert [o["symbol"] for o in out] == ["ZECUSDT", "SOLUSDT"]
