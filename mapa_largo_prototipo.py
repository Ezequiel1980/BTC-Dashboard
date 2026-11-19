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
# En la VM no existe `investigacion/`: el caché y la salida se pueden mover con variables de entorno.
CACHE = Path(os.environ.get("MAPA_LARGO_CACHE", REPO / "investigacion" / "cache"))
SALIDA = Path(os.environ.get("MAPA_LARGO_SALIDA", REPO / "investigacion"))
VISION = "https://data.binance.vision/data/futures/um/daily/metrics/{s}/{s}-metrics-{d}.zip"
VISION_KLINES = "https://data.binance.vision/data/futures/um/daily/klines/{s}/5m/{s}-5m-{d}.zip"
COHORTES_LARGAS = [(12, 5), (36, 15), (120, 60), (720, 240), (None, 1440)]   # horas de antigüedad, minutos de resolución

# Reparto por apalancamiento de TradingDifferent para BTC/Binance, leído de la leyenda de su mapa (2026-11-18):
# 3X 15.373K · 5X 31.563K · 10X 32.648K · 25X 3.433K (total 83.017K). Cada nivel se abre en un rango angosto alrededor de su etiqueta.
_TD_K = {3: 15373, 5: 31563, 10: 32648, 25: 3433}
REPARTO_TD = {3: (_TD_K[3] / 83017, (2.4, 3.6)), 5: (_TD_K[5] / 83017, (4.0, 6.0)),
              10: (_TD_K[10] / 83017, (8.0, 12.0)), 25: (_TD_K[25] / 83017, (20.0, 30.0))}


# --- Datos --------------------------------------------------------------------------------------

def _texto_vision(url: str, ruta: Path) -> Optional[str]:
    """El CSV de un zip diario de Vision, cacheado en disco por día. None si ese día todavía no está publicado (404)."""
    if ruta.exists():
        return ruta.read_text(encoding="utf-8")
    datos = None
    for intento in range(8):
        try:
            datos = urllib.request.urlopen(url, timeout=60).read()
            break
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(3 * (intento + 1))
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(3 * (intento + 1))
    if datos is None:
        raise RuntimeError(f"no se pudo bajar {url}")
    z = zipfile.ZipFile(io.BytesIO(datos))
    texto = z.read(z.namelist()[0]).decode("utf-8")
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(texto, encoding="utf-8")
    return texto


def _bajar_dia(symbol: str, fecha: str) -> Optional[List[Dict]]:
    texto = _texto_vision(VISION.format(s=symbol, d=fecha), CACHE / "vision" / symbol / f"{fecha}.csv")
    return None if texto is None else list(csv.DictReader(io.StringIO(texto)))


def _klines_vision_dia(symbol: str, fecha: str) -> Optional[List[List]]:
    """Las velas de 5 min de un día, con los 12 campos y los tipos de la API (tiempos enteros, el resto texto)."""
    texto = _texto_vision(VISION_KLINES.format(s=symbol, d=fecha), CACHE / "vision_klines" / symbol / f"{fecha}.csv")
    if texto is None:
        return None
    filas = []
    for linea in texto.splitlines():
        c = linea.split(",")
        if len(c) >= 12 and c[0].isdigit():                      # la primera línea es el encabezado
            filas.append([int(c[0]), c[1], c[2], c[3], c[4], c[5], int(c[6]), c[7], int(c[8]), c[9], c[10], c[11]])
    return filas


