#!/usr/bin/env python3
"""
mapa_largo_validar.py — ¿qué variante del mapa largo predice mejor a dónde va el precio?  (PROTOTIPO, no toca producción)

Para cada día (00:00 UTC) y cada franja de precio a igual distancia del precio (0,25 % de ancho, hasta ±10 %):
  heat   = liquidez estimada viva en la franja en ese instante (pools nacidos y aún no tocados, con su decaimiento por cierres)
  y      = ¿el precio tocó la franja en las siguientes H horas? (velas de 5 min)
Se compara "a igual distancia": por (lado, franja) se parten los días en quintiles de heat y se mira la tasa de toque de Q5 vs Q1,
y el AUC (heat -> toque). Se evalúa contra azar (permutación de los días dentro de cada franja) y con IC por bloques de semanas.

Variantes: reparto (produccion | td) x exponente de cierres f x memoria (todo el historial | sólo pools de <= 28 días, como produccion).
Dos pasos (el modelo parchea el módulo de produccion, así que cada reparto va en su proceso):
    python mapa_largo_validar.py generar --reparto produccion
    python mapa_largo_validar.py generar --reparto td
    python mapa_largo_validar.py evaluar
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

import mapa_largo_prototipo as M

DIA = 86_400_000
PASO = 1.0025                 # franja de 0,25 %
NB = 40                       # hasta ±10 %
CACHE = M.CACHE


def generar(symbol: str, dias: int, reparto: str) -> None:
    oi, ls, _ = M.interes_abierto(symbol, dias)
    velas = M.velas_5m(symbol, dias)
    r = M.correr_modelo(symbol, dias, velas, M.solo_aperturas(oi), ls, M.REPARTO_TD if reparto == "td" else None)
    grupos = [(p, True) for p in r["vivos"]] + [(p, False) for p in r["muertos"]]
    ts_e, log_e = M.curva_cierres(velas, oi)
    n = len(grupos)
    precio = np.empty(n); n0 = np.empty(n); nac = np.empty(n, dtype=np.int64); mue = np.empty(n, dtype=np.int64)
    for i, (p, vivo) in enumerate(grupos):
        precio[i] = float(p["precio"]); n0[i] = float(p.get("notional_usd") or 0)
        nac[i] = int(p["nacido_en"]); mue[i] = np.iinfo(np.int64).max if vivo else int(p["muerto_en"])
    ib = np.clip(np.searchsorted(ts_e, nac, side="right") - 1, 0, len(ts_e) - 1)
    v = np.array(velas, dtype=float)
    CACHE.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(CACHE / f"validar_{symbol}_{reparto}.npz", precio=precio, n0=n0, nac=nac, mue=mue, logE_nac=log_e[ib],
                        ts_e=ts_e, log_e=log_e, v_ts=v[:, 0].astype(np.int64), v_h=v[:, 2], v_l=v[:, 3], v_c=v[:, 4])
    print(f"{reparto}: {n} grupos guardados")


def _tabla_dispersa(x: np.ndarray, maximo: bool):
    """Consulta de máximo/mínimo en un rango en O(1): niveles de potencias de 2."""
    op = np.maximum if maximo else np.minimum
    niveles = [x]
    k = 1
    while 2 * k <= len(x):
        a = niveles[-1]
        niveles.append(op(a[:-k], a[k:]))
        k *= 2
    return niveles


def _consulta(niveles, l: np.ndarray, r: np.ndarray, maximo: bool) -> np.ndarray:
    op = np.maximum if maximo else np.minimum
    largo = r - l + 1
    kk = np.floor(np.log2(np.maximum(largo, 1))).astype(int)
    out = np.empty(len(l))
    for nivel in np.unique(kk):
        m = kk == nivel
        a = niveles[nivel]
        out[m] = op(a[l[m]], a[r[m] - (1 << nivel) + 1])
    return out


def preparar_tp(d) -> None:
    """Datos para la regla de toma de ganancias: precio de nacimiento, lado y tablas de máximos/mínimos de las velas."""
    if "tp_lista" in d:
        return
    i_nac = np.clip(np.searchsorted(d["v_ts"], d["nac"]), 0, len(d["v_ts"]) - 1)
    d["tp_i_nac"] = i_nac
    d["tp_pb"] = d["v_c"][i_nac]
    d["tp_long"] = d["precio"] < d["tp_pb"]          # liquidación debajo del precio de apertura = posición larga
    d["tp_max"] = _tabla_dispersa(d["v_h"], True)
    d["tp_min"] = _tabla_dispersa(d["v_l"], False)
    d["tp_lista"] = True


def tensor(d, f: float, memoria_dias: int | None, t_eval: np.ndarray, p_eval: np.ndarray, k_tp: float = 0.0) -> np.ndarray:
    """heat[dia, lado(0 abajo/longs, 1 arriba/shorts), franja 1..NB] en USD."""
    out = np.zeros((len(t_eval), 2, NB))
    for j, (t, P) in enumerate(zip(t_eval, p_eval)):
        m = (d["nac"] <= t) & (d["mue"] > t)
        if memoria_dias is not None:
            m &= d["nac"] >= t - memoria_dias * DIA
        rel = np.log(d["precio"][m] / P) / np.log(PASO)
        ok = (np.abs(rel) < NB) & (np.abs(rel) > 0)
        if not ok.any():
            continue
        i_e = min(max(np.searchsorted(d["ts_e"], t, side="right") - 1, 0), len(d["ts_e"]) - 1)
        val = d["n0"][m][ok] * (np.exp(f * (d["log_e"][i_e] - d["logE_nac"][m][ok])) if f else 1.0)
        if k_tp:
            # Toma de ganancias: cuanto más se alejó el precio A FAVOR de quien abrió, menos queda abierto.
            i_t = max(int(np.searchsorted(d["v_ts"], t, side="right")) - 1, 0)
            l = d["tp_i_nac"][m][ok]
            rr = np.maximum(np.full(len(l), i_t), l)
            pb = d["tp_pb"][m][ok]
            es_long = d["tp_long"][m][ok]
            pico = _consulta(d["tp_max"], l, rr, True)
            valle = _consulta(d["tp_min"], l, rr, False)
            exc = np.where(es_long, pico / pb - 1.0, 1.0 - valle / pb)
            val = val * np.exp(-k_tp * np.maximum(exc, 0.0))
        r = rel[ok]
        lado = (r > 0).astype(int)
        fr = np.clip(np.ceil(np.abs(r)).astype(int) - 1, 0, NB - 1)
        np.add.at(out[j], (lado, fr), val)
    return out


def tocadas(d, t_eval: np.ndarray, p_eval: np.ndarray, horas: int) -> np.ndarray:
    """y[dia, lado, franja]: el precio entró en la franja dentro de las siguientes `horas`."""
    y = np.zeros((len(t_eval), 2, NB), dtype=bool)
    k = np.arange(NB)
    for j, (t, P) in enumerate(zip(t_eval, p_eval)):
        s = (d["v_ts"] > t) & (d["v_ts"] <= t + horas * 3_600_000)
        if not s.any():
            continue
        hi, lo = d["v_h"][s].max(), d["v_l"][s].min()
        y[j, 1] = hi >= P * PASO ** k                    # franja de arriba k+1: borde inferior P*PASO^k
        y[j, 0] = lo <= P / PASO ** k                    # franja de abajo
    return y


def auc(x: np.ndarray, y: np.ndarray) -> float:
    pos, neg = x[y], x[~y]
    if len(pos) == 0 or len(neg) == 0:
        return float("nan")
    r = np.argsort(np.argsort(np.concatenate([pos, neg]))) + 1
    return (r[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))


def estadisticas(heat: np.ndarray, y: np.ndarray, banda: tuple[int, int], rng, semanas: np.ndarray, n_boot: int, n_perm: int) -> dict:
    """AUC y lift Q5-Q1, 'a igual distancia': todo se calcula dentro de cada (lado, franja) y se promedia."""
    ks = range(banda[0] - 1, banda[1])
    out = {}
    for lado, nombre in ((0, "longs"), (1, "shorts")):
        cols = []
        for k in ks:
            h = heat[:, lado, k]; yy = y[:, lado, k]
            cols.append((h, yy))

        def calc(idx):
            aucs, lifts = [], []
            for h, yy in cols:
                h2, y2 = h[idx], yy[idx]
                pos = h2 > 0
                if pos.sum() < 25 or y2[pos].all() or (~y2[pos]).all():
                    continue
                aucs.append(auc(h2[pos], y2[pos]))
                q = np.quantile(h2[pos], [0.2, 0.8])
                a, b = y2[pos][h2[pos] <= q[0]], y2[pos][h2[pos] >= q[1]]
                if len(a) and len(b):
                    lifts.append(b.mean() - a.mean())
            return (np.nanmean(aucs) if aucs else np.nan, np.nanmean(lifts) if lifts else np.nan)

        todos = np.arange(heat.shape[0])
        a0, l0 = calc(todos)
        usem = np.unique(semanas)
        bs = []
        for _ in range(n_boot):
            ss = rng.choice(usem, len(usem))
            idx = np.concatenate([np.where(semanas == s)[0] for s in ss])
            bs.append(calc(idx))
        bs = np.array(bs)
        nulos = []
        for _ in range(n_perm):                     # permuta los días de heat dentro de cada franja (rompe la relación, conserva marginales)
            cols_p = [(rng.permutation(h), yy) for h, yy in cols]
            cols_o, cols[:] = list(cols), cols_p
            nulos.append(calc(todos)[0])
            cols[:] = cols_o
        nulos = np.array(nulos)
        out[nombre] = {"auc": round(float(a0), 4), "auc_ic95": [round(float(np.nanpercentile(bs[:, 0], 2.5)), 4), round(float(np.nanpercentile(bs[:, 0], 97.5)), 4)],
                       "lift_q5_q1": round(float(l0), 4), "lift_ic95": [round(float(np.nanpercentile(bs[:, 1], 2.5)), 4), round(float(np.nanpercentile(bs[:, 1], 97.5)), 4)],
                       "p_perm_auc": round(float((np.sum(nulos >= a0) + 1) / (len(nulos) + 1)), 4)}
    return out


def evaluar(symbol: str, horas_lista, bandas, n_boot: int, n_perm: int, salto_dias: int, share: bool = False) -> None:
    rng = np.random.default_rng(7)
    variantes = [("produccion", 1.0, 28), ("produccion", 1.0, None), ("produccion", 0.35, None),
                 ("td", 1.0, 28), ("td", 1.0, None), ("td", 0.85, None)]
    datos = {r: dict(np.load(CACHE / f"validar_{symbol}_{r}.npz")) for r in ("produccion", "td")}
    d0 = datos["produccion"]
    t_ini = int(d0["v_ts"][0]) // DIA * DIA + 60 * DIA              # 60 días de arranque: el modelo necesita historia
    t_fin = int(d0["v_ts"][-1]) - 72 * 3_600_000
    t_eval = np.arange(t_ini, t_fin, salto_dias * DIA)
    idx = np.searchsorted(d0["v_ts"], t_eval)
    p_eval = d0["v_c"][np.clip(idx, 0, len(d0["v_c"]) - 1)]
    semanas = ((t_eval - t_eval[0]) // (7 * DIA)).astype(int)
    print(f"{len(t_eval)} instantes de evaluación (cada {salto_dias} d), {datetime.fromtimestamp(t_eval[0]/1000, timezone.utc):%Y-%m-%d} a {datetime.fromtimestamp(t_eval[-1]/1000, timezone.utc):%Y-%m-%d}", flush=True)
    ys = {h: tocadas(d0, t_eval, p_eval, h) for h in horas_lista}
    for h, y in ys.items():
        print(f"  tasa base de toque a {h} h, franjas 1-4%: longs {y[:, 0, 3:16].mean():.3f} · shorts {y[:, 1, 3:16].mean():.3f}")
    resultado = {}
    for rep, f, mem in variantes:
        t0 = time.time()
        heat = tensor(datos[rep], f, mem, t_eval, p_eval)
        if share:                                    # forma del mapa: cada lado normalizado por su total del día (quita el nivel de OI)
            heat = heat / np.maximum(heat.sum(axis=2, keepdims=True), 1.0)
        nombre = f"{rep}|f={f:g}|{'28d' if mem else 'todo'}"
        resultado[nombre] = {}
        for h in horas_lista:
            for b in bandas:
                resultado[nombre][f"{h}h|{b[0]*0.25:g}-{b[1]*0.25:g}%"] = estadisticas(heat, ys[h], b, rng, semanas, n_boot, n_perm)
        print(f"{nombre}: {time.time()-t0:.0f} s", flush=True)
    sal = CACHE.parent / f"mapa_largo_validar_{symbol}{'_share' if share else ''}.json"
    sal.write_text(json.dumps(resultado, indent=1, ensure_ascii=False))
    for clave in ("72h|1-4%", "72h|4.25-10%", "24h|1-4%"):
        print(f"\n=== {clave} (AUC; 0,5 = azar) ===")
        print(f"{'variante':<26}{'longs AUC [IC95]':<28}{'p':>7}{'  shorts AUC [IC95]':<28}{'p':>7}")
        for n, r in resultado.items():
            if clave in r:
                L, S = r[clave]["longs"], r[clave]["shorts"]
                print(f"{n:<26}{L['auc']:<8}{str(L['auc_ic95']):<20}{L['p_perm_auc']:>7}  {S['auc']:<8}{str(S['auc_ic95']):<20}{S['p_perm_auc']:>7}")


def evaluar_tp(symbol: str, ks, n_boot: int, n_perm: int) -> None:
    """Variante A (reparto de producción, exponente 0,35) con distintas fuerzas k de toma de ganancias."""
    rng = np.random.default_rng(7)
    d = dict(np.load(CACHE / f"validar_{symbol}_produccion.npz"))
    preparar_tp(d)
    t_ini = int(d["v_ts"][0]) // DIA * DIA + 60 * DIA
    t_fin = int(d["v_ts"][-1]) - 72 * 3_600_000
    t_eval = np.arange(t_ini, t_fin, DIA)
    p_eval = d["v_c"][np.clip(np.searchsorted(d["v_ts"], t_eval), 0, len(d["v_c"]) - 1)]
    semanas = ((t_eval - t_eval[0]) // (7 * DIA)).astype(int)
    ys = {h: tocadas(d, t_eval, p_eval, h) for h in (24, 72)}
    res = {}
    for k in ks:
        t0 = time.time()
        heat = tensor(d, 0.35, None, t_eval, p_eval, k_tp=k)
        heat_sh = heat / np.maximum(heat.sum(axis=2, keepdims=True), 1.0)
        res[f"k={k:g}"] = {}
        for nombre, H in (("share", heat_sh), ("crudo", heat)):
            for h in (24, 72):
                for b in ((4, 16), (17, 40)):
                    res[f"k={k:g}"][f"{nombre}|{h}h|{b[0]*0.25:g}-{b[1]*0.25:g}%"] = estadisticas(H, ys[h], b, rng, semanas, n_boot, n_perm)
        print(f"k={k:g}: {time.time()-t0:.0f} s", flush=True)
    (CACHE.parent / f"mapa_largo_validar_tp_{symbol}.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
    for clave in ("share|24h|1-4%", "crudo|24h|1-4%", "share|72h|1-4%", "share|24h|4.25-10%"):
        print(f"\n=== {symbol} {clave} (AUC) ===")
        for n, r in res.items():
            L, S = r[clave]["longs"], r[clave]["shorts"]
            print(f"  {n:<8} longs {L['auc']:<7}{str(L['auc_ic95']):<18} shorts {S['auc']:<7}{str(S['auc_ic95'])}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("modo", choices=("generar", "evaluar", "evaluar-tp"))
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--dias", type=int, default=365)
    ap.add_argument("--reparto", choices=("produccion", "td"), default="produccion")
    ap.add_argument("--n-boot", type=int, default=300)
    ap.add_argument("--n-perm", type=int, default=300)
    ap.add_argument("--salto-dias", type=int, default=1)
    ap.add_argument("--share", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if a.modo == "generar":
        generar(a.symbol, a.dias, a.reparto)
    elif a.modo == "evaluar-tp":
        evaluar_tp(a.symbol, [0, 5, 10, 20, 40], a.n_boot, a.n_perm)
    else:
        evaluar(a.symbol, [24, 72], [(4, 16), (1, 4), (17, 40)], a.n_boot, a.n_perm, a.salto_dias, a.share)
    return 0


if __name__ == "__main__":
    sys.exit(main())
