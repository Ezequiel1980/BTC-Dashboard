#!/usr/bin/env python3
"""
Cuántas señales de Setup B habría generado cada variante de filtro.

LA PREGUNTA
-----------
La lógica v2 agregó dos filtros que el código prometía y no aplicaba
—apalancamiento x25/x50/x100 y percentil 80 real— y en la foto de un momento
dio 0 candidatos en los 12 símbolos. La pregunta es si eso fue la foto o es
el estado permanente: un setup que no dispara nunca no se puede validar, por
más correcto que sea su filtro.

CÓMO SE MIDE
------------
Se recorren 28 días de velas de 15m de Binance y, para cada vela, se
pregunta si habría habido una señal B: un pool del percentil N que la mecha
tocó y la vela cerró de vuelta del lado original.

EL PERCENTIL SE CALCULA SOBRE 7 DÍAS, NO SOBRE 8 NIVELES
--------------------------------------------------------
La versión de v2 calcula el percentil sobre los pools del día —8 niveles por
símbolo— y con n=8 los percentiles sólo pueden valer 0, 12,5, 25... 87,5. Un
umbral de 80 sobre ocho valores significa "el más grande o el segundo", y
mover el umbral a 75 cambia la respuesta por completo. No es un percentil,
es un ranking de ocho.

Acá se usa la distribución de los pools de los últimos 7 días del símbolo,
que son miles: ahí el percentil 80 quiere decir lo que dice.

ESTO NO CAMBIA NADA EN EL BOT
-----------------------------
Es una medición. El bot sigue con lo que tiene hasta que se apruebe.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("medir-b")

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
BINANCE_REST = "https://fapi.binance.com"

NIVELES_B = ("x25", "x50", "x100")

# Las variantes que se comparan. La clave es el nombre y el valor es el
# umbral de percentil; `None` significa "sin filtro de percentil".
VARIANTES_PCT = {
    "sin_percentil": None,
    "p60": 60.0,
    "p70": 70.0,
    "p80": 80.0,
    "p90": 90.0,
}

# Proximidad para que un pool sea candidato, igual que en el motor.
DIST_CANDIDATO = 0.25

# Cuánto puede alejarse el precio del nivel y seguir siendo entrada válida.
MAX_DISTANCIA_REGRESO = 0.004


def klines(symbol: str, intervalo: str, desde: datetime) -> List[List]:
    out: List[List] = []
    cursor = int(desde.timestamp() * 1000)
    fin = int(datetime.now(timezone.utc).timestamp() * 1000)
    while cursor < fin:
        try:
            r = requests.get(f"{BINANCE_REST}/fapi/v1/klines", params={
                "symbol": symbol, "interval": intervalo,
                "startTime": cursor, "limit": 1500,
            }, timeout=30)
            r.raise_for_status()
            lote = r.json()
        except Exception as e:  # noqa: BLE001
            logger.warning(f"klines {symbol}: {e}")
            break
        if not lote:
            break
        out.extend(lote)
        ultimo = int(lote[-1][0])
        if ultimo <= cursor:
            break
        cursor = ultimo + 1
        if len(lote) < 1500:
            break
        time.sleep(0.2)
    return out


def pools_de_eventos(symbol: str) -> Optional[Dict]:
    """
    Los pools del modelo por eventos, que es el único que tiene el historial
    completo con el momento de nacimiento de cada uno.

    El modelo de cohortes publica una foto del presente: sirve para operar
    hoy, no para reconstruir qué pools existían hace tres semanas.
    """
    ruta = DATA_DIR / f"liq_pools_eventos_{symbol}.json"
    if not ruta.exists():
        return None
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"{ruta.name}: {e}")
        return None


def _percentiles(valores: List[float]) -> callable:
    """Devuelve una función que dice en qué percentil cae un valor."""
    orden = sorted(valores)
    n = len(orden)

    def pct(v: float) -> float:
        if not n:
            return 0.0
        # Búsqueda binaria: con miles de pools y miles de velas, el conteo
        # lineal de la versión de v2 sería O(n·m).
        lo, hi = 0, n
        while lo < hi:
            mid = (lo + hi) // 2
            if orden[mid] < v:
                lo = mid + 1
            else:
                hi = mid
        return 100.0 * lo / n

    return pct


def medir(symbol: str, dias: int = 28) -> Optional[Dict]:
    """
    Cuenta señales B por variante de filtro, sobre la ventana.

    Reconstruye el estado de pools en cada vela de 15m desde los eventos:
    un pool existe entre su nacimiento y su muerte.
    """
    ev = pools_de_eventos(symbol)
    if not ev:
        logger.warning(f"{symbol}: falta liq_pools_eventos_{symbol}.json")
        return None

    desde = datetime.now(timezone.utc) - timedelta(days=dias)
    velas = klines(symbol, "15m", desde)
    if len(velas) < 50:
        return None

    # Todos los pools con su ventana de vida. Los vivos no tienen muerte.
    def ts(s: str) -> int:
        return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")
                   .replace(tzinfo=timezone.utc).timestamp() * 1000)

    pools: List[Dict] = []
    for p in ev.get("barridos") or []:
        if p.get("nivel") not in NIVELES_B:
            continue
        pools.append({
            "precio": p["precio"], "lado": p["lado"], "nivel": p["nivel"],
            "notional": p["notional_usd"],
            # El barrido guarda la muerte; el nacimiento se deduce de las
            # velas que vivió.
            "muere": ts(p["t"]),
            "nace": ts(p["t"]) - (p.get("velas_vivo") or 0) * 300000,
        })
    for p in ev.get("pools") or []:
        if p.get("nivel") not in NIVELES_B:
            continue
        pools.append({
            "precio": p["precio"], "lado": p["lado"], "nivel": p["nivel"],
            "notional": p["notional_usd"],
            "muere": None,
            "nace": p.get("nacido_en") or 0,
        })

    if not pools:
        logger.warning(f"{symbol}: sin pools x25+ en el modelo de eventos")
        return None

    # La distribución de referencia: los pools de los últimos 7 días. Es la
    # que convierte el percentil en un percentil.
    corte_7d = int((datetime.now(timezone.utc) - timedelta(days=7))
                   .timestamp() * 1000)
    ref = [p["notional"] for p in pools if p["nace"] >= corte_7d]
    if len(ref) < 100:
        ref = [p["notional"] for p in pools]
    pct_de = _percentiles(ref)

    # Y la distribución del día, para reproducir lo que hace v2 hoy.
    conteos = {k: 0 for k in VARIANTES_PCT}
    conteos_dia8 = 0
    notional_min_por_variante: Dict[str, int] = {}

    # Umbrales de notional absoluto, como alternativa al percentil.
    topes_notional = sorted(ref)[-1] if ref else 0
    cortes_abs = {
        "abs_1pct_max": topes_notional * 0.01,
        "abs_5pct_max": topes_notional * 0.05,
        "abs_p70_7d": sorted(ref)[int(len(ref) * 0.70)] if ref else 0,
    }
    for k in cortes_abs:
        notional_min_por_variante[k] = 0

    for i in range(1, len(velas)):
        v = velas[i]
        try:
            t = int(v[0])
            alto, bajo, cierre = float(v[2]), float(v[3]), float(v[4])
        except (IndexError, TypeError, ValueError):
            continue

        precio_ref = float(velas[i - 1][4])

        for p in pools:
            # El pool tiene que estar vivo al principio de esta vela.
            if p["nace"] > t:
                continue
            if p["muere"] is not None and p["muere"] < t:
                continue

            nivel = p["precio"]
            dist = 100 * (nivel - precio_ref) / precio_ref
            if abs(dist) > DIST_CANDIDATO:
                continue

            # El gatillo: la mecha toca y la vela cierra del lado original.
            if p["lado"] == "long":
                if not (bajo <= nivel and cierre > nivel):
                    continue
            else:
                if not (alto >= nivel and cierre < nivel):
                    continue

            if abs(cierre - nivel) / nivel > MAX_DISTANCIA_REGRESO:
                continue

            pc = pct_de(p["notional"])
            for nombre, umbral in VARIANTES_PCT.items():
                if umbral is None or pc >= umbral:
                    conteos[nombre] += 1
            for nombre, minimo in cortes_abs.items():
                if p["notional"] >= minimo:
                    notional_min_por_variante[nombre] += 1

    semanas = dias / 7
    return {
        "symbol": symbol,
        "dias": dias,
        "velas_15m": len(velas),
        "pools_x25plus": len(pools),
        "ref_7d": len(ref),
        "por_semana": {
            k: round(v / semanas, 2) for k, v in
            {**conteos, **notional_min_por_variante}.items()
        },
        "totales": {**conteos, **notional_min_por_variante},
        "cortes_notional_usd": {k: round(v, 2) for k, v in cortes_abs.items()},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=None)
    ap.add_argument("--dias", type=int, default=28)
    args = ap.parse_args()

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    if args.symbols:
        simbolos = [s.strip().upper() for s in args.symbols.split(",")]
    else:
        from signals.universo import WHITELIST
        simbolos = list(WHITELIST)

    filas = [r for r in (medir(s, args.dias) for s in simbolos) if r]
    if not filas:
        print("sin datos")
        return 1

    variantes = list(filas[0]["totales"].keys())
    print()
    print(f"SEÑALES DE SETUP B EN {args.dias} DÍAS · total y por semana")
    print()
    cab = f"{'simbolo':<10}" + "".join(f"{v:>16}" for v in variantes)
    print(cab)
    for f in filas:
        linea = f"{f['symbol']:<10}"
        for v in variantes:
            linea += f"{f['totales'][v]:>8} {f['por_semana'][v]:>7.2f}"
        print(linea)

    print()
    print(f"{'TOTAL':<10}" + "".join(
        f"{sum(f['totales'][v] for f in filas):>8} "
        f"{sum(f['por_semana'][v] for f in filas):>7.2f}"
        for v in variantes))
    print()
    for f in filas[:3]:
        print(f"{f['symbol']}: {f['pools_x25plus']} pools x25+, "
              f"{f['ref_7d']} en la referencia de 7d · cortes "
              + ", ".join(f"{k}={v:,.0f}" for k, v in
                          f["cortes_notional_usd"].items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
