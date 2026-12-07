#!/usr/bin/env python3
"""
treasury_drain.py — emisión neta diaria del Tesoro de EE.UU. (bonos y letras) para la tarjeta "Drenaje del Tesoro" de /contexto/#macro.

Escribe en LIQ_DATA_DIR (por defecto ~/liq-collector) treasury_drain.json, que nginx sirve como /api/treasury-drain.json.

Cómo se calcula (todo en MILES DE MILLONES de USD):
  * Fuente: FiscalData, Daily Treasury Statement, public_debt_transactions (Issues / Redemptions por tipo de título; viene en MILLONES).
  * Emisión neta del día = Issues − Redemptions. Positiva = el Tesoro absorbe efectivo del sistema (drena liquidez hacia la TGA);
    negativa = devuelve efectivo. "Bonos" = Notes + Bonds (con vencimiento de años); "Letras" = Bills.
  * "Letras pagadas con RRP": cuando el RRP de la Fed BAJA y el Tesoro emite letras netas, los fondos monetarios pagan con efectivo que ya estaba
    fuera de las reservas, así que esa parte NO mueve la liquidez. Estimación: min(emisión neta de letras > 0, caída diaria del RRP). Es una
    aproximación por día (el RRP no etiqueta qué compró cada fondo); la pantalla la rotula "estimado".
  * Comparación: BTC, S&P 500, Nasdaq, petróleo WTI (FRED, sin clave por el CSV público) y oro (futuro GC=F, Yahoo; no oficial). Se rebasan a 100 en la pantalla.

ES CONTEXTO, NO UNA SEÑAL: no se validó contra el retorno de BTC. Sin proyecciones (no hay calendario de subastas confiable en la API).
Si una fuente falla se conserva la sección anterior marcada `desactualizado`; escritura atómica.

    python treasury_drain.py
"""
from __future__ import annotations

import csv
import io
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Tuple

import requests

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
SALIDA = "treasury_drain.json"
DTS_URL = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/public_debt_transactions"
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"
YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sim}"
ANIOS = 8
COMPARA_FRED = {"btc": "CBBTCUSD", "sp500": "SP500", "nasdaq": "NASDAQCOM", "petroleo": "DCOILWTICO"}
AVISO = ("Contexto, no señal: es aritmética de emisiones y no se validó contra el retorno de BTC. "
         "Las letras pagadas con RRP son una estimación diaria.")


# ───────────────────────────── puros (con tests) ─────────────────────────────

def netos_por_dia(filas: List[dict]) -> Dict[str, Dict[str, float]]:
    """filas de DTS (montos en millones, como texto) -> {fecha: {'bonos': mm, 'letras': mm}} en miles de millones, Issues − Redemptions."""
    out: Dict[str, Dict[str, float]] = {}
    for f in filas:
        tipo = f.get("security_type")
        clave = "letras" if tipo == "Bills" else "bonos" if tipo in ("Notes", "Bonds") else None
        if clave is None:
            continue
        try:
            monto = float(f["transaction_today_amt"]) / 1000.0
        except (KeyError, TypeError, ValueError):
            continue
        signo = 1.0 if f.get("transaction_type") == "Issues" else -1.0 if f.get("transaction_type") == "Redemptions" else 0.0
        d = out.setdefault(f["record_date"], {"bonos": 0.0, "letras": 0.0})
        d[clave] += signo * monto
    return out


def letras_con_rrp(letras_netas: Dict[str, float], rrp: List[Tuple[str, float]]) -> Dict[str, float]:
    """Parte de la emisión neta de letras (>0) cubierta por la caída del RRP respecto de la observación anterior. RRP en miles de millones."""
    rrp_ord = sorted(rrp)
    caida: Dict[str, float] = {}
    for (f0, v0), (f1, v1) in zip(rrp_ord, rrp_ord[1:]):
        caida[f1] = max(0.0, v0 - v1)
    return {f: round(min(max(v, 0.0), caida.get(f, 0.0)), 3) for f, v in letras_netas.items() if v > 0 and caida.get(f, 0.0) > 0}