def completar_cola_oi(symbol: str, oi: Dict[int, float], ls: Dict[int, float]) -> int:
    """
    Vision publica hasta ayer. Lo que falta hasta ahora se pide a la API (unas 500 muestras por llamada: uno o dos pedidos por serie).
    Si Binance no responde, el mapa queda "hasta ayer": se avisa y se sigue. Devuelve cuántas muestras se agregaron.
    """
    agregadas = 0
    for ruta, campo, destino in (("openInterestHist", "sumOpenInterest", oi), ("topLongShortPositionRatio", "longShortRatio", ls)):
        if not destino:
            continue
        cur = max(destino) + 1
        try:
            for _ in range(6):
                u = f"https://fapi.binance.com/futures/data/{ruta}?symbol={symbol}&period=5m&limit=500&startTime={cur}"
                filas = json.load(urllib.request.urlopen(u, timeout=30))
                for r in filas:
                    t, v = int(r["timestamp"]), float(r[campo])
                    if v > 0 and t not in destino:
                        destino[t] = v
                        agregadas += 1
                if len(filas) < 500:
                    break
                cur = int(filas[-1]["timestamp"]) + 1
        except Exception as e:                                    # noqa: BLE001
            print(f"  cola de {ruta}: no se pudo completar ({e}); el mapa queda hasta la última muestra de Vision", flush=True)
    return agregadas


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
    if not velas:
        # Primera vez: la historia sale de Binance Vision (archivos estáticos, sin peso de API). 365 días de velas de 5 min por la API
        # son ~70 pedidos de 1500 por símbolo, y la IP se comparte con el ciclo de 5 minutos y con el bot.
        hoy = datetime.now(timezone.utc).date()
        fechas = [(hoy - timedelta(days=i)).isoformat() for i in range(dias + 1, 0, -1)]
        with ThreadPoolExecutor(max_workers=6) as ex:
            por_dia = list(ex.map(lambda f: _klines_vision_dia(symbol, f), fechas))
        vistos = set()
        for filas in por_dia:
            for v in filas or []:
                if v[0] not in vistos and v[6] < ahora_ms:
                    vistos.add(v[0])
                    velas.append(v)
        velas.sort(key=lambda v: v[0])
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
    """Un OI que sólo acumula las subas: el modelo nunca ve una baja, así que cada grupo conserva su notional de nacimiento."""
    out: Dict[int, float] = {}
    acum = None
    previo = None
    for t in sorted(oi):
        acum = oi[t] if previo is None else acum + max(0.0, oi[t] - previo)
        previo = oi[t]
        out[t] = acum
    return out


def curva_cierres(velas: List[List], oi: Dict[int, float]) -> Tuple[np.ndarray, np.ndarray]:
    """
    log E(t): el factor acumulado de cierres, con la MISMA regla que el modelo (cada baja de OI cierra esa fracción del libro).
    Con exponente 1 reproduce el decaimiento de producción; con 0 no hay decaimiento.
    """
    ts, logs = [], []
    previo = None
    log_e = 0.0
    for v in velas:
        t = int(v[0])
        actual = oi.get(t)
        if actual is None:
            continue
        if previo is not None and actual < previo and previo > 0:
            fr = min(1.0, (previo - actual) / previo)
            log_e += np.log(max(1.0 - fr, 1e-12))
        previo = actual
        ts.append(t)
        logs.append(log_e)
    return np.array(ts), np.array(logs)


# --- Modelo (el de producción, sin tocar) -----------------------------------------------------------

class Medidor:
    def __init__(self):
        try:
            import psutil
            self.p = psutil.Process()
        except ImportError:                      # la VM no lo tiene: sin medición de memoria, el resto sigue igual
            self.p = None
        self.pico = 0
        self.vivo = True
        self.h = threading.Thread(target=self._run, daemon=True)
        self.h.start()

    def _run(self):
        while self.vivo and self.p is not None:
            self.pico = max(self.pico, self.p.memory_info().rss)
            time.sleep(0.3)

    def parar(self) -> float:
        self.vivo = False
        return self.pico / 2**30


def correr_modelo(symbol: str, dias: int, velas: List[List], oi: Dict[int, float], ls: Dict[int, float], reparto: Optional[Dict] = None) -> Dict:
    os.environ["LIQ_DATA_DIR"] = tempfile.mkdtemp(prefix="mapa_largo_")
    sys.path.insert(0, str(REPO))
    import liq_pools_eventos as L

    L.DIAS_MAXIMOS = dias
    L.RESOLUCION_COHORTE = COHORTES_LARGAS
    L.SUBPRECIOS_1M = False                      # sin velas de 1 min: cae al VWAP de 5 min (el modo de respaldo del propio modelo)
    L.MAX_POOLS = 5_000_000
    if reparto:                                  # otro reparto por apalancamiento, sólo en este proceso
        L.LEVERAGES = {k: w for k, (w, _) in reparto.items()}
        L.TIERS = {k: r for k, (_, r) in reparto.items()}
        L.SUB_LEVERAGES = [(tier, lev, L.LEVERAGES[tier] / L.PASOS_TIER)
                           for tier, (lo, hi) in L.TIERS.items() for lev in L._escalones(lo, hi, L.PASOS_TIER)]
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

