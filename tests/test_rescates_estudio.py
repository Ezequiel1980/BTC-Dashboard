"""Fase 14: el estudio detecta una señal sembrada, no inventa una donde no la hay, no mira el futuro y no abre la reserva sin motivo."""
import json
from datetime import date, timedelta

import numpy as np
import pytest

import rescates_estudio as E


def _snap(n_dias=2500, semilla=1, senal_sembrada=0.0, inicio=date(2018, 9, 1)):
    """Datos sintéticos: rescates con ruido y precio con caminata aleatoria. `senal_sembrada` > 0 hace que los rescates
    ALTOS de una semana precedan retornos BAJOS de la siguiente (lo que la hipótesis afirma)."""
    rng = np.random.default_rng(semilla)
    fechas = [inicio + timedelta(days=i) for i in range(n_dias)]
    circ = [1e9 * (1 + i / 300) for i in range(n_dias)]
    base = rng.lognormal(0, 0.5, n_dias)
    redeem = [float(b * c * 0.001) for b, c in zip(base, circ)]
    ret = rng.normal(0, 0.012, n_dias)
    if senal_sembrada:
        for i in range(14, n_dias):
            if fechas[i].weekday() == 0:                                  # lunes: el retorno de la semana depende de la anterior
                exceso = np.mean(base[i - 7:i]) - np.mean(base[max(0, i - 400):i])
                ret[i:i + 7] -= senal_sembrada * exceso / 7
    cierre = 20000 * np.exp(np.cumsum(ret))
    return {"fechas": [f.isoformat() for f in fechas], "usdc_redeem": redeem, "btc_cierre": [float(c) for c in cierre],
            "usdc_circulante": circ}


def test_la_prueba_detecta_una_relacion_negativa_sembrada():
    s = E.construir_semanas(_snap(senal_sembrada=3.0))
    r = E.pruebas(E.muestra(s, E.INICIO_DESARROLLO, E.FIN_DESARROLLO))
    assert r["A"]["rho"] < -0.15 and r["A"]["p"] <= E.ALFA, r
    assert "A" in E.sobrevivientes(r)


def test_sin_senal_no_aparece_una_relacion_significativa_ni_se_abre_la_reserva():
    hits = 0
    for semilla in range(6):
        out = E.estudiar(E.construir_semanas(_snap(semilla=semilla)))
        hits += bool(out["desarrollo"]["sobrevivientes"])
        if not out["desarrollo"]["sobrevivientes"]:
            assert out["reserva"] is None, "sin sobrevivientes la reserva NO se calcula"
    assert hits <= 1, "con 3 pruebas al 1,67% por prueba, lo normal es no tener ningún falso positivo"


def test_una_relacion_positiva_no_sobrevive_y_no_se_invierte():
    s = E.construir_semanas(_snap(senal_sembrada=-3.0))                    # rescates altos -> retornos ALTOS
    r = E.pruebas(E.muestra(s, E.INICIO_DESARROLLO, E.FIN_DESARROLLO))
    assert r["A"]["rho"] > 0 and E.sobrevivientes(r) == []
    assert r["A"]["p_positivo"] <= E.ALFA                                   # se informa, pero no cuenta como sobreviviente


def test_la_reserva_se_abre_solo_con_un_sobreviviente_y_solo_para_esas_pruebas():
    out = E.estudiar(E.construir_semanas(_snap(senal_sembrada=3.0)))
    assert out["desarrollo"]["sobrevivientes"] and out["reserva"]["abierta"]
    assert set(out["reserva"]["pruebas"]) == set(out["desarrollo"]["sobrevivientes"])


def test_la_senal_no_mira_el_futuro():
    snap = _snap(senal_sembrada=3.0)
    completo = E.construir_semanas(snap)
    corte = date(2022, 6, 5)
    cortado = {k: v[: snap["fechas"].index(corte.isoformat()) + 1] for k, v in snap.items()}
    parcial = E.construir_semanas(cortado)
    por_dia = {s["domingo"]: s for s in completo}
    comparadas = 0
    for s in parcial:
        o = por_dia[s["domingo"]]
        assert s["tasa"] == o["tasa"] and s["z"] == o["z"] and s["r"] == o["r"], "z, tasa y r no pueden depender de datos posteriores"
        comparadas += 1
    assert comparadas > 150


def test_la_tasa_usa_el_circulante_del_domingo_anterior_y_semanas_completas():
    snap = _snap(n_dias=30)
    snap["usdc_redeem"] = [10.0] * 30
    snap["usdc_circulante"] = [float(i + 1) for i in range(30)]
    s = E.construir_semanas(snap)
    primero = s[0]
    i = snap["fechas"].index(primero["domingo"].isoformat())
    assert primero["tasa"] == pytest.approx(70.0 / snap["usdc_circulante"][i - 7])
    assert all(x["domingo"].weekday() == 6 for x in s) and (primero["domingo"] - date.fromisoformat(snap["fechas"][0])).days >= 7


def test_z_pide_52_semanas_previas():
    s = E.construir_semanas(_snap())
    assert all(x["z"] is None for x in s[:E.VENTANA]) and s[E.VENTANA]["z"] is not None


def test_spearman_empates_y_p_circular():
    assert E.spearman(np.array([1, 2, 3, 4.0]), np.array([1, 2, 3, 4.0])) == pytest.approx(1.0)
    assert E.spearman(np.array([1, 1, 1, 1.0]), np.array([1, 2, 3, 4.0])) == 0.0
    a = np.arange(60.0)
    r = E.p_circular(a, -a)
    assert r["rho"] == pytest.approx(-1.0) and r["desplazamientos"] == 60 - 2 * E.DESPLAZAMIENTO_MIN + 1
    assert r["p"] == pytest.approx(1 / (1 + r["desplazamientos"]), abs=1e-4)


def test_el_residuo_quita_lo_que_explica_el_precio_de_la_misma_semana():
    rng = np.random.default_rng(0)
    r = rng.normal(0, 1, 500)
    z = -2.0 * r + rng.normal(0, 0.1, 500)
    e = E.residuo(z, r)
    assert abs(np.corrcoef(e, r)[0, 1]) < 0.02


def test_con_una_huella_distinta_el_estudio_se_niega(tmp_path):
    ruta, huella = tmp_path / "s.json", tmp_path / "h"
    ruta.write_text(json.dumps(_snap(n_dias=30)), encoding="utf-8")
    huella.write_text("0" * 64)
    with pytest.raises(SystemExit, match="no se corre"):
        E.cargar_snapshot(ruta, huella)
    huella.write_text(E.huella_de(json.loads(ruta.read_text(encoding="utf-8"))))
    assert E.cargar_snapshot(ruta, huella)["fechas"][0] == "2018-09-01"


def test_el_snapshot_congelado_del_repositorio_coincide_con_su_huella():
    snap = E.cargar_snapshot()                                              # lanza si alguien lo modificó
    assert snap["fechas"][0] == "2018-09-01" and len(snap["fechas"]) == len(snap["usdc_circulante"])
