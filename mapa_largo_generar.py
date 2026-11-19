#!/usr/bin/env python3
"""
mapa_largo_generar.py — el mapa de liquidaciones de largo plazo (365 días, columnas diarias), en el MISMO formato que `liq_pools_eventos_render.py`.

PROTOTIPO de prueba: no toca producción ni se instala en cron. Escribe `liq_eventos_mapa_<SIMBOLO>LARGO.json`; el front lo pide como
/api/liq-eventos-<SIMBOLO>LARGO.json (el regex alfanumérico de nginx ya lo cubre) cuando la página se abre con ?largo=1.

Qué hace distinto del 1D de producción (28 columnas):
  * historia: interés abierto de Binance Vision (5 min, desde 2020) en vez de los ~29 días de la API;
  * variante A del estudio de validación: reparto de apalancamiento de producción (x10/x25/x50/x100) y caída de lo viejo por cierres de
    OI con exponente f, calibrado por símbolo para que la liquidez viva sume el OI real (0,35 en BTC; entre 0,10 y 0,60). NO lleva regla de toma de ganancias: en la
    validación empeoraba la forma del mapa (ver memoria mapa-largo-validacion-predictiva);
  * como el valor de un pool cambia cada día por esa caída, un segmento no puede ser constante: se calcula la matriz
    (apalancamiento, lado, fila, día) y se emiten segmentos [fila, col_ini, col_fin, valor] fusionando días de valor casi igual.

    python mapa_largo_generar.py BTCUSDT --dias 365
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

import mapa_largo_prototipo as M

DIA = 86_400_000
EXTENSION = 3                                   # columnas que se proyecta un pool vivo, igual que COLUMNAS_EXTENSION del render
KERNEL = [0.25, 0.50, 0.25]                      # KERNEL_FILAS del render: el pool se reparte en tres filas
NIVELES = ("x10", "x25", "x50", "x100")
LADOS = ("long", "short")


class SinHistoria(Exception):
    """El símbolo no tiene suficiente interés abierto en Vision (listado hace poco): el front cae al 1D de 28 días."""


F_MIN, F_MAX = 0.10, 0.60                       # tope del exponente automático: fuera de esto el mapa deja de parecerse al de producción


def exponente_auto(n0, logE_nac, log_e_fin: float, objetivo: float) -> float:
    """
    El exponente de la caída por cierres que hace que la liquidez viva de hoy sume el interés abierto real (el ancla física del mapa).
    La suma baja al subir el exponente, así que se resuelve por bisección entre F_MIN y F_MAX; si ni el extremo alcanza, se queda en él.
    """
    def total(fx: float) -> float:
        return float((n0 * np.exp(fx * (log_e_fin - logE_nac))).sum())
    if total(F_MIN) <= objetivo:
        return F_MIN
    if total(F_MAX) >= objetivo:
        return F_MAX
    lo, hi = F_MIN, F_MAX
    for _ in range(40):
        mid = (lo + hi) / 2
        if total(mid) > objetivo:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2, 3)


def generar(symbol: str, dias: int, f: float | None, rango: float, celda: float, paso_q: float, min_dias: int = 90) -> dict:
    t0 = time.time()
    oi, ls, _ = M.interes_abierto(symbol, dias)
    if len(oi) < min_dias * 288:
        raise SinHistoria(f"{symbol}: {len(oi) / 288:.0f} días de OI en Vision (mínimo {min_dias})")
    agregadas = M.completar_cola_oi(symbol, oi, ls)                  # Vision llega hasta ayer; hoy sale de la API
    print(f"OI: {len(oi)} muestras ({agregadas} de la cola por API)", flush=True)
    velas = M.velas_5m(symbol, dias)
    r = M.correr_modelo(symbol, dias, velas, M.solo_aperturas(oi), ls, None)      # sólo aperturas: lo que abrió cada grupo
    vivos, muertos = r["vivos"], r["muertos"]
    tmp = os.environ.get("LIQ_DATA_DIR", "")                       # el modelo usa un directorio temporal propio: no se deja basura
    if tmp.startswith(tempfile.gettempdir()) and "mapa_largo_" in tmp:
        shutil.rmtree(tmp, ignore_errors=True)
    ts_e, log_e = M.curva_cierres(velas, oi)
    precio = float(velas[-1][4])
    print(f"modelo: {len(vivos)} vivos + {len(muertos)} muertos ({time.time() - t0:.0f} s)", flush=True)

    import liq_pools_eventos_render as R            # después del modelo: usa LIQ_DATA_DIR que correr_modelo ya fijó

    todos = [(p, True) for p in vivos] + [(p, False) for p in muertos]
    n = len(todos)
    pr = np.empty(n); n0 = np.empty(n); nac = np.empty(n, dtype=np.int64); mue = np.empty(n, dtype=np.int64)
    niv = np.empty(n, dtype=np.int8); lad = np.empty(n, dtype=np.int8)
    for i, (p, vivo) in enumerate(todos):
        pr[i] = float(p["precio"]); n0[i] = float(p.get("notional_usd") or 0)
        nac[i] = int(p["nacido_en"]); mue[i] = np.iinfo(np.int64).max if vivo else int(p["muerto_en"])
        niv[i] = NIVELES.index(p["nivel"]); lad[i] = LADOS.index(p["lado"])
    ib = np.clip(np.searchsorted(ts_e, nac, side="right") - 1, 0, len(ts_e) - 1)
    logE_nac = log_e[ib]

    fin = int(time.time() * 1000) // DIA * DIA
    inicio = fin - dias * DIA
    n_cols = dias + 1
    col_max = n_cols - 1 + EXTENSION
    piso, techo = precio * (1 - rango), precio * (1 + rango)
    alto = precio * celda
    n_rows = int((techo - piso) / alto) + 1
    prices = [round(piso + i * alto, 8) for i in range(n_rows)]

    fila = np.floor((pr - piso) / alto).astype(np.int64)
    ok = (fila >= 0) & (fila < n_rows) & (n0 > 0) & (mue >= inicio)
    # columnas de vida: la vela que mata al pool no lo pinta (misma regla que el render)
    c0 = np.maximum((np.maximum(nac, inicio) - inicio) // DIA, 0)
    c1 = np.where(mue == np.iinfo(np.int64).max, col_max, np.minimum((mue - inicio) // DIA - 1, col_max))
    ok &= (c1 >= c0) & (nac <= fin + EXTENSION * DIA)
    idx = np.where(ok)[0]
    print(f"pools dentro de la grilla ({n_rows} filas de {celda:.2%}, ±{rango:.0%}): {len(idx)} de {n}", flush=True)

    pr, n0, nac, mue, niv, lad, fila, c0, c1, logE_nac = (a[idx] for a in (pr, n0, nac, mue, niv, lad, fila, c0, c1, logE_nac))
    oi_hoy_usd = oi[max(oi)] * precio
    auto = f is None
    if auto:
        vivo = mue == np.iinfo(np.int64).max
        f = exponente_auto(n0[vivo], logE_nac[vivo], float(log_e[-1]), oi_hoy_usd)
    print(f"exponente de cierres: {f:g} ({'calibrado para que la liquidez viva sume el OI' if auto else 'fijo'})", flush=True)
    heat = np.zeros((len(NIVELES), len(LADOS), n_rows, col_max + 1))
    t1 = time.time()
    for c in range(col_max + 1):
        m = (c0 <= c) & (c1 >= c)
        if not m.any():
            continue
        tc = np.maximum(min(inicio + c * DIA, int(ts_e[-1])), nac[m])               # no se mira antes de que el pool exista
        i_e = np.clip(np.searchsorted(ts_e, tc, side="right") - 1, 0, len(ts_e) - 1)
        val = n0[m] * (np.exp(f * (log_e[i_e] - logE_nac[m])) if f else 1.0)
        for k, peso in enumerate(KERNEL):
            fk = fila[m] + k - len(KERNEL) // 2
            d = (fk >= 0) & (fk < n_rows)
            np.add.at(heat, (niv[m][d], lad[m][d], fk[d], c), val[d] * peso)
    print(f"matriz {heat.shape} en {time.time() - t1:.0f} s", flush=True)

    # --- a segmentos: se fusionan días consecutivos de valor casi igual (cuantizado en pasos de `paso_q`) ---
    lq = math.log(paso_q)
    segments, valores = {}, []
    for ni, nombre in enumerate(NIVELES):
        segments[nombre] = {"long": [], "short": []}
        for li, lado in enumerate(LADOS):
            dest = segments[nombre][lado]
            for fi in range(n_rows):
                serie = heat[ni, li, fi]
                pos = serie > 1.0
                if not pos.any():
                    continue
                q = np.where(pos, np.round(np.log(np.maximum(serie, 1.0)) / lq), -1e9)
                inicio_run = 0
                for c in range(1, col_max + 2):
                    if c == col_max + 1 or q[c] != q[inicio_run]:
                        if pos[inicio_run]:
                            v = float(serie[inicio_run:c].mean())
                            dest.append([fi, inicio_run, c - 1, round(v, 2)])
                            valores.append(v)
                        inicio_run = c
    valores.sort()
    print(f"segmentos: {len(valores)}", flush=True)

    def pct(q):
        return valores[min(int(len(valores) * q), len(valores) - 1)] if valores else 0.0

    # --- la foto de hoy (última columna real): perfil, paredes, totales ---
    ultima_foto, ultima_tier, tot_lado_nivel, por_nivel = {}, {}, {}, {}
    for ni, nombre in enumerate(NIVELES):
        tot_lado_nivel[nombre] = {"long": 0.0, "short": 0.0}
        for li, lado in enumerate(LADOS):
            col = heat[ni, li, :, n_cols - 1]
            for fi in np.nonzero(col > 1.0)[0]:
                v = float(col[fi])
                ultima_foto[(int(fi), lado)] = ultima_foto.get((int(fi), lado), 0.0) + v
                ultima_tier[(nombre, lado, int(fi))] = v
                tot_lado_nivel[nombre][lado] += v
        por_nivel[nombre] = tot_lado_nivel[nombre]["long"] + tot_lado_nivel[nombre]["short"]
    acumulados = R._acumulados(ultima_foto, prices, precio)
    paredes = R._detectar_paredes(acumulados, precio, por_nivel_celda=ultima_tier, prices=prices)

    times = [datetime.fromtimestamp((inicio + i * DIA) / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") for i in range(n_cols)]
    ratio = None
    if ls:
        ratio = ls[max(ls)]
    qs = [0.025, 0.05, 0.075, 0.1, 0.125, 0.15, 0.175, 0.2, 0.225, 0.25, 0.275, 0.3, 0.325, 0.35, 0.375, 0.4, 0.425, 0.45, 0.475, 0.5, 0.525,
          0.55, 0.575, 0.6, 0.625, 0.65, 0.675, 0.7, 0.725, 0.75, 0.775, 0.8, 0.825, 0.85, 0.875, 0.9, 0.92, 0.94, 0.96, 0.97, 0.98, 0.99, 0.995, 1.0]
    mapa = {
        "timeframe": "1d", "times": times, "prices": prices, "half_life_days": 0, "oi_from_col": 0,
        "totales_por_nivel": {k: round(v, 2) for k, v in sorted(por_nivel.items())},
        "meta": {}, "acumulados": acumulados,
        "totales_lado_nivel": {k: {"long": round(v["long"], 2), "short": round(v["short"], 2)} for k, v in sorted(tot_lado_nivel.items())},
        "paredes": paredes, "bucket": round(alto, 8), "bucket_pct": celda * 100, "price": precio, "ratio_largos": ratio,
        "rango_pct": rango * 100, "segments": segments, "pools_en_ventana": int(len(idx)),
        "percentiles": {"p50": round(pct(.5), 2), "p75": round(pct(.75), 2), "p90": round(pct(.9), 2), "p97": round(pct(.97), 2),
                        "max": round(valores[-1], 2) if valores else 0},
        "decay": False, "unidad": "usd",
        "escala_abs": {"qs": qs, "v": [round(pct(q), 2) for q in qs], "dias": dias},
    }
    return {
        "symbol": symbol, "model_version": "eventos-largo-1", "modelo": "eventos",
        "generado_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "precio": precio,
        "ventanas_h": {"1d": dias * 24}, "timeframes": {"1d": mapa},
        "metricas": {"origen": "Binance Vision", "dias": dias, "exponente_cierres": f, "exponente_auto": auto, "reparto": "produccion",
                     "oi_hoy_musd": round(oi[max(oi)] * precio / 1e6), "vivo_hoy_musd": round(sum(por_nivel.values()) / 1e6),
                     "segundos": round(time.time() - t0)},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("symbol", nargs="?", default="BTCUSDT")
    ap.add_argument("--dias", type=int, default=365)
    ap.add_argument("--f", type=float, default=None,
                    help="exponente de la caída por cierres de OI. Sin valor: se calibra por símbolo para que la liquidez viva sume el OI real")
    ap.add_argument("--rango", type=float, default=0.60, help="alcance vertical de la grilla, ± fracción del precio")
    ap.add_argument("--celda", type=float, default=0.005, help="alto de la celda, fracción del precio")
    ap.add_argument("--paso-q", type=float, default=1.05, help="cuantización para fusionar días de valor casi igual")
    ap.add_argument("--min-dias", type=int, default=90, help="días mínimos de OI en Vision; con menos, el símbolo se omite (código de salida 3)")
    ap.add_argument("--salida", default=None)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    M.CACHE.mkdir(parents=True, exist_ok=True)
    try:
        out = generar(a.symbol, a.dias, a.f, a.rango, a.celda, a.paso_q, a.min_dias)
    except SinHistoria as e:
        print(f"omitido: {e}")
        return 3
    destino = Path(a.salida) if a.salida else M.SALIDA / f"liq_eventos_mapa_{a.symbol}LARGO.json"
    tmp_out = destino.with_name(destino.name + ".tmp")                # escritura atómica: nginx nunca sirve un archivo a medias
    tmp_out.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp_out, destino)
    mb = destino.stat().st_size / 1e6
    print(f"escrito {destino} ({mb:.1f} MB) · vivo hoy {out['metricas']['vivo_hoy_musd']:,} M de {out['metricas']['oi_hoy_musd']:,} M de OI")
    return 0


if __name__ == "__main__":
    sys.exit(main())
