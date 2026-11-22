"""Paso 3 del plan del imán: el replay as-of (qa/replay_iman.py) y el análisis pre-registrado (investigacion/iman_replay_analisis.py).
Lo central: NADA posterior a t puede cambiar la lectura en t, y la regla de decisión hace lo que dice el pre-registro."""
import copy
import importlib.util
import json
import random
import sys
from pathlib import Path

import numpy as np
import pytest

RAIZ = Path(__file__).resolve().parent.parent
if not (RAIZ / "qa" / "replay_iman.py").exists() or not (RAIZ / "liq_pools_eventos.py").exists():
    pytest.skip("hace falta el replay y el modelo (máquina de desarrollo)", allow_module_level=True)


def _cargar(nombre, ruta):
    spec = importlib.util.spec_from_file_location(nombre, ruta)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[nombre] = mod
    spec.loader.exec_module(mod)
    return mod


TRI = _cargar("test_replay_intradia_base", RAIZ / "tests" / "test_replay_intradia.py")    # datos sintéticos y corrupción del futuro
RIM = _cargar("replay_iman", RAIZ / "qa" / "replay_iman.py")
sys.path.insert(0, str(RAIZ / "investigacion"))
AN = _cargar("iman_replay_analisis", RAIZ / "investigacion" / "iman_replay_analisis.py")

SIM, T = TRI.SIM, TRI.T


@pytest.fixture(scope="module")
def datos():
    return TRI.sinteticos()


def test_el_mercado_por_biseccion_devuelve_lo_mismo_que_el_original(datos):
    a, b = RIM.RI.MercadoAsOf(datos), RIM.MercadoRapido(datos)
    rnd = random.Random(5)
    k5 = datos["klines"][f"{SIM}|5m"]
    t_min, t_max = int(k5[0][0]), int(k5[-1][0]) + 600_000
    for _ in range(300):
        ahora = rnd.randint(t_min - 600_000, t_max)
        a.ahora_ms = b.ahora_ms = ahora
        iv = rnd.choice(["5m", "1m"])
        q = {"symbol": SIM, "interval": iv, "startTime": rnd.randint(t_min - 600_000, t_max), "limit": rnd.choice([1, 10, 500, 1500])}
        assert a.get("/fapi/v1/klines", q) == b.get("/fapi/v1/klines", q)
        ruta = rnd.choice(["/futures/data/openInterestHist", "/futures/data/topLongShortPositionRatio"])
        q2 = {"symbol": SIM, "period": "5m", "limit": rnd.choice([1, 30, 500])}
        if rnd.random() < 0.7:
            q2["endTime"] = rnd.randint(t_min - 600_000, t_max)
        assert a.get(ruta, q2) == b.get(ruta, q2)


@pytest.fixture(scope="module")
def fila_t(datos):
    return RIM.fila(datos, SIM, T, dias_modelo=TRI.DIAS_MODELO)


def test_la_fila_trae_lo_que_anota_produccion(fila_t):
    assert fila_t is not None
    assert fila_t["iman_v"] == 3 and isinstance(fila_t["ext"], dict)
    assert -1 <= fila_t["a60"] <= 1 and -1 <= fila_t["a20"] <= 1
    assert set(fila_t["ext"]) >= {"a5", "b5", "bnear", "dnear"}


def test_alterar_todo_lo_posterior_a_t_no_cambia_la_fila(datos, fila_t):
    otra = RIM.fila(TRI._corromper_futuro(datos, T), SIM, T, dias_modelo=TRI.DIAS_MODELO)
    assert json.dumps(otra, sort_keys=True) == json.dumps(fila_t, sort_keys=True)


def test_control_negativo_alterar_el_pasado_si_la_cambia(datos, fila_t):
    d = copy.deepcopy(datos)
    for f in d["series"][f"openInterestHist|{SIM}"]:
        if int(f["timestamp"]) <= T - 3_600_000:
            f["sumOpenInterest"] = f"{float(f['sumOpenInterest']) * random.Random(int(f['timestamp'])).uniform(0.5, 2):.4f}"
    otra = RIM.fila(d, SIM, T, dias_modelo=TRI.DIAS_MODELO)
    assert json.dumps(otra, sort_keys=True) != json.dumps(fila_t, sort_keys=True)


def test_no_quedan_modulos_cargados_despues_de_una_fila(datos):
    RIM.fila(datos, SIM, T - 3_600_000, dias_modelo=TRI.DIAS_MODELO)
    assert not [m for m in sys.modules if m.startswith("replay_modelo_") or m.startswith("replay_render_")]


# ───────────────────────────── análisis ─────────────────────────────

def _velas(n=4000, seed=1):
    rng = np.random.default_rng(seed)
    cl = 100 * np.exp(np.cumsum(rng.normal(scale=0.002, size=n)))
    t5 = 1_800_000_000_000 + np.arange(n, dtype=np.int64) * 300_000
    return t5, cl * 1.001, cl * 0.999, cl


def test_controles_y_placebo_no_miran_despues_de_t():
    import liq_pools_eventos_render as R
    t5, hi, lo, cl = _velas()
    ts = np.array([t5[3000] + 300_000], dtype=np.int64)           # justo al cerrar la vela 3000
    C1, F1 = AN.controles_y_resultado(t5, cl, ts)
    p1 = AN.placebos_en(t5, cl, AN.pools_placebo(hi, lo, cl), ts, R.variantes_iman)
    hi2, lo2, cl2 = hi.copy(), lo.copy(), cl.copy()
    hi2[3001:] *= 1.5; lo2[3001:] *= 1.5; cl2[3001:] *= 1.5     # todo lo que cierra después de t
    C2, F2 = AN.controles_y_resultado(t5, cl2, ts)
    p2 = AN.placebos_en(t5, cl2, AN.pools_placebo(hi2, lo2, cl2), ts, R.variantes_iman)
    assert all(C1[k][0] == C2[k][0] for k in C1)
    assert p1[0][0] == p2[0][0] and p1[1][0] == p2[1][0]
    assert F1[24][0] != F2[24][0]                                  # el resultado SÍ es futuro (sanidad)


