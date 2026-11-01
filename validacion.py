#!/usr/bin/env python3
"""
validacion.py — Lo que un backtest tiene que pasar antes de creerle.

POR QUÉ EXISTE
--------------
Esta semana un backtest positivo resultó ser la tendencia de octubre (los pools
CHICOS también daban +0,54R) y otro acertaba 58% con un R:R en el que las
comisiones se comían la ventaja exacta. Un backtest positivo no es evidencia:
lo es contra qué se lo compara y cuántas cosas se probaron antes de quedarse
con él.

Este módulo junta las cuatro herramientas que el plan (docs/INVESTIGACION_
ESTRATEGIAS.md, sección 3.2) pide para cada bot, con las mismas entradas para
cualquier setup: una serie de retornos por período.

    1. REGISTRO DE INTENTOS   cuántas configuraciones se probaron, incluidas las
                              que se descartaron. Sin ese número el DSR no se
                              puede calcular.
    2. DEFLATED SHARPE        el Sharpe, descontado por esa cantidad de intentos,
                              por la asimetría y por la curtosis.
    3. PBO                    la probabilidad de que la mejor configuración
                              dentro de la muestra rinda por debajo de la
                              mediana fuera de ella.
    4. STRESS                 qué le pasa al resultado con costos mayores,
                              sin los mejores trades y con otro orden.
    5. PERMUTACIÓN            el Sharpe de la mejor configuración contra el que
                              da la misma búsqueda sobre el mismo activo con el
                              ORDEN barajado: conserva la deriva y destruye la
                              predictibilidad. Es el nulo que el DSR no tiene.

REFERENCIAS
-----------
Bailey & López de Prado (2014), "The Deflated Sharpe Ratio", Journal of
Portfolio Management 40(5):94-107.
Bailey, Borwein, López de Prado & Zhu (2014), "Pseudo-Mathematics and Financial
Charlatanism" y "The Probability of Backtest Overfitting" (validación cruzada
combinatoria simétrica, CSCV).

LO QUE ESTO NO PUEDE HACER
--------------------------
No arregla un backtest mal planteado: si el nulo es degenerado o hay mirada al
futuro, estas cuentas lo certifican con mucha precisión. Y el DSR es tan
honesto como el conteo de intentos: contar de menos lo vuelve optimista.

Dos límites medidos al probar el propio módulo, que conviene tener presentes:

  - UN PBO SUELTO ES MUY RUIDOSO. Sobre ruido puro (20 configuraciones, 1.600
    períodos) el PBO promedia 0,55 pero con desvío de 0,18: entre 0,23 y 0,89
    según el dataset. Un 0,69 sobre ruido es normal. Por eso existe
    `pbo_con_nulo`, que lo compara con el PBO de ruido de la misma forma, y por
    eso no hay que leer el PBO a secas.

  - EL DSR ASUME QUE SIN HABILIDAD EL SHARPE ES CERO, y eso es falso para una
    estrategia long/short sobre un activo con deriva. Si la señal es positiva
    más veces que negativa porque el activo sube, la media es positiva SIN
    ninguna habilidad. Medido sobre momentum semanal de BTC: DSR 0,97 ("pasa")
    y, fuera de la muestra original, p de permutación 0,05 y por debajo de
    comprar y mantener. El DSR corrige por cuántas cosas se probaron, no por
    qué se espera encontrar con cero habilidad. Para eso está
    `permutacion_max_sharpe`. Usar las dos.

  - EL PBO NO DETECTA UN EDGE QUE VIVE EN UN SOLO TRAMO. Si una configuración
    ganó sólo en el primer cuarto de la historia, esos bloques caen a ambos
    lados de la partición y sólo en el 3,8% de las combinaciones quedan todos
    del lado de entrenamiento: el PBO da bajo, y está bien calculado. Ese caso
    —el de la tendencia de octubre— lo atrapa `estres(etiquetas=...)` cortando
    por régimen, no el PBO.

Uso:
    python3 validacion.py resumen          # los intentos registrados
"""

