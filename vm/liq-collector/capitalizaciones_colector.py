#!/usr/bin/env python3
"""
capitalizaciones_colector.py — capitalización de stablecoins, BTC y ETH, y la rotación entre ellas.

    python3 capitalizaciones_colector.py        un ciclo (cron cada 3 h); escribe capitalizaciones.json

QUÉ MIDE CADA COSA (la distinción importa)
------------------------------------------
  * STABLECOINS: cada unidad nueva se emite contra dólares que entraron y se destruye cuando alguien los retira. Su
    circulante SÍ mide dinero que entra o sale del mundo cripto. La emisión neta diaria es el cambio del circulante.
  * BTC y ETH: la oferta casi no se mueve (BTC creció 0,63% en un año mientras su precio cayó 31%). Su capitalización
    es, en la práctica, precio. Se muestra con el cambio descompuesto en precio y oferta para que no se lea como
    "entró dinero". El dinero que se mueve hacia/desde BTC y ETH se ve en los flujos (ETF, exchanges), no acá.
  * PARTICIPACIÓN: reparto del total ENTRE stablecoins + BTC + ETH (no es la dominancia global: ésa incluye el resto del
    mercado y sale aparte, de CoinGecko). Sirve para ver rotación: si baja BTC y sube stables, el dinero se refugia.
  * SSR (Stablecoin Supply Ratio): capitalización de BTC / circulante de stablecoins. Bajo = las stablecoins pesan mucho
    frente a BTC (mucho "poder de compra" potencial); alto = poco. Se muestra su percentil contra el último año.

Nada de esto está probado como predictor del precio: es contexto, y la página no lo pinta de alcista o bajista.

FUENTES (gratis, sin clave; verificadas desde la VM el 2026-11-15): DefiLlama stablecoins y CoinGecko. Si una falla se
conserva lo último que se tenía y se marca como desactualizado.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
SALIDA = DIR / "capitalizaciones.json"
LLAMA = "https://stablecoins.llama.fi"
CG = "https://api.coingecko.com/api/v3"
DIAS = 365
EMISORES_MAX = 10


# --- Red ----------------------------------------------------------------------

def _get(url: str, intentos: int = 3):
    ultimo = None
    for i in range(intentos):
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "liq-capitalizaciones/1.0"}), timeout=45)
            return json.loads(r.read())
        except urllib.error.HTTPError as e:
            ultimo = e
            if e.code == 429:
                time.sleep(25 * (i + 1))                 # CoinGecko limita: esperar y reintentar
                continue
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            ultimo = e
            time.sleep(3 * (i + 1))
    raise OSError(f"sin respuesta de {url.split('?')[0]}: {ultimo!r}"[:200])


def _dia(ts_s: float) -> str:
    return datetime.fromtimestamp(ts_s, timezone.utc).strftime("%Y-%m-%d")


# --- Series (puras) --------------------------------------------------------------

def serie_llama(filas: List[Dict]) -> Dict[str, float]:
    """Circulante total de stablecoins atadas al dólar, en USD, por día."""
    out: Dict[str, float] = {}
    for r in filas:
        v = (r.get("totalCirculatingUSD") or {}).get("peggedUSD")
        if v:
            out[_dia(int(r["date"]))] = float(v)
    return out


def serie_coingecko(puntos: List[List[float]]) -> Dict[str, float]:
    """[[ms, valor], ...] -> {día: valor}. Si hay dos puntos del mismo día (el de las 00:00 y el de ahora) gana el último."""
    out: Dict[str, float] = {}
    for ms, v in puntos:
        if v:
            out[_dia(ms / 1000)] = float(v)
    return out


def pct(nuevo: float, viejo: float) -> Optional[float]:
    return None if not viejo else round(100 * (nuevo / viejo - 1), 3)


def percentil(valor: float, serie: List[float]) -> float:
    """Qué fracción de la serie es menor o igual al valor (0-100)."""
    return round(100 * sum(1 for x in serie if x <= valor) / len(serie), 1) if serie else 0.0


def cambio_n(serie: List[float], n: int) -> Optional[float]:
    return pct(serie[-1], serie[-1 - n]) if len(serie) > n else None


def descomponer(cap: List[float], precio: List[float], n: int) -> Optional[Dict]:
    """Cambio de capitalización en n días = cambio de precio × cambio de oferta. Muestra cuánto es cada uno."""
    if len(cap) <= n or len(precio) <= n:
        return None
    c, p = cap[-1] / cap[-1 - n], precio[-1] / precio[-1 - n]
    return {"cap_pct": round(100 * (c - 1), 3), "precio_pct": round(100 * (p - 1), 3), "oferta_pct": round(100 * (c / p - 1), 3)}


def emisores(lista: List[Dict]) -> List[Dict]:
    """Los mayores emisores de stablecoins en dólares, con su cambio a 1, 7 y 30 días."""
    filas = []
    for a in lista:
        if a.get("pegType") != "peggedUSD":
            continue
        c = (a.get("circulating") or {}).get("peggedUSD") or 0
        if c <= 0:
            continue
        ant = lambda k: (a.get(k) or {}).get("peggedUSD") or 0
        filas.append({"symbol": a.get("symbol"), "nombre": a.get("name"), "circulante": round(c),
                      "d1_pct": pct(c, ant("circulatingPrevDay")), "d7_pct": pct(c, ant("circulatingPrevWeek")),
                      "d30_pct": pct(c, ant("circulatingPrevMonth")),
                      "d30_usd": round(c - ant("circulatingPrevMonth")) if ant("circulatingPrevMonth") else None,
                      "mecanismo": a.get("pegMechanism"), "cadenas": len(a.get("chains") or [])})
    return sorted(filas, key=lambda f: -f["circulante"])[:EMISORES_MAX]


def construir(stable: Dict[str, float], btc_cap: Dict[str, float], btc_px: Dict[str, float], eth_cap: Dict[str, float],
              eth_px: Dict[str, float], lista: List[Dict], glob: Dict, ahora: Optional[datetime] = None) -> Dict:
    ahora = ahora or datetime.now(timezone.utc)
    fechas = sorted(set(stable) & set(btc_cap) & set(btc_px) & set(eth_cap) & set(eth_px))[-DIAS:]
    s, bc, bp, ec, ep = ([d[f] for f in fechas] for d in (stable, btc_cap, btc_px, eth_cap, eth_px))
    total = [a + b + c for a, b, c in zip(s, bc, ec)]
    ssr = [b / a for a, b in zip(s, bc)]
    emision = [None] + [round(s[i] - s[i - 1]) for i in range(1, len(s))]

    dom = (glob or {}).get("market_cap_percentage") or {}
    cap_total = ((glob or {}).get("total_market_cap") or {}).get("usd")
    resumen = {
        "stable": {"circulante": round(s[-1]) if s else None, "d1_pct": cambio_n(s, 1), "d7_pct": cambio_n(s, 7),
                   "d30_pct": cambio_n(s, 30), "d365_pct": cambio_n(s, 364),
                   "d7_usd": round(s[-1] - s[-8]) if len(s) > 7 else None, "d30_usd": round(s[-1] - s[-31]) if len(s) > 30 else None,
                   "max_365": round(max(s)) if s else None, "desde_max_pct": pct(s[-1], max(s)) if s else None},
        "btc": {"cap": round(bc[-1]) if bc else None, "precio": round(bp[-1], 2) if bp else None,
                "d7": descomponer(bc, bp, 7), "d30": descomponer(bc, bp, 30), "d365": descomponer(bc, bp, len(bc) - 1)},
        "eth": {"cap": round(ec[-1]) if ec else None, "precio": round(ep[-1], 2) if ep else None,
                "d7": descomponer(ec, ep, 7), "d30": descomponer(ec, ep, 30), "d365": descomponer(ec, ep, len(ec) - 1)},
        "ssr": {"hoy": round(ssr[-1], 3) if ssr else None, "percentil": percentil(ssr[-1], ssr) if ssr else None,
                "min": round(min(ssr), 3) if ssr else None, "max": round(max(ssr), 3) if ssr else None,
                "mediana": round(sorted(ssr)[len(ssr) // 2], 3) if ssr else None},
        "participacion_hoy": ({"stable": round(100 * s[-1] / total[-1], 2), "btc": round(100 * bc[-1] / total[-1], 2),
                               "eth": round(100 * ec[-1] / total[-1], 2)} if total else None),
        "dominancia_global": {"btc": round(dom["btc"], 2) if dom.get("btc") is not None else None,
                              "eth": round(dom["eth"], 2) if dom.get("eth") is not None else None,
                              "stable": round(100 * s[-1] / cap_total, 2) if (cap_total and s) else None,
                              "cap_total": round(cap_total) if cap_total else None},
    }
    return {
        "generado": ahora.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "fechas": fechas, "stable": [round(x) for x in s], "btc_cap": [round(x) for x in bc], "eth_cap": [round(x) for x in ec],
        "btc_precio": [round(x, 2) for x in bp], "eth_precio": [round(x, 2) for x in ep],
        "emision_neta": emision, "ssr": [round(x, 3) for x in ssr],
        "participacion": {"stable": [round(100 * a / t, 2) for a, t in zip(s, total)],
                          "btc": [round(100 * a / t, 2) for a, t in zip(bc, total)],
                          "eth": [round(100 * a / t, 2) for a, t in zip(ec, total)]},
        "resumen": resumen, "emisores": emisores(lista),
    }


# --- Ciclo ---------------------------------------------------------------------------

def _leer_previo() -> Optional[Dict]:
    try:
        return json.loads(SALIDA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def recolectar() -> Dict:
    fallos: List[str] = []

    def probar(nombre, f):
        try:
            return f()
        except Exception as e:  # noqa: BLE001 — una fuente caída no tira las demás
            fallos.append(f"{nombre}: {type(e).__name__}")
            return None

    todas = probar("llama (historia)", lambda: _get(f"{LLAMA}/stablecoincharts/all"))
    lista = probar("llama (emisores)", lambda: (_get(f"{LLAMA}/stablecoins?includePrices=true") or {}).get("peggedAssets"))
    btc = probar("coingecko (BTC)", lambda: _get(f"{CG}/coins/bitcoin/market_chart?vs_currency=usd&days={DIAS}&interval=daily"))
    time.sleep(2)
    eth = probar("coingecko (ETH)", lambda: _get(f"{CG}/coins/ethereum/market_chart?vs_currency=usd&days={DIAS}&interval=daily"))
    time.sleep(2)
    glob = probar("coingecko (global)", lambda: (_get(f"{CG}/global") or {}).get("data"))

    previo = _leer_previo()
    if not (todas and btc and eth):
        # Sin lo esencial no se arma el documento: se conserva el anterior, marcado.
        if previo:
            previo["desactualizado"] = {"desde": previo.get("generado"), "fallos": fallos}
            return previo
        raise OSError("sin datos y sin documento previo: " + "; ".join(fallos))
    doc = construir(serie_llama(todas), serie_coingecko(btc["market_caps"]), serie_coingecko(btc["prices"]),
                    serie_coingecko(eth["market_caps"]), serie_coingecko(eth["prices"]),
                    lista or [], glob or {})
    if not lista and previo:
        doc["emisores"] = previo.get("emisores", [])
    if fallos:
        doc["avisos"] = fallos                       # lo esencial está; falta algo secundario (emisores o dominancia global)
    return doc


def main() -> int:
    DIR.mkdir(parents=True, exist_ok=True)
    try:
        doc = recolectar()
    except OSError as e:
        print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M}Z capitalizaciones: {e}")
        return 0
    tmp = SALIDA.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, SALIDA)
    os.chmod(SALIDA, 0o644)
    r = doc["resumen"]
    print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M}Z capitalizaciones: {len(doc['fechas'])} días; stables "
          f"{r['stable']['circulante'] / 1e9:.1f}B ({r['stable']['d30_pct']}% en 30 d); SSR {r['ssr']['hoy']}"
          + (" [desactualizado]" if doc.get("desactualizado") else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
