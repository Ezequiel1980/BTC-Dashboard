"""
Fase 11b: el registro tiene que sólo agregar, no mirar adelante y calcular los
retornos con lo que SE REGISTRÓ. Datos sintéticos con la respuesta conocida.
"""

import io
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tendencia_estudio as T  # noqa: E402
import tendencia_sombra as S  # noqa: E402


def datos_sinteticos(n=230, desde=date(2026, 3, 1), deriva=0.004, semilla=1):
    rng = np.random.default_rng(semilla)
    d0 = S._dia(desde)
    dias = np.arange(d0, d0 + n)
    btc = 100.0 * np.cumprod(1.0 + deriva + 0.01 * rng.standard_normal(n))
    eth = 50.0 * np.cumprod(1.0 + deriva + 0.012 * rng.standard_normal(n))
    return {"dias": dias, "btc": btc, "eth": eth}


def test_las_configs_son_las_tres_de_la_ronda_1():
    ids = {c["id"] for c in T.grilla()}
    assert all(c in ids for c in S.CONFIGS) and len(S.CONFIGS) == 3


def test_en_tendencia_alcista_estan_largos():
    d = datos_sinteticos()
    for cid in S.CONFIGS:
        p = S.posiciones_de(cid, d)
        assert p["btc"][-1] > 0 and p["eth"][-1] > 0


def test_registrar_agrega_y_es_idempotente(tmp_path):
    d = datos_sinteticos()
    ruta = tmp_path / "pos.jsonl"
    primera = S._fecha(int(d["dias"][-5]))
    nuevas = S.registrar(d, ruta, primera)
    assert len(nuevas) == 5 * 3                       # 5 días x 3 configs
    assert S.registrar(d, ruta, primera) == []        # la segunda vez no agrega nada
    assert len(S.leer_log(ruta)) == 15


def test_no_registra_antes_de_la_primera_fecha(tmp_path):
    d = datos_sinteticos()
    ruta = tmp_path / "pos.jsonl"
    S.registrar(d, ruta, S._fecha(int(d["dias"][-3])))
    assert min(r["fecha"] for r in S.leer_log(ruta)) == S._fecha(int(d["dias"][-3])).isoformat()


def test_lo_ya_escrito_no_se_reescribe(tmp_path):
    d = datos_sinteticos()
    ruta = tmp_path / "pos.jsonl"
    primera = S._fecha(int(d["dias"][-4]))
    S.registrar({k: v[:-1] for k, v in d.items()}, ruta, primera)       # un día menos
    antes = ruta.read_text()
    # llegan precios distintos para los días ya registrados: lo escrito no cambia
    d2 = dict(d, btc=d["btc"] * 1.5)
    S.registrar(d2, ruta, primera)
    assert ruta.read_text().startswith(antes)
    assert len(S.leer_log(ruta)) > len(antes.splitlines())


def test_la_posicion_de_un_dia_no_depende_del_futuro():
    d = datos_sinteticos()
    completo = S.posiciones_de("T2_N20_LF_vt", d)
    for corte in (150, 190, 220):
        parcial = S.posiciones_de("T2_N20_LF_vt", {k: v[:corte] for k, v in d.items()})
        np.testing.assert_allclose(parcial["btc"], completo["btc"][:corte])


# --- Retornos con lo registrado --------------------------------------------

def _log(cid, filas):
    return [{"fecha": f, "config": cid, "pos_btc": pb, "pos_eth": pe, "cierre_btc": 0, "cierre_eth": 0}
            for f, pb, pe in filas]


def test_retornos_registrados_a_mano():
    d0 = S._dia(date(2026, 11, 10))
    datos = {"dias": np.arange(d0, d0 + 5), "btc": np.array([100.0, 110.0, 99.0, 99.0, 99.0]),
             "eth": np.array([50.0, 50.0, 55.0, 55.0, 55.0])}
    log = _log("T2_N20_LF_vt", [("2026-11-10", 1.0, 0.0), ("2026-11-11", 1.0, 1.0)])
    r = S.retornos_registrados(log, "T2_N20_LF_vt", datos, {}, {})
    # día 11: pos BTC 1 rinde +10%, con el costo de entrar 1 unidad de BTC
    # día 12: BTC -10% (sin cambio de posición) y ETH +10% con el costo de entrar en ETH
    esperado1 = 0.5 * (1.0 * 0.10 - T.COSTO * 1.0)
    esperado2 = 0.5 * (1.0 * (99 / 110 - 1) - 0.0) + 0.5 * (1.0 * 0.10 - T.COSTO * 1.0)
    np.testing.assert_allclose(r["r"], [esperado1, esperado2], atol=1e-12)
    assert r["fechas"] == [date(2026, 11, 11), date(2026, 11, 12)]