from __future__ import annotations

import itertools
import json
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from statistics import NormalDist
from typing import Dict, Iterable, List, Optional, Sequence

import numpy as np

_N = NormalDist()
EULER_MASCHERONI = 0.5772156649015329

# El registro vive en el repo —es un cuaderno de investigación, no estado de
# runtime— y se puede redirigir cuando el script corre en otra máquina.
INTENTOS_PATH = Path(os.environ.get(
    "INTENTOS_PATH",
    str(Path(__file__).resolve().parent / "investigacion" / "intentos.jsonl")))


# ═══════════════════════════════════════════════════════════════════════════
# 1. Registro de intentos
# ═══════════════════════════════════════════════════════════════════════════

def registrar_intento(familia: str, descripcion: str, *, n_configs: int = 1,
                      params: Optional[Dict] = None,
                      metricas: Optional[Dict] = None,
                      fuente: str = "", reconstruido: bool = False,
                      aproximado: bool = False, unico: bool = True,
                      path: Optional[Path] = None) -> Dict:
    """
    Anota que se probaron `n_configs` configuraciones de una misma pregunta.

    `familia` es la PREGUNTA, no el script: todo lo que se examinó para
    contestar "¿esto tiene edge?" cuenta junto, porque el DSR descuenta la
    elección del máximo sobre ese conjunto. Dos familias distintas se descuentan
    por separado.

    Una línea puede valer varias configuraciones (`n_configs`), para anotar un
    barrido entero sin escribir cada punto. `reconstruido` marca lo que se
    anotó después de hecho, de memoria del trabajo, y `aproximado` que el
    conteo es una estimación: ambos existen para que el cuaderno no pretenda
    una exactitud que no tiene.

    `unico` (por defecto) evita contar dos veces lo mismo: volver a correr un
    script que ya registró su barrido NO son configuraciones nuevas, y sumarlas
    inflaría el N del DSR en cada corrida. La clave es (familia, descripción).
    """
    if unico:
        for previa in leer_intentos(path):
            if (previa.get("familia") == familia
                    and previa.get("descripcion") == descripcion):
                return previa
    fila = {
        "t": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "familia": familia,
        "descripcion": descripcion,
        "n_configs": int(n_configs),
        "params": params or {},
        "metricas": metricas or {},
        "fuente": fuente,
        "reconstruido": reconstruido,
        "aproximado": aproximado,
    }
    p = path or INTENTOS_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(fila, ensure_ascii=False) + "\n")
    return fila


def leer_intentos(path: Optional[Path] = None) -> List[Dict]:
    p = path or INTENTOS_PATH
    if not p.exists():
        return []
    out = []
    with p.open(encoding="utf-8") as fh:
        for linea in fh:
            linea = linea.strip()
            if not linea:
                continue
            try:
                out.append(json.loads(linea))
            except json.JSONDecodeError:
                continue
    return out


def n_intentos(familia: str, path: Optional[Path] = None) -> int:
    """Cuántas configuraciones lleva probadas una familia."""
    return sum(int(f.get("n_configs", 1)) for f in leer_intentos(path)
               if f.get("familia") == familia)


# ═══════════════════════════════════════════════════════════════════════════
# 2. Sharpe, PSR, DSR
# ═══════════════════════════════════════════════════════════════════════════

def _momentos(r: np.ndarray) -> Dict[str, float]:
    """Sharpe por período, asimetría y curtosis (cruda: la normal vale 3)."""
    r = np.asarray(r, dtype=float)
    n = len(r)
    if n < 3:
        return {"n": n, "sr": 0.0, "skew": 0.0, "kurt": 3.0}
    mu = r.mean()
    sd = r.std(ddof=1)
    if sd == 0:
        return {"n": n, "sr": 0.0, "skew": 0.0, "kurt": 3.0}
    z = (r - mu) / r.std(ddof=0)
    return {"n": n, "sr": float(mu / sd),
            "skew": float((z ** 3).mean()), "kurt": float((z ** 4).mean())}


