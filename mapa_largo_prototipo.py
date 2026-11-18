#!/usr/bin/env python3
"""
mapa_largo_prototipo.py — PROTOTIPO: ¿se puede armar un mapa de liquidaciones de meses, como el de TradingDifferent?

NO toca producción: no modifica `liq_pools_eventos.py` ni corre en la VM. Importa el modelo tal cual y lo alimenta desde afuera:
  * interés abierto (5 min) y long/short ratio: archivos diarios de Binance Vision (data.binance.vision), con historia desde 2020;
  * velas de 5 min con todos los campos (volumen en USD y taker): API de Binance, paginada;
  * menos detalle para lo viejo (cohortes de 4 h hasta 30 días, de 1 día más allá) para que entre en memoria.

    python mapa_largo_prototipo.py BTCUSDT --dias 365

Mide tiempo y memoria, valida el OI de Vision contra el archivo propio (el de la API) y dibuja `investigacion/mapa_largo_<SIMBOLO>.png`.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

REPO = Path(__file__).resolve().parent
CACHE = REPO / "investigacion" / "cache"
SALIDA = REPO / "investigacion"
VISION = "https://data.binance.vision/data/futures/um/daily/metrics/{s}/{s}-metrics-{d}.zip"
COHORTES_LARGAS = [(12, 5), (36, 15), (120, 60), (720, 240), (None, 1440)]   # horas de antigüedad, minutos de resolución


# --- Datos --------------------------------------------------------------------------------------

def _bajar_dia(symbol: str, fecha: str) -> Optional[List[Dict]]:
    ruta = CACHE / "vision" / symbol / f"{fecha}.csv"
    if ruta.exists():
        texto = ruta.read_text(encoding="utf-8")
    else:
        datos = None
        for intento in range(8):
            try:
                datos = urllib.request.urlopen(VISION.format(s=symbol, d=fecha), timeout=60).read()
                break
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                time.sleep(3 * (intento + 1))
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                time.sleep(3 * (intento + 1))
        if datos is None:
            raise RuntimeError(f"no se pudo bajar {fecha}")
        z = zipfile.ZipFile(io.BytesIO(datos))
        texto = z.read(z.namelist()[0]).decode("utf-8")
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(texto, encoding="utf-8")
    return list(csv.DictReader(io.StringIO(texto)))


def interes_abierto(symbol: str, dias: int) -> Tuple[Dict[int, float], Dict[int, float], List[str]]:
    hoy = datetime.now(timezone.utc).date()
    fechas = [(hoy - timedelta(days=i)).isoformat() for i in range(dias + 1, 0, -1)]      # hasta ayer: hoy aún no se publica
    with ThreadPoolExecutor(max_workers=6) as ex:
        filas_por_dia = list(ex.map(lambda f: _bajar_dia(symbol, f), fechas))
    oi: Dict[int, float] = {}
    ls: Dict[int, float] = {}
    faltan = [f for f, r in zip(fechas, filas_por_dia) if r is None]
    for rows in filas_por_dia:
        for r in rows or []:
            # Vision estampa cada muestra 5 min ANTES que la API (medido contra nuestro archivo: 94,5% idénticas con este corrimiento,
            # el resto difiere <3% por revisiones). El modelo trabaja con la estampa de la API.
            t = int(datetime.strptime(r["create_time"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp() * 1000) + 300_000
            try:
                v = float(r["sum_open_interest"])
            except (TypeError, ValueError):
                continue
            if v > 0:                              # Vision trae algunas muestras en 0 (error del dato): el modelo las leería como "se cerró todo"
                oi[t] = v
            try:
                x = float(r["sum_toptrader_long_short_ratio"])
            except (TypeError, ValueError):
                continue
            if x > 0:
                ls[t] = x
    return oi, ls, faltan


def validar_contra_archivo(symbol: str, oi: Dict[int, float], ls: Dict[int, float], archivo: Path) -> Dict:
    """Vision contra lo que la API nos dio y archivamos: ¿mismos instantes y mismos valores?"""
    res: Dict = {"archivo": str(archivo)}
    if not archivo.exists():
        return {**res, "error": "no está el archivo propio para comparar"}
    ref_oi, ref_ls = {}, {}
    for linea in archivo.read_text().splitlines():
        if linea.strip():
            r = json.loads(linea)
            if "oi" in r:
                ref_oi[int(r["t"])] = float(r["oi"])
            if "ls" in r:
                ref_ls[int(r["t"])] = float(r["ls"])
    for nombre, a, b in (("oi", oi, ref_oi), ("ls", ls, ref_ls)):
        comunes = sorted(set(a) & set(b))
        mejores = {}
        for corr in (0, -300_000, 300_000):
            c = [t for t in comunes if (t + corr) in a]
            iguales = sum(1 for t in c if abs(a[t + corr] - b[t]) <= 1e-3 * max(1.0, abs(b[t])) * (1e-1 if nombre == "ls" else 1e-3))
            mejores[corr] = (iguales, len(c))
        res[nombre] = {"comunes": len(comunes), "desfase_ms -> (iguales, comparados)": {str(k): v for k, v in mejores.items()}}
    return res


def velas_5m(symbol: str, dias: int) -> List[List]:
    """Velas CERRADAS de 5 min con los 12 campos de Binance (el modelo usa volumen en USD y taker)."""
    ruta = CACHE / f"velas5m_completas_{symbol}.json"
    velas: List[List] = json.loads(ruta.read_text()) if ruta.exists() else []
    ahora_ms = int(time.time() * 1000)
    inicio = ahora_ms - dias * 86_400_000
    if velas and int(velas[0][0]) > inicio + 86_400_000:       # el caché es de una corrida más corta: se rehace desde el inicio
        velas = []
    cur = int(velas[-1][0]) + 300_000 if velas else inicio // 300_000 * 300_000
    pedidos = 0
    while cur < ahora_ms - 300_000:
        u = f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=5m&startTime={cur}&limit=1500"
        for intento in range(6):
            try:
                k = json.load(urllib.request.urlopen(u, timeout=30))
                break
            except urllib.error.HTTPError as e:
                if e.code in (418, 429):
                    espera = int(e.headers.get("Retry-After", "60"))
                    print(f"  Binance {e.code}: espero {espera}s", flush=True)
                    time.sleep(espera + 5)
                else:
                    raise
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                time.sleep(5 * (intento + 1))
        else:
            raise RuntimeError("no se pudieron bajar las velas")
        if not k:
            break
        velas += [x for x in k if x[6] < ahora_ms]
        cur = int(k[-1][0]) + 300_000
        pedidos += 1
        if pedidos % 15 == 0:
            ruta.write_text(json.dumps(velas))
            print(f"  velas: {len(velas)} (hasta {datetime.fromtimestamp(cur / 1000, timezone.utc):%Y-%m-%d})", flush=True)
        time.sleep(0.5)
        if len(k) < 1500:
            break
    ruta.write_text(json.dumps(velas))
    return [v for v in velas if int(v[0]) >= inicio]


def solo_aperturas(oi: Dict[int, float]) -> Dict[int, float]:
    """Variante SIN decaimiento por cierres: un OI que sólo acumula las subas. El modelo nunca ve una baja, así que no achica los pools viejos."""
    out: Dict[int, float] = {}
    acum = None
    previo = None
    for t in sorted(oi):
        if previo is None:
            acum = oi[t]
        else:
            acum += max(0.0, oi[t] - previo)
        previo = oi[t]
        out[t] = acum
    return out


# --- Modelo (el de producción, sin tocar) -----------------------------------------------------------

class Medidor:
    def __init__(self):
        import psutil
        self.p = psutil.Process()
        self.pico = 0
        self.vivo = True
        self.h = threading.Thread(target=self._run, daemon=True)
        self.h.start()

    def _run(self):
        while self.vivo:
            self.pico = max(self.pico, self.p.memory_info().rss)
            time.sleep(0.3)

    def parar(self) -> float:
        self.vivo = False
        return self.pico / 2**30


def correr_modelo(symbol: str, dias: int, velas: List[List], oi: Dict[int, float], ls: Dict[int, float]) -> Dict:
    os.environ["LIQ_DATA_DIR"] = tempfile.mkdtemp(prefix="mapa_largo_")
    sys.path.insert(0, str(REPO))
    import liq_pools_eventos as L

    L.DIAS_MAXIMOS = dias
    L.RESOLUCION_COHORTE = COHORTES_LARGAS
    L.SUBPRECIOS_1M = False                      # sin velas de 1 min: cae al VWAP de 5 min (el modo de respaldo del propio modelo)
    L.MAX_POOLS = 5_000_000
    L.klines_5m = lambda s, d, usar_cache=False: velas
    L.oi_hist = lambda s, d, usar_cache=False: oi
    L.ls_ratio = lambda s, d, usar_cache=False: ls

    cap: Dict = {}
    original = L._resumir

    def captura(sym, vs, vivos, muertos, *a, **k):
        cap["vivos"], cap["muertos"] = vivos, muertos
        cap["escala"] = None
        return original(sym, vs, vivos, muertos, *a, **k)

    L._resumir = captura
    m = Medidor()
    t0 = time.time()
    res = L.construir(symbol, dias)
    seg = time.time() - t0
    gb = m.parar()
    return {"res": res, "vivos": cap.get("vivos", []), "muertos": cap.get("muertos", []), "segundos": seg, "pico_gb": gb}


# --- Dibujo ----------------------------------------------------------------------------------------

def dibujar(symbol: str, velas: List[List], vivos: List[Dict], muertos: List[Dict], destino: Path, titulo: str) -> Dict:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap

    t0 = int(velas[0][0]) // 86_400_000 * 86_400_000
    n_cols = (int(velas[-1][0]) - t0) // 86_400_000 + 1
    lo = min(float(v[3]) for v in velas)
    hi = max(float(v[2]) for v in velas)
    pmin, pmax = lo * 0.75, hi * 1.25
    n_rows = 420
    h = (pmax - pmin) / n_rows
    diff = np.zeros((n_rows, n_cols + 1))

    def col(t):
        return int(min(max((int(t) - t0) // 86_400_000, 0), n_cols - 1))

    usados = 0
    for lista, vivo in ((vivos, True), (muertos, False)):
        for p in lista:
            n = float(p.get("notional_usd") or 0)
            r = int((float(p["precio"]) - pmin) / h)
            if n <= 0 or not 0 <= r < n_rows:
                continue
            c0 = col(p["nacido_en"])
            c1 = n_cols - 1 if vivo else col(p["muerto_en"])
            diff[r, c0] += n
            diff[r, c1 + 1] -= n
            usados += 1
    heat = np.cumsum(diff[:, :n_cols], axis=1)

    # Escala: percentiles sobre las celdas con liquidez, en log, para que lo viejo (que el modelo va achicando con los cierres) no desaparezca
    pos = heat[heat > 0]
    vmax = np.percentile(pos, 99.5) if pos.size else 1.0
    img = np.where(heat > 0, np.sqrt(np.clip(heat / vmax, 0, 1)), np.nan)
    cmap = LinearSegmentedColormap.from_list("td", ["#10203c", "#1d5fa8", "#1fa9a0", "#3fcf4a", "#f2e03d", "#e8352b"])
    cmap.set_bad("#0b0e13")

    fig, ax = plt.subplots(figsize=(18, 8), dpi=110)
    fig.patch.set_facecolor("#0b0e13")
    ax.set_facecolor("#0b0e13")
    ax.imshow(img, origin="lower", aspect="auto", cmap=cmap, vmin=0, vmax=1, interpolation="nearest",
              extent=(0, n_cols, pmin, pmax), alpha=0.95)

    # Velas diarias
    por_dia: Dict[int, List[float]] = {}
    for v in velas:
        d = (int(v[0]) - t0) // 86_400_000
        o, hh, ll, c = float(v[1]), float(v[2]), float(v[3]), float(v[4])
        if d not in por_dia:
            por_dia[d] = [o, hh, ll, c]
        else:
            por_dia[d][1] = max(por_dia[d][1], hh)
            por_dia[d][2] = min(por_dia[d][2], ll)
            por_dia[d][3] = c
    for d, (o, hh, ll, c) in por_dia.items():
        color = "#26a69a" if c >= o else "#ef5350"
        ax.vlines(d + 0.5, ll, hh, color=color, lw=0.8)
        ax.vlines(d + 0.5, min(o, c), max(o, c), color=color, lw=2.6)

    ax.set_xlim(0, n_cols)
    ax.set_ylim(pmin, pmax)
    marcas = list(range(0, n_cols, 30))
    ax.set_xticks([m + 0.5 for m in marcas])
    ax.set_xticklabels([datetime.fromtimestamp((t0 + m * 86_400_000) / 1000, timezone.utc).strftime("%d %b %y") for m in marcas],
                       color="#8590a3", fontsize=8, rotation=0)
    ax.tick_params(axis="y", colors="#8590a3", labelsize=8)
    ax.yaxis.tick_right()
    for s in ax.spines.values():
        s.set_color("#2a3140")
    ax.set_title(titulo, color="#e7eaf0", fontsize=11, loc="left")
    fig.tight_layout()
    fig.savefig(destino, facecolor=fig.get_facecolor())
    plt.close(fig)
    return {"columnas": n_cols, "filas": n_rows, "pools_dibujados": usados, "rango_precio": [round(pmin), round(pmax)]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("symbol", nargs="?", default="BTCUSDT")
    ap.add_argument("--dias", type=int, default=365)
    ap.add_argument("--sin-cierres", action="store_true", help="variante: los cierres (bajas de OI) no achican los pools viejos")
    ap.add_argument("--archivo-oi", default=None, help="oi_historico_<SIMBOLO>.jsonl copiado de la VM, para validar Vision")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    CACHE.mkdir(parents=True, exist_ok=True)

    t = time.time()
    print(f"[1/4] interés abierto de Binance Vision, {a.dias} días…", flush=True)
    oi, ls, faltan = interes_abierto(a.symbol, a.dias)
    print(f"      {len(oi)} muestras de OI, {len(ls)} de ratio, días sin archivo: {len(faltan)} {faltan[:3]} ({time.time() - t:.0f} s)", flush=True)

    validacion = None
    if a.archivo_oi:
        validacion = validar_contra_archivo(a.symbol, oi, ls, Path(a.archivo_oi))
        print("      validación contra el archivo propio:", json.dumps(validacion, ensure_ascii=False), flush=True)

    t = time.time()
    print("[2/4] velas de 5 min (API de Binance)…", flush=True)
    velas = velas_5m(a.symbol, a.dias)
    print(f"      {len(velas)} velas ({time.time() - t:.0f} s)", flush=True)

    print("[3/4] modelo de producción sobre la historia larga…" + (" (variante sin cierres)" if a.sin_cierres else ""), flush=True)
    r = correr_modelo(a.symbol, a.dias, velas, solo_aperturas(oi) if a.sin_cierres else oi, ls)
    res = r["res"]
    if not res:
        print("      el modelo no devolvió resultado")
        return 1
    met = res["metricas"]
    print(f"      {r['segundos']:.0f} s · pico de memoria {r['pico_gb']:.2f} GB · vivos {met['vivos_ahora']} · muertos {met['muertos']} · nacidos {met['nacidos']}", flush=True)
    print(f"      ventana real: desde {res['desde']} · velas {res['velas']}", flush=True)

    print("[4/4] dibujo…", flush=True)
    sufijo = "_sin_cierres" if a.sin_cierres else ""
    destino = SALIDA / f"mapa_largo_{a.symbol}{sufijo}.png"
    d = dibujar(a.symbol, velas, r["vivos"], r["muertos"], destino,
                f"{a.symbol} · mapa de liquidaciones largo (PROTOTIPO{', sin decaimiento por cierres' if a.sin_cierres else ', con cierres como en producción'}) · {a.dias} días de Binance Vision · {datetime.now(timezone.utc):%Y-%m-%d}")
    print(f"      {destino}  {d}", flush=True)
    informe = {"symbol": a.symbol, "dias": a.dias, "oi_muestras": len(oi), "dias_sin_archivo": faltan, "validacion": validacion,
               "segundos_modelo": round(r["segundos"], 1), "pico_gb": round(r["pico_gb"], 2), "metricas": met, "dibujo": d}
    (SALIDA / f"mapa_largo_{a.symbol}{sufijo}_resultado.json").write_text(json.dumps(informe, indent=2, default=float, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
