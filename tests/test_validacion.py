"""
Tests de validacion.py con series sintéticas donde la respuesta correcta se
conoce de antemano: ruido puro no tiene edge, una configuración con edge de
verdad sí. Un módulo que certifica backtests tiene que probarse contra casos
donde sabemos qué debería decir.

    python -m pytest tests/test_validacion.py -q
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import validacion as V  # noqa: E402


def ruido(t=1600, n=20, semilla=1):
    return np.random.default_rng(semilla).normal(0, 1, (t, n))


# ── PSR / DSR ──────────────────────────────────────────────────────────────

def test_psr_de_ruido_puro_ronda_la_mitad():
    """Sin edge, la probabilidad de que el Sharpe verdadero sea > 0 es ~0,5."""
    r = np.random.default_rng(3).normal(0, 1, 5000)
    assert 0.2 < V.psr(r) < 0.8


def test_psr_sube_con_el_largo_de_la_serie():
    """El mismo Sharpe sobre más observaciones es más creíble."""
    g = np.random.default_rng(4)
    corto = g.normal(0.1, 1, 60)
    largo = np.concatenate([corto] * 40)       # misma media y desvío, 40x más datos
    assert V.psr(largo) > V.psr(corto)


def test_dsr_con_un_solo_intento_es_el_psr_contra_cero():
    r = np.random.default_rng(5).normal(0.05, 1, 400)
    d = V.dsr(r, n_trials=1)
    assert d["sr0_por_azar"] == 0.0
    assert d["dsr"] == pytest.approx(V.psr(r, 0.0))


def test_dsr_cae_al_aumentar_los_intentos():
    """
    Lo central del DSR: el MISMO resultado vale menos si hubo que probar muchas
    cosas para encontrarlo.
    """
    r = np.random.default_rng(6).normal(0.08, 1, 500)
    valores = [V.dsr(r, n_trials=n)["dsr"] for n in (1, 5, 20, 100, 500)]
    assert all(a > b for a, b in zip(valores, valores[1:])), valores


def test_sr0_crece_con_los_intentos_y_con_la_varianza():
    assert V.sr0_esperado(100, 0.01) > V.sr0_esperado(10, 0.01)
    assert V.sr0_esperado(100, 0.04) > V.sr0_esperado(100, 0.01)
    assert V.sr0_esperado(1, 0.01) == 0.0


def test_el_mejor_de_ruido_no_pasa_el_dsr():
    """
    El caso que justifica todo el módulo: de 50 estrategias SIN edge, la mejor
    tiene un Sharpe lindo y el DSR tiene que desmentirlo.
    """
    m = ruido(t=1000, n=50, semilla=7)
    srs = m.mean(axis=0) / m.std(axis=0, ddof=1)
    mejor = int(np.argmax(srs))
    ingenuo = V.psr(m[:, mejor], 0.0)
    ajustado = V.dsr(m[:, mejor], n_trials=50, sharpes_trials=srs)["dsr"]
    assert ingenuo > 0.9          # se ve como un hallazgo...
    assert ajustado < 0.95        # ...y el DSR no lo avala


def test_un_edge_de_verdad_sobrevive_al_dsr():
    """Una configuración con Sharpe alto de verdad pasa aun con 20 intentos."""
    g = np.random.default_rng(8)
    r = g.normal(0.25, 1, 1500)
    assert V.dsr(r, n_trials=20)["dsr"] > 0.95


def test_min_trl_infinito_si_no_supera_la_referencia():
    r = np.random.default_rng(9).normal(-0.1, 1, 300)
    assert V.min_trl(r) == math.inf


def test_min_trl_es_menor_con_mas_sharpe():
    g = np.random.default_rng(10)
    flojo = g.normal(0.05, 1, 2000)
    fuerte = g.normal(0.30, 1, 2000)
    assert V.min_trl(fuerte) < V.min_trl(flojo)


def test_min_btl_crece_con_los_intentos():
    assert V.min_btl_anios(100, 1.0) > V.min_btl_anios(10, 1.0)
    # y baja si se exige un Sharpe mayor
    assert V.min_btl_anios(100, 2.0) < V.min_btl_anios(100, 1.0)


# ── PBO ────────────────────────────────────────────────────────────────────

def test_pbo_de_ruido_puro_ronda_la_mitad_en_promedio():
    """
    Sin edge en ninguna configuración, elegir la mejor es tirar una moneda.

    Se promedia sobre varios datasets porque UNO SOLO es muy ruidoso: medido,
    el PBO de ruido puro tiene un desvío de ~0,18 y un dataset suelto puede dar
    0,69 sin que haya ningún error. Con una sola semilla este test era frágil.
    """
    pbos = [V.pbo_cscv(ruido(t=1600, n=20, semilla=100 + i), s=16,
                       max_combos=1500)["pbo"] for i in range(15)]
    assert 0.40 < float(np.mean(pbos)) < 0.70, pbos
    # y la dispersión es real: confirma que un PBO suelto no se puede leer solo
    assert float(np.std(pbos)) > 0.05


def test_pbo_bajo_cuando_una_configuracion_es_buena_de_verdad():
    m = ruido(t=1600, n=20, semilla=12)
    m[:, 3] += 0.35                              # una con edge real y sostenido
    r = V.pbo_cscv(m, s=16)
    assert r["pbo"] < 0.15, r
    assert r["sr_oos_medio_del_elegido"] > 0


def test_pbo_no_detecta_un_edge_de_un_solo_tramo_y_el_corte_por_regimen_si():
    """
    LÍMITE DOCUMENTADO del PBO: una configuración que ganó sólo en el primer
    cuarto de la historia sale con PBO BAJO, y está bien calculado.

    Esos bloques caen a los dos lados de la partición; sólo en 495 de 12.870
    combinaciones (3,8%) quedan todos del lado de entrenamiento. Este es el caso
    de "el edge era la tendencia de octubre": lo atrapa el corte por régimen de
    `estres`, no el PBO.
    """
    m = ruido(t=1600, n=20, semilla=13)
    m[:400, 5] += 1.2
    assert V.pbo_cscv(m, s=16)["pbo"] < 0.25        # el PBO NO lo ve

    etiquetas = ["tramo-1"] * 400 + ["resto"] * 1200
    e = V.estres(m[:, 5], costo=0.0, etiquetas=etiquetas, n_boot=20)
    assert e["por_etiqueta"]["tramo-1"]["media"] > 1.0   # el corte SI lo ve
    assert abs(e["por_etiqueta"]["resto"]["media"]) < 0.2


def test_pbo_con_nulo_deja_al_ruido_dentro_de_su_propio_rango():
    """Una matriz de ruido no puede salir 'por debajo del nulo' de forma habitual."""
    veces = sum(V.pbo_con_nulo(ruido(t=1200, n=16, semilla=200 + i), s=16,
                               n_nulo=20, max_combos=800, semilla=i)["por_debajo_del_nulo"]
                for i in range(8))
    assert veces <= 2        # el p5 deja pasar ~5% de falsos positivos por construccion


def test_pbo_con_nulo_si_ve_un_edge_sostenido():
    m = ruido(t=1600, n=16, semilla=17)
    m[:, 2] += 0.35
    r = V.pbo_con_nulo(m, s=16, n_nulo=20, max_combos=1500, semilla=3)
    assert r["por_debajo_del_nulo"] is True, r
    assert r["pbo"] < r["nulo_p05"]


def test_pbo_exige_al_menos_dos_configuraciones():
    with pytest.raises(ValueError):
        V.pbo_cscv(np.zeros((100, 1)))


def test_pbo_con_configuraciones_constantes_no_revienta():
    """Una configuración sin operaciones (retorno 0 siempre) tiene desvío 0."""
    m = ruido(t=800, n=6, semilla=14)
    m[:, 0] = 0.0
    r = V.pbo_cscv(m, s=8)
    assert 0.0 <= r["pbo"] <= 1.0


def test_pbo_es_reproducible_con_semilla():
    m = ruido(t=1600, n=12, semilla=15)
    a = V.pbo_cscv(m, s=16, max_combos=500, semilla=1)
    b = V.pbo_cscv(m, s=16, max_combos=500, semilla=1)
    assert a == b


# ── Stress ─────────────────────────────────────────────────────────────────

def serie_con_edge(n=300, semilla=20):
    g = np.random.default_rng(semilla)
    # 30% de aciertos a +3R, 70% de pérdidas de -1R: expectativa bruta +0,2R
    return np.where(g.random(n) < 0.30, 3.0, -1.0)


def test_estres_los_costos_restan_exactamente():
    r = serie_con_edge()
    e = V.estres(r, costo=0.19, n_boot=50)
    base = r.mean()
    assert e["costos"]["x1"]["media"] == pytest.approx(base - 0.19)
    assert e["costos"]["x2"]["media"] == pytest.approx(base - 0.38)
    assert e["costos"]["x3"]["media"] == pytest.approx(base - 0.57)


def test_estres_un_edge_chico_no_resiste_costos_mayores():
    """Con +0,2R bruto y costo 0,19R, duplicar el costo lo vuelve negativo."""
    e = V.estres(serie_con_edge(), costo=0.19, n_boot=50)
    assert e["costos"]["x2"]["media"] < 0


def test_estres_quitar_los_mejores_empeora_el_resultado():
    e = V.estres(serie_con_edge(), costo=0.0, n_boot=50)
    s = e["sin_los_mejores"]
    assert s["10%"]["media"] < s["5%"]["media"] < s["1%"]["media"]
    assert s["1%"]["media"] < e["costos"]["x1"]["media"]


def test_estres_una_racha_no_es_un_edge():
    """Un solo trade gigante sostiene el resultado: sin él tiene que verse."""
    r = np.full(100, -0.1)
    r[50] = 30.0
    e = V.estres(r, costo=0.0, n_boot=50)
    assert e["costos"]["x1"]["total"] > 0
    assert e["sin_los_mejores"]["1%"]["total"] < 0


def test_estres_remuestreo_es_reproducible_y_ordenado():
    r = serie_con_edge()
    a = V.estres(r, costo=0.1, n_boot=300, semilla=1)["remuestreo"]
    b = V.estres(r, costo=0.1, n_boot=300, semilla=1)["remuestreo"]
    assert a == b
    assert a["total_p5"] <= a["total_p50"] <= a["total_p95"]
    assert 0.0 <= a["prob_toca_limite"] <= 1.0
    assert a["dd_p50"] <= a["dd_p95"]


def test_estres_peor_ventana_es_la_peor():
    r = np.concatenate([np.full(50, 1.0), np.full(20, -2.0), np.full(50, 1.0)])
    e = V.estres(r, costo=0.0, bloque=5, n_boot=20)
    assert e["peor_ventana"]["suma"] < 0
    assert e["peor_ventana"]["largo"] == 20


def test_estres_por_etiqueta_separa_los_regimenes():
    """Si todo el resultado vive en un régimen, la tabla lo muestra."""
    g = np.random.default_rng(21)
    r = np.concatenate([g.normal(0.5, 1, 100), g.normal(-0.5, 1, 100)])
    et = ["alcista"] * 100 + ["bajista"] * 100
    e = V.estres(r, costo=0.0, etiquetas=et, n_boot=20)
    assert e["por_etiqueta"]["alcista"]["media"] > 0 > e["por_etiqueta"]["bajista"]["media"]


def test_estres_con_pocas_operaciones_se_niega():
    with pytest.raises(ValueError):
        V.estres([1.0, -1.0, 1.0], costo=0.1)


# ── Registro de intentos ───────────────────────────────────────────────────

def test_el_registro_suma_las_configuraciones_por_familia(tmp_path):
    p = tmp_path / "intentos.jsonl"
    V.registrar_intento("fam-a", "barrido uno", n_configs=10, path=p)
    V.registrar_intento("fam-a", "barrido dos", n_configs=5, path=p)
    V.registrar_intento("fam-b", "otra pregunta", path=p)
    assert V.n_intentos("fam-a", p) == 15
    assert V.n_intentos("fam-b", p) == 1
    assert V.n_intentos("no-existe", p) == 0


def test_el_registro_marca_lo_reconstruido_y_lo_aproximado(tmp_path):
    p = tmp_path / "intentos.jsonl"
    fila = V.registrar_intento("fam", "de memoria", n_configs=50,
                               reconstruido=True, aproximado=True, path=p)
    assert fila["reconstruido"] and fila["aproximado"]
    assert V.leer_intentos(p)[0]["aproximado"] is True


def test_leer_un_registro_inexistente_o_con_basura_no_rompe(tmp_path):
    assert V.leer_intentos(tmp_path / "nada.jsonl") == []
    p = tmp_path / "x.jsonl"
    p.write_text('{"familia":"a","n_configs":2}\nno es json\n\n{"familia":"a"}\n',
                 encoding="utf-8")
    assert V.n_intentos("a", p) == 3


def test_el_registro_no_cuenta_dos_veces_lo_mismo(tmp_path):
    """Volver a correr un script no son configuraciones nuevas: no infla el N."""
    p = tmp_path / "intentos.jsonl"
    for _ in range(3):
        V.registrar_intento("fam", "el mismo barrido", n_configs=16, path=p)
    assert V.n_intentos("fam", p) == 16
    V.registrar_intento("fam", "otro barrido distinto", n_configs=4, path=p)
    assert V.n_intentos("fam", p) == 20


def test_veredicto_lee_el_pbo_contra_el_ruido_no_contra_un_corte_fijo():
    dentro = {"pbo": 0.72, "por_debajo_del_nulo": False, "nulo_p95": 0.90}
    bajo = {"pbo": 0.10, "por_debajo_del_nulo": True, "nulo_p95": 0.90}
    peor = {"pbo": 0.95, "por_debajo_del_nulo": False, "nulo_p95": 0.90}
    # 0,72 estaba por encima de 0,5 y un corte fijo lo llamaria sobreajuste;
    # contra el ruido de su misma forma es un resultado sin informacion.
    assert "dentro del ruido" in V.veredicto(dentro)
    assert "bajo el ruido" in V.veredicto(bajo)
    assert "peor que el ruido" in V.veredicto(peor)


def test_veredicto_usa_umbrales_fijos_para_dsr_y_permutacion():
    assert "DSR pasa" in V.veredicto(dsr_valor=0.97)
    assert "DSR falla" in V.veredicto(dsr_valor=0.10)
    assert "permutación pasa" in V.veredicto(p_perm=0.01)
    assert "permutación no pasa" in V.veredicto(p_perm=0.20)
    assert V.veredicto() == "sin datos"


# ── Permutación: el nulo que el DSR no tiene ───────────────────────────────

def _signo_del_pasado(ret):
    """Estrategia de prueba: ir en el sentido de la semana anterior (1 config)."""
    r = np.asarray(ret)
    s = np.where(r[:-1] > 0, 1.0, -1.0)
    return (s * r[1:]).reshape(-1, 1)


def test_el_dsr_certifica_la_deriva_y_la_permutacion_la_desmiente():
    """
    El caso que motivó esta función. Retornos iid con deriva fuerte y SIN
    ninguna predictibilidad: una estrategia que va en el sentido del pasado
    gana igual, porque el pasado es positivo más veces que negativo.

    La prueba contra cero la da por significativa; barajar el orden —que
    conserva la deriva— muestra que no hay habilidad.
    """
    g = np.random.default_rng(31)
    ret = g.normal(0.03, 0.05, 400)
    estrat = _signo_del_pasado(ret)[:, 0]

    assert V.psr(estrat, 0.0) > 0.99                  # "es significativo"...
    perm = V.permutacion_max_sharpe(ret, _signo_del_pasado, n_perm=400, semilla=1)
    assert perm["p_valor"] > 0.10, perm               # ...y no hay habilidad


def test_la_permutacion_si_ve_una_predictibilidad_de_verdad():
    """Retornos con autocorrelación positiva: ir con el pasado SÍ tiene edge."""
    g = np.random.default_rng(32)
    ret = np.zeros(600)
    for i in range(1, 600):
        ret[i] = 0.5 * ret[i - 1] + g.normal(0, 0.03)
    perm = V.permutacion_max_sharpe(ret, _signo_del_pasado, n_perm=400, semilla=2)
    assert perm["p_valor"] < 0.05, perm


def test_la_permutacion_descuenta_la_seleccion():
    """
    Con 30 configuraciones de ruido, la mejor luce bien; como en cada barajada
    también se toma la mejor de las 30, el p-valor tiene que quedar alto.
    """
    g = np.random.default_rng(33)
    ret = g.normal(0, 0.05, 500)

    def treinta_al_azar(serie):
        rr = np.random.default_rng(len(serie) + int(abs(serie.sum()) * 1e6))
        return rr.normal(0, 1, (len(serie), 30))

    perm = V.permutacion_max_sharpe(ret, treinta_al_azar, n_perm=200, semilla=3)
    assert perm["p_valor"] > 0.10, perm


def test_la_permutacion_es_reproducible_y_acepta_bloques():
    g = np.random.default_rng(34)
    ret = g.normal(0.01, 0.05, 300)
    a = V.permutacion_max_sharpe(ret, _signo_del_pasado, n_perm=100, semilla=5)
    b = V.permutacion_max_sharpe(ret, _signo_del_pasado, n_perm=100, semilla=5)
    assert a == b
    c = V.permutacion_max_sharpe(ret, _signo_del_pasado, n_perm=100, semilla=5, bloque=4)
    assert 0 < c["p_valor"] <= 1
