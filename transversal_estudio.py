#!/usr/bin/env python3
"""
transversal_estudio.py — Fase 12, ronda 2: factores entre monedas, neutrales.

Implementa el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 12), tal cual.

    python3 transversal_estudio.py --bajar     descarga el panel (reanudable, con pausa)
    python3 transversal_estudio.py             el estudio

PUNTO EN EL TIEMPO
------------------
En cada semana el universo y las señales usan sólo información hasta el cierre del
domingo. El universo NO se elige por el volumen de hoy: eso premiaría a las que
después se hicieron grandes. Los tests recortan el futuro y exigen que no cambie
nada de lo ya calculado.

LA RESERVA (desde 2025-01-06) SE ABRE POR CÓDIGO
------------------------------------------------
Sólo se calcula si hay un sobreviviente del desarrollo.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

COSTO = 0.0015                  # por unidad de cambio de posición
UNIVERSO = 20
MIN_ELEGIBLES = 12
HISTORIA_MIN = 91
VENTANA_VOLUMEN = 30
PEG_VENTANA, PEG_MIN = 90, 0.005
QUINTIL = 0.2
MIN_POR_LADO = 3
SEMANAS_ANIO = 52
SHARPE_MIN, SHARPE_MIN_REVERSION, DD_MAX, ANIOS_MIN = 0.7, 1.0, 0.35, 3
N_EFECTIVO_DSR = 56
N_PERM = 300
SEMILLA = 20261112
PRIMER_DOMINGO_DEV = int(datetime(2021, 1, 3, tzinfo=timezone.utc).timestamp() // 86400)
FIN_DEV = int(datetime(2024, 12, 31, tzinfo=timezone.utc).timestamp() // 86400)
INICIO_RESERVA = int(datetime(2025, 1, 5, tzinfo=timezone.utc).timestamp() // 86400)   # domingo
ALTA_MAX = datetime(2024, 10, 1, tzinfo=timezone.utc)


# --- Descarga ---------------------------------------------------------------

def _cache() -> Path:
    return Path(__file__).parent / "investigacion" / "cache" / "panel"


def _get(url: str, pausa: float = 0.75):
    time.sleep(pausa)
    for intento in range(4):
        try:
            return json.load(urllib.request.urlopen(url, timeout=40))
        except urllib.error.HTTPError as e:
            if e.code in (418, 429):
                espera = int(e.headers.get("Retry-After", "60"))
                if e.code == 418:
                    raise SystemExit(f"Binance respondió 418 (ban de IP): se corta la descarga. Reintentar en {espera}s.")
                time.sleep(min(espera, 120))
                continue
            raise
    raise RuntimeError("sin respuesta de Binance")


def lista_simbolos() -> List[Dict]:
    ex = _get("https://fapi.binance.com/fapi/v1/exchangeInfo")
    out = []
    for s in ex["symbols"]:
        alta = datetime.fromtimestamp(s["onboardDate"] / 1000, timezone.utc)
        if (s["contractType"] == "PERPETUAL" and s["quoteAsset"] == "USDT" and s["status"] == "TRADING"
                and alta <= ALTA_MAX):
            out.append({"symbol": s["symbol"], "alta": int(s["onboardDate"])})
    return sorted(out, key=lambda x: x["symbol"])


def bajar_simbolo(sym: str, alta_ms: int) -> Dict:
    hoy = int(time.time() // 86400)
    cierre, qv, fund = {}, {}, {}
    cur = alta_ms
    while True:
        k = _get(f"https://fapi.binance.com/fapi/v1/klines?symbol={sym}&interval=1d&startTime={cur}&limit=1500")
        if not k:
            break
        for x in k:
            d = int(x[0] // 1000 // 86400)
            if d < hoy:
                cierre[d], qv[d] = float(x[4]), float(x[7])
        cur = k[-1][0] + 86400_000
        if len(k) < 1500:
            break
    cur = alta_ms
    while True:
        f = _get(f"https://fapi.binance.com/fapi/v1/fundingRate?symbol={sym}&startTime={cur}&limit=1000")
        if not f:
            break
        for x in f:
            d = int(x["fundingTime"] // 1000 // 86400)
            fund[d] = fund.get(d, 0.0) + float(x["fundingRate"])
        cur = f[-1]["fundingTime"] + 1
        if len(f) < 1000:
            break
    return {"c": cierre, "q": qv, "f": fund}


def bajar() -> int:
    c = _cache()
    c.mkdir(parents=True, exist_ok=True)
    lista = lista_simbolos()
    (c / "_lista.json").write_text(json.dumps(lista))
    print(f"{len(lista)} símbolos con alta hasta {ALTA_MAX:%Y-%m}")
    for i, s in enumerate(lista, 1):
        ruta = c / f"{s['symbol']}.json"
        if ruta.exists():
            continue
        try:
            datos = bajar_simbolo(s["symbol"], s["alta"])
        except urllib.error.HTTPError as e:
            print(f"  {s['symbol']}: HTTP {e.code}, se saltea")
            continue
        ruta.write_text(json.dumps(datos))
        print(f"  [{i}/{len(lista)}] {s['symbol']}: {len(datos['c'])} días, {len(datos['f'])} con funding", flush=True)
    print("descarga completa")
    return 0


# --- Panel ------------------------------------------------------------------

def construir(paneles: Dict[str, Dict]) -> Dict:
    """Matrices (día x símbolo): cierre, volumen en USD y funding diario. NaN si no cotizaba."""
    simbolos = sorted(paneles)
    todos = [int(d) for s in simbolos for d in paneles[s]["c"]]
    d0, d1 = min(todos), max(todos)
    n, m = d1 - d0 + 1, len(simbolos)
    close = np.full((n, m), np.nan)
    qv = np.full((n, m), np.nan)
    fund = np.zeros((n, m))
    for j, s in enumerate(simbolos):
        for d, v in paneles[s]["c"].items():
            close[int(d) - d0, j] = v
        for d, v in paneles[s]["q"].items():
            qv[int(d) - d0, j] = v
        for d, v in paneles[s]["f"].items():
            if 0 <= int(d) - d0 < n:
                fund[int(d) - d0, j] = v
    return {"d0": d0, "simbolos": simbolos, "close": close, "qv": qv, "fund": fund}


def es_domingo(dia: int) -> bool:
    return (dia + 3) % 7 == 6        # el día 0 (1970-01-01) fue jueves


# --- Universo y señales ------------------------------------------------------

def elegibles(p: Dict, i: int) -> np.ndarray:
    """
    Índices de columnas elegibles al cierre del día i (posición en la matriz), con
    información hasta i: historia completa, precio no atado y las UNIVERSO de mayor
    volumen medio de los 30 días previos. Ordenadas de mayor a menor volumen.
    """
    c, q = p["close"], p["qv"]
    if i < HISTORIA_MIN + PEG_VENTANA:
        return np.array([], dtype=int)
    ok = ~np.isnan(c[i - HISTORIA_MIN + 1:i + 1]).any(axis=0)
    cand = np.flatnonzero(ok)
    if len(cand) == 0:
        return cand
    ret = c[i - PEG_VENTANA + 1:i + 1][:, cand] / c[i - PEG_VENTANA:i][:, cand] - 1.0
    cand = cand[np.nanstd(ret, axis=0) >= PEG_MIN]
    vol = np.nanmean(q[i - VENTANA_VOLUMEN + 1:i + 1][:, cand], axis=0)
    orden = np.argsort(-vol, kind="stable")
    return cand[orden][:UNIVERSO]


def puntaje(cfg: str, p: Dict, i: int, idx: np.ndarray) -> np.ndarray:
    """Puntaje de cada elegible (se va largo en los más altos), con datos hasta i."""
    c, f = p["close"], p["fund"]
    fam, L = cfg.rstrip("0123456789"), int(cfg[len(cfg.rstrip("0123456789")):])
    if fam in ("M", "R"):
        s = np.log(c[i, idx] / c[i - L, idx])
        return s if fam == "M" else -s
    if fam == "C":
        return -f[i - L + 1:i + 1][:, idx].mean(axis=0)
    ret = c[i - L + 1:i + 1][:, idx] / c[i - L:i][:, idx] - 1.0
    v = np.std(ret, axis=0, ddof=1)
    return -v if fam == "V" else v


CONFIGS = ("M7", "M30", "M90", "R7", "R30", "R90", "C7", "C30", "V30", "V90", "HV30", "HV90")


def pesos(punt: np.ndarray) -> np.ndarray:
    """Quintil superior largo y quintil inferior corto, pesos iguales, bruto 1, neutral."""
    n = len(punt)
    k = max(MIN_POR_LADO, int(round(QUINTIL * n)))
    orden = np.argsort(punt, kind="stable")
    w = np.zeros(n)
    w[orden[-k:]] = 0.5 / k
    w[orden[:k]] = -0.5 / k
    return w


# --- Semanas ------------------------------------------------------------------

def domingos(p: Dict, desde: int, hasta_fin: int) -> List[int]:
    """Índices (posición en la matriz) de los domingos cuya semana termina <= hasta_fin."""
    out = []
    for i in range(len(p["close"])):
        dia = p["d0"] + i
        if es_domingo(dia) and dia >= desde and dia + 7 <= hasta_fin and i + 7 < len(p["close"]):
            out.append(i)
    return out


def preparar(p: Dict, fechas: Sequence[int]) -> List[Dict]:
    """Por semana: elegibles, retorno de la semana y funding de la semana de cada una."""
    out = []
    for i in fechas:
        idx = elegibles(p, i)
        if len(idx) < MIN_ELEGIBLES:
            out.append({"i": i, "idx": idx, "ok": False})
            continue
        r = p["close"][i + 7, idx] / p["close"][i, idx] - 1.0
        r = np.where(np.isnan(r), 0.0, r)
        f = p["fund"][i + 1:i + 8][:, idx].sum(axis=0)
        out.append({"i": i, "idx": idx, "ok": True, "r": r, "f": f})
    return out


def retornos_semanales(cfg: str, p: Dict, semanas: List[Dict], puntajes: Optional[List[np.ndarray]] = None,
                       mult_costo: float = 1.0, mult_fund: float = 1.0) -> np.ndarray:
    """Retorno neto de cada semana. `puntajes` permite pasar los barajados del nulo."""
    out = np.zeros(len(semanas))
    previo: Dict[int, float] = {}
    for n, s in enumerate(semanas):
        if not s["ok"]:
            nuevo: Dict[int, float] = {}
        else:
            punt = puntajes[n] if puntajes is not None else puntaje(cfg, p, s["i"], s["idx"])
            w = pesos(punt)
            nuevo = {int(j): float(wi) for j, wi in zip(s["idx"], w) if wi != 0.0}
            bruto = float(np.dot(w, s["r"]))
            # Un largo paga el funding positivo y un corto lo cobra: pnl = -w . f
            funding = -float(np.dot(w, s["f"]))
            out[n] = bruto + mult_fund * funding
        claves = set(nuevo) | set(previo)
        turnover = sum(abs(nuevo.get(j, 0.0) - previo.get(j, 0.0)) for j in claves)
        out[n] -= mult_costo * COSTO * turnover
        previo = nuevo
    return out


# --- Estadísticas -----------------------------------------------------------

def sharpe(r: np.ndarray) -> float:
    s = r.std(ddof=1)
    return float(r.mean() / s * np.sqrt(SEMANAS_ANIO)) if s > 0 else 0.0


def max_drawdown(r: np.ndarray) -> float:
    eq = np.cumprod(1.0 + r)
    return float((1.0 - eq / np.maximum.accumulate(eq)).max())


def retorno_por_anio(r: np.ndarray, p: Dict, semanas: List[Dict]) -> Dict[int, float]:
    anios = np.array([datetime.fromtimestamp((p["d0"] + s["i"] + 1) * 86400, timezone.utc).year for s in semanas])
    return {int(a): float(np.prod(1.0 + r[anios == a]) - 1.0) for a in sorted(set(anios))}


def minimo_sharpe(cfg: str) -> float:
    """La reversión compra perdedoras: el sesgo de supervivencia la favorece, así que se le exige más."""
    return SHARPE_MIN_REVERSION if cfg.startswith("R") else SHARPE_MIN


def evaluar_config(cfg: str, p: Dict, semanas: List[Dict]) -> Dict:
    r = retornos_semanales(cfg, p, semanas)
    r3 = retornos_semanales(cfg, p, semanas, mult_costo=3.0, mult_fund=2.0)
    anual = retorno_por_anio(r, p, semanas)
    minimo = minimo_sharpe(cfg)
    sh = sharpe(r)
    anios_ok = sum(1 for v in anual.values() if v > 0)
    return {"id": cfg, "sharpe": sh, "dd": max_drawdown(r), "anios_positivos": anios_ok, "por_anio": anual,
            "sharpe_x3": sharpe(r3), "semanas_operadas": int(sum(1 for s in semanas if s["ok"])),
            "c1_sharpe": sh >= minimo, "c2_dd": max_drawdown(r) <= DD_MAX, "c3_anios": anios_ok >= ANIOS_MIN,
            "c4_estres": sharpe(r3) > 0}


def elegir_ganadora(filas: Sequence[Dict]) -> Optional[Dict]:
    pasan = [f for f in filas if f["c1_sharpe"] and f["c2_dd"] and f["c3_anios"] and f["c4_estres"]]
    return max(pasan, key=lambda f: f["sharpe"]) if pasan else None


def permutacion_maximo(p: Dict, semanas: List[Dict], cfgs: Sequence[str], observado: float,
                       n_perm: int = N_PERM) -> float:
    """p del máximo Sharpe: cada semana el puntaje de cada config se reparte al azar entre las monedas."""
    base = {c: [puntaje(c, p, s["i"], s["idx"]) if s["ok"] else None for s in semanas] for c in cfgs}
    mayores = 0
    for k in range(n_perm):
        rng = np.random.default_rng(SEMILLA + k)
        mejor = -np.inf
        for c in cfgs:
            punt = [rng.permutation(x) if x is not None else None for x in base[c]]
            mejor = max(mejor, sharpe(retornos_semanales(c, p, semanas, puntajes=punt)))
        mayores += mejor >= observado
    return (mayores + 1) / (n_perm + 1)


# --- Corrida ----------------------------------------------------------------

def cargar_panel() -> Dict:
    c = _cache()
    lista = json.loads((c / "_lista.json").read_text())
    paneles = {s["symbol"]: json.loads((c / f"{s['symbol']}.json").read_text())
               for s in lista if (c / f"{s['symbol']}.json").exists()}
    paneles = {s: {k: {int(d): v for d, v in x.items()} for k, x in pn.items()} for s, pn in paneles.items()}
    return construir(paneles)


def main() -> int:
    if "--bajar" in sys.argv:
        return bajar()
    sys.path.insert(0, str(Path(__file__).parent))
    import validacion as V

    p = cargar_panel()
    dev = preparar(p, domingos(p, PRIMER_DOMINGO_DEV, FIN_DEV))
    print(f"panel: {len(p['simbolos'])} símbolos, {len(p['close'])} días; desarrollo {len(dev)} semanas "
          f"({sum(s['ok'] for s in dev)} operables); reserva (NO se toca todavía)")
    elegibles_medio = np.mean([len(s["idx"]) for s in dev if s["ok"]])
    print(f"elegibles por semana (media, de las operables): {elegibles_medio:.1f}")

    filas = [evaluar_config(c, p, dev) for c in CONFIGS]
    print(f"\n{'config':7} {'Sharpe':>7} {'DD':>5} {'años+':>5} {'Sh x3':>6}  c1 c2 c3 c4")
    for f in sorted(filas, key=lambda x: -x["sharpe"]):
        print(f"{f['id']:7} {f['sharpe']:>7.2f} {f['dd']:>5.0%} {f['anios_positivos']:>5} {f['sharpe_x3']:>6.2f}  "
              + "  ".join("S" if f[k] else "." for k in ("c1_sharpe", "c2_dd", "c3_anios", "c4_estres")))

    reporte: Dict = {"configs": filas, "reserva_abierta": False,
                     "semanas_desarrollo": len(dev), "elegibles_medio": float(elegibles_medio)}
    gan = elegir_ganadora(filas)
    max_sharpe = max(f["sharpe"] for f in filas)
    if gan is None:
        print("\nNINGUNA candidata pasa las cuatro condiciones de desarrollo. La reserva NO se abre.")
        reporte["resultado"] = "sin sobreviviente"
    else:
        r = retornos_semanales(gan["id"], p, dev)
        ds = V.dsr(r, N_EFECTIVO_DSR, sharpes_trials=[f["sharpe"] / np.sqrt(SEMANAS_ANIO) for f in filas])
        pv = permutacion_maximo(p, dev, CONFIGS, max_sharpe)
        print(f"\nGanadora del desarrollo: {gan['id']} (Sharpe {gan['sharpe']:.2f})")
        print(f"DSR (N={N_EFECTIVO_DSR}) = {ds['dsr']:.3f}   permutación del máximo: p = {pv:.4f}")
        reporte["resultado"] = {"ganadora": gan["id"], "dsr": ds["dsr"], "p_perm": pv}
        if ds["dsr"] >= 0.95 and pv < 0.05:
            res = preparar(p, domingos(p, INICIO_RESERVA, 10 ** 9))
            rr = retornos_semanales(gan["id"], p, res)
            sh = sharpe(rr)
            c7 = sh > 0 and sh >= 0.5 * gan["sharpe"] and max_drawdown(rr) <= DD_MAX
            reporte["reserva_abierta"] = True
            reporte["resultado"].update({"reserva_sharpe": sh, "reserva_dd": max_drawdown(rr), "c7": bool(c7)})
            print(f"RESERVA (abierta una vez): Sharpe {sh:.2f}  DD {max_drawdown(rr):.0%}  -> "
                  f"{'SOBREVIVE' if c7 else 'no sobrevive'}")
        else:
            print("No pasa DSR/permutación: la reserva NO se abre.")

    destino = Path(__file__).parent / "investigacion" / "transversal_resultado.json"
    destino.write_text(json.dumps(reporte, indent=2, default=float))
    print(f"\nGuardado en {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
