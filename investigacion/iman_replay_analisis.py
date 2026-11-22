#!/usr/bin/env python3
"""
iman_replay_analisis.py — Paso 3 del plan del imán: ¿un imán hecho sólo con zonas RELEVANTES le gana al imán de producción?

═══════════════════════════════════ PRE-REGISTRO (fijado y commiteado ANTES de generar datos) ═══════════════════════════════════

ENMIENDA 2026-11-22 (ANTES de generar una sola fila y de mirar ningún contraste; motivo: decisión de alcance de Ezequiel, "sólo BTC, ningún
otro activo"; no responde a ningún resultado). Versión original: BTC, ETH y SOL promediados. Cambios, y sólo estos:
  * Símbolo único: BTCUSDT. No hay promedio entre símbolos; el nulo (desplazamiento circular) y el bootstrap de bloques se aplican a la serie de BTC.
  * Estabilidad: la condición "Δ24 > 0 en >= 2 de los 3 símbolos" se reemplaza por "Δ24 > 0 en las dos mitades del año" (se mantiene "en >= 3 de 4 trimestres").
  * Todo lo demás queda igual: instantes, horizontes, controles, placebo, Holm, MDE, umbrales, puertas y la evaluación prospectiva del 2027-03-23 (con BTC).
  * Costo declarado: menos potencia (una serie en vez de tres, aunque muy correlacionadas): el MDE va a subir y (iii) es más probable. Un resultado a
    favor valdría sólo para BTC. La puerta P2 ya pasó (6/6, BTC y ETH) antes de esta enmienda; lo de ETH deja de ser necesario.

PREGUNTA ÚNICA. Δ = ρp(B5) − ρp(A60): ¿el imán con zonas relevantes (B5) anticipa el retorno mejor que el imán de producción (A60),
una vez descontado lo que explica el propio recorrido del precio?

DATOS (replay as-of, qa/replay_iman.py). El modelo y el render REALES se vuelven a correr con el reloj congelado en cada instante t y sólo
con datos asentados hasta t (velas cerradas, muestras de OI con sello <= t). En cada t se registra lo que la bitácora de producción
habría anotado (`_anotar_iman`, iman_v 3):
  A60   score de la columna 1h (gravedad d0=2% sobre `acumulados_ancho`, hasta ±60%) = imán de producción v2
  B5    `ext.b5` (gravedad sobre zonas relevantes de ±5%: ventana 0,5%, >= 35% de la mayor) = la noción nueva
  A20   iman(acumulados) de 1h (±20%) = producción v1, sólo como sensibilidad y para la puerta de fidelidad
Símbolo: BTCUSDT (ver ENMIENDA; el original era BTC, ETH y SOL). Instantes: cada 8 h (00/08/16 UTC) de 2025-11-01T00:00 a
2026-10-25T16:00 (t + 72 h termina antes del 2026-10-29, primer día usado en los pasos 0-1: fuera de muestra). El OI de todo el período
sale de Binance Vision.

RESULTADO. Retorno logarítmico entre el cierre de 5 m en t + 10 min y el cierre en t + 10 min + h (embargo de 10 min contra cualquier
fuga de minutos en el sello del OI). Horizonte PRIMARIO h = 24 h; confirmatorio h = 72 h.

CONTROLES (fijos). Retorno pasado a 4, 24, 72 y 168 h; posición del precio en su rango de 168 h; volatilidad realizada de 24 h; y el
IMÁN PLACEBO de cada predictor: el mismo cálculo (A60 para A60, B5 para B5) sobre un mapa sintético que sólo depende del precio
(en cada vela de 5 m nacen pools de notional 1 en 10/25/50/100x, long y short, con el precio de liquidación del modelo; mueren al ser
cruzados o a los 28 días). Contiene la mecánica de lo barrido sin información de interés abierto.

ESTADÍSTICO. Por símbolo: todo a rangos; predictor y retorno se residualizan por MCO contra los controles (Frisch-Waugh); ρp = correlación
de los residuos (un solo símbolo: no hay promedio). Δh = ρp(B5) − ρp(A60), cada uno con sus propios controles.
NULO: desplazamiento circular de los predictores residualizados (los dos a la vez para Δ), desplazamientos de
>= max(48 h, 2h) (6 instantes a 24 h, 18 a 72 h), enumeración completa. IC95: bootstrap de bloques de 7 días (21 instantes),
2000 réplicas, semilla 20261123. Holm sobre los dos contrastes Δ24 y Δ72. MDE = 2,8 × desvío del nulo de Δ.

PUERTAS (antes de mirar el resultado; si alguna falla, NO se lee el contraste y la decisión es (iii)):
  P1 sin anticipación: alterar todo lo posterior a t no cambia la fila (test sintético + una verificación con datos reales).
  P2 fidelidad contra la verdad as-of guardada en vivo, en instantes del período 2026-11-17..2026-11-21 (el modelo no cambió desde el
     congelamiento del 16/11, así que el replay corre el MISMO código que produjo esas lecturas; 30 instantes por símbolo y fuente,
     elegidos con semilla fija entre los disponibles):
     - A5/B5 del replay vs los mismos calculados con los snapshots de pools (BTC, ETH): correlación >= 0,9 y |sesgo medio| <= 0,05
     - A20 del replay vs la columna 1h de la bitácora v1 (BTC, ETH, misma hora): correlación >= 0,9 y |sesgo medio| <= 0,05

REGLA DE DECISIÓN (se evalúa en este orden):
  (i)  ADOPTAR la relevancia en el imán si se cumplen TODAS: Δ24 >= +0,03 con IC95 que excluye 0; Δ72 > 0; p de Holm < 0,05 en Δ24 y Δ72;
       ρp(B5) a 24 h > 0 con p < 0,05; signo de Δ24 positivo en >= 3 de los 4 trimestres y en las 2 mitades del año; puertas P1-P2 pasadas.
  (ii) DEJARLO COMO ESTÁ y cerrar la familia `iman_relevancia` si: Δ24 <= 0; o IC95(Δ24) incluye 0 y MDE <= 0,03; o ni ρp(A60) ni ρp(B5)
       tienen p < 0,05 a 24 h (el imán no aporta nada más allá del recorrido del precio).
  (iii) SEGUIR ESPERANDO (evaluación prospectiva única el 2027-03-23 con las mismas reglas sobre la bitácora v3) si una puerta falla o si
       IC95(Δ24) incluye 0 con MDE > 0,05.
  Cualquier otro caso: (ii). Si la evaluación del 2027-03-23 también es inconclusa: (ii). Después de eso la familia se cierra.
  Prohibido cambiar FRAC_RELEVANTE (35%), ANCHO_ZONA (0,5%), D0 (2%), la banda, los controles, los horizontes o las fechas después de ver datos.

══════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════

    python investigacion/iman_replay_analisis.py --filas <carpeta con SIM.*.jsonl> --velas <carpeta con velas5m_SIM.npz> [--puertas puertas.json]
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "investigacion"))

SIMBOLOS = ("BTCUSDT",)          # enmienda 2026-11-22: sólo BTC (originalmente BTC, ETH y SOL)
DESDE = "2025-11-01T00:00:00Z"
HASTA = "2026-10-25T16:00:00Z"
PASO_H = 8
HORIZONTES_H = (24, 72)
EMBARGO_MS = 10 * 60_000
HORA = 3_600_000
LEVS = (10, 25, 50, 100)
MMR = 0.004
VIDA_VELAS = 8064
D0 = 0.02
SEMILLA = 20261123
N_BOOT = 2000
BLOQUE = 21                       # instantes de 8 h = 7 días
CONTROLES = ("r4", "r24", "r72", "r168", "pos168", "vol24")


def _ts(s: str) -> int:
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000)


def instantes() -> np.ndarray:
    return np.arange(_ts(DESDE), _ts(HASTA) + 1, PASO_H * HORA)


# ───────────────────────────── placebo: mapa que sólo depende del precio ─────────────────────────────

def pools_placebo(hi: np.ndarray, lo: np.ndarray, cl: np.ndarray):
    """Todos los pools sintéticos con nacimiento, precio de liquidación, lado y vela de muerte (cruce o vencimiento a 28 días)."""
    n = len(cl)
    nac, liq, corto, muer = [], [], [], []
    for lev in LEVS:
        for es_corto in (False, True):
            lq = cl * ((1 + 1 / lev - MMR) if es_corto else (1 - 1 / lev + MMR))
            for i in range(n - 1):
                f = slice(i + 1, min(n, i + 1 + VIDA_VELAS))
                cruce = (hi[f] >= lq[i]) if es_corto else (lo[f] <= lq[i])
                j = i + 1 + int(np.argmax(cruce)) if cruce.any() else i + VIDA_VELAS
                nac.append(i); liq.append(lq[i]); corto.append(es_corto); muer.append(j)
    return np.array(nac), np.array(liq), np.array(corto), np.array(muer)


def placebos_en(t5: np.ndarray, cl: np.ndarray, pp, ts: np.ndarray, variantes) -> Tuple[np.ndarray, np.ndarray]:
    """A60-placebo y B5-placebo en cada t (última vela de 5 m cerrada en t). `variantes` = la función de producción (render.variantes_iman)."""
    nac, liq, corto, muer = pp
    a60 = np.full(len(ts), np.nan)
    b5 = np.full(len(ts), np.nan)
    for m, t in enumerate(ts):
        k = int(np.searchsorted(t5, t, side="left")) - 1
        if k < 1 or t5[k] + 300_000 > t:
            continue
        p = cl[k]
        vivo = (nac <= k) & (muer > k) & (k - nac < VIDA_VELAS)
        lq, c = liq[vivo], corto[vivo]
        d = np.abs(lq - p) / p
        ok = d <= 0.60
        w = 1.0 / (1.0 + d[ok] / D0) ** 2
        up, dn = w[c[ok]].sum(), w[~c[ok]].sum()
        if up + dn > 0:
            a60[m] = (up - dn) / (up + dn)
        cerca = d <= 0.05
        tuplas = [(float(x), "short" if s else "long", "x", 1.0, 0, None) for x, s in zip(lq[cerca], c[cerca])]
        v = variantes(tuplas, float(p))
        if v.get("b5") is not None:
            b5[m] = v["b5"]
    return a60, b5


# ───────────────────────────── controles y resultado ─────────────────────────────

def cierre_en(t5: np.ndarray, cl: np.ndarray, t: float) -> float:
    """Cierre de la última vela de 5 m que terminó en o antes de t."""
    k = int(np.searchsorted(t5, t - 300_000, side="right")) - 1
    return float(cl[k]) if k >= 0 and t5[k] + 300_000 <= t else math.nan


def controles_y_resultado(t5: np.ndarray, cl: np.ndarray, ts: np.ndarray) -> Tuple[Dict[str, np.ndarray], Dict[int, np.ndarray]]:
    C = {k: np.full(len(ts), np.nan) for k in CONTROLES}
    F = {h: np.full(len(ts), np.nan) for h in HORIZONTES_H}
    for m, t in enumerate(ts):
        p = cierre_en(t5, cl, t)
        for h, k in ((4, "r4"), (24, "r24"), (72, "r72"), (168, "r168")):
            q = cierre_en(t5, cl, t - h * HORA)
            if np.isfinite(p) and np.isfinite(q):
                C[k][m] = math.log(p / q)
        v = np.array([cierre_en(t5, cl, t - j * HORA) for j in range(169)])
        if np.isfinite(v).all():
            C["pos168"][m] = (p - v.min()) / (v.max() - v.min()) if v.max() > v.min() else 0.5
            C["vol24"][m] = float(np.std(np.diff(np.log(v[:25]))))
        p0 = cierre_en(t5, cl, t + EMBARGO_MS)
        for h in HORIZONTES_H:
            p1 = cierre_en(t5, cl, t + EMBARGO_MS + h * HORA)
            if np.isfinite(p0) and np.isfinite(p1):
                F[h][m] = math.log(p1 / p0)
    return C, F


# ───────────────────────────── estadística ─────────────────────────────

def _rangos(a):
    return pd.Series(a).rank(method="average", pct=True).to_numpy()


def residuos(x: np.ndarray, y: np.ndarray, C: List[np.ndarray]) -> Tuple[np.ndarray, np.ndarray]:
    mat = np.column_stack([x, y] + list(C))
    ok = np.isfinite(mat).all(axis=1)
    rx, ry = np.full(len(x), np.nan), np.full(len(x), np.nan)
    if ok.sum() < 40:
        return rx, ry
    r = np.column_stack([_rangos(mat[ok, j]) for j in range(mat.shape[1])])
    A = np.column_stack([np.ones(ok.sum())] + [r[:, j] for j in range(2, r.shape[1])])
    for col, dst in ((0, rx), (1, ry)):
        dst[ok] = r[:, col] - A @ np.linalg.lstsq(A, r[:, col], rcond=None)[0]
    return rx, ry


def rho_medio(RX: np.ndarray, RY: np.ndarray, cols=None) -> float:
    rs = []
    for i in range(RX.shape[0]):
        a, b = (RX[i], RY[i]) if cols is None else (RX[i][cols], RY[i][cols])
        m = np.isfinite(a) & np.isfinite(b)
        if m.sum() >= 30 and np.std(a[m]) > 0 and np.std(b[m]) > 0:
            rs.append(np.corrcoef(a[m], b[m])[0, 1])
    return float(np.mean(rs)) if rs else math.nan


def desplazamientos(K: int, h: int) -> range:
    minimo = max(6, math.ceil(2 * h / PASO_H))
    return range(minimo, K - minimo)


def p_dos_colas(obs: float, nul: np.ndarray) -> float:
    nul = nul[np.isfinite(nul)]
    return float((1 + np.sum(np.abs(nul) >= abs(obs))) / (1 + len(nul))) if len(nul) else math.nan


def residualizar(X: np.ndarray, Y: np.ndarray, C: Dict[str, np.ndarray], placebo: np.ndarray):
    RX, RY = np.full_like(X, np.nan), np.full_like(Y, np.nan)
    for i in range(X.shape[0]):
        RX[i], RY[i] = residuos(X[i], Y[i], [C[k][i] for k in CONTROLES] + [placebo[i]])
    return RX, RY


def contraste(B: Tuple, A: Tuple, h: int, rng) -> Dict:
    """B, A = (RX, RY) residualizados con sus propios controles. Δ = ρp(B) − ρp(A)."""
    (RXb, RYb), (RXa, RYa) = B, A
    K = RXb.shape[1]
    rb, ra = rho_medio(RXb, RYb), rho_medio(RXa, RYa)
    nul_d, nul_b, nul_a = [], [], []
    for s in desplazamientos(K, h):
        xb, xa = np.roll(RXb, s, axis=1), np.roll(RXa, s, axis=1)
        vb, va = rho_medio(xb, RYb), rho_medio(xa, RYa)
        nul_b.append(vb); nul_a.append(va); nul_d.append(vb - va)
    nul_d, nul_b, nul_a = map(np.array, (nul_d, nul_b, nul_a))
    nb = max(1, K // BLOQUE)
    boot = []
    for _ in range(N_BOOT):
        cols = np.concatenate([np.arange(s, s + BLOQUE) for s in rng.integers(0, max(1, K - BLOQUE), size=nb)])
        boot.append(rho_medio(RXb, RYb, cols) - rho_medio(RXa, RYa, cols))
    boot = np.array([b for b in boot if np.isfinite(b)])
    cuartos = np.array_split(np.arange(K), 4)
    return {
        "h": h, "rho_B5": round(rb, 4), "p_B5": round(p_dos_colas(rb, nul_b), 4), "rho_A60": round(ra, 4), "p_A60": round(p_dos_colas(ra, nul_a), 4),
        "delta": round(rb - ra, 4), "p_delta": round(p_dos_colas(rb - ra, nul_d), 4),
        "ic95": [round(float(np.percentile(boot, 2.5)), 4), round(float(np.percentile(boot, 97.5)), 4)],
        "mde": round(2.8 * float(np.nanstd(nul_d)), 4),
        "delta_por_trimestre": [round(rho_medio(RXb, RYb, c) - rho_medio(RXa, RYa, c), 4) for c in cuartos],
        "delta_por_mitad": [round(rho_medio(RXb, RYb, c) - rho_medio(RXa, RYa, c), 4) for c in np.array_split(np.arange(K), 2)],
        "delta_por_simbolo": [round(rho_medio(RXb[i:i + 1], RYb[i:i + 1]) - rho_medio(RXa[i:i + 1], RYa[i:i + 1]), 4) for i in range(RXb.shape[0])],
    }


def holm(ps: List[float]) -> List[float]:
    orden = np.argsort(ps)
    aj, previo = [0.0] * len(ps), 0.0
    for rango, i in enumerate(orden):
        previo = max(previo, min(1.0, (len(ps) - rango) * ps[i]))
        aj[i] = previo
    return aj


def decidir(c24: Dict, c72: Dict, puertas_ok: bool) -> Tuple[str, str]:
    """Aplica la regla pre-registrada en su orden. Devuelve (código, explicación)."""
    h24, h72 = c24["p_holm"], c72["p_holm"]
    ic_sin_cero = c24["ic95"][0] > 0 or c24["ic95"][1] < 0
    estable = sum(d > 0 for d in c24["delta_por_trimestre"]) >= 3 and all(d > 0 for d in c24["delta_por_mitad"])
    if (puertas_ok and c24["delta"] >= 0.03 and c24["ic95"][0] > 0 and c72["delta"] > 0 and h24 < 0.05 and h72 < 0.05
            and c24["rho_B5"] > 0 and c24["p_B5"] < 0.05 and estable):
        return "i", "adoptar la relevancia en el imán"
    if not puertas_ok:
        return "iii", "una puerta falló: no se lee el contraste; evaluación prospectiva única el 2027-03-23"
    if c24["delta"] <= 0:
        return "ii", "Δ24 <= 0: la relevancia no mejora al imán de producción"
    if not ic_sin_cero and c24["mde"] <= 0.03:
        return "ii", "IC de Δ24 incluye 0 con potencia suficiente (MDE <= 0,03): no mejora de forma útil"
    if c24["p_B5"] >= 0.05 and c24["p_A60"] >= 0.05:
        return "ii", "ni A60 ni B5 aportan más allá del recorrido del precio a 24 h: no tiene sentido refinarlo"
    if not ic_sin_cero and c24["mde"] > 0.05:
        return "iii", "IC de Δ24 incluye 0 sin potencia (MDE > 0,05): evaluación prospectiva única el 2027-03-23"
    return "ii", "no cumple (i) ni (iii): queda como está"


# ───────────────────────────── carga y corrida ─────────────────────────────

def leer_filas(carpeta: Path, sim: str) -> Dict[int, Dict]:
    filas = {}
    for f in glob.glob(str(carpeta / f"{sim}.*.jsonl")):
        for l in open(f, encoding="utf-8"):
            if l.strip():
                r = json.loads(l)
                filas[int(r["t"])] = r
    return filas


def analizar(carpeta_filas: Path, carpeta_velas: Path, puertas: Optional[Dict], variantes) -> Dict:
    ts = instantes()
    K = len(ts)
    n = len(SIMBOLOS)
    X = {k: np.full((n, K), np.nan) for k in ("A60", "B5", "A20", "A60p", "B5p")}
    C = {k: np.full((n, K), np.nan) for k in CONTROLES}
    F = {h: np.full((n, K), np.nan) for h in HORIZONTES_H}
    cobertura = {}
    for i, s in enumerate(SIMBOLOS):
        filas = leer_filas(carpeta_filas, s)
        cobertura[s] = sum(int(t) in filas for t in ts)
        for m, t in enumerate(ts):
            r = filas.get(int(t))
            if r:
                X["A60"][i, m] = r.get("a60", np.nan) if r.get("a60") is not None else np.nan
                X["A20"][i, m] = r.get("a20", np.nan) if r.get("a20") is not None else np.nan
                b = (r.get("ext") or {}).get("b5")
                X["B5"][i, m] = b if b is not None else np.nan
        v = np.load(carpeta_velas / f"velas5m_{s}.npz")
        t5, hi, lo, cl = v["t"], v["high"], v["low"], v["close"]
        X["A60p"][i], X["B5p"][i] = placebos_en(t5, cl, pools_placebo(hi, lo, cl), ts, variantes)
        ci, fi = controles_y_resultado(t5, cl, ts)
        for k in C:
            C[k][i] = ci[k]
        for h in F:
            F[h][i] = fi[h]
    rng = np.random.default_rng(SEMILLA)
    contr = {}
    for h in HORIZONTES_H:
        B = residualizar(X["B5"], F[h], C, X["B5p"])
        A = residualizar(X["A60"], F[h], C, X["A60p"])
        contr[h] = contraste(B, A, h, rng)
        # sensibilidad (no decide): A20 con el placebo de A60
        A20 = residualizar(X["A20"], F[h], C, X["A60p"])
        contr[h]["rho_A20_sensibilidad"] = round(rho_medio(*A20), 4)
    for c, aj in zip((contr[24], contr[72]), holm([contr[24]["p_delta"], contr[72]["p_delta"]])):
        c["p_holm"] = round(aj, 4)
    puertas_ok = bool(puertas and puertas.get("todas_pasan"))
    codigo, motivo = decidir(contr[24], contr[72], puertas_ok)
    return {"simbolos": list(SIMBOLOS), "instantes": int(K), "cobertura": cobertura, "puertas": puertas,
            "contrastes": {str(h): contr[h] for h in HORIZONTES_H}, "decision": {"codigo": codigo, "motivo": motivo}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--filas", required=True, type=Path)
    ap.add_argument("--velas", required=True, type=Path)
    ap.add_argument("--puertas", type=Path)
    ap.add_argument("--salida", type=Path, default=RAIZ / "investigacion" / "iman_replay_resultado.json")
    a = ap.parse_args(argv)
    import liq_pools_eventos_render as R
    try:
        from validacion import registrar_intento
        registrar_intento("iman_relevancia", "paso 3: replay as-of 2025-11..2026-10 solo BTC (enmienda 2026-11-22), Δ=ρp(B5)−ρp(A60) a 24 y 72 h", n_configs=2,
                          fuente="iman_replay_analisis.py")
    except Exception as e:  # noqa: BLE001
        print("no se pudo registrar el intento:", e)
    puertas = json.loads(a.puertas.read_text(encoding="utf-8")) if a.puertas and a.puertas.exists() else None
    res = analizar(a.filas, a.velas, puertas, R.variantes_iman)
    a.salida.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(res, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
