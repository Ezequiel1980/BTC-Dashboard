#!/usr/bin/env python3
"""
HAR-RV como FILTRO (no como señal direccional) sobre las señales del motor del repo.

Reproducible y determinista: sin LLM, semilla fija. Uso:
    python backtests/har_rv/datos.py          # baja 1m (una vez)
    python backtests/har_rv/har_rv.py         # corre todo y escribe resultados.md / .json / trades.csv

QUÉ REUSA DEL REPO
  - estrategias.CATALOGO (señales deterministas sobre velas 15m, sin mirar el futuro)
  - backtest_estrategias.resolver / comision_r (misma regla de empate = stop, misma comisión maker/taker)
  - bajar_1m_vision (cargador de 1m, vía datos.py)

NOTA SOBRE "Triple TF / EZQ": esa operativa es discrecional (TradingView + heatmap) y no existe como
código en el repo, así que no se puede reproducir de forma determinista. Se usan como "señales actuales"
las del motor que son sus análogas: barrido_pool (Setup A), ruptura_compresion (B), reversion_rango y
continuacion_impulso. Es una sustitución, no la operativa real.

MODELO   ln v_h = b0 + b1 ln RV(w1) + b5 ln RV(w2) + b15 ln RV(w3)
  RV(w) = vol realizada (raíz de la suma de retornos 1m al cuadrado) de los últimos w minutos al cierre de cada barra 15m.
  M1: ventanas 1m / 5m / 15m.   M2 (variante): ventanas 15m / 1h / 4h.
  v_h = vol realizada de los próximos h minutos (h = 15m y 1h).
  Walk-forward: ventana móvil de 30 días, se reajusta cada 96 barras, usando sólo muestras cuyo objetivo
  ya está completamente realizado en el momento de predecir. sigma_h = exp(mu + 0.5*var_resid).

VARIANTES (todas con TP = 3R, mismo costo)
  A  base: entrada y stop de la señal, TP a 3R.
  B  filtro: opera sólo si dist(TP)/entrada <= k * sigma_h.   modelo in {M1, M2}, h in {15m, 1h}, k in {1, 1.5, 2}
  C  SL/TP adaptativos: SL = ks*sigma_1h, TP = 3*SL.          modelo in {M1, M2}, ks in {0.5, 1, 1.5}
Elección de parámetros: SOLO con train (70%). Test (30%, con 1 día de embargo) no se usa para elegir.
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parents[1]
sys.path.insert(0, str(RAIZ))

SIMBOLOS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT"]
ESTRATEGIAS = ["barrido_pool", "ruptura_compresion", "reversion_rango", "continuacion_impulso"]
RR = 3.0                       # R:R objetivo (mínimo del sistema)
SLIP = 0.0002                  # slippage 2 pb por lado taker (supuesto, ver README)
VENTANA_FIT = 2880             # 30 días de barras 15m
REFIT = 96                     # 1 día
MIN_OBS = 1500
GRILLA_K = [1.0, 1.5, 2.0]
GRILLA_H = {"15m": 15, "1h": 60}          # minutos
MODELOS = {"M1": (1, 5, 15), "M2": (15, 60, 240)}   # ventanas RV en minutos
GRILLA_KS = [0.5, 1.0, 1.5]
FRAC_TRAIN = 0.7
EMBARGO_S = 86400
N_PERM = 5000
SEMILLA = 7
USD_POR_R = 200.0              # 1R = $200 (skill triple-tf)


# ── datos ────────────────────────────────────────────────────────────────
def cargar_1m(sym):
    return np.load(AQUI / "cache" / f"{sym}_1m.npy")


def barras_15m(a):
    t = a[:, 0]
    b = (t // 900).astype(np.int64)
    ub, ini = np.unique(b, return_index=True)
    fin = np.append(ini[1:], len(a))
    lc = np.log(a[:, 4])
    r = np.diff(lc, prepend=lc[0])
    rv2 = np.add.reduceat(r * r, ini)
    return {
        "t": ub * 900,                       # s
        "open": a[ini, 1],
        "high": np.maximum.reduceat(a[:, 2], ini),
        "low": np.minimum.reduceat(a[:, 3], ini),
        "close": a[fin - 1, 4],
        "vol": np.add.reduceat(a[:, 5], ini),
        "fin1m": fin,                        # índice 1m (exclusivo) donde termina la barra
        "rv2": rv2,
        "r2_1m": r * r,
    }


# ── modelo HAR-RV ────────────────────────────────────────────────────────
def har_sigma(r2, cierre, ventanas, h):
    """sigma_h[i] = movimiento esperado (fracción del precio) de los próximos h minutos, conocido al cierre de la barra i.
    r2: retornos 1m al cuadrado; cierre[i]: índice 1m del último minuto de la barra i; ventanas y h en minutos."""
    n = len(cierre)
    eps = 1e-12
    cs = np.cumsum(np.insert(r2, 0, 0.0))
    e = cierre.astype(np.int64)
    cols = [np.ones(n)]
    for w in ventanas:
        lo = np.maximum(e + 1 - w, 0)
        cols.append(np.log(np.sqrt(np.maximum(cs[e + 1] - cs[lo], eps))))
    X = np.column_stack(cols)
    y = np.full(n, np.nan)                                # ln sqrt(suma r2 de los próximos h minutos)
    ok = e + 1 + h <= len(r2)
    y[ok] = 0.5 * np.log(np.maximum(cs[e[ok] + 1 + h] - cs[e[ok] + 1], eps))
    paso = max(1, -(-h // 15))                            # barras 15m que cubre el horizonte
    i0 = max(MIN_OBS, 2 + max(ventanas) // 15)
    sig = np.full(n, np.nan)
    mu_ln = np.full(n, np.nan)
    for i in range(i0, n, REFIT):
        lo = max(0, i - VENTANA_FIT)
        s = np.arange(lo, i - paso + 1)                   # objetivo ya realizado al predecir
        s = s[np.isfinite(y[s])]
        b, *_ = np.linalg.lstsq(X[s], y[s], rcond=None)
        var = float(np.var(y[s] - X[s] @ b))
        j = np.arange(i, min(i + REFIT, n))
        mu = X[j] @ b
        mu_ln[j] = mu
        sig[j] = np.exp(mu + 0.5 * var)
    naive = 0.5 * np.log(h / ventanas[-1]) + X[:, -1]     # persistencia de la ventana más larga
    return sig, mu_ln, y, naive


# ── señales y simulación ─────────────────────────────────────────────────
def _preparar_motor():
    import backtest_estrategias as BE
    from estrategias import CATALOGO
    BE.VELAS_VALIDEZ = 8 * 15                              # 8 barras de 15m, expresadas en velas de 1m
    return BE, CATALOGO


def generar_senales(barras, i_ini, ventana=150):
    """Todas las señales crudas (sin candado de 'una a la vez'; el candado se aplica por variante)."""
    BE, CAT = _preparar_motor()
    n = len(barras["t"])
    velas = [{"t": int(barras["t"][i] * 1000), "open": float(barras["open"][i]), "high": float(barras["high"][i]),
              "low": float(barras["low"][i]), "close": float(barras["close"][i]), "vol": float(barras["vol"][i])}
             for i in range(n)]
    out = []
    for i in range(max(i_ini, ventana), n - 61):
        w = velas[i + 1 - ventana:i + 1]
        for nom in ESTRATEGIAS:
            try:
                s = CAT[nom](w)
            except Exception:                              # noqa: BLE001
                s = None
            if s:
                out.append({"i": i, "estrategia": nom, "side": s["side"], "entry": s["entry"],
                            "stop": s["stop"], "tipo": s.get("tipo", "stop")})
    return out


def _velas1m(a):
    return [{"t": int(x[0] * 1000), "open": x[1], "high": x[2], "low": x[3], "close": x[4]} for x in a]


def simular(sym, barras, v1m, senales, sig, variante, par):
    """Devuelve la lista de operaciones resueltas de una variante."""
    BE, _ = _preparar_motor()
    ops = []
    por_est = {}
    for s in senales:
        por_est.setdefault(s["estrategia"], []).append(s)
    for nom, lst in por_est.items():
        lock = -1
        for s in sorted(lst, key=lambda z: z["i"]):
            i = s["i"]
            if i < lock:
                continue
            entry, stop, largo = s["entry"], s["stop"], s["side"] == "long"
            if variante == "C":
                sg = sig[(par[0], "1h")][i]
                if not np.isfinite(sg):
                    continue
                riesgo = par[1] * sg * entry
                stop = entry - riesgo if largo else entry + riesgo
            else:
                riesgo = abs(entry - stop)
            if riesgo <= 0:
                continue
            obj = entry + RR * riesgo if largo else entry - RR * riesgo
            if variante == "B":
                sg = sig[(par[0], par[1])][i]
                if not np.isfinite(sg) or (RR * riesgo / entry) > par[2] * sg:
                    continue
            elif variante == "A" and not np.isfinite(sig[("M1", "1h")][i]):
                continue                                   # mismas barras evaluables en todas las variantes
            señal = {"side": s["side"], "entry": entry, "stop": stop, "objetivo": obj, "tipo": s["tipo"]}
            j0 = int(barras["fin1m"][i])
            r = BE.resolver(señal, v1m[j0:j0 + 900])
            if not r or r.get("r") is None:
                continue
            lock = i + 8
            dist = abs(entry - stop) / entry
            n_taker = (0 if s["tipo"] == "limit" else 1) + (1 if r["estado"] == "stop" else 0)
            slip_r = SLIP * n_taker / dist
            bruto = r["r"]
            neto = bruto - r["comision_r"] - slip_r
            ops.append({"sym": sym, "estrategia": nom, "t": int(barras["t"][i]), "estado": r["estado"],
                        "bruto": bruto, "neto": neto, "dist": dist})
    return ops


def _trabajo(sym):
    t0 = time.time()
    a = cargar_1m(sym)
    b = barras_15m(a)
    sig = {}
    meta = {}
    for mn, vent in MODELOS.items():
        for nh, h in GRILLA_H.items():
            sg, mu, y, naive = har_sigma(b["r2_1m"], b["fin1m"] - 1, vent, h)
            sig[(mn, nh)] = sg
            ok = np.isfinite(mu) & np.isfinite(y) & np.isfinite(naive)
            m = ok.copy()
            corte = int(np.where(ok)[0][int(ok.sum() * FRAC_TRAIN)])
            m[:corte] = False                              # diagnóstico sólo en el tramo de test
            mse_har = float(np.mean((y[m] - mu[m]) ** 2))
            mse_nai = float(np.mean((y[m] - naive[m]) ** 2))
            meta[f"{mn}|{nh}"] = {"corr_ln": float(np.corrcoef(y[m], mu[m])[0, 1]),
                                  "r2_oos": 1 - mse_har / float(np.var(y[m])),
                                  "mse_har_sobre_naive": mse_har / mse_nai,
                                  "sigma_mediana_pct": float(np.nanmedian(sg) * 100)}
    i_ini = max(int(np.where(np.isfinite(v))[0][0]) for v in sig.values())
    señales = generar_senales(b, i_ini)
    v1m = _velas1m(a)
    t_ini, t_fin = b["t"][i_ini], b["t"][-1]
    t_corte = t_ini + FRAC_TRAIN * (t_fin - t_ini)
    # CONTROL K: mismo stop/TP que C pero con sigma CONSTANTE (mediana de sigma_1h M1 en train). Si C no le gana a K,
    # lo que importa es el ancho del stop (costo en R), no que sea adaptativo.
    en_train = (b["t"] < t_corte) & np.isfinite(sig[("M1", "1h")])
    sig[("K", "1h")] = np.full(len(b["t"]), float(np.median(sig[("M1", "1h")][en_train])))
    res = {"A": simular(sym, b, v1m, señales, sig, "A", None)}
    for mn in MODELOS:
        for nh in GRILLA_H:
            for k in GRILLA_K:
                res[f"B|{mn}|{nh}|{k}"] = simular(sym, b, v1m, señales, sig, "B", (mn, nh, k))
        for ks in GRILLA_KS:
            res[f"C|{mn}|{ks}"] = simular(sym, b, v1m, señales, sig, "C", (mn, ks))
    for ks in GRILLA_KS:
        res[f"K|{ks}"] = simular(sym, b, v1m, señales, sig, "C", ("K", ks))
    info = {"sym": sym, "dias_eval": (t_fin - t_ini) / 86400, "t_ini": int(t_ini), "t_corte": float(t_corte),
            "t_fin": int(t_fin), "n_senales": len(señales), "har": meta, "seg": time.time() - t0}
    print(f"{sym}: {len(señales)} señales crudas, {info['dias_eval']:.0f} días eval, {info['seg']:.0f}s", flush=True)
    return sym, res, info


# ── métricas ─────────────────────────────────────────────────────────────
def metricas(ops):
    if not ops:
        return {"n": 0, "winrate": float("nan"), "exp_neta_R": float("nan"), "exp_bruta_R": float("nan"),
                "pf": float("nan"), "maxdd_R": 0.0, "neto_R": 0.0, "neto_usd": 0.0}
    ops = sorted(ops, key=lambda o: o["t"])
    x = np.array([o["neto"] for o in ops])
    g = float(x[x > 0].sum())
    p = float(-x[x < 0].sum())
    eq = np.cumsum(x)
    dd = float(np.max(np.maximum.accumulate(np.maximum(eq, 0)) - eq)) if len(eq) else 0.0
    return {"n": len(x), "winrate": float((x > 0).mean()), "exp_neta_R": float(x.mean()),
            "exp_bruta_R": float(np.mean([o["bruto"] for o in ops])), "pf": g / p if p > 0 else float("inf"),
            "maxdd_R": dd, "neto_R": float(x.sum()), "neto_usd": float(x.sum() * USD_POR_R)}


def partir(ops, info):
    tr = [o for o in ops if o["t"] < info["t_corte"]]
    te = [o for o in ops if o["t"] >= info["t_corte"] + EMBARGO_S]
    return tr, te


def fmt(m):
    return (f" {m['n']:d} | {m['winrate']*100:.1f}% | {m['exp_neta_R']:+.3f} | {m['exp_bruta_R']:+.3f} | "
            f"{m['pf']:5.2f} | {m['maxdd_R']:6.1f} | {m['neto_R']:+7.1f} | {m['neto_usd']:+9.0f}")


CAB = "n | win% | exp neta R | exp bruta R | PF | maxDD R | neto R | neto $"
SEP = "|---|---|---|---|---|---|---|---|---|"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=len(SIMBOLOS)) as ex:
        sal = list(ex.map(_trabajo, SIMBOLOS))
    res = {s: r for s, r, _ in sal}
    info = {s: i for s, _, i in sal}
    claves = list(res[SIMBOLOS[0]].keys())

    def pooled(clave, lado):
        out = []
        for s in SIMBOLOS:
            tr, te = partir(res[s][clave], info[s])
            out += tr if lado == "train" else te
        return out

    L = []
    w = L.append
    w("# HAR-RV como filtro: resultados\n")
    w(f"Generado en {time.time()-t0:.0f} s. Semilla {SEMILLA}. Señales: {', '.join(ESTRATEGIAS)} (15m); resolución con velas 1m; "
      f"TP = {RR:g}R; comisión maker/taker del repo + slippage {SLIP*1e4:.0f} pb por lado taker; 1R = ${USD_POR_R:.0f}.\n")
    w("## Datos\n")
    for s in SIMBOLOS:
        i = info[s]
        w(f"- {s}: {i['dias_eval']:.0f} días de evaluación (tras ~16 días de calentamiento del modelo), "
          f"{i['n_senales']} señales crudas.")
    w("\n## Calidad del modelo HAR-RV (sólo tramo de test, fuera de muestra)\n")
    w("| símbolo | modelo horizonte | corr(ln v real, ln v pred) | R² OOS | MSE HAR / MSE ingenuo | σ mediana |")
    w("|---|---|---|---|---|---|")
    for s in SIMBOLOS:
        for nh in info[s]["har"]:
            m = info[s]["har"][nh]
            w(f"| {s} | {nh.replace('|', ' ')} | {m['corr_ln']:.3f} | {m['r2_oos']:.3f} | {m['mse_har_sobre_naive']:.3f} | {m['sigma_mediana_pct']:.3f}% |")

    w("\n## Elección de parámetros (SOLO train, 4 monedas juntas)\n")
    w("| variante | " + CAB.strip() + " |")
    w(SEP)
    tr_m = {}
    for c in claves:
        tr_m[c] = metricas(pooled(c, "train"))
        w(f"| {c.replace('|', ' ')} |" + fmt(tr_m[c]) + " |")
    candB = [c for c in claves if c.startswith("B|") and tr_m[c]["n"] >= 30]
    candC = [c for c in claves if c.startswith("C|") and tr_m[c]["n"] >= 30]
    mejorB = max(candB, key=lambda c: tr_m[c]["exp_neta_R"]) if candB else None
    mejorC = max(candC, key=lambda c: tr_m[c]["exp_neta_R"]) if candC else None
    w(f"\nElegidos en train: B = {mejorB}, C = {mejorC}. A (referencia) en train: exp neta {tr_m['A']['exp_neta_R']:+.3f} R.")

    w("\n## TEST (30% final, parámetros ya fijados) — 4 monedas juntas\n")
    w("| variante | " + CAB.strip() + " |")
    w(SEP)
    te_m = {}
    for c in claves:
        te_m[c] = metricas(pooled(c, "test"))
        marca = " **(elegida)**" if c in (mejorB, mejorC) else ""
        w(f"| {c.replace('|', ' ')}{marca} |" + fmt(te_m[c]) + " |")

    w("\n## TEST por moneda: A vs B elegida vs C elegida\n")
    w("| símbolo | variante | " + CAB.strip() + " |")
    w(SEP[:-4] if False else "|---|---|---|---|---|---|---|---|---|---|")
    consist = {}
    for s in SIMBOLOS:
        fila = {}
        for nom, c in (("A", "A"), ("B", mejorB), ("C", mejorC)):
            if c is None:
                continue
            _, te = partir(res[s][c], info[s])
            fila[nom] = metricas(te)
            w(f"| {s} | {nom} ({str(c).replace('|', ' ')}) |" + fmt(fila[nom]) + " |")
        consist[s] = fila
    for nom in ("B", "C"):
        if nom in consist[SIMBOLOS[0]]:
            mejora = sum(1 for s in SIMBOLOS if consist[s][nom]["exp_neta_R"] > consist[s]["A"]["exp_neta_R"])
            w(f"\n- {nom} supera a A en expectativa neta en {mejora} de {len(SIMBOLOS)} monedas (test).")

    ksel = mejorC.split("|")[-1] if mejorC else None
    if ksel:
        w(f"\n## Control: ¿importa que el SL/TP sea adaptativo? (C {mejorC} vs K constante, mismo ks={ksel}, test)\n")
        w("| símbolo | variante | " + CAB + " |")
        w("|---|---|" + "---|" * 8)
        for s_ in SIMBOLOS:
            for nom, c in (("C adaptativo", mejorC), ("K constante", f"K|{ksel}")):
                _, te = partir(res[s_][c], info[s_])
                w(f"| {s_} | {nom} |" + fmt(metricas(te)) + " |")
        mk, mc = metricas(pooled(f"K|{ksel}", "test")), te_m[mejorC]
        w(f"\nJuntas: C {mc['exp_neta_R']:+.3f} R vs K {mk['exp_neta_R']:+.3f} R (neto, test).")
    w("\n## ¿Es ruido? Filtro al azar con la misma retención (test)\n")
    rng = np.random.default_rng(SEMILLA)
    perm = {}
    for nom, c in (("B", mejorB),):
        if c is None:
            continue
        obs = te_m[c]["exp_neta_R"]
        pools = {}
        cnt = {}
        for s in SIMBOLOS:
            _, teA = partir(res[s]["A"], info[s])
            _, teB = partir(res[s][c], info[s])
            pools[s] = np.array([o["neto"] for o in teA])
            cnt[s] = min(len(teB), len(pools[s]))
        medias = np.empty(N_PERM)
        for d in range(N_PERM):
            tot, n = 0.0, 0
            for s in SIMBOLOS:
                if cnt[s] > 0:
                    tot += rng.choice(pools[s], cnt[s], replace=False).sum()
                    n += cnt[s]
            medias[d] = tot / n if n else np.nan
        p = float((medias >= obs).mean())
        perm[nom] = {"obs": obs, "azar_media": float(np.nanmean(medias)), "azar_p95": float(np.nanpercentile(medias, 95)), "p": p}
        w(f"- {c}: exp neta observada {obs:+.3f} R; filtro al azar da en media {perm[nom]['azar_media']:+.3f} R "
          f"(p95 {perm[nom]['azar_p95']:+.3f}); **p = {p:.3f}** ({N_PERM} sorteos).")

    w("\nNota: se probaron 12 combinaciones de B y 6 de C. El p anterior es de la elegida en train, no de la mejor en test, "
      "pero con 4 monedas y pocas operaciones el poder es bajo: un p alto no prueba que no sirva, sólo que no se distingue del azar.\n")
    (AQUI / "resultados.md").write_text("\n".join(L), encoding="utf-8")
    (AQUI / "resultados.json").write_text(json.dumps(
        {"elegidos": {"B": mejorB, "C": mejorC}, "train": tr_m, "test": te_m, "perm": perm, "info": info},
        indent=1, default=float), encoding="utf-8")
    import csv
    with open(AQUI / "trades.csv", "w", newline="", encoding="utf-8") as f:
        wr = csv.writer(f)
        wr.writerow(["variante", "sym", "estrategia", "t", "estado", "bruto_R", "neto_R", "dist_stop"])
        for c in claves:
            for s in SIMBOLOS:
                for o in res[s][c]:
                    wr.writerow([c, o["sym"], o["estrategia"], o["t"], o["estado"], round(o["bruto"], 4),
                                 round(o["neto"], 4), round(o["dist"], 5)])
    print("\n".join(L))


if __name__ == "__main__":
    main()
