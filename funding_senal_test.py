#!/usr/bin/env python3
"""
funding_senal_test.py — ¿El funding predice el retorno de los 3 días siguientes?

Implementa EXACTAMENTE el preregistro del candidato 4 de
docs/INVESTIGACION_ESTRATEGIAS.md (commit e94c7d3, escrito antes de calcular
ninguna relación). Las constantes de abajo son las fijadas allá y NO son
parámetros: no hay banderas de línea de comandos a propósito. Cambiar una es
un intento nuevo y se anota en investigacion/intentos.jsonl.

    python3 funding_senal_test.py

Criterio de éxito, los tres a la vez:
  1. |Spearman promedio| >= 0,05 y p bilateral < 0,05 en la muestra completa.
  2. El mismo signo en 2019-09..2023-12 y en 2024-01 en adelante.
  3. El signo se reporta; no se usa para decidir.
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from binance_cliente import get as _get
except ImportError:
    import requests

    def _get(url, params=None, timeout=30):
        return requests.get(url, params=params, timeout=timeout)

# ── Lo fijado en el preregistro ────────────────────────────────────────────
SIMBOLOS = ("BTCUSDT", "ETHUSDT")
VENTANA_Z = 90                 # días previos para estandarizar
HORIZONTE = 3                  # días hacia adelante
N_DESPLAZ = 10_000
DESPLAZ_MIN = 30               # días
RHO_MIN = 0.05
ALFA = 0.05
CORTE_TRAMOS = datetime(2024, 1, 1, tzinfo=timezone.utc)
Z_EXTREMO = 2.0                # sólo descriptivo
SEMILLA = 0
# ───────────────────────────────────────────────────────────────────────────

DIA_MS = 86_400_000
FAPI = "https://fapi.binance.com/fapi/v1"


def _pag(url, params, campo_t, ini):
    out = []
    while True:
        r = _get(url, params={**params, "startTime": ini}, timeout=30)
        r.raise_for_status()
        lote = r.json()
        if not lote:
            break
        out += lote
        ini = int(lote[-1][campo_t] if isinstance(lote[-1], list) else lote[-1]["fundingTime"]) + 1
        if len(lote) < params["limit"]:
            break
    return out


def bajar(symbol: str) -> Tuple[Dict[int, float], Dict[int, float]]:
    """(funding por día UTC, cierre por día UTC). Sólo días con los 3 pagos."""
    ini = int(datetime(2019, 9, 1, tzinfo=timezone.utc).timestamp() * 1000)
    pagos: Dict[int, list] = {}
    for f in _pag(f"{FAPI}/fundingRate", {"symbol": symbol, "limit": 1000}, 0, ini):
        d = int(f["fundingTime"]) // DIA_MS
        pagos.setdefault(d, []).append(float(f["fundingRate"]))
    funding = {d: sum(v) for d, v in pagos.items() if len(v) == 3}

    cierre: Dict[int, float] = {}
    for k in _pag(f"{FAPI}/klines", {"symbol": symbol, "interval": "1d", "limit": 1500}, 0, ini):
        cierre[int(k[0]) // DIA_MS] = float(k[4])
    return funding, cierre


def señal_z(funding: np.ndarray, ventana: int = VENTANA_Z) -> np.ndarray:
    """
    Funding del día estandarizado con los `ventana` días ANTERIORES.

    El día t no entra en su propia media ni en su desvío: si entrara, un pico de
    hoy se auto-atenuaría y la señal dejaría de ser la que se habría visto.

    Si falta cualquier día de la ventana, o el propio t, la señal de ese día es
    NaN: rellenar un hueco con cero sesgaría la media y el desvío de los 90
    días siguientes. Los primeros `ventana` valores quedan en NaN.
    """
    n = len(funding)
    z = np.full(n, np.nan)
    for t in range(ventana, n):
        previo = funding[t - ventana:t]
        if np.isnan(funding[t]) or np.isnan(previo).any():
            continue
        sd = previo.std(ddof=1)
        # No `sd > 0`: una ventana de valores iguales da un desvío de ~1e-20 por
        # ruido de punto flotante, no cero, y la señal saldría como basura
        # enorme. Binance fija el funding en 0,01% por pago durante tramos
        # largos, así que pasa. El desvío real del funding es >= 1e-6.
        if sd > 1e-12:
            z[t] = (funding[t] - previo.mean()) / sd
    return z


def rangos(x: np.ndarray) -> np.ndarray:
    """Rangos 1..n, con el promedio en los empates."""
    orden = np.argsort(x, kind="mergesort")
    r = np.empty(len(x))
    r[orden] = np.arange(1, len(x) + 1)
    _, inv, cuenta = np.unique(x, return_inverse=True, return_counts=True)
    suma = np.zeros(len(cuenta))
    np.add.at(suma, inv, r)
    return (suma / cuenta)[inv]


def spearman(a: np.ndarray, b: np.ndarray) -> float:
    ra, rb = rangos(a), rangos(b)
    ra, rb = ra - ra.mean(), rb - rb.mean()
    den = np.sqrt((ra ** 2).sum() * (rb ** 2).sum())
    return float((ra * rb).sum() / den) if den > 0 else 0.0


def desplazamientos(z_por_simbolo, r_por_simbolo, n_desplaz=N_DESPLAZ,
                    desplaz_min=DESPLAZ_MIN, semilla=SEMILLA) -> np.ndarray:
    """
    Distribución nula del Spearman PROMEDIADO, por desplazamiento circular.

    Se desplaza la señal respecto de los retornos con el MISMO corrimiento para
    todos los símbolos: BTC y ETH se mueven juntos, y desplazarlos por separado
    rompería esa dependencia y daría una nula demasiado angosta (p-valores
    demasiado chicos). Cada serie conserva su autocorrelación completa, que en
    el funding es muy alta.
    """
    n = len(next(iter(z_por_simbolo)))
    rz = [rangos(z) - (n + 1) / 2 for z in z_por_simbolo]
    rr = [rangos(r) - (n + 1) / 2 for r in r_por_simbolo]
    den = [np.sqrt((a ** 2).sum() * (b ** 2).sum()) for a, b in zip(rz, rr)]
    g = np.random.default_rng(semilla)
    desp = g.integers(desplaz_min, n - desplaz_min, n_desplaz)
    out = np.empty(n_desplaz)
    for i, k in enumerate(desp):
        out[i] = np.mean([(np.roll(a, k) * b).sum() / d for a, b, d in zip(rz, rr, den)])
    return out


def construir(funding: Dict[int, float], cierre: Dict[int, float]):
    """Eje de días contiguo; los que faltan quedan en NaN, no se rellenan."""
    d0, d1 = min(min(funding), min(cierre)), max(max(funding), max(cierre))
    idx = np.arange(d0, d1 + 1)
    f = np.array([funding.get(int(d), np.nan) for d in idx])
    c = np.array([cierre.get(int(d), np.nan) for d in idx])
    return idx, f, c


def alinear(idx, f, c):
    """
    Señal y retorno futuro por día, sólo donde ambos existen.

    ret3[t] = log(c[t+3] / c[t]): sale del cierre de t, y el funding de las 16:00
    UTC de t ya se conoce a esa hora, así que no hay mirada al futuro.
    """
    z = señal_z(f)
    ret = np.full(len(c), np.nan)
    ret[:-HORIZONTE] = np.log(c[HORIZONTE:] / c[:-HORIZONTE])
    ok = ~np.isnan(z) & ~np.isnan(ret)
    return idx[ok], z[ok], ret[ok]


def fecha(d) -> str:
    return datetime.fromtimestamp(int(d) * DIA_MS / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def main() -> int:
    series = {}
    for s in SIMBOLOS:
        f, c = bajar(s)
        series[s] = alinear(*construir(f, c))
        print(f"{s}: {len(series[s][0])} días utilizables ({fecha(series[s][0][0])} a {fecha(series[s][0][-1])})")

    # rango común de fechas, para poder usar el mismo desplazamiento en los dos
    comunes = sorted(set.intersection(*[set(v[0].tolist()) for v in series.values()]))
    comunes = np.asarray(comunes)
    alineadas = {}
    for s, (idx, z, r) in series.items():
        pos = np.searchsorted(idx, comunes)
        alineadas[s] = (z[pos], r[pos])
    n = len(comunes)
    corte = int(CORTE_TRAMOS.timestamp() * 1000) // DIA_MS
    print(f"\nrango común: {n} días, {fecha(comunes[0])} a {fecha(comunes[-1])}\n")

    rhos = {s: spearman(*alineadas[s]) for s in SIMBOLOS}
    rho = float(np.mean(list(rhos.values())))
    nulo = desplazamientos([alineadas[s][0] for s in SIMBOLOS],
                           [alineadas[s][1] for s in SIMBOLOS])
    # (k + 1) / (N + 1): una nula finita nunca justifica un p exactamente 0
    p = float(((np.abs(nulo) >= abs(rho)).sum() + 1) / (len(nulo) + 1))
    print("Spearman (muestra completa)")
    for s in SIMBOLOS:
        print(f"    {s}: {rhos[s]:+.4f}")
    print(f"    promedio: {rho:+.4f}")
    print(f"    nulo por desplazamientos: p5/p95 del promedio = "
          f"{np.percentile(nulo, 5):+.4f} / {np.percentile(nulo, 95):+.4f}")
    print(f"    p bilateral = {p:.4f}\n")

    print("Por tramo")
    tramos = {}
    for nombre, mask in (("2019-09 a 2023-12", comunes < corte),
                         ("2024-01 en adelante", comunes >= corte)):
        rr = [spearman(alineadas[s][0][mask], alineadas[s][1][mask]) for s in SIMBOLOS]
        tramos[nombre] = float(np.mean(rr))
        print(f"    {nombre:22} n={int(mask.sum()):5}  BTC {rr[0]:+.4f}  ETH {rr[1]:+.4f}  promedio {tramos[nombre]:+.4f}")

    print("\nDescriptivo (NO decide nada, declarado de antemano)")
    for s in SIMBOLOS:
        z, r = alineadas[s]
        alto, bajo = r[z > Z_EXTREMO], r[z < -Z_EXTREMO]
        fm = lambda x: f"{x.mean():+.3%}" if len(x) else "sin días"
        print(f"    {s}: incondicional {r.mean():+.3%} (n={n}) · "
              f"z>+{Z_EXTREMO:g}: {fm(alto)} (n={len(alto)}) · "
              f"z<-{Z_EXTREMO:g}: {fm(bajo)} (n={len(bajo)})")

    # ── Veredicto, aplicando el criterio tal cual se preregistró ───────────
    c1 = abs(rho) >= RHO_MIN and p < ALFA
    signos = [np.sign(v) for v in tramos.values()]
    c2 = signos[0] == signos[1] and signos[0] != 0
    print("\nVeredicto (criterio preregistrado)")
    print(f"    1. |rho| >= {RHO_MIN} y p < {ALFA}: {'SÍ' if c1 else 'NO'}  (rho {rho:+.4f}, p {p:.4f})")
    print(f"    2. mismo signo en los dos tramos: {'SÍ' if c2 else 'NO'}  "
          f"({' / '.join(f'{v:+.4f}' for v in tramos.values())})")
    print(f"\n    >> {'ÉXITO' if (c1 and c2) else 'FRACASO'}: "
          f"{'se puede diseñar una regla (familia nueva)' if (c1 and c2) else 'el funding como señal direccional se descarta; no se prueban variantes'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
