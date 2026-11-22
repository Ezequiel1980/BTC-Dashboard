"""
Fase 22: la máquina de fases tiene que encontrar una acumulación de libro, su espejo, exigir el volumen, y NO mirar adelante.
Sólo datos sintéticos.
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import wyckoff_fases as F  # noqa: E402


def acumulacion_de_libro():
    """Caída → SC (vela 60, volumen 4x) → AR (64) → ST (72, volumen bajo) → rango → Spring (86, volumen bajo) → SOS (96, volumen 2,5x) → LPS (99)."""
    c = list(np.linspace(120, 100.3, 60))                       # 0..59 caída
    vol = [100.0] * 60
    o = [120.0] + c[:-1]
    def vela(op, cl, v):
        o.append(op); c.append(cl); vol.append(v)
    vela(100.3, 96.0, 400)                                      # 60 SC
    for cl in (97.5, 99.0, 100.5, 101.0):                       # 61..64 AR
        vela(c[-1], cl, 120)
    for cl in (100.4, 99.6, 98.8, 98.0, 97.4, 97.0, 96.8, 96.5):   # 65..72 ST en 72
        vela(c[-1], cl, 90)
    vol[72] = 150
    for k, cl in enumerate((97.0, 97.5, 98.2, 99.0, 99.6, 99.2, 98.6, 98.0, 97.5, 97.2, 97.6, 98.0, 97.4)):   # 73..85 fase B
        vela(c[-1], cl, 100)
    vela(c[-1], 95.8, 80)                                       # 86 spring (mínimo forzado abajo)
    for cl in (96.6, 97.4, 98.2, 99.0, 99.7, 100.3, 100.8, 101.0, 101.2):  # 87..95
        vela(c[-1], cl, 100)
    vela(101.2, 104.0, 250)                                     # 96 SOS
    for cl in (103.2, 102.0, 100.8):                            # 97..99 retroceso
        vela(c[-1], cl, 60)
    for cl in (101.5, 102.5, 103.5, 104.5, 105.5, 106.0, 106.5) + tuple(np.linspace(107, 112, 30)):
        vela(c[-1], cl, 80)
    o, c, vol = np.array(o), np.array(c), np.array(vol)
    h = np.maximum(o, c) + 0.3
    l = np.minimum(o, c) - 0.3
    l[60] = 95.0
    l[86] = 94.5
    taker = vol * 0.5
    taker[96] = vol[96] * 0.8
    return o, h, l, c, vol, taker


def test_encuentra_la_acumulacion_de_libro():
    evs, emb = F.estructuras(*acumulacion_de_libro())
    lps = [e for e in evs if e["tipo"] == "LPS"]
    assert len(lps) == 1, emb
    e = lps[0]
    assert (e["sc"], e["ar"], e["st"], e["spring"], e["sos"], e["lps"]) == (60, 64, 72, 86, 96, 99)
    assert e["i"] == 102 and e["delta_ok"]


def test_el_espejo_da_distribucion():
    o, h, l, c, v, tk = acumulacion_de_libro()
    evs, _ = F.estructuras(-o + 300, -l + 300, -h + 300, -c + 300, v, v - tk)
    assert [e["tipo"] for e in evs] == ["LPSY"] and evs[0]["delta_ok"]


def test_sin_volumen_en_el_sos_no_hay_evento_pero_sin_exigir_volumen_si():
    o, h, l, c, v, tk = acumulacion_de_libro()
    v = v.copy()
    v[96] = 100                                                  # ruptura sin volumen
    assert not [e for e in F.estructuras(o, h, l, c, v, tk)[0] if e["tipo"] == "LPS"]
    assert [e for e in F.estructuras(o, h, l, c, v, tk, usar_volumen=False)[0] if e["tipo"] == "LPS"]


def test_spring_con_volumen_alto_no_es_spring():
    o, h, l, c, v, tk = acumulacion_de_libro()
    v = v.copy()
    v[86] = 500
    assert not [e for e in F.estructuras(o, h, l, c, v, tk)[0] if e["tipo"] == "LPS"]


def test_delta_vendedor_en_el_sos_no_pasa_h2():
    o, h, l, c, v, tk = acumulacion_de_libro()
    tk = tk.copy()
    tk[96] = v[96] * 0.3
    e = [x for x in F.estructuras(o, h, l, c, v, tk)[0] if x["tipo"] == "LPS"][0]
    assert not e["delta_ok"]


def caminata(n=6000, semilla=4):
    rng = np.random.default_rng(semilla)
    r = rng.standard_t(3, n) * 0.006
    c = 100 * np.exp(np.cumsum(r))
    o = np.concatenate([[100.0], c[:-1]])
    h = np.maximum(o, c) * (1 + rng.uniform(0, 0.003, n))
    l = np.minimum(o, c) * (1 - rng.uniform(0, 0.003, n))
    v = rng.lognormal(3, 0.6, n) * (1 + 30 * np.abs(r))
    tk = v * rng.uniform(0.3, 0.7, n)
    return o, h, l, c, v, tk


def _clave(evs):
    return [(e["tipo"], e["i"], e["sc"], e["lps"], e["delta_ok"]) for e in evs]


def mezcla():
    """Caminata aleatoria con 3 acumulaciones y 3 distribuciones de libro intercaladas (escaladas al precio del momento)."""
    rng = np.random.default_rng(11)
    partes = [[] for _ in range(6)]
    base = acumulacion_de_libro()
    precio = 100.0
    for k in range(6):
        o, h, l, c, v, tk = caminata(500, semilla=20 + k)
        esc = precio / o[0]
        bloque = [o * esc, h * esc, l * esc, c * esc, v, tk]
        precio = c[-1] * esc
        o2, h2, l2, c2, v2, tk2 = (x.copy() for x in base)
        if k % 2:                                               # distribución: espejo alrededor de 110
            o2, h2, l2, c2, tk2 = 220 - o2, 220 - l2, 220 - h2, 220 - c2, v2 - tk2
        esc2 = precio / o2[0]
        sch = [o2 * esc2, h2 * esc2, l2 * esc2, c2 * esc2, v2 * rng.uniform(0.95, 1.05), tk2]
        precio = sch[3][-1]
        for j in range(6):
            partes[j].append(np.concatenate([bloque[j], sch[j]]))
    return tuple(np.concatenate(p) for p in partes)


def test_la_mezcla_tiene_eventos_de_los_dos_lados_con_volumen():
    evs, emb = F.estructuras(*mezcla())
    assert {e["tipo"] for e in evs} == {"LPS", "LPSY"} and len(evs) >= 4, emb


def test_cortar_o_alterar_el_futuro_no_cambia_los_eventos_pasados():
    serie = mezcla()
    n = len(serie[0])
    for vol in (True, False):
        evs, _ = F.estructuras(*serie, usar_volumen=vol)
        cortes = sorted({e["i"] for e in evs} | {e["i"] + 1 for e in evs} | {e["sos"] + 2 for e in evs} | {n // 3, 2 * n // 3})
        for corte in cortes:
            antes = [e for e in evs if e["i"] < corte]
            cortado, _ = F.estructuras(*(x[:corte] for x in serie), usar_volumen=vol)
            assert _clave(cortado) == _clave(antes)
            alterada = [x.copy() for x in serie]
            for x in alterada:
                x[corte:] *= 1.7
            otro, _ = F.estructuras(*alterada, usar_volumen=vol)
            assert _clave([e for e in otro if e["i"] < corte]) == _clave(antes)
