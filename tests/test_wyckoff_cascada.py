"""
Fase 23: la cascada (semanal → diaria → 1h → 15m → 1m) agrega bien, lee el contexto sin mirar adelante, simula salidas conservadoras
y no cambia ninguna entrada pasada si se altera el futuro. Sólo datos sintéticos.
"""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import wyckoff_cascada as C  # noqa: E402

T0 = 1_704_067_200 + 4 * C.DIA     # 2024-01-05 00:00 UTC (viernes); el lunes siguiente es T0 + 3 días


def serie_1m(dias=20, semilla=1, deriva=0.0, vol=0.0008):
    rng = np.random.default_rng(semilla)
    n = dias * 1440
    r = rng.standard_t(4, n) * vol + deriva
    c = 30000 * np.exp(np.cumsum(r))
    o = np.concatenate([[30000.0], c[:-1]])
    h = np.maximum(o, c) * (1 + rng.uniform(0, 0.0004, n))
    l = np.minimum(o, c) * (1 - rng.uniform(0, 0.0004, n))
    v = rng.lognormal(2, 0.5, n) * (1 + 800 * np.abs(r))
    tk = v * np.clip(0.5 + 40 * r + rng.normal(0, 0.05, n), 0.02, 0.98)
    return np.column_stack([T0 + np.arange(n) * 60.0, o, h, l, c, v, tk])


def test_agregar_suma_bien_y_descarta_cubos_incompletos():
    a = serie_1m(3)
    s = C.agregar(a, C.HORA)
    assert len(s["t"]) == 72
    k = 5
    blk = a[k * 60:(k + 1) * 60]
    assert s["o"][k] == blk[0, 1] and s["c"][k] == blk[-1, 4] and s["h"][k] == blk[:, 2].max() and s["l"][k] == blk[:, 3].min()
    assert s["v"][k] == pytest.approx(blk[:, 5].sum()) and s["tk"][k] == pytest.approx(blk[:, 6].sum())
    assert len(C.agregar(a[:-1], C.DIA)["t"]) == 2                     # el último día quedó incompleto
    sw = C.agregar(serie_1m(21), C.SEMANA, C.LUNES)
    assert all(((t - C.LUNES) % C.SEMANA) == 0 for t in sw["t"])
    assert len(sw["t"]) == 2                                            # 21 días desde un viernes: 2 semanas completas


