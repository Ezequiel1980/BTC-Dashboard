#!/usr/bin/env python3
"""
factores_estudio.py — Modelo de seis factores diarios, BTC + ETH, horizonte 5 días.

Implementa EXACTAMENTE el preregistro de la Fase 7 de
docs/INVESTIGACION_ESTRATEGIAS.md (commit 36f7ee8, escrito antes de bajar datos).
Las constantes de abajo son las fijadas allá y NO son parámetros: no hay
banderas a propósito. Cambiar una es un intento nuevo y se anota en
investigacion/intentos.jsonl.

    python3 factores_estudio.py

DOS DETALLES OPERATIVOS que el preregistro no especificaba, decididos ANTES de
ver ningún resultado y escritos acá para que no se puedan ajustar después:

  - Los promedios de 7 días (funding, flujo, basis) exigen los 7 días completos.
    Un día faltante deja el factor en NaN y la posición de ese período en 0.
  - El primer reajuste ocurre cuando la ventana de 540 días tiene al menos 486
    pares válidos (el 90%).

REPRODUCIBILIDAD: la primera corrida baja los datos y guarda una foto en
investigacion/cache/. Las siguientes la reusan, así el resultado no cambia
porque Binance agregó un día. Borrar esa carpeta para volver a bajarlos.
"""

from __future__ import annotations

import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from binance_cliente import get as _get
except ImportError:
    import requests

    def _get(url, params=None, timeout=30):
        return requests.get(url, params=params, timeout=timeout)

# ── Lo fijado en el preregistro ────────────────────────────────────────────
SIMBOLOS = ("BTCUSDT", "ETHUSDT")
HORIZONTE = 5                      # días del retorno a predecir
VENTANA_Z = 180                    # días para estandarizar cada factor
MIN_Z = 162                        # 90% de la ventana
ENTRENO = 540                      # días de la ventana de entrenamiento
MIN_PARES = 486                    # 90% de la ventana, para el primer reajuste
REAJUSTE_CADA = 30
ALFA = 10.0
COSTO = 0.0007                     # por unidad de cambio de posición
BLOQUE = 20                        # días de los bloques del nulo
N_PERM = 500
SHARPE_MIN = 0.5
P_MAX = 0.05
SEMILLA = 0
DESDE = datetime(2019, 9, 1, tzinfo=timezone.utc)
# ───────────────────────────────────────────────────────────────────────────

FACTORES = ["mom28", "rev3", "volratio", "fund7", "flow7", "basis7"]
DIA_MS = 86_400_000
FAPI = "https://fapi.binance.com/fapi/v1"
SPOT = "https://api.binance.com/api/v3/klines"
CACHE = Path(os.environ.get(
    "FACTORES_CACHE", str(Path(__file__).resolve().parent / "investigacion" / "cache")))


# ═══════════════════════════════════════════════════════════════════════════
# Datos
# ═══════════════════════════════════════════════════════════════════════════

def _paginar(url: str, params: dict, ini_ms: int, tiempo) -> list:
    out = []
    while True:
        r = _get(url, params={**params, "startTime": ini_ms}, timeout=30)
        r.raise_for_status()
        lote = r.json()
        if not lote:
            break
        out += lote
        ini_ms = int(tiempo(lote[-1])) + 1
        if len(lote) < params["limit"]:
            break
    return out


