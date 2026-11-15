"""Fase 15: detecta una relación POSITIVA sembrada, no inventa una nula, no mira el futuro y no abre la reserva sin motivo."""
from datetime import date, timedelta

import numpy as np
import pytest

import emision_usdt_estudio as E


def _snap(n_dias=2600, semilla=1, sembrada=0.0, inicio=date(2017, 11, 29)):
    """Circulante con crecimiento semanal ruidoso y precio de caminata aleatoria. `sembrada` > 0: una emisión inusualmente
    ALTA de una semana precede un retorno ALTO de la siguiente (lo que afirma la hipótesis)."""
    rng = np.random.default_rng(semilla)
    fechas = [inicio + timedelta(days=i) for i in range(n_dias)]
    crec = rng.normal(0.003, 0.004, n_dias) / 7
    circ = 1e9 * np.cumprod(1 + crec)
    ret = rng.normal(0, 0.012, n_dias)
    if sembrada:
        for i in range(14, n_dias):
            if fechas[i].weekday() == 0:
                exceso = (crec[i - 7:i].sum() - 0.003) / 0.004
                ret[i:i + 7] += sembrada * 0.01 * exceso / 7
    return {"fechas": [f.isoformat() for f in fechas], "usdt_circulante": [float(c) for c in circ],
            "btc_cierre": [float(c) for c in 20000 * np.exp(np.cumsum(ret))]}


def test_detecta_una_relacion_positiva_sembrada():
    s = E.construir_semanas(_snap(sembrada=4.0))
    r = E.R.pruebas(E.R.muestra(s, E.INICIO_DESARROLLO, E.FIN_DESARROLLO))
    assert r["A"]["rho"] > 0.15 and r["A"]["p_positivo"] <= E.ALFA, r
    assert "A" in E.sobrevivientes(r)


def test_sin_senal_no_hay_sobrevivientes_y_la_reserva_queda_cerrada():
    hits = 0
    for semilla in range(6):
        out = E.estudiar(E.construir_semanas(_snap(semilla=semilla)))
        hits += bool(out["desarrollo"]["sobrevivientes"])
        if not out["desarrollo"]["sobrevivientes"]:
            assert out["reserva"] is None
    assert hits <= 1


def test_una_relacion_negativa_no_sobrevive_y_no_se_invierte():
    s = E.construir_semanas(_snap(sembrada=-4.0))
    r = E.R.pruebas(E.R.muestra(s, E.INICIO_DESARROLLO, E.FIN_DESARROLLO))
    assert r["A"]["rho"] < 0 and E.sobrevivientes(r) == []


def test_el_umbral_cuenta_las_seis_pruebas():
    assert E.ALFA == pytest.approx(0.05 / 6)


def test_la_reserva_se_abre_solo_con_un_sobreviviente():
    out = E.estudiar(E.construir_semanas(_snap(sembrada=4.0)))
    assert out["desarrollo"]["sobrevivientes"] and out["reserva"]["abierta"]
    assert set(out["reserva"]["pruebas"]) == set(out["desarrollo"]["sobrevivientes"])


def test_la_senal_no_mira_el_futuro():
    snap = _snap(sembrada=4.0)
    completo = {s["domingo"]: s for s in E.construir_semanas(snap)}
    corte = date(2022, 6, 5)
    k = snap["fechas"].index(corte.isoformat()) + 1
    parcial = E.construir_semanas({c: v[:k] for c, v in snap.items()})
    assert len(parcial) > 200
    for s in parcial:
        o = completo[s["domingo"]]
        assert s["tasa"] == o["tasa"] and s["z"] == o["z"] and s["r"] == o["r"]


def test_la_tasa_es_el_crecimiento_del_circulante_entre_domingos():
    snap = _snap(n_dias=40)
    snap["usdt_circulante"] = [100.0 + i for i in range(40)]
    s = E.construir_semanas(snap)[0]
    i = snap["fechas"].index(s["domingo"].isoformat())
    assert s["tasa"] == pytest.approx(snap["usdt_circulante"][i] / snap["usdt_circulante"][i - 7] - 1)
    assert s["domingo"].weekday() == 6


def test_el_snapshot_congelado_coincide_con_su_huella_y_empieza_en_2017():
    snap = E.cargar_snapshot()                                                 # lanza si alguien lo modificó
    assert snap["fechas"][0] == "2017-11-29" and len(snap["fechas"]) == len(snap["usdt_circulante"]) == len(snap["btc_cierre"])