def sharpe_anualizado(r: Sequence[float], periodos_por_anio: float) -> float:
    return _momentos(np.asarray(r))["sr"] * math.sqrt(periodos_por_anio)


def psr(r: Sequence[float], sr_ref: float = 0.0) -> float:
    """
    Probabilistic Sharpe Ratio: la probabilidad de que el Sharpe verdadero
    supere `sr_ref`, dado que se observó este con esta muestra.

    Corrige por el largo de la serie, la asimetría y la curtosis. Un Sharpe de
    1 sobre 30 observaciones y sobre 3.000 no significan lo mismo.
    """
    m = _momentos(np.asarray(r))
    n, sr = m["n"], m["sr"]
    if n < 3:
        return float("nan")
    den = 1 - m["skew"] * sr + (m["kurt"] - 1) / 4 * sr ** 2
    if den <= 0:
        return float("nan")
    return _N.cdf((sr - sr_ref) * math.sqrt(n - 1) / math.sqrt(den))


def sr0_esperado(n_trials: int, var_sharpes: float) -> float:
    """
    El Sharpe máximo que se espera encontrar por puro azar entre `n_trials`
    configuraciones sin edge. Es el umbral que el Sharpe observado tiene que
    superar para que haya algo que celebrar.
    """
    if n_trials <= 1 or var_sharpes <= 0:
        return 0.0
    g = EULER_MASCHERONI
    return math.sqrt(var_sharpes) * (
        (1 - g) * _N.inv_cdf(1 - 1 / n_trials)
        + g * _N.inv_cdf(1 - 1 / (n_trials * math.e)))


def dsr(r: Sequence[float], n_trials: int,
        sharpes_trials: Optional[Sequence[float]] = None) -> Dict:
    """
    Deflated Sharpe Ratio de la configuración elegida.

    `r`               retornos por período de la configuración que ganó.
    `n_trials`        cuántas configuraciones se probaron para llegar a ella
                      (usar `n_intentos(familia)`, no sólo las que se grafican).
    `sharpes_trials`  los Sharpes por período de TODAS las probadas, si se
                      tienen: de ahí sale la varianza entre intentos. Si no, se
                      usa la teórica 1/(T-1), que es la de un Sharpe de ruido.

    Devuelve el DSR (una probabilidad: arriba de ~0,95 hay evidencia) y los
    números intermedios, para poder ver de dónde sale.
    """
    m = _momentos(np.asarray(r))
    n = m["n"]
    if sharpes_trials is not None and len(sharpes_trials) >= 2:
        var_sr = float(np.var(np.asarray(sharpes_trials, dtype=float), ddof=1))
        origen_var = "medida entre los intentos"
    else:
        var_sr = 1.0 / max(n - 1, 1)
        origen_var = "teórica 1/(T-1)"
    sr0 = sr0_esperado(n_trials, var_sr)
    return {
        "dsr": psr(r, sr_ref=sr0),
        "psr_vs_cero": psr(r, sr_ref=0.0),
        "sr_observado": m["sr"],
        "sr0_por_azar": sr0,
        "n_trials": n_trials,
        "n_obs": n,
        "skew": m["skew"], "kurt": m["kurt"],
        "var_entre_intentos": var_sr, "origen_var": origen_var,
    }


def min_trl(r: Sequence[float], sr_ref: float = 0.0, alfa: float = 0.05) -> float:
    """
    Cuántas observaciones hacen falta para que el Sharpe observado sea
    significativo contra `sr_ref` al nivel `alfa`. `inf` si ni siquiera lo
    supera: en ese caso ninguna muestra alcanza.
    """
    m = _momentos(np.asarray(r))
    sr = m["sr"]
    if sr <= sr_ref:
        return float("inf")
    den = 1 - m["skew"] * sr + (m["kurt"] - 1) / 4 * sr ** 2
    return 1 + den * (_N.inv_cdf(1 - alfa) / (sr - sr_ref)) ** 2