def bajar(symbol: str) -> pd.DataFrame:
    """
    Una fila por día UTC: cierre del perpetuo, volumen, compra de takers,
    cierre spot y funding (suma de los 3 pagos; NaN si el día no tiene los 3).
    """
    ini = int(DESDE.timestamp() * 1000)
    perp = _paginar(f"{FAPI}/klines", {"symbol": symbol, "interval": "1d", "limit": 1500},
                    ini, lambda k: k[0])
    spot = _paginar(SPOT, {"symbol": symbol, "interval": "1d", "limit": 1000},
                    ini, lambda k: k[0])
    fund = _paginar(f"{FAPI}/fundingRate", {"symbol": symbol, "limit": 1000},
                    ini, lambda f: f["fundingTime"])

    df = pd.DataFrame({
        "c": {int(k[0]) // DIA_MS: float(k[4]) for k in perp},
        "vol": {int(k[0]) // DIA_MS: float(k[5]) for k in perp},
        "taker": {int(k[0]) // DIA_MS: float(k[9]) for k in perp},
        "spot": {int(k[0]) // DIA_MS: float(k[4]) for k in spot},
    })
    pagos: Dict[int, list] = {}
    for f in fund:
        pagos.setdefault(int(f["fundingTime"]) // DIA_MS, []).append(float(f["fundingRate"]))
    df["funding"] = pd.Series({d: sum(v) for d, v in pagos.items() if len(v) == 3})
    df = df.sort_index()
    return df.reindex(range(int(df.index[0]), int(df.index[-1]) + 1))


def cargar(symbol: str) -> pd.DataFrame:
    CACHE.mkdir(parents=True, exist_ok=True)
    ruta = CACHE / f"{symbol}_diario.csv"
    if ruta.exists():
        return pd.read_csv(ruta, index_col=0)
    df = bajar(symbol)
    df.to_csv(ruta)
    return df


# ═══════════════════════════════════════════════════════════════════════════
# Factores
# ═══════════════════════════════════════════════════════════════════════════

def factores_de_precio(c: pd.Series) -> pd.DataFrame:
    """Los tres factores que salen SÓLO del precio. Se rehacen en cada barajada."""
    r = np.log(c).diff()
    vol30 = r.rolling(30, min_periods=30).std()
    vol180 = r.rolling(180, min_periods=180).std()
    return pd.DataFrame({
        "mom28": np.log(c / c.shift(28)),
        "rev3": np.log(c / c.shift(3)),
        "volratio": np.log(vol30 / vol180),
    })


def factores_otros(df: pd.DataFrame) -> pd.DataFrame:
    """
    Funding, flujo de takers y basis: promedios de 7 días con los 7 completos.

    En la barajada del nulo ESTOS NO se tocan: quedan alineados al calendario.
    """
    flujo = 2 * df["taker"] / df["vol"] - 1
    basis = df["c"] / df["spot"] - 1
    return pd.DataFrame({
        "fund7": df["funding"].rolling(7, min_periods=7).mean(),
        "flow7": flujo.rolling(7, min_periods=7).mean(),
        "basis7": basis.rolling(7, min_periods=7).mean(),
    })


def estandarizar(raw: pd.DataFrame) -> pd.DataFrame:
    """
    Cada factor contra los `VENTANA_Z` días ANTERIORES: el día t no entra en su
    propia media ni en su desvío, así un pico no se auto-atenúa.
    """
    media = raw.rolling(VENTANA_Z, min_periods=MIN_Z).mean().shift(1)
    desvio = raw.rolling(VENTANA_Z, min_periods=MIN_Z).std().shift(1)
    z = (raw - media) / desvio.where(desvio > 1e-12)
    return z[FACTORES]


def objetivo(c: pd.Series) -> pd.Series:
    """y_t = log(c_{t+5} / c_t). El último tramo queda en NaN: aún no se realizó."""
    return np.log(c.shift(-HORIZONTE) / c)


# ═══════════════════════════════════════════════════════════════════════════
# Modelo
# ═══════════════════════════════════════════════════════════════════════════

def ridge(X: np.ndarray, y: np.ndarray, alfa: float = ALFA) -> np.ndarray:
    """
    Coeficientes de cresta con y CENTRADO y SIN intercepto en la predicción.

    Centrar el objetivo en la media de entrenamiento y no sumarla después hace
    que el modelo no pueda ganar sólo por la deriva: predice desvíos respecto del
    retorno promedio, no el retorno.
    """
    yc = y - y.mean()
    p = X.shape[1]
    return np.linalg.solve(X.T @ X + alfa * np.eye(p), X.T @ yc)


def walk_forward(Z: pd.DataFrame, y: pd.Series) -> Tuple[pd.Series, Optional[int], List[np.ndarray]]:
    """
    Predicción de cada día con un modelo que NO vio ese tramo.

    En cada fecha de reajuste T se entrena con los pares t en (T-5-540, T-5]:
    t <= T-5 garantiza que el objetivo (que mira 5 días adelante) ya estaba
    realizado en T. Las predicciones de T a T+29 usan ese modelo.
    """
    n = len(Z)
    pred = pd.Series(np.nan, index=Z.index)
    X = Z.to_numpy()
    yv = y.to_numpy()
    ok = ~np.isnan(X).any(axis=1) & ~np.isnan(yv)

    t0 = None
    betas: List[np.ndarray] = []
    T = ENTRENO
    while T < n:
        lo, hi = max(0, T - HORIZONTE - ENTRENO + 1), T - HORIZONTE + 1
        idx = np.flatnonzero(ok[lo:hi]) + lo
        if len(idx) >= MIN_PARES:
            if t0 is None:
                t0 = T
            beta = ridge(X[idx], yv[idx])
            betas.append(beta)
            fin = min(T + REAJUSTE_CADA, n)
            bloque = X[T:fin]
            p = bloque @ beta
            p[np.isnan(bloque).any(axis=1)] = np.nan
            pred.iloc[T:fin] = p
            T += REAJUSTE_CADA
        else:
            T += 1
    return pred, t0, betas


def retornos_por_periodo(pred: Dict[str, pd.Series], y: Dict[str, pd.Series],
                         inicio: int) -> pd.DataFrame:
    """
    Posición cada 5 días y retorno neto de cada período, por símbolo y cartera.

    pos = +1 si la predicción es > 0, -1 si es <= 0, 0 si falta algún factor.
    ret = pos * y - COSTO * |pos - pos_anterior|, con pos_anterior = 0 al empezar.
    """
    simbolos = list(pred)
    n = len(next(iter(pred.values())))
    filas = []
    previa = {s: 0.0 for s in simbolos}
    for d in range(inicio, n - HORIZONTE, HORIZONTE):
        fila = {"d": d}
        rets = []
        for s in simbolos:
            p, yy = pred[s].iloc[d], y[s].iloc[d]
            if np.isnan(yy):
                continue
            pos = 0.0 if np.isnan(p) else (1.0 if p > 0 else -1.0)
            r = pos * yy - COSTO * abs(pos - previa[s])
            previa[s] = pos
            fila[f"pos_{s}"], fila[f"ret_{s}"], fila[f"y_{s}"] = pos, r, yy
            rets.append(r)
        if len(rets) == len(simbolos):
            fila["cartera"] = float(np.mean(rets))
            fila["bh"] = float(np.mean([fila[f"y_{s}"] for s in simbolos]))
            filas.append(fila)
    return pd.DataFrame(filas)


def sharpe_anual(r: np.ndarray) -> float:
    sd = np.std(r, ddof=1)
    return float(np.mean(r) / sd * math.sqrt(365 / HORIZONTE)) if sd > 0 else 0.0


# ═══════════════════════════════════════════════════════════════════════════
# Procedimiento completo y nulo
# ═══════════════════════════════════════════════════════════════════════════

def procedimiento(cierres: Dict[str, pd.Series], otros: Dict[str, pd.DataFrame],
                  inicio: Optional[int] = None):
    """Todo: factores, estandarización, reajustes, posiciones. Es lo que se baraja."""
    pred, ys, t0s = {}, {}, []
    for s in cierres:
        raw = pd.concat([factores_de_precio(cierres[s]), otros[s]], axis=1)
        Z = estandarizar(raw)
        ys[s] = objetivo(cierres[s])
        pred[s], t0, _ = walk_forward(Z, ys[s])
        if t0 is not None:
            t0s.append(t0)
    if len(t0s) < len(cierres):
        return None, None
    inicio = max(t0s) if inicio is None else inicio
    return retornos_por_periodo(pred, ys, inicio), inicio


def barajar_precios(cierres: Dict[str, pd.Series], rng: np.random.Generator,
                    bloque: int = BLOQUE) -> Dict[str, pd.Series]:
    """
    Baraja bloques de `bloque` días de los retornos diarios con el MISMO orden
    para todos los símbolos (conserva su dependencia) y reconstruye los precios.

    SÓLO SE BARAJA LA VENTANA EN QUE TODOS LOS SÍMBOLOS TIENEN PRECIO. BTC
    tiene tres meses más de perpetuo que ETH; ese tramo previo se deja intacto.
    Recortarlo le sacaba a BTC historia de entrenamiento y movía la fecha de su
    primer reajuste, o sea cambiaba el resultado observado respecto del
    preregistrado (que usa los datos "desde 2019-09"). Antes de esta versión,
    los NaN de ese tramo contaminaban todo el precio reconstruido y la nula
    quedaba vacía.
    """
    inicios = {s: c.first_valid_index() for s, c in cierres.items()}
    comun = max(inicios.values())
    for s, c in cierres.items():
        if c.loc[comun:].isna().any():
            raise ValueError(f"{s}: hay NaN en los cierres dentro de la ventana común; "
                             f"barajar los propagaría a todo el precio reconstruido")
    pos = {s: c.index.get_loc(comun) for s, c in cierres.items()}
    n = len(next(iter(cierres.values())))
    ini = next(iter(pos.values()))            # mismo eje para todos
    # Los retornos de la ventana son los de los días ini+1 .. n-1.
    trozos = [(i, min(i + bloque, n)) for i in range(ini + 1, n, bloque)]
    orden = rng.permutation(len(trozos))
    out = {}
    for s, c in cierres.items():
        r = np.log(c).diff().to_numpy()
        nuevo = np.concatenate([r[a:b] for a, b in (trozos[i] for i in orden)])
        logp = np.log(c.iloc[ini]) + np.concatenate([[0.0], np.cumsum(nuevo)])
        serie = c.copy()
        serie.iloc[ini:] = np.exp(logp)
        out[s] = serie
    return out


def nulo(cierres, otros, inicio, n_perm=N_PERM, semilla=SEMILLA) -> np.ndarray:
    """
    Sharpe del procedimiento completo sobre `n_perm` barajadas.

    Si una barajada no produce períodos se cuenta como fallo y, pasado el 5%,
    se corta con error: descartarlas en silencio sesgaría la nula hacia las
    barajadas que sí funcionan, y una nula así vuelve significativo cualquier
    resultado. Una corrida que devolvió 0 repeticiones válidas es lo que
    motivó esta guarda.
    """
    rng = np.random.default_rng(semilla)
    out, fallos = [], 0
    for _ in range(n_perm):
        per, _ = procedimiento(barajar_precios(cierres, rng), otros, inicio)
        if per is not None and len(per) > 10:
            out.append(sharpe_anual(per["cartera"].to_numpy()))
        else:
            fallos += 1
    if fallos > 0.05 * n_perm:
        raise RuntimeError(f"{fallos} de {n_perm} barajadas no produjeron períodos: "
                           f"la nula no es confiable")
    return np.asarray(out)


# ═══════════════════════════════════════════════════════════════════════════

def fecha(d) -> str:
    return datetime.fromtimestamp(int(d) * DIA_MS / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def main() -> int:
    datos = {s: cargar(s) for s in SIMBOLOS}
    # Cada símbolo usa TODA su historia, desde que existe su perpetuo: es lo que
    # dice el preregistro. Antes de que exista, el cierre queda en NaN y ningún
    # factor se puede calcular.
    d0 = max(int(df.index[0]) for df in datos.values())
    d1 = min(int(df.index[-1]) for df in datos.values())
    for s in SIMBOLOS:
        datos[s] = datos[s].loc[d0:d1]
    for s in SIMBOLOS:
        c = datos[s]["c"]
        huecos = int(c.loc[c.first_valid_index():].isna().sum())
        if huecos:
            raise SystemExit(f"{s}: {huecos} días sin cierre de perpetuo; el estudio no "
                             f"rellena huecos de precio")
    cierres = {s: datos[s]["c"].astype(float) for s in SIMBOLOS}
    otros = {s: factores_otros(datos[s].astype(float)) for s in SIMBOLOS}
    print(f"datos comunes: {fecha(d0)} a {fecha(d1)} ({d1 - d0 + 1} días)")

    per, inicio = procedimiento(cierres, otros)
    if per is None or len(per) < 30:
        print("no hay períodos suficientes fuera de muestra")
        return 1
    d_ini = d0 + int(per["d"].iloc[0])
    d_fin = d0 + int(per["d"].iloc[-1]) + HORIZONTE
    r = per["cartera"].to_numpy()
    sh = sharpe_anual(r)
    print(f"fuera de muestra: {fecha(d_ini)} a {fecha(d_fin)} · {len(per)} períodos de {HORIZONTE} días\n")

    print(f"Sharpe neto anualizado de la cartera 50/50: {sh:+.3f}")
    print(f"   retorno medio por período {r.mean():+.4%} · desvío {r.std(ddof=1):.4%}")

    dist = nulo(cierres, otros, inicio)
    p = float(((dist >= sh).sum() + 1) / (len(dist) + 1))
    print(f"\nNulo (bloques de {BLOQUE} días barajados, procedimiento completo, {len(dist)} repeticiones)")
    print(f"   Sharpe del nulo: mediana {np.median(dist):+.3f} · p95 {np.percentile(dist, 95):+.3f} "
          f"· máximo {dist.max():+.3f}")
    print(f"   p unilateral = {p:.4f}")

    mitad = len(per) // 2
    m1, m2 = float(r[:mitad].mean()), float(r[mitad:].mean())
    print(f"\nPor mitades: {fecha(d_ini)} a {fecha(d0 + int(per['d'].iloc[mitad]))}: {m1:+.4%}   ·   "
          f"resto: {m2:+.4%}")

    print("\nDescriptivo (NO decide nada, declarado de antemano)")
    bh = per["bh"].to_numpy()
    print(f"   comprar y mantener 50/50, mismo período: Sharpe {sharpe_anual(bh):+.3f} "
          f"· correlación con la estrategia {np.corrcoef(r, bh)[0, 1]:+.3f}")
    años = [datetime.fromtimestamp((d0 + int(d)) * DIA_MS / 1000, tz=timezone.utc).year for d in per["d"]]
    for a in sorted(set(años)):
        m = np.array(años) == a
        print(f"   {a}: {m.sum():3} períodos · retorno neto acumulado {r[m].sum():+.2%}")
    for s in SIMBOLOS:
        pos = per[f"pos_{s}"].to_numpy()
        print(f"   {s}: largo {np.mean(pos > 0):.0%} · corto {np.mean(pos < 0):.0%} · "
              f"sin posición {np.mean(pos == 0):.0%} · cambios de signo {np.mean(np.abs(np.diff(pos)) > 1):.0%}")

    c1 = sh >= SHARPE_MIN
    c2 = p < P_MAX
    c3 = m1 > 0 and m2 > 0
    print("\nVeredicto (criterio preregistrado)")
    print(f"   1. Sharpe neto >= {SHARPE_MIN}: {'SÍ' if c1 else 'NO'}  ({sh:+.3f})")
    print(f"   2. p unilateral < {P_MAX}: {'SÍ' if c2 else 'NO'}  ({p:.4f})")
    print(f"   3. media neta positiva en las dos mitades: {'SÍ' if c3 else 'NO'}  ({m1:+.4%} / {m2:+.4%})")
    ok = c1 and c2 and c3
    print(f"\n   >> {'ÉXITO' if ok else 'FRACASO'}: " + (
        "se aplican las puertas de la Fase 4 antes de pensar en operar" if ok else
        ("depende del régimen: se trata como fracaso" if (c1 and c2) else
         "el modelo de factores diarios con estos seis se descarta; no se prueban variantes")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
