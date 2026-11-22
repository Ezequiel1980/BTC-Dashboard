#!/usr/bin/env python3
"""
iman_sesgo_snapshots.py — Paso 0 del plan del imán: ¿cuánto sesga la reconstrucción desde la salida del modelo?

Contra qué se mide: los snapshots de `snapshot_pools.py` (BTC y ETH, ±5%, ~cada 6 h desde el 1/11/2026), que guardan los
pools con el notional VIGENTE en ese momento (norm × escala_t). Es la única verdad "as-of" con la definición de producción.
La reconstrucción de `iman_relevancia.py` usa el notional FINAL de los vivos y el de la muerte de los barridos, y las
muertes cuantizadas a 4 h (ver el docstring de snapshot_pools.py y liq_pools_eventos.py ~l.820/960/1023).

Se mide, por símbolo, sobre los instantes en común:
  1. FIDELIDAD   correlación, diferencia media y sesgo de A5 / B5 / NAIVE entre reconstrucción y snapshot.
  2. VINTAGE     entre los pools que se pueden emparejar (precio, lado, nivel, nacido_en), cociente notional_final / notional_snapshot,
                 separado por lado. Si el notional final infla un lado respecto del otro, el score reconstruido se sesga.
  3. EFECTO      ρ(Spearman) de cada versión contra el retorno futuro (24 h y 72 h) sobre los MISMOS instantes: ¿la reconstrucción
                 "predice" más que la verdad? Nulo: desplazamiento circular (todos los desplazamientos >= 8 instantes).
Es descriptivo: n ≈ 60-70 por símbolo, sólo informa cuánto pesa el sesgo; no decide nada sobre el imán.

    python investigacion/iman_sesgo_snapshots.py --datos <carpeta con liq_pools_eventos_*, velas1h_* y snap/>
"""
from __future__ import annotations

import argparse
import glob
import gzip
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "investigacion"))
import iman_relevancia as I  # noqa: E402

PREDS = ("A5", "B5", "NAIVE")
HORIZ = (24, 72)
DESPL_MIN = 8