def min_btl_anios(n_trials: int, sr_anual: float) -> float:
    """
    Años de backtest mínimos para que un Sharpe anual de `sr_anual` no sea
    esperable por azar entre `n_trials` configuraciones (Bailey et al. 2014):
    MinBTL ≈ 2·ln(N) / SR². Con más intentos hace falta más historia, y con
    28 días de datos casi nada se puede afirmar.
    """
    if n_trials <= 1 or sr_anual <= 0:
        return 0.0
    return 2 * math.log(n_trials) / sr_anual ** 2


# ═══════════════════════════════════════════════════════════════════════════
# 3. PBO por validación cruzada combinatoria simétrica (CSCV)
# ═══════════════════════════════════════════════════════════════════════════

def pbo_cscv(matriz: np.ndarray, s: int = 16, max_combos: int = 20000,
             semilla: int = 0) -> Dict:
    """
    Probability of Backtest Overfitting.

    `matriz` tiene T filas (períodos) y N columnas (configuraciones). Se corta
    en `s` bloques contiguos; cada combinación de s/2 bloques es la muestra de
    entrenamiento y el resto la de prueba. En cada una se elige la
    configuración de mayor Sharpe adentro y se mira en qué lugar queda afuera.

    PBO = proporción de combinaciones en las que la elegida queda por debajo de
    la mediana fuera de la muestra. Con puro ruido da ~0,5. Cerca de 0 es lo
    que se quiere; arriba de 0,5, elegir la mejor es peor que tirar una moneda.

    Los bloques son CONTIGUOS a propósito: barajar períodos rompería la
    autocorrelación y regalaría un resultado mejor del que hay.
    """
    m = np.asarray(matriz, dtype=float)
    t, n = m.shape
    if n < 2:
        raise ValueError("hacen falta al menos 2 configuraciones para comparar")
    if s % 2:
        s += 1
    largo = t // s
    if largo < 2:
        raise ValueError(f"{t} períodos no alcanzan para {s} bloques")
    m = m[:largo * s]

    bloques = m.reshape(s, largo, n)
    suma = bloques.sum(axis=1)                 # (s, n)
    suma2 = (bloques ** 2).sum(axis=1)

    todas = list(itertools.combinations(range(s), s // 2))
    if len(todas) > max_combos:
        rng = np.random.default_rng(semilla)
        todas = [todas[i] for i in rng.choice(len(todas), max_combos, replace=False)]

    def sharpe_de(idx: Sequence[int]) -> np.ndarray:
        k = len(idx) * largo
        mu = suma[list(idx)].sum(axis=0) / k
        var = suma2[list(idx)].sum(axis=0) / k - mu ** 2
        var = np.maximum(var * k / (k - 1), 0.0)
        sd = np.sqrt(var)
        return np.where(sd > 0, mu / np.where(sd > 0, sd, 1.0), 0.0)

    todos = set(range(s))
    logits, deg, sr_oos_elegido = [], [], []
    for comb in todas:
        resto = sorted(todos - set(comb))
        sr_is = sharpe_de(comb)
        sr_oos = sharpe_de(resto)
        mejor = int(np.argmax(sr_is))
        # rango medio fuera de la muestra, para que los empates no sesguen
        menores = float((sr_oos < sr_oos[mejor]).sum())
        iguales = float((sr_oos == sr_oos[mejor]).sum())
        rango = menores + (iguales + 1) / 2          # 1..N
        omega = rango / (n + 1)
        logits.append(math.log(omega / (1 - omega)))
        deg.append(sr_is[mejor] - sr_oos[mejor])
        sr_oos_elegido.append(sr_oos[mejor])

    logits = np.asarray(logits)
    return {
        "pbo": float((logits <= 0).mean()),
        "n_configs": n,
        "n_periodos": int(largo * s),
        "n_combinaciones": len(todas),
        "degradacion_sr": float(np.mean(deg)),
        "sr_oos_medio_del_elegido": float(np.mean(sr_oos_elegido)),
        "prob_perdida_oos": float((np.asarray(sr_oos_elegido) < 0).mean()),
        "logit_mediano": float(np.median(logits)),
    }


def permutacion_max_sharpe(ret: Sequence[float], f_matriz, n_perm: int = 1000,
                           semilla: int = 0, bloque: int = 1) -> Dict:
    """
    El Sharpe de la mejor configuración contra el de la MISMA BÚSQUEDA sobre el
    mismo activo con el orden barajado.

    `ret`       retornos por período del ACTIVO (no de la estrategia).
    `f_matriz`  función que recibe una serie de retornos y devuelve la matriz
                (períodos x configuraciones) de retornos de cada configuración.
                Se llama una vez con la serie real y n_perm veces con barajadas.
    `bloque`    1 baraja período a período; mayor baraja bloques contiguos y
                conserva algo de la dependencia local.

    Por qué existe: barajar conserva la distribución y la deriva del activo y
    destruye cualquier relación entre el pasado y el futuro. Si la estrategia
    gana igual con las semanas barajadas, lo que gana es la deriva. Y como en
    cada barajada se vuelve a tomar el MEJOR de las N, la selección queda
    descontada sin necesidad de contar intentos.

    p_valor = (barajadas con Sharpe >= observado + 1) / (n_perm + 1).
    """
    r = np.asarray(ret, dtype=float)

    def mejor_sharpe(serie: np.ndarray):
        m = np.asarray(f_matriz(serie), dtype=float)
        sd = m.std(axis=0, ddof=1)
        sr = np.where(sd > 0, m.mean(axis=0) / np.where(sd > 0, sd, 1.0), 0.0)
        return float(sr.max()), int(sr.argmax())

    obs, mejor = mejor_sharpe(r)
    rng = np.random.default_rng(semilla)
    t = len(r)
    b = max(1, int(bloque))
    nulo = np.empty(n_perm)
    for i in range(n_perm):
        if b == 1:
            barajada = rng.permutation(r)
        else:
            trozos = [r[j:j + b] for j in range(0, t, b)]
            orden = rng.permutation(len(trozos))
            barajada = np.concatenate([trozos[j] for j in orden])[:t]
        nulo[i] = mejor_sharpe(barajada)[0]
    return {
        "sr_obs": obs, "mejor_idx": mejor,
        "nulo_p50": float(np.percentile(nulo, 50)),
        "nulo_p95": float(np.percentile(nulo, 95)),
        "p_valor": float(((nulo >= obs).sum() + 1) / (n_perm + 1)),
        "n_perm": n_perm,
    }


def pbo_con_nulo(matriz: np.ndarray, s: int = 16, n_nulo: int = 30,
                 max_combos: int = 2000, semilla: int = 0) -> Dict:
    """
    El PBO de la matriz, junto con el que daría ruido puro de la MISMA forma.

    Un PBO suelto no se puede leer: sobre ruido varía entre 0,2 y 0,9. Esto
    simula `n_nulo` matrices de ruido con los mismos T y N, calcula el PBO de
    cada una y devuelve en qué lugar de esa distribución cae el observado.

    `por_debajo_del_nulo` es True cuando el PBO observado es menor que el
    percentil 5 del ruido: recién ahí hay evidencia de que elegir la mejor
    configuración sirve de algo. Si cae adentro del rango del ruido, la
    selección no se distingue de tirar una moneda, diga lo que diga el número.
    """
    m = np.asarray(matriz, dtype=float)
    obs = pbo_cscv(m, s=s, max_combos=max_combos, semilla=semilla)
    rng = np.random.default_rng(semilla + 1)
    t, n = m.shape
    nulo = np.array([
        pbo_cscv(rng.normal(0, 1, (t, n)), s=s, max_combos=max_combos,
                 semilla=semilla)["pbo"]
        for _ in range(n_nulo)])
    p05, p50, p95 = (float(x) for x in np.percentile(nulo, [5, 50, 95]))
    obs.update({
        "nulo_p05": p05, "nulo_p50": p50, "nulo_p95": p95,
        "nulo_media": float(nulo.mean()),
        "por_debajo_del_nulo": obs["pbo"] < p05,
        "percentil_en_el_nulo": float((nulo < obs["pbo"]).mean()),
    })
    return obs


# ═══════════════════════════════════════════════════════════════════════════
# 4. Batería de stress
# ═══════════════════════════════════════════════════════════════════════════

def _max_drawdown(r: np.ndarray) -> float:
    curva = np.cumsum(r)
    pico = np.maximum.accumulate(np.concatenate(([0.0], curva)))[1:]
    return float((pico - curva).max()) if len(curva) else 0.0


def estres(r_bruto: Sequence[float], *, costo: float = 0.0,
           etiquetas: Optional[Sequence[str]] = None,
           bloque: int = 5, n_boot: int = 2000, limite_perdida: float = 3.0,
           semilla: int = 0) -> Dict:
    """
    Qué le pasa al resultado cuando las cosas salen peor que en el backtest.

    `r_bruto`  resultado de cada operación ANTES de costos, en la unidad que se
               use (típicamente R). Se pide bruto para poder escalar los costos.
    `costo`    costo por operación en esa misma unidad (0,19R en este bot).

    Escenarios:
      costos x1, x2, x3       cuánta holgura tiene el edge. Si con x2 ya es
                              negativo, el edge es el costo.
      sin los mejores         quitando el 1%, el 5% y el 10% de mejores
                              operaciones: si el resultado depende de un
                              puñado, no es un edge sino una racha.
      peor ventana            el peor tramo de `bloque*4` operaciones seguidas.
      remuestreo por bloques  reordena la historia preservando rachas, y
                              estima drawdown y probabilidad de tocar
                              `limite_perdida` (el kill switch diario).
      por etiqueta            si se pasa (p. ej. régimen), el resultado de cada
                              grupo por separado: ¿vive en un solo régimen?

    NO cubre latencia, feed caído ni los siete eventos de cascada: esos
    necesitan el simulador del propio setup, no una lista de resultados.
    """
    rb = np.asarray(r_bruto, dtype=float)
    n = len(rb)
    if n < 10:
        raise ValueError("menos de 10 operaciones: el stress no dice nada")

    def resumen(x: np.ndarray) -> Dict:
        return {"media": float(x.mean()), "total": float(x.sum()),
                "acierto": float((x > 0).mean()), "max_dd": _max_drawdown(x)}

    out: Dict = {"n": n, "costo": costo}
    out["costos"] = {f"x{k}": resumen(rb - costo * k) for k in (1, 2, 3)}

    neto = rb - costo
    orden = np.sort(neto)[::-1]
    out["sin_los_mejores"] = {}
    for pct in (0.01, 0.05, 0.10):
        k = max(1, int(round(n * pct)))
        resto = orden[k:]
        out["sin_los_mejores"][f"{int(pct*100)}%"] = {
            "quitadas": k, "media": float(resto.mean()), "total": float(resto.sum())}

    ventana = max(5, min(n, bloque * 4))
    sumas = np.convolve(neto, np.ones(ventana), mode="valid")
    out["peor_ventana"] = {"largo": ventana, "suma": float(sumas.min()),
                           "media": float(sumas.min() / ventana)}

    rng = np.random.default_rng(semilla)
    b = max(1, min(bloque, n))
    n_bloques = math.ceil(n / b)
    totales, dds, toca = [], [], 0
    for _ in range(n_boot):
        ini = rng.integers(0, n - b + 1, n_bloques)
        remuestra = np.concatenate([neto[i:i + b] for i in ini])[:n]
        totales.append(remuestra.sum())
        dds.append(_max_drawdown(remuestra))
        if (np.cumsum(remuestra) <= -limite_perdida).any():
            toca += 1
    totales, dds = np.asarray(totales), np.asarray(dds)
    out["remuestreo"] = {
        "total_p5": float(np.percentile(totales, 5)),
        "total_p50": float(np.percentile(totales, 50)),
        "total_p95": float(np.percentile(totales, 95)),
        "prob_total_negativo": float((totales < 0).mean()),
        "dd_p50": float(np.percentile(dds, 50)),
        "dd_p95": float(np.percentile(dds, 95)),
        "prob_toca_limite": toca / n_boot,
        "limite_perdida": limite_perdida,
    }

    if etiquetas is not None:
        et = np.asarray(etiquetas)
        out["por_etiqueta"] = {
            str(e): {"n": int((et == e).sum()),
                     "media": float(neto[et == e].mean())}
            for e in sorted(set(et.tolist()), key=str)}
    return out


# ═══════════════════════════════════════════════════════════════════════════
# Presentación
# ═══════════════════════════════════════════════════════════════════════════

def veredicto(pbo: Optional[Dict] = None, dsr_valor: Optional[float] = None,
              p_perm: Optional[float] = None) -> str:
    """
    Una lectura en una línea, con umbrales fijados de antemano.

    El PBO se lee SIEMPRE contra su referencia de ruido (`pbo_con_nulo`), no
    contra un corte fijo: sobre ruido puro promedia 0,55 y varía entre 0,2 y
    0,9, así que "PBO > 0,5 = sobreajuste" llamaría sobreajuste al azar.
    """
    partes = []
    if dsr_valor is not None and not math.isnan(dsr_valor):
        partes.append("DSR " + ("pasa" if dsr_valor >= 0.95 else
                                "no alcanza" if dsr_valor >= 0.5 else "falla"))
    if p_perm is not None:
        partes.append(f"permutación {'pasa' if p_perm < 0.05 else 'no pasa'} "
                      f"(p={p_perm:.3f})")
    if pbo is not None:
        if pbo.get("por_debajo_del_nulo"):
            partes.append("PBO bajo el ruido")
        elif pbo["pbo"] >= pbo.get("nulo_p95", 1.0):
            partes.append("PBO peor que el ruido")
        else:
            partes.append("PBO dentro del ruido (no concluyente)")
    return " · ".join(partes) or "sin datos"


def _resumen_cli() -> int:
    filas = leer_intentos()
    if not filas:
        print(f"sin intentos registrados en {INTENTOS_PATH}")
        return 0
    por_fam: Dict[str, Dict] = {}
    for f in filas:
        d = por_fam.setdefault(f["familia"], {"n": 0, "aprox": False, "rec": False})
        d["n"] += int(f.get("n_configs", 1))
        d["aprox"] |= bool(f.get("aproximado"))
        d["rec"] |= bool(f.get("reconstruido"))
    print(f"{'familia':34} {'intentos':>9}  notas")
    for fam, d in sorted(por_fam.items()):
        notas = []
        if d["aprox"]:
            notas.append("conteo aproximado")
        if d["rec"]:
            notas.append("reconstruido")
        print(f"{fam:34} {d['n']:>9}  {', '.join(notas)}")
    print(f"\n{sum(d['n'] for d in por_fam.values())} configuraciones en "
          f"{len(por_fam)} familias · {INTENTOS_PATH}")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "resumen"
    raise SystemExit(_resumen_cli() if cmd == "resumen" else
                     print(__doc__) or 0)