def mapa_de_calor(velas: List[List], grupos: List[Tuple[Dict, bool]], ts_e: np.ndarray, log_e: np.ndarray, f: float) -> Tuple[np.ndarray, Dict]:
    """
    Liquidez viva por (precio, día). Cada grupo vale, el día c: tam x (E(c)/E(nacimiento))^f, donde `tam` es lo que abrió
    (sale de la corrida sin decaimiento) y E la curva de cierres. f = 1: producción · f = 0: sin decaimiento.
    """
    t0 = int(velas[0][0]) // 86_400_000 * 86_400_000
    n_cols = (int(velas[-1][0]) - t0) // 86_400_000 + 1
    lo = min(float(v[3]) for v in velas)
    hi = max(float(v[2]) for v in velas)
    pmin, pmax = lo * 0.75, hi * 1.25
    n_rows = 420
    h = (pmax - pmin) / n_rows
    fin_dia = t0 + (np.arange(n_cols) + 1) * 86_400_000 - 1
    idx = np.clip(np.searchsorted(ts_e, fin_dia, side="right") - 1, 0, len(ts_e) - 1)
    le_col = log_e[idx]
    heat = np.zeros((n_rows, n_cols))
    for p, vivo in grupos:
        n = float(p.get("notional_usd") or 0)
        r = int((float(p["precio"]) - pmin) / h)
        if n <= 0 or not 0 <= r < n_rows:
            continue
        c0 = int(min(max((int(p["nacido_en"]) - t0) // 86_400_000, 0), n_cols - 1))
        c1 = n_cols - 1 if vivo else int(min(max((int(p["muerto_en"]) - t0) // 86_400_000, 0), n_cols - 1))
        if c1 < c0:
            continue
        if f == 0:
            heat[r, c0:c1 + 1] += n
        else:
            i_b = min(max(np.searchsorted(ts_e, int(p["nacido_en"]), side="right") - 1, 0), len(ts_e) - 1)
            heat[r, c0:c1 + 1] += n * np.exp(f * (le_col[c0:c1 + 1] - log_e[i_b]))
    return heat, {"t0": t0, "n_cols": n_cols, "pmin": pmin, "pmax": pmax, "n_rows": n_rows, "h": h}


def lectura_actual(heat: np.ndarray, g: Dict, precio: float) -> Dict:
    """Lo que dice la ultima columna: liquidez arriba y abajo del precio, a +-10% y +-20%."""
    col = heat[:, -1]
    filas = g["pmin"] + (np.arange(g["n_rows"]) + 0.5) * g["h"]
    out = {"total_musd": round(float(col.sum()) / 1e6)}
    for pct in (10, 20):
        arriba = float(col[(filas > precio) & (filas <= precio * (1 + pct / 100))].sum())
        abajo = float(col[(filas < precio) & (filas >= precio * (1 - pct / 100))].sum())
        tot = arriba + abajo
        out[f"+-{pct}%"] = {"arriba_musd": round(arriba / 1e6), "abajo_musd": round(abajo / 1e6),
                            "presion": round((arriba - abajo) / tot, 3) if tot else None}
    return out


def totales_por_nivel(grupos: List[Tuple[Dict, bool]], ts_e: np.ndarray, log_e: np.ndarray, f: float) -> Dict:
    """Liquidez viva HOY por nivel de apalancamiento (como la leyenda de TD), en millones de USD."""
    fin = log_e[-1]
    out: Dict[str, float] = {}
    for p, vivo in grupos:
        if not vivo:
            continue
        i_b = min(max(np.searchsorted(ts_e, int(p["nacido_en"]), side="right") - 1, 0), len(ts_e) - 1)
        v = float(p.get("notional_usd") or 0) * (np.exp(f * (fin - log_e[i_b])) if f else 1.0)
        out[p["nivel"]] = out.get(p["nivel"], 0.0) + v
    tot = sum(out.values()) or 1.0
    return {k: {"musd": round(v / 1e6), "pct": round(100 * v / tot, 1)} for k, v in sorted(out.items(), key=lambda kv: float(kv[0][1:]))}


def dibujar(symbol: str, velas: List[List], heat: np.ndarray, g: Dict, destino: Path, titulo: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap

    t0, n_cols, pmin, pmax = g["t0"], g["n_cols"], g["pmin"], g["pmax"]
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
                       color="#8590a3", fontsize=8)
    ax.tick_params(axis="y", colors="#8590a3", labelsize=8)
    ax.yaxis.tick_right()
    for s in ax.spines.values():
        s.set_color("#2a3140")
    ax.set_title(titulo, color="#e7eaf0", fontsize=11, loc="left")
    fig.tight_layout()
    fig.savefig(destino, facecolor=fig.get_facecolor())
    plt.close(fig)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("symbol", nargs="?", default="BTCUSDT")
    ap.add_argument("--dias", type=int, default=365)
    ap.add_argument("--exponentes", default="1,0.25,0",
                    help="cuanto del decaimiento por cierres se aplica a cada nivel: 1 = produccion, 0 = ninguno, intermedios = mas lento")
    ap.add_argument("--reparto", choices=("produccion", "td"), default="produccion",
                    help="reparto por apalancamiento: el del modelo o el de la leyenda de TradingDifferent")
    ap.add_argument("--solo-lectura", action="store_true", help="no dibuja: sólo calcula la lectura de hoy por exponente")
    ap.add_argument("--archivo-oi", default=None, help="oi_historico_<SIMBOLO>.jsonl copiado de la VM, para validar Vision")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    CACHE.mkdir(parents=True, exist_ok=True)

    t = time.time()
    print(f"[1/4] interes abierto de Binance Vision, {a.dias} dias...", flush=True)
    oi, ls, faltan = interes_abierto(a.symbol, a.dias)
    print(f"      {len(oi)} muestras de OI, {len(ls)} de ratio, dias sin archivo: {len(faltan)} ({time.time() - t:.0f} s)", flush=True)
    validacion = validar_contra_archivo(a.symbol, oi, ls, Path(a.archivo_oi)) if a.archivo_oi else None

    t = time.time()
    print("[2/4] velas de 5 min (API de Binance)...", flush=True)
    velas = velas_5m(a.symbol, a.dias)
    print(f"      {len(velas)} velas ({time.time() - t:.0f} s)", flush=True)

    print("[3/4] modelo de produccion sobre la historia larga (una corrida, sin decaimiento: da lo que abrio cada grupo)...", flush=True)
    r = correr_modelo(a.symbol, a.dias, velas, solo_aperturas(oi), ls, REPARTO_TD if a.reparto == "td" else None)
    res = r["res"]
    if not res:
        print("      el modelo no devolvio resultado")
        return 1
    met = res["metricas"]
    print(f"      {r['segundos']:.0f} s - pico de memoria {r['pico_gb']:.2f} GB - vivos {met['vivos_ahora']} - muertos {met['muertos']} - nacidos {met['nacidos']}", flush=True)
    grupos = [(p, True) for p in r["vivos"]] + [(p, False) for p in r["muertos"]]
    ts_e, log_e = curva_cierres(velas, oi)
    precio = float(velas[-1][4])
    oi_hoy_musd = oi[max(oi)] * float(velas[-1][4]) / 1e6
    print(f"      OI de hoy: {oi_hoy_musd:,.0f} M USD (lo que hay abierto en total, ambos lados)", flush=True)
    print(f"      curva de cierres: E final = {np.exp(log_e[-1]):.3e} ({log_e[-1]:.1f} en log)", flush=True)

    print("[4/4] mapas...", flush=True)
    lecturas = {}
    for f in [float(x) for x in a.exponentes.split(",")]:
        heat, g = mapa_de_calor(velas, grupos, ts_e, log_e, f)
        lecturas[f"{f:g}"] = {**lectura_actual(heat, g, precio), "por_nivel": totales_por_nivel(grupos, ts_e, log_e, f)}
        if a.solo_lectura:
            print(f"      f={f:g}: {lecturas[f'{f:g}']}", flush=True)
            continue
        destino = SALIDA / f"mapa_largo_{a.symbol}{'_td' if a.reparto == 'td' else ''}_f{f:g}.png"
        etiqueta = "como produccion" if f == 1 else ("sin decaimiento" if f == 0 else f"decaimiento ^{f:g}")
        dibujar(a.symbol, velas, heat, g, destino,
                f"{a.symbol} - mapa de liquidaciones largo (PROTOTIPO) - {etiqueta} - {a.dias} dias de Binance Vision - {datetime.now(timezone.utc):%Y-%m-%d}")
        print(f"      f={f:g}: {destino.name} - lectura de hoy {lecturas[f'{f:g}']}", flush=True)
    informe = {"symbol": a.symbol, "dias": a.dias, "oi_muestras": len(oi), "dias_sin_archivo": faltan, "validacion": validacion,
               "segundos_modelo": round(r["segundos"], 1), "pico_gb": round(r["pico_gb"], 2), "metricas_sin_decaimiento": met,
               "log_E_final": float(log_e[-1]), "lectura_actual": lecturas}
    (SALIDA / f"mapa_largo_{a.symbol}{'_td' if a.reparto == 'td' else ''}_resultado.json").write_text(json.dumps(informe, indent=2, default=float, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
