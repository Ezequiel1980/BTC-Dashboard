"""Sombra del carry cruzado: decisión sin mirar el futuro, registro que sólo se agrega, retornos y veredicto."""
import copy
from datetime import date, datetime, timezone

import numpy as np

import carry_sombra as C

DOM = C._dia(date(2026, 11, 15))                  # un domingo
INICIO = DOM - 220


def _paneles(n=30, hasta=DOM + 3, semilla=1):
    rng = np.random.default_rng(semilla)
    out = {}
    for k in range(n):
        precio, c, q, f = 100.0, {}, {}, {}
        for d in range(INICIO, hasta + 1):
            precio *= 1 + rng.normal(0, 0.03)
            c[d], q[d] = precio, 1e6 * (n - k) * (1 + 0.1 * rng.random())
            f[d] = rng.normal(0.0003 * (k - n / 2) / n, 0.0001)
        out[f"S{k:02d}USDT"] = {"c": c, "q": q, "f": f}
    return out


def test_pesos_neutrales_y_bruto_uno():
    d = C.pesos_del_domingo(_paneles(), DOM)
    for cid in C.CONFIGS:
        w = d["pesos"][cid]
        assert abs(sum(w.values())) < 1e-9
        assert abs(sum(abs(x) for x in w.values()) - 1.0) < 1e-9


def test_la_decision_no_depende_del_futuro():
    completo = _paneles(hasta=DOM + 3)
    cortado = copy.deepcopy(completo)
    for s in cortado.values():
        for k in ("c", "q", "f"):
            s[k] = {d: v for d, v in s[k].items() if d <= DOM}
    a, b = C.pesos_del_domingo(completo, DOM), C.pesos_del_domingo(cortado, DOM)
    assert a["pesos"] == b["pesos"] and a["cierres"] == b["cierres"]


def test_no_decide_en_un_dia_que_no_es_domingo():
    assert C.pesos_del_domingo(_paneles(), DOM + 1) is None


def test_registrar_solo_agrega_y_no_duplica(tmp_path):
    ruta = tmp_path / "c.jsonl"
    ahora = datetime(2026, 11, 16, 0, 17, tzinfo=timezone.utc)      # lunes
    p = _paneles(hasta=DOM)
    assert len(C.registrar(p, ahora, ruta)) == 1
    antes = ruta.read_text(encoding="utf-8")
    assert C.registrar(p, ahora, ruta) == []
    assert ruta.read_text(encoding="utf-8") == antes


def test_un_domingo_viejo_no_se_registra_tarde(tmp_path):
    ahora = datetime(2026, 11, 20, 0, 17, tzinfo=timezone.utc)      # 5 días después
    assert C.registrar(_paneles(hasta=DOM + 4), ahora, tmp_path / "c.jsonl") == []


def test_no_registra_antes_de_la_primera_fecha(tmp_path):
    ahora = datetime(2026, 11, 9, 0, 17, tzinfo=timezone.utc)
    previo = C._dia(date(2026, 11, 8))
    assert C.registrar(_paneles(hasta=previo), ahora, tmp_path / "c.jsonl") == []


def _log(w):
    return [{"fecha": "2026-11-15", "pesos": {"C7": w}, "cierres": {"A": 100.0, "B": 100.0}}]


def test_retorno_de_una_semana_con_funding_y_costo():
    d0 = C._dia(date(2026, 11, 15))
    cierres = {"A": {d0 + 7: 110.0}, "B": {d0 + 7: 90.0}}
    fund = {"A": {d0 + 1: 0.001}, "B": {d0 + 1: 0.001}}
    r = C.retornos_registrados(_log({"A": 0.5, "B": -0.5}), "C7", cierres, fund, d0 + 8)["r"]
    # bruto 0,5*0,10 + (-0,5)*(-0,10) = 0,10; funding: el largo paga 0,0005 y el corto cobra 0,0005 = 0;
    # costo: 0,0015 * turnover 1,0
    assert abs(r[0] - (0.10 - 0.0015)) < 1e-12


def test_semana_sin_cerrar_no_cuenta():
    d0 = C._dia(date(2026, 11, 15))
    assert len(C.retornos_registrados(_log({"A": 0.5, "B": -0.5}), "C7", {}, {}, d0 + 7)["r"]) == 0


def test_moneda_sin_precio_se_cuenta_como_faltante():
    d0 = C._dia(date(2026, 11, 15))
    r = C.retornos_registrados(_log({"A": 0.5, "B": -0.5}), "C7", {"A": {d0 + 7: 100.0}}, {}, d0 + 9)
    assert r["faltantes"] == 1


def test_veredicto_pide_26_semanas():
    r = np.full(10, 0.01)
    assert C.veredicto(r, r)["veredicto"] is None
    assert C.veredicto(np.full(30, 0.01), np.full(30, 0.01))["veredicto"] == "sostiene"
    assert C.veredicto(np.full(30, -0.01), np.full(30, 0.01))["veredicto"] == "falla"