def zigzag(sube=True, n=60):
    base = np.arange(n) * (1.0 if sube else -1.0) + 200
    osc = np.tile([0, 3, 6, 3], n // 4 + 1)[:n]
    c = base + osc
    return c + 1, c - 1, c


def test_contexto_por_pivotes():
    est, _ = C.contexto(*zigzag(True))
    assert est[-1] == 1
    est, _ = C.contexto(*zigzag(False))
    assert est[-1] == -1
    h = np.array([10, 12, 11, 10, 9, 10, 11, 12, 11, 10, 9, 10, 11, 12, 11, 10, 9, 10.0])
    est, _ = C.contexto(h + 0.5, h - 0.5, h)
    assert est[-1] == 0                                                 # máximos y mínimos iguales: rango


def test_spring_diario():
    c = np.array([10, 9, 8, 9, 10, 11, 10, 9, 10, 11, 10, 9.2])
    h, l = c + 0.2, c - 0.2
    l[-1] = 8.5                                                         # perfora el último pivote bajo (8,8, vela 7) y cierra arriba
    _, sp = C.contexto(h, l, c)
    assert sp[-1]
    c2 = c.copy()
    c2[-1] = 8.7                                                        # cierra debajo: no es spring
    _, sp2 = C.contexto(h, l, c2)
    assert not sp2[-1]


def test_contexto_no_mira_adelante():
    h, l, c = zigzag(True, 80)
    est, sp = C.contexto(h, l, c)
    for k in (20, 40, 60):
        h2, l2, c2 = h.copy(), l.copy(), c.copy()
        h2[k + 1:] *= 0.3; l2[k + 1:] *= 0.3; c2[k + 1:] *= 0.3
        e2, s2 = C.contexto(h2, l2, c2)
        assert (e2[:k + 1] == est[:k + 1]).all() and (s2[:k + 1] == sp[:k + 1]).all()


def caja(n=100, precio=100.0):
    a = np.zeros((n, 7))
    a[:, 0] = T0 + np.arange(n) * 60
    a[:, 1:5] = precio
    a[:, 2] += 0.1
    a[:, 3] -= 0.1
    a[:, 5] = 10
    a[:, 6] = 5
    return a


def test_simular_stop_primero_si_tocan_los_dos():
    a = caja()
    a[10, 2], a[10, 3] = 110, 90
    sal, t, m = C.simular(a, 0, 100, 95, 105)
    assert (sal, m) == (95, "stop") and t == a[10, 0] + 60


def test_simular_objetivo_y_salida_por_tiempo():
    a = caja(4000)
    a[30, 2] = 106
    assert C.simular(a, 0, 100, 95, 105)[::2] == (105, "objetivo")
    b = caja(4000)
    b[:, 4] = 101
    sal, t, m = C.simular(b, 0, 100, 95, 105)
    assert m == "tiempo" and sal == 101 and t == b[2879, 0] + 60


def test_r_y_costo():
    rb, c = C.r_de(100, 99, 102)
    assert rb == pytest.approx(2.0) and c == pytest.approx(0.075)


def test_espejo_da_el_r_de_un_corto():
    rb, c = C.r_de(-100, -101, -98)                                     # corto en 100, stop 101, salida 98
    assert rb == pytest.approx(2.0) and c == pytest.approx(0.075)
    a = serie_1m(2)
    e = C.espejo(a)
    assert (e[:, 2] == -a[:, 3]).all() and (e[:, 3] == -a[:, 2]).all()
    dr, dre = (2 * a[:, 6] - a[:, 5]) / a[:, 5], (2 * e[:, 6] - e[:, 5]) / e[:, 5]
    assert np.allclose(dr, -dre)


def test_placebo_entra_el_mismo_dia():
    a = serie_1m(4)
    op = {"t_ent": float(a[2000, 0] + 60), "stop_pct": 0.004, "obj_pct": 0.01}
    r = C.placebo(a, op, 30, np.random.default_rng(0))
    assert len(r) == 30 and np.isfinite(r).all() and (r >= -1 - 0.2).all()


SIN_FILTROS = {"contexto": False, "volumen": False}


def _clave(ops):
    return [(o["t_ent"], round(o["entrada"], 8), round(o["stop"], 8), round(o["objetivo"], 8)) for o in ops]


def serie_con_volumen_en_rupturas(semilla=3):
    """Como serie_1m, pero el volumen crece con el movimiento de la última hora: hay SOS con volumen y retrocesos sin él."""
    a = serie_1m(120, semilla=semilla, deriva=0.00001)
    r = np.diff(np.log(a[:, 4]), prepend=np.log(a[0, 4]))
    rh = np.convolve(r, np.ones(60))[:len(r)]
    a[:, 5] = a[:, 5] * (1 + 30000 * np.abs(rh) ** 1.5)
    a[:, 6] = a[:, 5] * np.clip(0.5 + 20 * r, 0.05, 0.95)
    return a


@pytest.mark.parametrize("cfg", [SIN_FILTROS, {"volumen": False}, {}])
def test_alterar_el_futuro_no_cambia_ninguna_entrada_pasada(cfg):
    a = serie_con_volumen_en_rupturas()
    ops, emb = C.operaciones(a, cfg)
    assert len(ops) >= 5, emb
    cortes = sorted({int(o["t_ent"]) for o in ops[:6]} | {int(a[len(a) // 2, 0])})
    for corte in cortes:
        antes = [o for o in ops if o["t_ent"] <= corte]
        b = a.copy()
        fut = b[:, 0] >= corte
        b[fut, 1:5] *= 1.25
        b[fut, 5:7] *= 3
        otro, _ = C.operaciones(b, cfg)
        assert _clave([o for o in otro if o["t_ent"] <= corte]) == _clave(antes)
        cortado, _ = C.operaciones(a[~fut], cfg)
        assert _clave([o for o in cortado if o["t_ent"] <= corte]) == _clave(antes)
