#!/usr/bin/env python3
"""
iman_confusor.py — Paso 1 del plan del imán: ¿el imán VIVO aporta algo más allá del recorrido del precio?

PRE-REGISTRO (mini, escrito antes de correr; es DESCRIPTIVO: orienta, no decide la adopción de la relevancia)
---------------------------------------------------------------------------------------------------------
Dato: `iman_bitacora.jsonl`, SÓLO las filas v1 (sin `iman_v`), columna `1h` (= A20 de producción, tal como se vio en vivo),
12 símbolos, 2026-10-29 a 2026-11-22; una lectura por hora (la primera de la hora, dentro de los primeros 6 min). No hay
reconstrucción: no hay anticipación por notional ni por muertes cuantizadas (ver iman_sesgo_snapshots.py).

El confusor: el score depende de lo que el precio barrió (si sube, mueren shorts y el score baja), así que correlacionar
con el retorno futuro puede medir sólo "reversión/momento del retorno pasado".

IMÁN PLACEBO: mapa sintético que depende SÓLO del precio. En cada vela de 5 m nacen 8 pools de notional 1 (4 apalancamientos
10/25/50/100 × long/short) con el precio de liquidación del modelo (entrada·(1 ∓ 1/lev ± MMR), MMR 0,4%); mueren cuando una vela
los cruza y a los 28 días. Sobre eso se calcula el MISMO A20 (gravedad d0=2%, hasta ±20%). Contiene toda la mecánica de lo barrido
sin información de interés abierto. Se usa a la vez como control y como predictor de comparación.

CONTROLES (fijos): retorno pasado a 4, 24, 72 y 168 h; posición del precio en el rango de 168 h; volatilidad realizada de 24 h;
imán placebo. Estadístico: Spearman PARCIAL por símbolo (se pasan a rangos, se residualiza predictor y retorno contra los controles
por MCO —Frisch-Waugh— y se correlacionan los residuos), promediado entre los 12 símbolos. Horizontes 4, 24 y 72 h.
Nulo: desplazamiento circular del predictor residualizado, el mismo para todos los símbolos, de >= max(24, 2h) horas.
IC95: bootstrap de bloques de 7 días común a todos los símbolos. Variante secundaria "neutral al mercado": se resta en cada hora el
promedio entre símbolos al predictor y al retorno.
Lectura pre-fijada: |ρp| < 0,05 con p > 0,2 en 24 y 72 h => el imán vivo sólo describe lo barrido. Con ~24 días no se puede cerrar
nada: sólo orientar. Cada corrida de esta familia se cuenta en `registrar_intento`.

    python investigacion/iman_confusor.py --datos <carpeta con iman_bitacora.jsonl>   # baja las velas a <datos>/velas_paso1
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

HORIZONTES_H = (4, 24, 72)
LEVS = (10, 25, 50, 100)
MMR = 0.004
VIDA_VELAS = 8064            # 28 días de velas de 5 m
D0 = 0.02
BANDA = 0.20
BLOQUE_H = 168
N_BOOT = 2000
SEMILLA = 20261123
HORA = 3_600_000


def _ts(s: str) -> int:
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000)


# ───────────────────────────── velas ─────────────────────────────

def bajar_velas(symbol: str, intervalo: str, desde_ms: int, hasta_ms: int, cache: Path) -> pd.DataFrame:
    """OHLC por apertura (ms). Con caché en disco."""
    ruta = cache / f"velas_{intervalo}_{symbol}.json"
    if ruta.exists():
        filas = json.loads(ruta.read_text())
    else:
        import requests
        paso = {"1h": 3_600_000, "5m": 300_000}[intervalo]
        filas, t = [], desde_ms
        while t < hasta_ms:
            r = requests.get("https://fapi.binance.com/fapi/v1/klines",
                             params={"symbol": symbol, "interval": intervalo, "startTime": t, "limit": 1500}, timeout=30)
            r.raise_for_status()
            lote = r.json()
            if not lote:
                break
            filas += [[int(x[0]), float(x[2]), float(x[3]), float(x[4])] for x in lote]
            t = int(lote[-1][0]) + paso
            time.sleep(0.15)
        ruta.write_text(json.dumps(filas))
    df = pd.DataFrame(filas, columns=["t", "high", "low", "close"]).drop_duplicates("t").set_index("t").sort_index()
    return df


# ───────────────────────────── imán placebo ─────────────────────────────

def placebo_a20(velas5: pd.DataFrame, horas_ms: np.ndarray) -> np.ndarray:
    """A20 de un mapa que sólo depende del precio, en cada instante `horas_ms` (fin de una vela de 1 h = inicio de la siguiente)."""
    t5 = velas5.index.to_numpy()
    hi, lo, cl = velas5["high"].to_numpy(), velas5["low"].to_numpy(), velas5["close"].to_numpy()
    n = len(cl)
    nac, liq, corto, muer = [], [], [], []
    for lev in LEVS:
        for es_corto in (False, True):
            lq = cl * ((1 + 1 / lev - MMR) if es_corto else (1 - 1 / lev + MMR))
            for i in range(n - 1):
                f = slice(i + 1, min(n, i + 1 + VIDA_VELAS))
                cruce = (hi[f] >= lq[i]) if es_corto else (lo[f] <= lq[i])
                j = i + 1 + int(np.argmax(cruce)) if cruce.any() else i + VIDA_VELAS     # sin cruce: vive hasta que vence
                nac.append(i); liq.append(lq[i]); corto.append(es_corto); muer.append(j)
    nac, liq, corto, muer = map(np.array, (nac, liq, corto, muer))
    out = np.full(len(horas_ms), np.nan)
    for m, t in enumerate(horas_ms):
        k = np.searchsorted(t5, t, side="left") - 1          # última vela CERRADA en t (abre < t)
        if k < 1 or t5[k] + 300_000 > t:
            continue
        p = cl[k]
        vivo = (nac <= k) & (muer > k) & (k - nac < VIDA_VELAS)
        d = np.abs(liq[vivo] - p) / p
        ok = d <= BANDA
        w = 1.0 / (1.0 + d[ok] / D0) ** 2
        c = corto[vivo][ok]
        up, dn = w[c].sum(), w[~c].sum()
        if up + dn > 0:
            out[m] = (up - dn) / (up + dn)
    return out


# ───────────────────────────── controles y estadística ─────────────────────────────

def controles(cierre: pd.Series, ts: np.ndarray) -> Dict[str, np.ndarray]:
    """Controles as-of t a partir de cierres de 1 h (índice = apertura): usa sólo velas que terminan <= t."""
    def en(t):          # cierre de la vela que TERMINA en t
        return cierre.get(int(t) - HORA, np.nan)
    c = {k: np.full(len(ts), np.nan) for k in ("r4", "r24", "r72", "r168", "pos168", "vol24")}
    for m, t in enumerate(ts):
        p = en(t)
        for h, k in ((4, "r4"), (24, "r24"), (72, "r72"), (168, "r168")):
            q = en(t - h * HORA)
            if np.isfinite(p) and np.isfinite(q):
                c[k][m] = math.log(p / q)
        ventana = np.array([en(t - j * HORA) for j in range(0, 169)])
        if np.isfinite(ventana).all():
            lo, hi = ventana.min(), ventana.max()
            c["pos168"][m] = (p - lo) / (hi - lo) if hi > lo else 0.5
        v24 = np.array([en(t - j * HORA) for j in range(0, 25)])
        if np.isfinite(v24).all():
            c["vol24"][m] = float(np.std(np.diff(np.log(v24))))
    return c


def _rangos(a: np.ndarray) -> np.ndarray:
    return pd.Series(a).rank(method="average", pct=True).to_numpy()


def residuos(x: np.ndarray, y: np.ndarray, C: List[np.ndarray]) -> Tuple[np.ndarray, np.ndarray]:
    """Rangos de x e y, residualizados contra los rangos de los controles por MCO. NaN donde falte algo."""
    mat = np.column_stack([x, y] + C)
    ok = np.isfinite(mat).all(axis=1)
    rx, ry = np.full(len(x), np.nan), np.full(len(x), np.nan)
    if ok.sum() < 40:
        return rx, ry
    r = np.column_stack([_rangos(mat[ok, j]) for j in range(mat.shape[1])])
    A = np.column_stack([np.ones(ok.sum())] + [r[:, j] for j in range(2, r.shape[1])]) if C else np.ones((ok.sum(), 1))
    for col, dst in ((0, rx), (1, ry)):
        beta = np.linalg.lstsq(A, r[:, col], rcond=None)[0]
        dst[ok] = r[:, col] - A @ beta
    return rx, ry


def rho_parcial_medio(RX: np.ndarray, RY: np.ndarray, cols: Optional[np.ndarray] = None) -> float:
    rs = []
    for i in range(RX.shape[0]):
        a, b = RX[i], RY[i]
        if cols is not None:
            a, b = a[cols], b[cols]
        m = np.isfinite(a) & np.isfinite(b)
        if m.sum() >= 30 and np.std(a[m]) > 0 and np.std(b[m]) > 0:
            rs.append(np.corrcoef(a[m], b[m])[0, 1])
    return float(np.mean(rs)) if rs else math.nan


def nulo(RX: np.ndarray, RY: np.ndarray, h: int) -> np.ndarray:
    K = RX.shape[1]
    minimo = max(24, 2 * h)
    return np.array([rho_parcial_medio(np.roll(RX, s, axis=1), RY) for s in range(minimo, K - minimo)])


def p_nulo(obs: float, nul: np.ndarray) -> float:
    nul = nul[np.isfinite(nul)]
    return float((1 + np.sum(np.abs(nul) >= abs(obs))) / (1 + len(nul))) if len(nul) else math.nan


def ic_bloques(RX: np.ndarray, RY: np.ndarray, rng) -> Tuple[float, float]:
    K = RX.shape[1]
    nb = max(1, K // BLOQUE_H)
    vals = []
    for _ in range(N_BOOT):
        ini = rng.integers(0, max(1, K - BLOQUE_H), size=nb)
        cols = np.concatenate([np.arange(s, s + BLOQUE_H) for s in ini])
        vals.append(rho_parcial_medio(RX, RY, cols))
    vals = np.array([v for v in vals if np.isfinite(v)])
    return float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))


def estadistico(X: np.ndarray, F: Dict[int, np.ndarray], C: Dict[str, np.ndarray], con: List[str], h: int, rng,
                neutral: bool = False) -> Dict:
    """X: (símbolos, tiempo) predictor; F[h]: retorno futuro; C[k]: control (símbolos, tiempo)."""
    Xn, Yn = X.copy(), F[h].copy()
    if neutral:
        Xn = Xn - np.nanmean(Xn, axis=0, keepdims=True)
        Yn = Yn - np.nanmean(Yn, axis=0, keepdims=True)
    RX = np.full_like(Xn, np.nan)
    RY = np.full_like(Yn, np.nan)
    for i in range(X.shape[0]):
        RX[i], RY[i] = residuos(Xn[i], Yn[i], [C[k][i] for k in con])
    obs = rho_parcial_medio(RX, RY)
    nul = nulo(RX, RY, h)
    lo, hi = ic_bloques(RX, RY, rng)
    return {"rho_parcial": round(obs, 4), "p_nulo": round(p_nulo(obs, nul), 4), "ic95": [round(lo, 4), round(hi, 4)],
            "sd_nulo": round(float(np.nanstd(nul)), 4)}


# ───────────────────────────── datos ─────────────────────────────

def leer_bitacora(ruta: Path) -> pd.DataFrame:
    filas = []
    with open(ruta, encoding="utf-8") as fh:
        for l in fh:
            try:
                r = json.loads(l)
            except ValueError:
                continue
            if r.get("iman_v") or "1h" not in r:
                continue
            filas.append((r["symbol"], _ts(r["at"]), r["1h"]["score"]))
    df = pd.DataFrame(filas, columns=["s", "t", "score"])
    df["hora"] = (df["t"] // HORA) * HORA
    df = df[(df["t"] - df["hora"]) < 6 * 60_000]
    return df.groupby(["s", "hora"], as_index=False)["score"].first()


def construir(datos: Path) -> Dict:
    bit = leer_bitacora(datos / "iman_bitacora.jsonl")
    simbolos = sorted(bit["s"].unique())
    t_ini, t_fin = int(bit["hora"].min()), int(bit["hora"].max())
    ts = np.arange(t_ini, t_fin + 1, HORA)
    cache = datos / "velas_paso1"
    cache.mkdir(exist_ok=True)
    ahora = int(time.time() * 1000)
    S = np.full((len(simbolos), len(ts)), np.nan)
    P = np.full_like(S, np.nan)
    C = {k: np.full_like(S, np.nan) for k in ("r4", "r24", "r72", "r168", "pos168", "vol24")}
    F = {h: np.full_like(S, np.nan) for h in HORIZONTES_H}
    for i, s in enumerate(simbolos):
        v1 = bajar_velas(s, "1h", t_ini - 9 * 24 * HORA, ahora, cache)["close"]
        v5 = bajar_velas(s, "5m", t_ini - 30 * 24 * HORA, ahora, cache)
        sub = bit[bit["s"] == s].set_index("hora")["score"]
        S[i] = [sub.get(int(t), np.nan) for t in ts]
        P[i] = placebo_a20(v5, ts)
        ci = controles(v1, ts)
        for k in C:
            C[k][i] = ci[k]
        for m, t in enumerate(ts):
            p = v1.get(int(t) - HORA, np.nan)
            for h in HORIZONTES_H:
                q = v1.get(int(t) + (h - 1) * HORA, np.nan)
                if np.isfinite(p) and np.isfinite(q):
                    F[h][i, m] = math.log(q / p)
        print(f"  {s}: listo", flush=True)
    C["placebo"] = P
    return {"simbolos": simbolos, "ts": ts, "S": S, "P": P, "C": C, "F": F}


def analizar(M: Dict) -> Dict:
    rng = np.random.default_rng(SEMILLA)
    S, P, C, F = M["S"], M["P"], M["C"], M["F"]
    base = ["r4", "r24", "r72", "r168", "pos168", "vol24"]
    out = {"simbolos": M["simbolos"], "horas": int(len(M["ts"])),
           "desde": datetime.fromtimestamp(M["ts"][0] / 1000, timezone.utc).isoformat(),
           "hasta": datetime.fromtimestamp(M["ts"][-1] / 1000, timezone.utc).isoformat(),
           "lecturas_validas": int(np.isfinite(S).sum()), "fraccion_positivo": round(float(np.nanmean(S > 0)), 4),
           "correlacion_vivo_vs_placebo": round(float(pd.DataFrame({"a": S.ravel(), "b": P.ravel()}).corr(method="spearman").iloc[0, 1]), 4),
           "resultados": {}}
    casos = {
        "crudo": (S, []),
        "parcial_sin_placebo": (S, base),
        "parcial_con_placebo": (S, base + ["placebo"]),
        "neutral_parcial_con_placebo": (S, base + ["placebo"]),
        "placebo_crudo": (P, []),
        "placebo_parcial": (P, base),
    }
    for nombre, (X, con) in casos.items():
        out["resultados"][nombre] = {str(h): estadistico(X, F, C, con, h, rng, neutral=nombre.startswith("neutral")) for h in HORIZONTES_H}
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--datos", required=True, type=Path)
    ap.add_argument("--salida", type=Path, default=RAIZ / "investigacion" / "iman_confusor_resultado.json")
    a = ap.parse_args(argv)
    try:
        from validacion import registrar_intento
        registrar_intento("iman_relevancia", "paso 1: imán vivo A20 vs confusor (parcial + placebo), 3 horizontes", n_configs=18,
                          fuente="iman_confusor.py")
    except Exception as e:  # noqa: BLE001
        print("no se pudo registrar el intento:", e)
    M = construir(a.datos)
    res = analizar(M)
    a.salida.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(res, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
