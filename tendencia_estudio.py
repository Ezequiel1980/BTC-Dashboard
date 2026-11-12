#!/usr/bin/env python3
"""
tendencia_estudio.py — Fase 11, ronda 1: tendencia y pares sobre BTC y ETH (diario).

Implementa el preregistro de docs/INVESTIGACION_ESTRATEGIAS.md (Fase 11), tal cual.

    python3 tendencia_estudio.py

LA RESERVA (2025-01-01 en adelante) SE ABRE POR CÓDIGO, NO POR BUENA VOLUNTAD
-----------------------------------------------------------------------------
Sólo se calcula si existe un sobreviviente del desarrollo. Si no lo hay, el
programa ni la toca: no hay una variable para "mirar un poquito".

SIN MIRAR ADELANTE
------------------
La señal se calcula con el cierre del día t y se aplica al retorno del día t+1.
Los tests recortan el futuro y exigen que las posiciones ya calculadas no cambien.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

# --- Parámetros fijados en el preregistro -----------------------------------
COSTO = 0.0010                 # por unidad de cambio de posición
VOL_OBJETIVO = 0.40
APALANCAMIENTO_MAX = 2.0
COM_VOL = 60                   # centro de masa de la volatilidad exponencial, en días
DIAS_ANIO = 365
FIN_DESARROLLO = datetime(2024, 12, 31, tzinfo=timezone.utc)
LOOKBACKS = (20, 50, 100, 200)
DONCHIAN = (20, 55, 100)
CRUCES = ((20, 100), (50, 200))
VOL_BH = (0.40, 0.60)
PARES_W = (20, 60)
PARES_THETA = (1.5, 2.0)
PARES_SALIDA = 0.5
SHARPE_MIN, DD_MAX, ANIOS_MIN = 0.7, 0.45, 4
N_EFECTIVO_DSR = 44
BLOQUE = 20
N_PERM = 300
SEMILLA = 20261112


# --- Datos ------------------------------------------------------------------

def _cache() -> Path:
    return Path(__file__).parent / "investigacion" / "cache"


def cierres_diarios(symbol: str) -> Dict[int, float]:
    """Cierre de cada día UTC COMPLETO (24 velas de 1 h), a partir del caché de 1 h."""
    import starter_somosbulls_test as st
    velas = st.bajar(symbol, "1h", _cache())
    por_dia: Dict[int, List[List[float]]] = {}
    for v in velas:
        por_dia.setdefault(int(v[0] // 86400), []).append(v)
    return {d: float(vs[-1][4]) for d, vs in sorted(por_dia.items()) if len(vs) == 24}


def funding_diario(symbol: str) -> Dict[int, float]:
    """Suma de los pagos de funding de cada día UTC (positivo: los largos pagan)."""
    ruta = _cache() / f"funding_{symbol}.json"
    if ruta.exists():
        return {int(k): v for k, v in json.loads(ruta.read_text()).items()}
    out: Dict[int, float] = {}
    cur = int(datetime(2019, 9, 1, tzinfo=timezone.utc).timestamp() * 1000)
    while True:
        u = f"https://fapi.binance.com/fapi/v1/fundingRate?symbol={symbol}&startTime={cur}&limit=1000"
        f = json.load(urllib.request.urlopen(u, timeout=30))
        if not f:
            break
        for x in f:
            d = int(x["fundingTime"] // 1000 // 86400)
            out[d] = out.get(d, 0.0) + float(x["fundingRate"])
        cur = f[-1]["fundingTime"] + 1
        if len(f) < 1000:
            break
    ruta.write_text(json.dumps(out))
    return out


def cargar() -> Dict:
    cb, ce = cierres_diarios("BTCUSDT"), cierres_diarios("ETHUSDT")
    dias = sorted(set(cb) & set(ce))
    # Se exige continuidad: un día faltante rompe los retornos diarios.
    dias = [d for i, d in enumerate(dias) if i == 0 or d == dias[i - 1] + 1]
    fb, fe = funding_diario("BTCUSDT"), funding_diario("ETHUSDT")
    return {
        "dias": np.array(dias),
        "btc": np.array([cb[d] for d in dias]), "eth": np.array([ce[d] for d in dias]),
        "f_btc": np.array([fb.get(d, 0.0) for d in dias]), "f_eth": np.array([fe.get(d, 0.0) for d in dias]),
    }


# --- Piezas -----------------------------------------------------------------

def retornos(close: np.ndarray) -> np.ndarray:
    r = np.zeros(len(close))
    r[1:] = close[1:] / close[:-1] - 1.0
    return r


def vol_ewma(ret: np.ndarray, com: int = COM_VOL) -> np.ndarray:
    """
    σ anualizada con pesos exponenciales (centro de masa `com` días), con
    información hasta el día t inclusive. NaN en los primeros 20 días.
    """
    delta = com / (1.0 + com)
    v = np.full(len(ret), np.nan)
    acc = ret[1] ** 2 if len(ret) > 1 else 0.0
    for t in range(1, len(ret)):
        acc = delta * acc + (1 - delta) * ret[t] ** 2
        if t >= 20:
            v[t] = np.sqrt(acc * DIAS_ANIO)
    return v


def _sma(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        cs = np.cumsum(x)
        out[n - 1:] = (cs[n - 1:] - np.concatenate(([0.0], cs[:-n]))) / n
    return out


def senal_tsmom(close: np.ndarray, k: int, ls: bool) -> np.ndarray:
    raw = np.zeros(len(close))
    lc = np.log(close)
    raw[k:] = np.sign(lc[k:] - lc[:-k])
    return raw if ls else np.maximum(raw, 0.0)


def senal_donchian(close: np.ndarray, n: int, ls: bool) -> np.ndarray:
    from numpy.lib.stride_tricks import sliding_window_view as swv
    N = len(close)
    hi, lo = np.full(N, np.nan), np.full(N, np.nan)
    hi2, lo2 = np.full(N, np.nan), np.full(N, np.nan)
    if N > n:
        w = swv(close, n)                       # w[i] = close[i:i+n]
        hi[n:], lo[n:] = w[:-1].max(axis=1), w[:-1].min(axis=1)
        m = max(1, n // 2)
        w2 = swv(close, m)
        hi2[n:] = w2[n - m:N - m].max(axis=1)
        lo2[n:] = w2[n - m:N - m].min(axis=1)
    out = np.zeros(N)
    pos = 0.0
    for t in range(n, N):
        if close[t] > hi[t]:
            pos = 1.0
        elif ls and close[t] < lo[t]:
            pos = -1.0
        elif pos == 1.0 and close[t] < lo2[t]:
            pos = 0.0
        elif pos == -1.0 and close[t] > hi2[t]:
            pos = 0.0
        out[t] = pos
    return out


def senal_cruce(close: np.ndarray, rapida: int, lenta: int, ls: bool) -> np.ndarray:
    f, s = _sma(close, rapida), _sma(close, lenta)
    raw = np.where(np.isnan(s), 0.0, np.where(f > s, 1.0, -1.0))
    return raw if ls else np.maximum(raw, 0.0)


def posicion(raw: np.ndarray, vol: np.ndarray, objetivo: Optional[float]) -> np.ndarray:
    """Con volatilidad objetivo: raw * mín(2, objetivo/σ). Sin σ conocida, flat."""
    if objetivo is None:
        return raw.copy()
    with np.errstate(invalid="ignore", divide="ignore"):
        lev = np.minimum(APALANCAMIENTO_MAX, objetivo / vol)
    return np.where(np.isnan(lev), 0.0, raw * lev)


def retorno_neto(pos: np.ndarray, ret: np.ndarray, fund: np.ndarray,
                 costo: float = COSTO, mult_costo: float = 1.0, mult_fund: float = 1.0) -> np.ndarray:
    """
    Retorno del día t+1 con la posición fijada al cierre del día t. Largo paga
    funding positivo, corto lo cobra. Costo sobre el cambio de posición.
    """
    out = np.zeros(len(ret))
    p0 = pos[:-1]
    out[1:] = p0 * ret[1:] - mult_fund * p0 * fund[1:]
    cambio = np.abs(np.diff(pos, prepend=0.0))
    out[1:] -= mult_costo * costo * cambio[:-1]
    return out


# --- Configuraciones -------------------------------------------------------

def grilla() -> List[Dict]:
    cfg: List[Dict] = []
    for k in LOOKBACKS:
        for ls in (False, True):
            for vt in (False, True):
                cfg.append({"id": f"T1_k{k}_{'LS' if ls else 'LF'}_{'vt' if vt else 'x1'}",
                            "fam": "T1", "k": k, "ls": ls, "vt": vt})
    for n in DONCHIAN:
        for ls in (False, True):
            cfg.append({"id": f"T2_N{n}_{'LS' if ls else 'LF'}_vt", "fam": "T2", "n": n, "ls": ls, "vt": True})
    for a, b in CRUCES:
        for ls in (False, True):
            cfg.append({"id": f"T3_{a}-{b}_{'LS' if ls else 'LF'}_vt", "fam": "T3", "a": a, "b": b, "ls": ls, "vt": True})
    for o in VOL_BH:
        cfg.append({"id": f"T4_BH_vol{int(o * 100)}", "fam": "T4", "obj": o, "vt": True})
    return cfg


def raw_de(c: Dict, close: np.ndarray) -> np.ndarray:
    if c["fam"] == "T1":
        return senal_tsmom(close, c["k"], c["ls"])
    if c["fam"] == "T2":
        return senal_donchian(close, c["n"], c["ls"])
    if c["fam"] == "T3":
        return senal_cruce(close, c["a"], c["b"], c["ls"])
    return np.ones(len(close))


def retorno_cartera(c: Dict, d: Dict, **kw) -> np.ndarray:
    """50/50 BTC y ETH, cada pata con su propia señal."""
    out = np.zeros(len(d["btc"]))
    for close, fund in ((d["btc"], d["f_btc"]), (d["eth"], d["f_eth"])):
        ret = retornos(close)
        obj = c.get("obj", VOL_OBJETIVO) if c["vt"] else None
        pos = posicion(raw_de(c, close), vol_ewma(ret), obj)
        out += 0.5 * retorno_neto(pos, ret, fund, **kw)
    return out


# --- Pares ----------------------------------------------------------------

def posicion_pares(btc: np.ndarray, eth: np.ndarray, w: int, theta: float) -> np.ndarray:
    """+1 largo el spread (largo ETH, corto BTC), -1 corto; sale con |z| < PARES_SALIDA."""
    s = np.log(eth) - np.log(btc)
    n = len(s)
    z = np.full(n, np.nan)
    if n >= w:
        from numpy.lib.stride_tricks import sliding_window_view as swv
        ww = swv(s, w)
        z[w - 1:] = (s[w - 1:] - ww.mean(axis=1)) / np.where(ww.std(axis=1) > 0, ww.std(axis=1), np.nan)
    pos = np.zeros(n)
    p = 0.0
    for t in range(n):
        if np.isnan(z[t]):
            pos[t] = 0.0
            continue
        if z[t] > theta:
            p = -1.0
        elif z[t] < -theta:
            p = 1.0
        elif abs(z[t]) < PARES_SALIDA:
            p = 0.0
        pos[t] = p
    return pos


def retorno_pares(pos: np.ndarray, d: Dict, mult_costo: float = 1.0, mult_fund: float = 1.0) -> np.ndarray:
    rb, re_ = retornos(d["btc"]), retornos(d["eth"])
    out = np.zeros(len(pos))
    out[1:] = pos[:-1] * 0.5 * (re_[1:] - rb[1:]) - mult_fund * pos[:-1] * 0.5 * (d["f_eth"][1:] - d["f_btc"][1:])
    out[1:] -= mult_costo * COSTO * np.abs(np.diff(pos, prepend=0.0))[:-1]
    return out


# --- Estadísticas ---------------------------------------------------------

def sharpe(r: np.ndarray) -> float:
    s = r.std(ddof=1)
    return float(r.mean() / s * np.sqrt(DIAS_ANIO)) if s > 0 else 0.0


def max_drawdown(r: np.ndarray) -> float:
    eq = np.cumprod(1.0 + r)
    pico = np.maximum.accumulate(eq)
    return float((1.0 - eq / pico).max())


def retorno_por_anio(r: np.ndarray, dias: np.ndarray) -> Dict[int, float]:
    anios = np.array([datetime.fromtimestamp(int(d) * 86400, timezone.utc).year for d in dias])
    return {int(a): float(np.prod(1.0 + r[anios == a]) - 1.0) for a in sorted(set(anios))}


def barajar_bloques(d: Dict, hasta: int, semilla: int, bloque: int = BLOQUE) -> Dict:
    """
    Reordena en bloques los retornos Y el funding de la ventana [0, hasta), con el
    MISMO orden para BTC y ETH (conserva su dependencia) y reconstruye los precios.
    """
    rng = np.random.default_rng(semilla)
    n = hasta
    inicios = np.arange(1, n, bloque)
    orden = rng.permutation(len(inicios))
    idx = np.concatenate([np.arange(inicios[i], min(inicios[i] + bloque, n)) for i in orden])
    out = {"dias": d["dias"][:n]}
    for clave, f in (("btc", "f_btc"), ("eth", "f_eth")):
        r = retornos(d[clave])[:n]
        nuevo = np.concatenate(([0.0], r[idx]))
        out[clave] = d[clave][0] * np.cumprod(1.0 + nuevo)[:n]
        out[f] = np.concatenate(([0.0], d[f][:n][idx]))[:n]
    return out


def elegir_ganadora(filas: Sequence[Dict]) -> Optional[Dict]:
    """De las que pasan las cuatro condiciones de desarrollo, la de mayor Sharpe."""
    pasan = [f for f in filas if f["c1_sharpe"] and f["c2_dd"] and f["c3_anios"] and f["c4_estres"]]
    return max(pasan, key=lambda f: f["sharpe"]) if pasan else None


def evaluar_config(c: Dict, d: Dict, fin_dev: int) -> Dict:
    dev = slice(0, fin_dev)
    r = retorno_cartera(c, d)[dev]
    r3 = retorno_cartera(c, d, mult_costo=3.0, mult_fund=2.0)[dev]
    anual = retorno_por_anio(r, d["dias"][dev])
    anios_ok = sum(1 for v in anual.values() if v > 0)
    return {
        "id": c["id"], "sharpe": sharpe(r), "dd": max_drawdown(r), "anios_positivos": anios_ok,
        "por_anio": anual, "sharpe_x3": sharpe(r3),
        "c1_sharpe": sharpe(r) >= SHARPE_MIN, "c2_dd": max_drawdown(r) <= DD_MAX,
        "c3_anios": anios_ok >= ANIOS_MIN, "c4_estres": sharpe(r3) > 0,
    }


def permutacion_maximo(d: Dict, fin_dev: int, cfgs: Sequence[Dict], observado: float,
                       n_perm: int = N_PERM) -> float:
    """p del máximo Sharpe de la búsqueda contra la misma búsqueda sobre días barajados."""
    mayores = 0
    for i in range(n_perm):
        dp = barajar_bloques(d, fin_dev, SEMILLA + i)
        mejor = max(sharpe(retorno_cartera(c, dp)) for c in cfgs)
        mayores += mejor >= observado
    return (mayores + 1) / (n_perm + 1)


def main() -> int:
    sys.path.insert(0, str(Path(__file__).parent))
    import validacion as V

    d = cargar()
    fin_dev = int(np.searchsorted(d["dias"], int(FIN_DESARROLLO.timestamp() // 86400), side="right"))
    print(f"datos: {len(d['dias'])} días; desarrollo {fin_dev} días (hasta 2024-12-31); "
          f"reserva {len(d['dias']) - fin_dev} días (NO se toca todavía)")
    cfgs = grilla()
    assert len(cfgs) == 28, len(cfgs)

    filas = [evaluar_config(c, d, fin_dev) for c in cfgs]
    bh = 0.5 * (retornos(d["btc"]) + retornos(d["eth"]))[:fin_dev]
    print(f"\ncomprar y mantener 50/50 (descriptivo): Sharpe {sharpe(bh):.2f}  DD {max_drawdown(bh):.0%}")
    print(f"\n{'config':22} {'Sharpe':>7} {'DD':>5} {'años+':>5} {'Sh x3':>6}  c1 c2 c3 c4")
    for f in sorted(filas, key=lambda x: -x["sharpe"]):
        print(f"{f['id']:22} {f['sharpe']:>7.2f} {f['dd']:>5.0%} {f['anios_positivos']:>5} {f['sharpe_x3']:>6.2f}  "
              + "  ".join("S" if f[k] else "." for k in ("c1_sharpe", "c2_dd", "c3_anios", "c4_estres")))

    reporte: Dict = {"configs": filas, "reserva_abierta": False}
    gan = elegir_ganadora(filas)
    max_sharpe = max(f["sharpe"] for f in filas)
    if gan is None:
        print("\nNINGUNA candidata de tendencia pasa las cuatro condiciones de desarrollo.")
        print("La reserva NO se abre.")
        reporte["tendencia"] = "sin sobreviviente"
    else:
        c = next(x for x in cfgs if x["id"] == gan["id"])
        r = retorno_cartera(c, d)[:fin_dev]
        sh_trials = [f["sharpe"] / np.sqrt(DIAS_ANIO) for f in filas]
        ds = V.dsr(r, N_EFECTIVO_DSR, sharpes_trials=sh_trials)
        p = permutacion_maximo(d, fin_dev, cfgs, max_sharpe)
        print(f"\nGanadora del desarrollo: {gan['id']} (Sharpe {gan['sharpe']:.2f})")
        print(f"DSR (N={N_EFECTIVO_DSR}) = {ds['dsr']:.3f}   permutación del máximo: p = {p:.4f}")
        c5, c6 = ds["dsr"] >= 0.95, p < 0.05
        reporte["tendencia"] = {"ganadora": gan["id"], "dsr": ds["dsr"], "p_perm": p, "c5": bool(c5), "c6": bool(c6)}
        if c5 and c6:
            rr = retorno_cartera(c, d)[fin_dev:]
            sh_res = sharpe(rr)
            c7 = sh_res > 0 and sh_res >= 0.5 * gan["sharpe"] and max_drawdown(rr) <= DD_MAX
            reporte["reserva_abierta"] = True
            reporte["tendencia"].update({"reserva_sharpe": sh_res, "reserva_dd": max_drawdown(rr), "c7": bool(c7)})
            print(f"RESERVA (abierta una vez): Sharpe {sh_res:.2f}  DD {max_drawdown(rr):.0%}  -> "
                  f"{'SOBREVIVE' if c7 else 'no sobrevive'}")
        else:
            print("No pasa DSR/permutación: la reserva NO se abre.")

    # --- Pares (familia aparte) --------------------------------------------
    print("\n=== P1: pares ETH/BTC ===")
    filas_p = []
    for w in PARES_W:
        for th in PARES_THETA:
            pos = posicion_pares(d["btc"], d["eth"], w, th)
            r = retorno_pares(pos, d)[:fin_dev]
            r3 = retorno_pares(pos, d, mult_costo=3.0, mult_fund=2.0)[:fin_dev]
            anual = retorno_por_anio(r, d["dias"][:fin_dev])
            corr = float(np.corrcoef(r, retornos(d["btc"])[:fin_dev])[0, 1])
            filas_p.append({"id": f"P1_w{w}_th{th}", "w": w, "th": th, "sharpe": sharpe(r), "dd": max_drawdown(r),
                            "anios_positivos": sum(1 for v in anual.values() if v > 0),
                            "sharpe_x3": sharpe(r3), "corr_btc": corr, "operaciones": int((np.diff(pos) != 0).sum())})
            f = filas_p[-1]
            print(f"{f['id']:16} Sharpe {f['sharpe']:>5.2f}  DD {f['dd']:>4.0%}  años+ {f['anios_positivos']}  "
                  f"Sh x3 {f['sharpe_x3']:>5.2f}  corr BTC {corr:+.2f}  cambios {f['operaciones']}")
    reporte["pares"] = filas_p
    mejor_p = max(filas_p, key=lambda x: x["sharpe"])
    pasa_p = (mejor_p["sharpe"] >= 0.5 and mejor_p["anios_positivos"] >= 4 and abs(mejor_p["corr_btc"]) < 0.3
              and mejor_p["sharpe_x3"] > 0)
    print(f"Mejor par: {mejor_p['id']}; pasa las condiciones de desarrollo: {pasa_p}")
    reporte["pares_pasa_desarrollo"] = bool(pasa_p)
    if pasa_p:
        pos = posicion_pares(d["btc"], d["eth"], mejor_p["w"], mejor_p["th"])
        r = retorno_pares(pos, d)[:fin_dev]
        ds = V.dsr(r, len(filas_p), sharpes_trials=[f["sharpe"] / np.sqrt(DIAS_ANIO) for f in filas_p])
        mayores = 0
        for i in range(N_PERM):
            dp = barajar_bloques(d, fin_dev, SEMILLA + i)
            mejor = max(sharpe(retorno_pares(posicion_pares(dp["btc"], dp["eth"], ww, tt), dp))
                        for ww in PARES_W for tt in PARES_THETA)
            mayores += mejor >= max(f["sharpe"] for f in filas_p)
        p_par = (mayores + 1) / (N_PERM + 1)
        print(f"DSR (N={len(filas_p)}) = {ds['dsr']:.3f}   permutación: p = {p_par:.4f}")
        reporte["pares_estadisticas"] = {"dsr": ds["dsr"], "p_perm": p_par}
        if ds["dsr"] >= 0.95 and p_par < 0.05:
            rr = retorno_pares(pos, d)[fin_dev:]
            reporte["pares_reserva_abierta"] = True
            reporte["pares_reserva_sharpe"] = sharpe(rr)
            print(f"RESERVA de pares (abierta una vez): Sharpe {sharpe(rr):.2f}  -> "
                  f"{'SOBREVIVE' if sharpe(rr) > 0 else 'no sobrevive'}")
        else:
            print("Los pares no pasan DSR/permutación: la reserva NO se abre.")

    destino = Path(__file__).parent / "investigacion" / "tendencia_resultado.json"
    destino.write_text(json.dumps(reporte, indent=2, default=float))
    print(f"\nGuardado en {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