def test_el_funding_lo_paga_el_largo():
    d0 = S._dia(date(2026, 11, 10))
    datos = {"dias": np.arange(d0, d0 + 3), "btc": np.full(3, 100.0), "eth": np.full(3, 50.0)}
    log = _log("T2_N20_LF_vt", [("2026-11-10", 1.0, 1.0)])
    r = S.retornos_registrados(log, "T2_N20_LF_vt", datos, {d0 + 1: 0.001}, {d0 + 1: 0.001})
    assert abs(r["r"][0] - (-0.001 - T.COSTO)) < 1e-12


def test_no_calcula_retornos_de_dias_que_no_cerraron():
    d0 = S._dia(date(2026, 11, 10))
    datos = {"dias": np.arange(d0, d0 + 2), "btc": np.array([100.0, 101.0]), "eth": np.array([50.0, 51.0])}
    log = _log("T2_N20_LF_vt", [("2026-11-10", 1, 1), ("2026-11-11", 1, 1)])    # el del 11 aún no tiene retorno
    assert len(S.retornos_registrados(log, "T2_N20_LF_vt", datos, {}, {})["r"]) == 1


# --- Veredicto --------------------------------------------------------------

def test_sin_180_dias_no_hay_veredicto():
    r = np.full(100, 0.001)
    assert S.veredicto(r, r)["veredicto"] is None


def test_veredicto_sostiene_cuando_recorta_el_riesgo():
    rng = np.random.default_rng(2)
    bh = np.concatenate([np.full(60, 0.004), np.full(40, -0.012), np.full(100, 0.004)])   # cae ~40%
    cfg = np.concatenate([np.full(60, 0.003), np.zeros(40), np.full(100, 0.003)])
    v = S.veredicto(cfg + 1e-9 * rng.standard_normal(200), bh)
    assert v["veredicto"] == "sostiene" and v["prueba_de_estres"] is True and v["dd_bh"] > 0.25


def test_veredicto_falla_si_no_recorta():
    bh = np.concatenate([np.full(60, 0.004), np.full(40, -0.012), np.full(100, 0.004)])
    v = S.veredicto(bh.copy(), bh)
    assert v["veredicto"] == "falla" and v["c3_recorta"] is False


def test_sin_estres_la_condicion_3_no_aplica():
    suave = np.full(200, 0.001)
    suave[::2] = 0.0009
    v = S.veredicto(suave, suave)
    assert v["c3_recorta"] is None and v["prueba_de_estres"] is False and v["veredicto"] == "sostiene"


def test_veredicto_falla_con_drawdown_alto():
    r = np.concatenate([np.full(100, 0.002), np.full(60, -0.01), np.full(40, 0.002)])
    assert S.veredicto(r, np.full(200, 0.0005))["c1_dd"] is False


# --- Datos de Binance --------------------------------------------------------

def test_el_dia_en_curso_no_entra(monkeypatch):
    ahora = datetime(2026, 11, 13, 5, 0, tzinfo=timezone.utc)
    hoy = int(ahora.timestamp() // 86400)
    filas = [[(hoy - 2) * 86400 * 1000, 0, 0, 0, "100"], [(hoy - 1) * 86400 * 1000, 0, 0, 0, "101"],
             [hoy * 86400 * 1000, 0, 0, 0, "102"]]
    monkeypatch.setattr(S.urllib.request, "urlopen", lambda *a, **k: io.StringIO(json.dumps(filas)))
    out = S.cierres_completos("BTCUSDT", date(2026, 11, 1), ahora)
    assert hoy not in out and out[hoy - 1] == 101.0 and len(out) == 2


def test_alinear_exige_dias_consecutivos():
    b = {1: 1.0, 2: 2.0, 3: 3.0, 5: 5.0}
    e = {1: 1.0, 2: 2.0, 3: 3.0, 5: 5.0}
    out = S.alinear(b, e)
    assert out["dias"].tolist() == [1, 2, 3]