def test_el_resultado_respeta_el_embargo():
    t5, hi, lo, cl = _velas()
    t = int(t5[2000] + 300_000)
    _, F = AN.controles_y_resultado(t5, cl, np.array([t]))
    p0 = AN.cierre_en(t5, cl, t + AN.EMBARGO_MS)
    p1 = AN.cierre_en(t5, cl, t + AN.EMBARGO_MS + 24 * AN.HORA)
    assert F[24][0] == pytest.approx(np.log(p1 / p0))
    assert p0 == cl[2002]                                          # vela que cierra a t + 10 min, no la de t


def _mats(seed, K=600, efecto_b=0.0, efecto_a=0.0):
    rng = np.random.default_rng(seed)
    n = 3
    y = rng.normal(size=(n, K))
    xb = efecto_b * y + rng.normal(size=(n, K))
    xa = efecto_a * y + rng.normal(size=(n, K))
    return y, xb, xa


def _contraste(seed, efecto_b, efecto_a, h=24):
    y, xb, xa = _mats(seed, efecto_b=efecto_b, efecto_a=efecto_a)
    rng = np.random.default_rng(0)
    nan = np.full_like(y, np.nan)
    B = (np.array([AN.residuos(xb[i], y[i], [])[0] for i in range(3)]), np.array([AN.residuos(xb[i], y[i], [])[1] for i in range(3)]))
    A = (np.array([AN.residuos(xa[i], y[i], [])[0] for i in range(3)]), np.array([AN.residuos(xa[i], y[i], [])[1] for i in range(3)]))
    return AN.contraste(B, A, h, rng)


def test_el_contraste_ve_una_mejora_plantada_y_no_inventa_una_en_ruido():
    c = _contraste(1, efecto_b=0.6, efecto_a=0.1)
    assert c["delta"] > 0.2 and c["ic95"][0] > 0 and c["p_delta"] < 0.05
    r = _contraste(2, efecto_b=0.0, efecto_a=0.0)
    assert abs(r["delta"]) < 0.1 and r["ic95"][0] < 0 < r["ic95"][1]


def _c(delta, ic, p_holm, rho_b=0.1, p_b=0.01, rho_a=0.05, p_a=0.01, trim=(1, 1, 1, 1), mitad=(1, 1), mde=0.02):
    return {"delta": delta, "ic95": list(ic), "p_holm": p_holm, "rho_B5": rho_b, "p_B5": p_b, "rho_A60": rho_a, "p_A60": p_a,
            "delta_por_trimestre": list(trim), "delta_por_mitad": list(mitad), "mde": mde}


def test_solo_btc_el_contraste_funciona_con_un_simbolo():
    assert AN.SIMBOLOS == ("BTCUSDT",)
    rng = np.random.default_rng(3)
    y, xb, xa = _mats(7, efecto_b=0.6, efecto_a=0.1)
    y, xb, xa = y[:1], xb[:1], xa[:1]
    B = (np.array([AN.residuos(xb[0], y[0], [])[0]]), np.array([AN.residuos(xb[0], y[0], [])[1]]))
    A = (np.array([AN.residuos(xa[0], y[0], [])[0]]), np.array([AN.residuos(xa[0], y[0], [])[1]]))
    c = AN.contraste(B, A, 24, rng)
    assert c["delta"] > 0.2 and len(c["delta_por_mitad"]) == 2 and len(c["delta_por_simbolo"]) == 1
    assert all(d > 0 for d in c["delta_por_mitad"]) and len(c["delta_por_trimestre"]) == 4


def test_la_regla_de_decision_sigue_el_preregistro():
    bueno24, bueno72 = _c(0.05, (0.01, 0.09), 0.01), _c(0.03, (-0.01, 0.07), 0.03)
    assert AN.decidir(bueno24, bueno72, True)[0] == "i"
    assert AN.decidir(bueno24, bueno72, False)[0] == "iii"                                  # puerta caída: no se lee
    assert AN.decidir(_c(0.02, (0.005, 0.04), 0.01), bueno72, True)[0] != "i"               # Δ24 < 0,03
    assert AN.decidir(_c(0.05, (0.01, 0.09), 0.01, trim=(1, 1, -1, -1)), bueno72, True)[0] != "i"   # inestable por trimestre
    assert AN.decidir(_c(0.05, (0.01, 0.09), 0.01, mitad=(1, -1)), bueno72, True)[0] != "i"          # inestable por mitad del año
    assert AN.decidir(_c(-0.01, (-0.05, 0.03), 0.5), bueno72, True)[0] == "ii"              # Δ24 <= 0
    assert AN.decidir(_c(0.01, (-0.01, 0.03), 0.4, mde=0.02), bueno72, True)[0] == "ii"     # sin efecto y con potencia
    assert AN.decidir(_c(0.02, (-0.02, 0.06), 0.4, mde=0.08, p_b=0.01), bueno72, True)[0] == "iii"   # sin potencia
    assert AN.decidir(_c(0.02, (-0.02, 0.06), 0.4, mde=0.08, p_b=0.3, p_a=0.4), bueno72, True)[0] == "ii"  # el imán no aporta nada


def test_los_desplazamientos_respetan_el_horizonte():
    assert min(AN.desplazamientos(1000, 24)) == 6 and min(AN.desplazamientos(1000, 72)) == 18