def armar_dias(netos: Dict[str, Dict[str, float]], rrp: List[Tuple[str, float]]) -> List[list]:
    """[[fecha, bonos_neto, letras_neto, letras_con_rrp], ...] ordenado; miles de millones, 2 decimales."""
    con_rrp = letras_con_rrp({f: d["letras"] for f, d in netos.items()}, rrp)
    return [[f, round(d["bonos"], 2) + 0.0, round(d["letras"], 2) + 0.0, round(con_rrp.get(f, 0.0), 2) + 0.0] for f, d in sorted(netos.items())]


# ───────────────────────────── red ─────────────────────────────

def dts_filas(desde: str) -> List[dict]:
    filas, pagina = [], 1
    while True:
        r = requests.get(DTS_URL, params={
            "fields": "record_date,transaction_type,security_type,transaction_today_amt",
            "filter": f"record_date:gte:{desde},security_type:in:(Bills,Notes,Bonds)",
            "page[size]": 10000, "page[number]": pagina, "sort": "record_date"}, timeout=60)
        r.raise_for_status()
        j = r.json()
        filas += j["data"]
        if pagina >= int(j["meta"].get("total-pages", 1)):
            return filas
        pagina += 1


def fred_csv(serie: str, desde: str) -> List[Tuple[str, float]]:
    r = requests.get(FRED_CSV, params={"id": serie, "cosd": desde}, timeout=40)
    r.raise_for_status()
    out = []
    for fila in csv.reader(io.StringIO(r.text)):
        if len(fila) == 2 and fila[0][:2] == "20":
            try:
                out.append((fila[0], float(fila[1])))
            except ValueError:
                pass                              # "." = sin dato ese día
    return out


def yahoo_diario(sim: str, desde: str) -> List[Tuple[str, float]]:
    r = requests.get(YAHOO_URL.format(sim=sim), params={"range": "10y", "interval": "1d"}, headers={"User-Agent": "Mozilla/5.0"}, timeout=40)
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    cierres = res["indicators"]["quote"][0]["close"]
    out = []
    for t, c in zip(res["timestamp"], cierres):
        if c is not None:
            f = datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")
            if f >= desde:
                out.append((f, round(float(c), 2)))
    return out


def _previo() -> dict:
    try:
        return json.loads((DATA_DIR / SALIDA).read_text(encoding="utf-8"))
    except Exception:                               # noqa: BLE001
        return {}


def main() -> int:
    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    desde = (date.today() - timedelta(days=365 * ANIOS + 10)).isoformat()
    previo, errores = _previo(), {}
    out: dict = {"generado_at": ahora, "aviso": AVISO, "unidades": {"flujos": "miles de millones de USD", "comparacion": "nivel de cada activo"}}

    try:
        rrp = fred_csv("RRPONTSYD", desde)
        dias = armar_dias(netos_por_dia(dts_filas(desde)), rrp)
        if len(dias) < 500:
            raise RuntimeError(f"sólo {len(dias)} días")
        out["dias"] = dias
    except Exception as e:                          # noqa: BLE001
        errores["dias"] = f"{type(e).__name__}: {str(e)[:120]}"
        if previo.get("dias"):
            out["dias"], out["desactualizado"] = previo["dias"], True

    comp: dict = {}
    fuentes = {k: (lambda s=s: fred_csv(s, desde)) for k, s in COMPARA_FRED.items()}
    fuentes["oro"] = lambda: yahoo_diario("GC%3DF", desde)
    for k, fn in fuentes.items():
        try:
            serie = fn()
            if len(serie) < 200:
                raise RuntimeError(f"sólo {len(serie)} puntos")
            comp[k] = serie
        except Exception as e:                      # noqa: BLE001
            errores[k] = f"{type(e).__name__}: {str(e)[:120]}"
            if previo.get("comparacion", {}).get(k):
                comp[k] = previo["comparacion"][k]
    out["comparacion"] = comp
    if errores:
        out["errores"] = errores
        for k, v in errores.items():
            print(f"{ahora} treasury_drain: {k}: {v}", flush=True)
    if "dias" not in out:
        return 1
    ruta = DATA_DIR / SALIDA
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, ruta)
    print(f"{ahora} treasury_drain: ok ({len(out['dias'])} días, {len(comp)} comparaciones){' · con errores' if errores else ''}", flush=True)
    return 0 if not errores else 2


if __name__ == "__main__":
    sys.exit(main())