def leer_snapshots(carpeta: Path):
    out = []
    for f in sorted(glob.glob(str(carpeta / "*.json.gz"))):
        d = json.load(gzip.open(f))
        t = int(datetime.strptime(d["dato_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000)
        arr = np.array(d["pools"], float).reshape(-1, 5)
        out.append({"t": t, "precio": float(d["precio"]), "pools": {
            "pr": arr[:, 0], "short": arr[:, 1] == 1, "nt": arr[:, 3], "nace": arr[:, 4], "muere": np.full(len(arr), np.inf)},
            "claves": {(round(float(p[0]), 6), int(p[1]), int(p[2]), int(p[4])): float(p[3]) for p in arr}})
    return out


def corr(a, b):
    m = np.isfinite(a) & np.isfinite(b)
    return float(np.corrcoef(a[m], b[m])[0, 1]) if m.sum() > 5 else None


def spearman(a, b):
    m = np.isfinite(a) & np.isfinite(b)
    return float(pd.Series(a[m]).corr(pd.Series(b[m]), method="spearman")) if m.sum() > 12 else float("nan")


def p_desplazamiento(x, y):
    obs = spearman(x, y)
    nul = np.array([spearman(np.roll(x, s), y) for s in range(DESPL_MIN, len(x) - DESPL_MIN)])
    nul = nul[np.isfinite(nul)]
    return obs, float((1 + np.sum(np.abs(nul) >= abs(obs))) / (1 + len(nul))), float(np.std(nul))


def analizar(datos: Path, simbolos):
    res = {}
    for s in simbolos:
        snaps = leer_snapshots(datos / "snap" / s)
        modelo = I.cargar_pools(datos / f"liq_pools_eventos_{s}.json")
        crudo = json.loads((datos / f"liq_pools_eventos_{s}.json").read_text(encoding="utf-8"))
        vivos_final = {(round(p["precio"], 6), 1 if p["lado"] == "short" else 0, int(p["nivel"][1:]), int(p.get("nacido_en") or 0)): p["notional_usd"]
                       for p in crudo.get("pools") or []}
        velas = I.bajar_velas_1h(s, snaps[0]["t"] - 7_200_000, snaps[-1]["t"] + 80 * 3_600_000, datos)
        gen = I._ts(modelo["generado_at"])
        corte = gen - I.VENTANA_BARRIDOS_H * 3_600_000          # antes de esto no hay barridos: la reconstrucción no es válida
        filas = []
        for sn in snaps:
            if sn["t"] < corte:
                continue
            cierre = lambda t: velas.get(int(t // 3_600_000 * 3_600_000) - 3_600_000, np.nan)   # cierre de la hora anterior a t
            p = sn["precio"]
            real = I.predictores_en(sn["pools"], sn["t"], p)
            reco = I.predictores_en(modelo, sn["t"], p)
            fila = {"t": sn["t"]}
            for k in PREDS:
                fila["real_" + k], fila["reco_" + k] = real[k], reco[k]
            for h in HORIZ:
                q = cierre(sn["t"] + h * 3_600_000)
                fila[f"f{h}"] = float(np.log(q / cierre(sn["t"]))) if np.isfinite(q) and np.isfinite(cierre(sn["t"])) else np.nan
            # vintage: cociente final/snapshot entre pools emparejables, por lado
            rat = {0: [], 1: []}
            for clave, nt in sn["claves"].items():
                nf = vivos_final.get(clave)
                if nf:
                    rat[clave[1]].append(nf / nt)
            fila["n_emparejados"] = len(rat[0]) + len(rat[1])
            fila["n_snapshot"] = len(sn["claves"])
            fila["ratio_short"] = float(np.median(rat[1])) if rat[1] else np.nan
            fila["ratio_long"] = float(np.median(rat[0])) if rat[0] else np.nan
            filas.append(fila)
        df = pd.DataFrame(filas)
        r = {"instantes": int(len(df)), "desde": datetime.fromtimestamp(df["t"].min() / 1000, timezone.utc).isoformat(),
             "hasta": datetime.fromtimestamp(df["t"].max() / 1000, timezone.utc).isoformat(), "fidelidad": {}, "efecto": {}}
        for k in PREDS:
            a, b = df["reco_" + k].to_numpy(), df["real_" + k].to_numpy()
            r["fidelidad"][k] = {"correlacion": corr(a, b), "sesgo_medio_reco_menos_real": float(np.nanmean(a - b)),
                                 "dif_abs_media": float(np.nanmean(np.abs(a - b)))}
        r["vintage"] = {"fraccion_emparejada": float((df["n_emparejados"] / df["n_snapshot"]).mean()),
                        "mediana_cociente_final_sobre_snapshot_short": float(df["ratio_short"].median()),
                        "mediana_cociente_final_sobre_snapshot_long": float(df["ratio_long"].median())}
        for k in PREDS:
            for h in HORIZ:
                m = np.isfinite(df[f"f{h}"].to_numpy())
                d = df[m]
                o_real, p_real, sd = p_desplazamiento(d["real_" + k].to_numpy(), d[f"f{h}"].to_numpy())
                o_reco, p_reco, _ = p_desplazamiento(d["reco_" + k].to_numpy(), d[f"f{h}"].to_numpy())
                r["efecto"][f"{k}_{h}h"] = {"n": int(m.sum()), "rho_real": round(o_real, 3), "p_real": round(p_real, 3),
                                            "rho_reco": round(o_reco, 3), "p_reco": round(p_reco, 3), "sd_nulo": round(sd, 3),
                                            "inflacion_reco_menos_real": round(o_reco - o_real, 3)}
        res[s] = r
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--datos", required=True, type=Path)
    ap.add_argument("--salida", type=Path, default=RAIZ / "investigacion" / "iman_sesgo_snapshots_resultado.json")
    a = ap.parse_args(argv)
    res = analizar(a.datos, ["BTCUSDT", "ETHUSDT"])
    a.salida.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(res, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
