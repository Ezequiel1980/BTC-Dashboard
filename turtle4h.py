#!/usr/bin/env python3
"""
turtle4h.py — Fase 19: sombra "Turtle 4h" en papel sobre BTC y ETH perpetuos. Preregistro en docs/INVESTIGACION_ESTRATEGIAS.md.

    python3 turtle4h.py correr    una vez por cierre de vela 4h (cron :03 de las 00,04,08,12,16,20 UTC)
    python3 turtle4h.py estado    posiciones, operaciones cerradas y avance hacia el veredicto (no da veredicto)

NO opera: no lee credenciales, no importa nada de execution/ y no toca el estado del bot, del motor ni de las otras sombras.
Escribe sólo en ~/liq-sombra/turtle4h (o $TURTLE_DIR).

POR QUÉ SE RECALCULA TODO DESDE EL INICIO
-----------------------------------------
La estrategia es una máquina de estados (su posición de hoy depende de la historia). En vez de guardar y mutar un estado,
cada corrida baja las velas desde el inicio de la sombra y corre `simular` de nuevo, la MISMA función del replay. El registro
de operaciones cerradas (`turtle4h_trades.jsonl`) sólo se agrega: si lo recalculado difiere de lo ya escrito se avisa
(DIVERGENCIA) y no se reescribe nada.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

import numpy as np

N_ENTRADA = 55
N_SALIDA = 20
N_ATR = 20
K_STOP = 2.0
RIESGO = 0.01
CAPITAL_INICIAL = 10_000.0
COMISION = 0.0007            # por lado, a mercado
VELA_S = 4 * 3600
SIMBOLOS = ("BTCUSDT", "ETHUSDT")
MARGEN_VELAS = 100           # velas previas al inicio para que existan Max55 y el ATR20

DIR = Path(os.path.expanduser(os.environ.get("TURTLE_DIR", "~/liq-sombra/turtle4h")))


# --- Indicadores -------------------------------------------------------------

def atr_wilder(h: np.ndarray, l: np.ndarray, c: np.ndarray, n: int = N_ATR) -> np.ndarray:
    """ATR de Wilder: sembrado con el promedio de los primeros n TR (de 1 a n); NaN antes del índice n."""
    out = np.full(len(c), np.nan)
    if len(c) <= n:
        return out
    tr = np.empty(len(c))
    tr[0] = h[0] - l[0]
    tr[1:] = np.maximum.reduce([h[1:] - l[1:], np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])])
    out[n] = tr[1:n + 1].mean()
    for i in range(n + 1, len(c)):
        out[i] = (out[i - 1] * (n - 1) + tr[i]) / n
    return out


def previas(x: np.ndarray, n: int, f: Callable) -> np.ndarray:
    """f de las n velas ANTERIORES a cada índice; la actual no entra. NaN si no hay n previas."""
    out = np.full(len(x), np.nan)
    for i in range(n, len(x)):
        out[i] = f(x[i - n:i])
    return out


def indicadores(h: np.ndarray, l: np.ndarray, c: np.ndarray) -> Dict[str, np.ndarray]:
    return {"atr": atr_wilder(h, l, c), "max55": previas(h, N_ENTRADA, np.max), "min55": previas(l, N_ENTRADA, np.min),
            "max20": previas(h, N_SALIDA, np.max), "min20": previas(l, N_SALIDA, np.min)}


# --- Simulación ----------------------------------------------------------------

def funding_neto(eventos: List[tuple], t_ent: float, t_sal: float) -> float:
    """Suma de las tasas de funding liquidadas en (t_ent, t_sal]; positiva = un LARGO paga."""
    return float(sum(r for t, r in eventos if t_ent < t <= t_sal))


def _r(lado: int, entrada: float, salida: float, stop: float, fund: float) -> Dict[str, float]:
    dist = abs(entrada - stop) / entrada
    bruto = lado * (salida - entrada) / entrada
    f = lado * fund                         # fracción del nocional que la posición paga (+) o cobra (-)
    c1 = 2 * COMISION + f
    c2 = 2 * (2 * COMISION) + (2 * f if f > 0 else f)       # x2: el funding a favor no se duplica
    return {"dist_stop": dist, "r_bruto": bruto / dist, "r_neto": (bruto - c1) / dist, "r_x2": (bruto - c2) / dist,
            "ret_neto": bruto - c1, "ret_x2": bruto - c2, "funding": f}


def _vacio() -> Dict:
    return {"pos": None, "pend_entrada": None, "pend_salida": False, "capital": CAPITAL_INICIAL, "capital_x2": CAPITAL_INICIAL}


def simular(t: np.ndarray, o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, i0: int,
            funding: Optional[List[tuple]] = None, simbolo: str = "", be_en_r: Optional[float] = None) -> Dict:
    """
    Recorre las velas desde `i0` (la sombra arranca sin posición). Sólo velas CERRADAS.
    Orden dentro de cada vela j: (1) apertura: gap más allá del stop o salida pendiente; (2) entrada pendiente;
    (3) stop intravela (gana el stop); (4) al cierre: salida por señal y entrada nueva.
    Devuelve {"trades": [...], "estado": {...}, "omitidas": [...]}.
    """
    ind = indicadores(h, l, c)
    atr, mx55, mn55, mx20, mn20 = ind["atr"], ind["max55"], ind["min55"], ind["max20"], ind["min20"]
    est = _vacio()
    trades: List[Dict] = []
    omitidas: List[Dict] = []
    fund = funding or []

    def cerrar(j: int, precio: float, motivo: str) -> None:
        p = est["pos"]
        fnd = funding_neto(fund, p["t_entrada"], float(t[j]))
        m = _r(p["lado"], p["entrada"], precio, p["stop_inicial"], fnd)
        usd = est["capital"] * RIESGO * m["r_neto"]
        usd2 = est["capital_x2"] * RIESGO * m["r_x2"]
        est["capital"] += usd
        est["capital_x2"] += usd2
        trades.append({
            "activo": simbolo, "lado": "LONG" if p["lado"] == 1 else "SHORT",
            "t_senal": p["t_senal"], "t_entrada": p["t_entrada"], "t_salida": float(t[j]),
            "entrada": p["entrada"], "stop": p["stop_inicial"], "salida": float(precio), "motivo": motivo,
            "r_neto": m["r_neto"], "r_x2": m["r_x2"], "r_bruto": m["r_bruto"], "funding_pct": m["funding"] * 100,
            "atr": p["atr"], "dist_stop_pct": m["dist_stop"] * 100, "duracion_velas": j - p["i_entrada"],
            "pnl_usd": usd, "pnl_usd_x2": usd2, "capital": est["capital"], "capital_x2": est["capital_x2"],
        })
        est["pos"] = None

    for j in range(i0, len(c)):
        # (1) apertura de la vela j
        p = est["pos"]
        if p is not None:
            mas_alla = o[j] <= p["stop"] if p["lado"] == 1 else o[j] >= p["stop"]
            if mas_alla:
                cerrar(j, o[j], "stop")
                est["pend_salida"] = False
            elif est["pend_salida"]:
                cerrar(j, o[j], "señal")
                est["pend_salida"] = False
        # (2) entrada pendiente, a mercado en la apertura
        pe = est["pend_entrada"]
        if pe is not None and est["pos"] is None:
            ya = o[j] <= pe["stop"] if pe["lado"] == 1 else o[j] >= pe["stop"]
            if ya:
                omitidas.append({"activo": simbolo, "t_senal": pe["t_senal"], "lado": pe["lado"], "motivo": "abre más allá del stop"})
            else:
                est["pos"] = {**pe, "stop_inicial": pe["stop"], "entrada": float(o[j]), "t_entrada": float(t[j]), "i_entrada": j}
        est["pend_entrada"] = None
        # (3) stop dentro de la vela (también la de la entrada); si coincide con otra condición, gana el stop
        p = est["pos"]
        if p is not None:
            if p["lado"] == 1 and l[j] <= p["stop"]:
                cerrar(j, p["stop"], "stop")
                est["pend_salida"] = False
            elif p["lado"] == -1 and h[j] >= p["stop"]:
                cerrar(j, p["stop"], "stop")
                est["pend_salida"] = False
        # (3b) estudio Fase 19b (apagado por defecto): breakeven desde la vela siguiente
        p = est["pos"]
        if p is not None and be_en_r is not None:
            objetivo = p["entrada"] + p["lado"] * be_en_r * abs(p["entrada"] - p["stop_inicial"])
            if (p["lado"] == 1 and h[j] >= objetivo) or (p["lado"] == -1 and l[j] <= objetivo):
                p["stop"] = p["entrada"]
        # (4) cierre de la vela j
        p = est["pos"]
        if p is not None and not est["pend_salida"]:
            if (p["lado"] == 1 and not np.isnan(mn20[j]) and c[j] < mn20[j]) or \
               (p["lado"] == -1 and not np.isnan(mx20[j]) and c[j] > mx20[j]):
                est["pend_salida"] = True
        if (est["pos"] is None or est["pend_salida"]) and not np.isnan(atr[j]) and not np.isnan(mx55[j]):
            lado = 1 if c[j] > mx55[j] else (-1 if c[j] < mn55[j] else 0)
            if lado:
                est["pend_entrada"] = {"lado": lado, "stop": float(c[j] - lado * K_STOP * atr[j]), "atr": float(atr[j]),
                                       "t_senal": float(t[j]), "cierre_senal": float(c[j])}
    return {"trades": trades, "estado": est, "omitidas": omitidas}


# --- Datos -----------------------------------------------------------------------

def _get(url: str):
    for intento in range(4):
        try:
            return json.load(urllib.request.urlopen(url, timeout=30))
        except Exception:  # noqa: BLE001
            if intento == 3:
                raise
            time.sleep(5 * (intento + 1))


def velas_4h(symbol: str, desde_s: float, ahora_s: Optional[float] = None) -> np.ndarray:
    """Velas 4h CERRADAS de los perpetuos desde `desde_s`: [t, o, h, l, c, v]."""
    ahora_ms = int((ahora_s or time.time()) * 1000)
    cur = int(desde_s * 1000)
    filas: List[list] = []
    while cur < ahora_ms:
        k = _get(f"https://fapi.binance.com/fapi/v1/klines?symbol={symbol}&interval=4h&startTime={cur}&limit=1500")
        if not k:
            break
        filas += [[x[0] / 1000, float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5])] for x in k if x[6] < ahora_ms]
        cur = k[-1][0] + VELA_S * 1000
        if len(k) < 1500:
            break
    return np.array(filas, dtype=float).reshape(-1, 6)


def eventos_funding(symbol: str, desde_s: float) -> List[tuple]:
    """(instante en s redondeado al minuto, tasa) de cada liquidación de funding desde `desde_s`."""
    out: List[tuple] = []
    cur = int(desde_s * 1000)
    while True:
        f = _get(f"https://fapi.binance.com/fapi/v1/fundingRate?symbol={symbol}&startTime={cur}&limit=1000")
        if not f:
            break
        out += [(round(x["fundingTime"] / 1000 / 60) * 60.0, float(x["fundingRate"])) for x in f]
        cur = f[-1]["fundingTime"] + 1
        if len(f) < 1000:
            break
    return out


# --- Corrida en vivo ------------------------------------------------------------------

def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def inicio_t(dir_: Path, ahora_s: float) -> float:
    """Apertura de la primera vela cuya señal cuenta. Se fija una vez, en la primera corrida: la próxima vela aún no cerrada."""
    f = dir_ / "turtle4h_inicio.json"
    if f.exists():
        return float(json.loads(f.read_text())["inicio_t"])
    ini = (int(ahora_s) // VELA_S) * VELA_S
    f.write_text(json.dumps({"inicio_t": ini, "inicio": _iso(ini), "fijado_en": _iso(ahora_s)}))
    return float(ini)


def leer_trades(ruta: Path) -> List[Dict]:
    if not ruta.exists():
        return []
    return [json.loads(x) for x in ruta.read_text(encoding="utf-8").splitlines() if x.strip()]


def clave_trade(x: Dict) -> tuple:
    return (x["activo"], x["t_senal"], x["lado"], round(x["entrada"], 6), round(x["salida"], 6), x["motivo"])


def correr(dir_: Path = DIR, ahora_s: Optional[float] = None, datos: Optional[Dict] = None) -> Dict:
    """`datos` (para pruebas) = {símbolo: {"velas": ndarray, "funding": [...]}}; si no, se baja de Binance."""
    dir_.mkdir(parents=True, exist_ok=True)
    ahora_s = ahora_s or time.time()
    ini = inicio_t(dir_, ahora_s)
    log = dir_ / "turtle4h_trades.jsonl"
    previos = leer_trades(log)
    claves = {clave_trade(x) for x in previos}
    estado: Dict = {"generado_at": _iso(ahora_s), "generado_ts": ahora_s, "inicio": _iso(ini), "activos": {}, "divergencias": []}
    for s in SIMBOLOS:
        if datos is not None:
            v, fnd = datos[s]["velas"], datos[s]["funding"]
        else:
            v = velas_4h(s, ini - MARGEN_VELAS * VELA_S, ahora_s)
            fnd = eventos_funding(s, ini - VELA_S)
        v = v[v[:, 0] + VELA_S <= ahora_s]
        idx = np.flatnonzero(v[:, 0] >= ini)
        i0 = int(idx[0]) if len(idx) else len(v)
        r = simular(v[:, 0], v[:, 1], v[:, 2], v[:, 3], v[:, 4], i0, fnd, s)
        nuevos = [x for x in r["trades"] if clave_trade(x) not in claves]
        prev_s = [x for x in previos if x["activo"] == s]
        if [clave_trade(x) for x in r["trades"][:len(prev_s)]] != [clave_trade(x) for x in prev_s]:
            estado["divergencias"].append(f"{s}: lo recalculado no coincide con lo ya registrado")
        elif nuevos:
            with open(log, "a", encoding="utf-8") as f:
                for x in nuevos:
                    f.write(json.dumps(x, ensure_ascii=False) + "\n")
        e = r["estado"]
        pos = e["pos"]
        estado["activos"][s] = {
            "ultima_vela": _iso(float(v[-1, 0])) if len(v) else None,
            "ultima_vela_t": float(v[-1, 0]) if len(v) else None,
            "velas_procesadas": max(0, len(v) - i0),
            "posicion": None if pos is None else {"lado": "LONG" if pos["lado"] == 1 else "SHORT", "entrada": pos["entrada"],
                                                   "stop": pos["stop"], "desde": _iso(pos["t_entrada"]),
                                                   "no_realizado_r": (pos["lado"] * (float(v[-1, 4]) - pos["entrada"]) / pos["entrada"]
                                                                      / (abs(pos["entrada"] - pos["stop"]) / pos["entrada"]))},
            "salida_pendiente": bool(e["pend_salida"]),
            "entrada_pendiente": None if e["pend_entrada"] is None else {"lado": "LONG" if e["pend_entrada"]["lado"] == 1 else "SHORT",
                                                                          "stop": e["pend_entrada"]["stop"]},
            "capital": e["capital"], "capital_x2": e["capital_x2"],
            "operaciones_cerradas": len(r["trades"]), "omitidas": len(r["omitidas"]),
        }
    tmp = dir_ / "turtle4h_estado.json.tmp"
    tmp.write_text(json.dumps(estado, indent=2, ensure_ascii=False))
    tmp.replace(dir_ / "turtle4h_estado.json")
    return estado


def resumen(dir_: Path = DIR, ahora_s: Optional[float] = None) -> str:
    ahora_s = ahora_s or time.time()
    fe = dir_ / "turtle4h_estado.json"
    if not fe.exists():
        return "turtle4h: todavía no corrió."
    est = json.loads(fe.read_text())
    trades = leer_trades(dir_ / "turtle4h_trades.jsonl")
    ini = float(json.loads((dir_ / "turtle4h_inicio.json").read_text())["inicio_t"])
    meses = (ahora_s - ini) / 86400 / 30.44
    out = [f"Turtle 4h (sombra, sin dinero) · inicio {est['inicio']} · actualizado {est['generado_at']} · {meses:.1f} meses"]
    for s, a in est["activos"].items():
        mis = [x for x in trades if x["activo"] == s]
        pos = a["posicion"]
        txt = "sin posición" if pos is None else f"{pos['lado']} desde {pos['desde']} entrada {pos['entrada']:.2f} stop {pos['stop']:.2f} ({pos['no_realizado_r']:+.2f} R abierto)"
        if a["salida_pendiente"]:
            txt += " · salida por señal en la próxima apertura"
        if a["entrada_pendiente"]:
            txt += f" · entrada {a['entrada_pendiente']['lado']} en la próxima apertura"
        out.append(f"  {s}: {txt} · última vela {a['ultima_vela']} · capital {a['capital']:.0f} (x2 {a['capital_x2']:.0f})")
        out.append(f"      cerradas {len(mis)}/30 · omitidas por gap {a['omitidas']}")
    out.append("  Veredicto: no antes de 30 operaciones cerradas POR ACTIVO y 6 meses (lo que ocurra último); este comando no lo da.")
    if est["divergencias"]:
        out.append("  ¡DIVERGENCIA!: " + "; ".join(est["divergencias"]))
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("correr", "estado"))
    a = ap.parse_args()
    if a.cmd == "estado":
        print(resumen())
        return 0
    import fcntl

    DIR.mkdir(parents=True, exist_ok=True)
    with open(DIR / ".lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("turtle4h: otra corrida en curso, salgo", file=sys.stderr)
            return 0
        est = correr()
    print(f"{est['generado_at']} turtle4h OK " + " ".join(f"{s}:{a['ultima_vela']}" for s, a in est["activos"].items()))
    return 1 if est["divergencias"] else 0


if __name__ == "__main__":
    sys.exit(main())
