"""El registro hacia adelante de las variantes del imán (render: `variantes_iman`, `_anotar_iman`) tiene que ser EXACTAMENTE lo que estudió investigacion/iman_relevancia.py."""
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "investigacion"))

import liq_pools_eventos_render as R  # noqa: E402
import iman_relevancia as I  # noqa: E402

T = 10 * 3_600_000


def pools_aleatorios(seed, n=3000, precio=1000.0, ancho=0.08):
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        px = precio * (1 + rng.uniform(-ancho, ancho))
        lado = "short" if rng.random() < 0.5 else "long"
        nt = float(rng.lognormal(10, 1.2)) * (4 if rng.random() < 0.03 else 1)       # algunos muros grandes
        muere = None if rng.random() < 0.85 else T - 1                                 # el 15% ya murió
        out.append((px, lado, "x25", nt, 0, muere))
    return out


def como_arrays(pools):
    return {"pr": np.array([p[0] for p in pools], float), "short": np.array([p[1] == "short" for p in pools]),
            "nt": np.array([p[3] for p in pools], float), "nace": np.array([p[4] for p in pools], float),
            "muere": np.array([np.inf if p[5] is None else p[5] for p in pools], float)}


def casi(a, b):
    if a is None or b is None or (isinstance(b, float) and math.isnan(b)):
        return (a is None) and (b is None or (isinstance(b, float) and math.isnan(b)))
    return abs(a - b) < 1e-3          # el render redondea a 4 decimales


def test_coincide_con_la_funcion_del_estudio_en_muchos_casos():
    for seed in range(25):
        ancho = 0.08 if seed % 5 else 0.03
        pools = pools_aleatorios(seed, n=200 + 300 * (seed % 7), ancho=ancho)
        r = R.variantes_iman(pools, 1000.0)
        e = I.predictores_en(como_arrays(pools), T, 1000.0)
        for k_r, k_e in (("a5", "A5"), ("b5", "B5"), ("naive", "NAIVE")):
            assert casi(r[k_r], e[k_e]), (seed, k_r, r[k_r], e[k_e])
        for k_r, k_e in (("bnear", "Bnear"), ("dnear", "Dnear")):
            assert r[k_r] == (None if math.isnan(e[k_e]) else int(e[k_e])), (seed, k_r, r[k_r], e[k_e])


def test_los_casos_vacios_no_rompen():
    assert R.variantes_iman([], 1000.0)["b5"] is None
    solo_lejos = [(1500.0, "short", "x10", 5.0, 0, None)]
    r = R.variantes_iman(solo_lejos, 1000.0)
    assert r["a5"] is None and r["bnear"] is None
    sin_nivel_vivo = [(1010.0, "short", "x10", 5.0, 0, T - 1)]     # murió
    assert R.variantes_iman(sin_nivel_vivo, 1000.0)["a5"] is None


def test_la_zona_relevante_manda_sobre_la_chica_pegada():
    pools = [(1003.0, "short", "x100", 1.0, 0, None), (1014.0, "short", "x25", 20.0, 0, None),
             (1015.0, "short", "x25", 10.0, 0, None), (985.0, "long", "x50", 6.0, 0, None)]
    r = R.variantes_iman(pools, 1000.0)
    assert r["dnear"] == 1 and r["bnear"] == 1
    assert abs(r["ref"] - 30.0) < 1e-6 and abs(r["bnear_notional"] - 30.0) < 1e-6 and r["bnear_dist"] > 1.3


def test_no_tarda_con_cien_mil_pools():
    pools = pools_aleatorios(1, n=100_000, ancho=0.3)
    t = time.time()
    R.variantes_iman(pools, 1000.0)
    assert time.time() - t < 2.0


def _tfs(score=0.3):
    ac = {"short": [{"precio": 101.0, "notional": 10.0, "acumulado": 10.0}], "long": []}
    return {tf: {"acumulados": ac, "rango_pct": 20.0} for tf in R.TF_BITACORA}


def test_la_bitacora_agrega_ext_y_v3_sin_tocar_el_score(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "BITACORA_IMAN", tmp_path / "iman.jsonl")
    pools = pools_aleatorios(2, n=500)
    R._anotar_iman("BTCUSDT", 1000.0, _tfs())
    R._anotar_iman("BTCUSDT", 1000.0, _tfs(), pools=pools)
    sin, con = [json.loads(l) for l in (tmp_path / "iman.jsonl").read_text().splitlines()]
    assert sin["iman_v"] == 2 and "ext" not in sin
    assert con["iman_v"] == 3 and set(con["ext"]) >= {"a5", "b5", "naive", "bnear", "dnear", "ref", "bnear_dist", "bnear_notional"}
    for tf in R.TF_BITACORA:                      # el score de siempre, idéntico
        assert con[tf] == sin[tf]
    assert con["iman_rango_pct"] == sin["iman_rango_pct"]


def test_si_falla_el_registro_adicional_la_fila_se_escribe_igual(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "BITACORA_IMAN", tmp_path / "iman.jsonl")
    def roto(*a, **k):
        raise RuntimeError("falla de prueba")
    monkeypatch.setattr(R, "variantes_iman", roto)
    R._anotar_iman("BTCUSDT", 1000.0, _tfs(), pools=pools_aleatorios(3, n=50))
    fila = json.loads((tmp_path / "iman.jsonl").read_text().splitlines()[0])
    assert fila["iman_v"] == 2 and "ext" not in fila and "5m" in fila
