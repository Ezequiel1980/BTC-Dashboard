#!/usr/bin/env python3
"""
contexto_macro.py — series históricas de contexto macro para la pestaña "Macro y liquidez" de /contexto/.

Qué escribe (en LIQ_DATA_DIR, por defecto ~/liq-collector): macro_contexto.json, que nginx sirve como /api/macro-contexto.json.
  * liquidez_neta : liquidez neta de la Fed = WALCL − WTREGEN − RRPONTSYD, semanal (fechas de WALCL), desde 2021.
  * tasas         : SOFR, IORB, bono a 2 y a 10 años; spread SOFR−IORB (presión de efectivo) y curva 10−2, con serie diaria de 1 año.
  * cot           : posiciones de la CFTC (TFF, futuros CME de Bitcoin y Ether) por categoría, 5 años semanales, en contratos.
  * fondeo        : SOFR, BGCR y TGCR del NY Fed con sus percentiles 1/99 y volúmenes; fricción contra IORB (180 días diarios).
  * credito       : spreads High Yield/IG, índice MOVE, VIX, condiciones financieras (NFCI, St. Louis), dólar amplio y líneas swap de la Fed (5 años semanales).
  * fondos_monetarios : fondos del mercado monetario (OFR, mensual): total, en Tesoros y en repos.
  * cot_ust       : posiciones de la CFTC en futuros de bonos del Tesoro de 2, 5 y 10 años (fondos apalancados: base trade).

ES CONTEXTO, NO UNA SEÑAL. Nada de esto se validó contra el retorno de BTC y no entra al régimen del informe (`classify_regime` no se toca):
el JSON lleva ese aviso y la pantalla lo repite. Es la versión con historia de lo que `informe/collector.py` calcula sólo para el último día.

Reglas:
  * UNIDADES verificadas contra FRED (21/11/2026), no asumidas: WALCL y WTREGEN en MILLONES de USD, RRPONTSYD en MILES DE MILLONES.
  * IORB publica fechas FUTURAS programadas: se descarta todo lo posterior a hoy.
  * Si una fuente falla se CONSERVA la sección anterior y se marca `desactualizado`; nunca se escribe una sección vacía encima de una buena.
  * Escritura atómica. Sólo lectura de APIs públicas; la clave de FRED sale del entorno o del .env del ciclo y no se imprime.

    python contexto_macro.py
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
ENV_FILE = Path(os.path.expanduser(os.environ.get("MACRO_ENV_FILE", "~/btc-cycle-collector/.env")))
SALIDA = "macro_contexto.json"

FRED_URL = "https://api.stlouisfed.org/fred/series/observations"
CFTC_URL = "https://publicreporting.cftc.gov/resource/gpe5-46if.json"     # TFF, futuros solos (el legacy NO trae "leveraged funds")
MERCADOS_COT = {"BTC": "BITCOIN - CHICAGO MERCANTILE EXCHANGE", "ETH": "ETHER CASH SETTLED - CHICAGO MERCANTILE EXCHANGE"}
DESDE_LIQUIDEZ = "2021-01-01"
SEMANAS_COT = 260
DIAS_TASAS = 365
SECCIONES = ("liquidez_neta", "tasas", "cot", "fondeo", "credito", "fondos_monetarios", "cot_ust")
RANGO_SANO_T = (3.0, 9.0)                       # billones de USD: fuera de acá algo cambió de unidades

NYFED_URL = "https://markets.newyorkfed.org/api/rates/secured/{tipo}/search.json"
OFR_URL = "https://data.financialresearch.gov/v1/series/timeseries"
YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/%5EMOVE"      # no oficial: el MOVE es de ICE/BofA y no está en FRED
DIAS_FONDEO = 180
ANIOS_CREDITO = 5
MESES_OFR = 60
FRED_CREDITO = [   # (id, serie FRED, nombre, unidad)
    ("hy", "BAMLH0A0HYM2", "Spread de crédito High Yield", "%"),
    ("ig", "BAMLC0A0CM", "Spread de crédito Investment Grade", "%"),
    ("vix", "VIXCLS", "VIX (volatilidad de acciones)", "pts"),
    ("nfci", "NFCI", "Condiciones financieras (Chicago Fed, NFCI)", "índice"),
    ("stlfsi", "STLFSI4", "Estrés financiero (St. Louis Fed)", "índice"),
    ("dolar", "DTWEXBGS", "Dólar amplio (ponderado por comercio)", "índice"),
    ("swaps", "SWPT", "Líneas swap de la Fed con otros bancos centrales", "millones USD"),
]
OFR_MMF = [("total", "MMF-MMF_TOT-M", "Fondos monetarios: activos totales"),
           ("tesoros", "MMF-MMF_T_TOT-M", "En letras y bonos del Tesoro"),
           ("repos", "MMF-MMF_RP_TOT-M", "En repos (prestan efectivo contra colateral)")]
COT_UST = {"2Y": "UST 2Y NOTE - CHICAGO BOARD OF TRADE", "5Y": "UST 5Y NOTE - CHICAGO BOARD OF TRADE", "10Y": "UST 10Y NOTE - CHICAGO BOARD OF TRADE"}

AVISO = ("Contexto, no señal: estas series no se validaron contra el retorno de BTC ni alimentan el régimen del informe. "
         "Sirven para ubicarse, no para operar.")


# ───────────────────────────── puros (con tests) ─────────────────────────────

def liquidez_neta(walcl: List[Tuple[str, float]], tga: List[Tuple[str, float]], rrp: List[Tuple[str, float]]) -> List[dict]:
    """
    Liquidez neta semanal, en billones de USD. Una fila por fecha de WALCL que también tenga WTREGEN (mismo miércoles) y algún RRP
    en esa fecha o antes (RRP es DIARIO: se usa el vigente, no el de hoy contra el WALCL de otra semana). Todas las listas, de más vieja a más nueva.
    """
    tga_por_fecha = dict(tga)
    rrp_ord = sorted(rrp)
    filas, j, rrp_vig = [], 0, None
    for fecha, w in sorted(walcl):
        while j < len(rrp_ord) and rrp_ord[j][0] <= fecha:
            rrp_vig = rrp_ord[j]
            j += 1
        if fecha not in tga_por_fecha or rrp_vig is None:
            continue
        walcl_t, tga_t, rrp_t = w / 1_000_000, tga_por_fecha[fecha] / 1_000_000, rrp_vig[1] / 1_000
        filas.append({"fecha": fecha, "neta_t": round(walcl_t - tga_t - rrp_t, 4), "walcl_t": round(walcl_t, 4),
                      "tga_t": round(tga_t, 4), "rrp_t": round(rrp_t, 4), "rrp_fecha": rrp_vig[0]})
    return filas


def resumen_liquidez(filas: List[dict]) -> Optional[dict]:
    if not filas:
        return None
    u = filas[-1]

    def cambio(n: int) -> Optional[float]:
        return round(u["neta_t"] - filas[-1 - n]["neta_t"], 4) if len(filas) > n else None

    c4 = cambio(4)
    return {
        "fecha": u["fecha"], "neta_t": u["neta_t"], "cambio_4s_t": c4, "cambio_13s_t": cambio(13),
        "direccion_4s": None if c4 is None else ("expandiendo" if c4 > 0 else "contrayendo" if c4 < 0 else "estable"),
        "as_of": min(u["fecha"], u["rrp_fecha"]),
        "en_rango_sano": RANGO_SANO_T[0] <= u["neta_t"] <= RANGO_SANO_T[1],
        "componentes": {k: u[k] for k in ("walcl_t", "tga_t", "rrp_t")},
    }


def _vigente(serie: List[Tuple[str, float]], fecha: str) -> Optional[float]:
    """Último valor con fecha <= `fecha` (serie ascendente)."""
    out = None
    for f, v in serie:
        if f > fecha:
            break
        out = v
    return out


def tasas(sofr, iorb, us2y, us10y, hoy: str) -> Optional[dict]:
    """Presión de efectivo (SOFR − IORB, en puntos básicos) y curva 10−2. Se descarta toda fecha posterior a `hoy` (IORB publica a futuro)."""
    sofr, iorb, us2y, us10y = ([(f, v) for f, v in s if f <= hoy] for s in (sofr, iorb, us2y, us10y))
    if not sofr or not iorb:
        return None
    serie = []
    for f, v in sofr[-DIAS_TASAS:]:
        i = _vigente(iorb, f)
        if i is not None:
            serie.append([f, round((v - i) * 100, 1)])
    f_u = sofr[-1][0]
    i_u = _vigente(iorb, f_u)
    d2, d10 = (_vigente(us2y, f_u), _vigente(us10y, f_u)) if us2y and us10y else (None, None)
    return {
        "fecha": f_u, "sofr": sofr[-1][1], "iorb": i_u,
        "spread_sofr_iorb_pb": round((sofr[-1][1] - i_u) * 100, 1) if i_u is not None else None,
        "us2y": d2, "us10y": d10, "curva_10_2_pb": round((d10 - d2) * 100, 1) if d2 is not None and d10 is not None else None,
        "serie_spread_pb": serie,
    }


def fila_cot(r: dict) -> dict:
    """Una fila cruda de la CFTC a [largos, cortos] por categoría."""
    n = lambda k: int(float(r[k]))              # noqa: E731
    return {
        "fecha": str(r["report_date_as_yyyy_mm_dd"])[:10], "oi": n("open_interest_all"),
        "dealer": [n("dealer_positions_long_all"), n("dealer_positions_short_all")],
        "asset": [n("asset_mgr_positions_long"), n("asset_mgr_positions_short")],
        "lev": [n("lev_money_positions_long"), n("lev_money_positions_short")],
        "other": [n("other_rept_positions_long"), n("other_rept_positions_short")],
        "nonrept": [n("nonrept_positions_long_all"), n("nonrept_positions_short_all")],
    }


def armar_cot(rows: List[dict]) -> Optional[dict]:
    if not rows:
        return None
    serie = sorted((fila_cot(r) for r in rows), key=lambda x: x["fecha"])
    return {"contrato": rows[0].get("contract_units"), "ultima_fecha": serie[-1]["fecha"], "serie": serie}


def muestreo_semanal(serie: List[Tuple[str, float]], maximo: int) -> List[List]:
    """Una observación por semana ISO (la última de cada una) y sólo las últimas `maximo`: series diarias de 5 años pesan demasiado para el navegador."""
    por_semana: Dict[Tuple[int, int], Tuple[str, float]] = {}
    for f, v in sorted(serie):
        y, w, _ = date.fromisoformat(f).isocalendar()
        por_semana[(y, w)] = (f, v)
    return [[f, v] for f, v in sorted(por_semana.values())][-maximo:]


def item_serie(id_: str, nombre: str, unidad: str, semanal: List[List], nota: Optional[str] = None) -> Optional[dict]:
    """Último valor, cambio contra 4 observaciones atrás y la serie. None si no hay datos."""
    if not semanal:
        return None
    u = semanal[-1]
    c4 = round(u[1] - semanal[-5][1], 4) if len(semanal) >= 5 else None
    out = {"id": id_, "nombre": nombre, "unidad": unidad, "fecha": u[0], "ultimo": round(u[1], 4), "cambio_4": c4,
           "serie": [[f, round(v, 4)] for f, v in semanal]}
    if nota:
        out["nota"] = nota
    return out


def armar_fondeo(sofr: List[dict], bgcr: List[dict], tgcr: List[dict], iorb: List[Tuple[str, float]], hoy: str) -> Optional[dict]:
    """
    Filas crudas del NY Fed (SOFR, BGCR, TGCR) a fricción de fondeo. Todo en puntos básicos salvo tasas (%) y volúmenes (miles de millones de USD).
      sofr_iorb_pb   : SOFR - IORB (ya estaba en `tasas`; acá va junto al resto).
      p99_iorb_pb    : percentil 99 de las operaciones de SOFR - IORB: la "cola" de quienes pagan más; es lo primero que se mueve en una escasez.
      sofr_tgcr_pb   : SOFR - TGCR: cuánto más caro es el repo general frente al repo sólo contra Tesoros (fricción de colateral).
      dispersion_pb  : p99 - p1 de SOFR: ancho del abanico de tasas del día.
    """
    def por_fecha(rows):
        d = {}
        for r in rows:
            if str(r.get("effectiveDate", "")) <= hoy and r.get("percentRate") is not None:
                d[r["effectiveDate"]] = r                     # si hay revisiones queda la última
        return d

    S, B, T = por_fecha(sofr), por_fecha(bgcr), por_fecha(tgcr)
    iorb = [(f, v) for f, v in iorb if f <= hoy]
    fechas = sorted(f for f in S if f in T)
    if not fechas or not iorb:
        return None
    serie = []
    for f in fechas[-DIAS_FONDEO:]:
        i = _vigente(iorb, f)
        if i is None:
            continue
        s_, t_ = S[f], T[f]
        serie.append([f, round((s_["percentRate"] - i) * 100, 1), round((s_["percentPercentile99"] - i) * 100, 1),
                      round((s_["percentRate"] - t_["percentRate"]) * 100, 1),
                      round((s_["percentPercentile99"] - s_["percentPercentile1"]) * 100, 1), s_.get("volumeInBillions")])
    if not serie:
        return None
    f = serie[-1][0]
    vols = [x[5] for x in serie[-61:-1] if x[5]]
    vol_hoy = serie[-1][5]
    return {
        "fecha": f, "iorb": _vigente(iorb, f), "sofr": S[f]["percentRate"], "tgcr": T[f]["percentRate"],
        "bgcr": B[f]["percentRate"] if f in B else None,
        "sofr_iorb_pb": serie[-1][1], "p99_iorb_pb": serie[-1][2], "sofr_tgcr_pb": serie[-1][3], "dispersion_pb": serie[-1][4],
        "volumen_sofr_mm": vol_hoy, "volumen_bgcr_mm": B[f].get("volumeInBillions") if f in B else None,
        "volumen_tgcr_mm": T[f].get("volumeInBillions"),
        "volumen_vs_media60": round(vol_hoy / (sum(vols) / len(vols)), 3) if vol_hoy and vols else None,
        "columnas": ["fecha", "sofr_iorb_pb", "p99_iorb_pb", "sofr_tgcr_pb", "dispersion_pb", "volumen_sofr_mm"],
        "serie": serie,
    }


def armar_ofr(series: Dict[str, List[List]]) -> Optional[dict]:
    """Series mensuales de OFR (en USD) a billones de USD con cambio a 3 meses. Se ignoran las vacías."""
    out = {}
    for id_, _mnem, nombre in OFR_MMF:
        filas = [[f, v / 1e12] for f, v in (series.get(id_) or []) if v is not None][-MESES_OFR:]
        if not filas:
            continue
        c3 = round(filas[-1][1] - filas[-4][1], 4) if len(filas) >= 4 else None
        out[id_] = {"nombre": nombre, "fecha": filas[-1][0], "ultimo_t": round(filas[-1][1], 4), "cambio_3m_t": c3,
                    "serie": [[f, round(v, 4)] for f, v in filas]}
    return {"series": out} if out else None


# ───────────────────────────── red ─────────────────────────────

def cargar_clave() -> Optional[str]:
    k = os.environ.get("FRED_API_KEY")
    if k:
        return k
    try:
        for linea in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if linea.startswith("FRED_API_KEY="):
                return linea.split("=", 1)[1].strip().strip('"').strip("'") or None
    except OSError:
        pass
    return None


def fred_obs(serie: str, clave: str, desde: str) -> List[Tuple[str, float]]:
    r = requests.get(FRED_URL, params={"series_id": serie, "api_key": clave, "file_type": "json",
                                       "observation_start": desde, "sort_order": "asc"}, timeout=30)
    r.raise_for_status()
    return [(o["date"], float(o["value"])) for o in r.json()["observations"] if o["value"] != "."]


def cftc_filas(mercado: str, semanas: int) -> List[dict]:
    r = requests.get(CFTC_URL, params={"market_and_exchange_names": mercado, "$order": "report_date_as_yyyy_mm_dd DESC",
                                       "$limit": semanas}, timeout=40)
    r.raise_for_status()
    return r.json()


def nyfed_filas(tipo: str, dias: int) -> List[dict]:
    desde = (date.today() - timedelta(days=dias)).isoformat()
    r = requests.get(NYFED_URL.format(tipo=tipo), params={"startDate": desde, "endDate": date.today().isoformat()}, timeout=40)
    r.raise_for_status()
    return r.json().get("refRates", [])


def ofr_serie(mnemonico: str) -> List[List]:
    r = requests.get(OFR_URL, params={"mnemonic": mnemonico}, timeout=40, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    return r.json()


def move_semanal(anios: int) -> List[Tuple[str, float]]:
    r = requests.get(YAHOO_URL, params={"range": f"{anios}y", "interval": "1wk"}, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    cierres = res["indicators"]["quote"][0]["close"]
    return [(datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d"), c) for t, c in zip(res["timestamp"], cierres) if c is not None]


def _previo(ruta: Path) -> dict:
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except Exception:                           # noqa: BLE001
        return {}


def main() -> int:
    ruta = DATA_DIR / SALIDA
    previo = _previo(ruta)
    hoy = date.today().isoformat()
    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    errores: Dict[str, str] = {}
    out: dict = {"generado_at": ahora, "aviso": AVISO, "unidades": {"liquidez": "billones de USD", "cot": "contratos"}}

    def seccion(nombre: str, fn) -> None:
        try:
            val = fn()
            if not val:
                raise RuntimeError("sin datos")
            out[nombre] = val
        except Exception as e:                  # noqa: BLE001
            errores[nombre] = f"{type(e).__name__}: {str(e)[:120]}".replace(os.environ.get("FRED_API_KEY", "\0"), "***")
            if previo.get(nombre):
                out[nombre] = dict(previo[nombre], desactualizado=True)

    clave = cargar_clave()

    def _liq():
        if not clave:
            raise RuntimeError("falta FRED_API_KEY")
        filas = liquidez_neta(fred_obs("WALCL", clave, DESDE_LIQUIDEZ), fred_obs("WTREGEN", clave, DESDE_LIQUIDEZ),
                              fred_obs("RRPONTSYD", clave, DESDE_LIQUIDEZ))
        return {"resumen": resumen_liquidez(filas), "serie": filas}

    def _tasas():
        if not clave:
            raise RuntimeError("falta FRED_API_KEY")
        desde = (date.today() - timedelta(days=DIAS_TASAS + 30)).isoformat()
        return tasas(*(fred_obs(s, clave, desde) for s in ("SOFR", "IORB", "DGS2", "DGS10")), hoy=hoy)

    def _cot():
        mercados = {}
        for sim, nombre in MERCADOS_COT.items():
            m = armar_cot(cftc_filas(nombre, SEMANAS_COT))
            if m:
                mercados[sim] = m
        return {"mercados": mercados} if mercados else None

    def _fondeo():
        if not clave:
            raise RuntimeError("falta FRED_API_KEY")
        desde = (date.today() - timedelta(days=DIAS_FONDEO + 30)).isoformat()
        return armar_fondeo(nyfed_filas("sofr", DIAS_FONDEO + 30), nyfed_filas("bgcr", DIAS_FONDEO + 30), nyfed_filas("tgcr", DIAS_FONDEO + 30),
                            fred_obs("IORB", clave, desde), hoy)

    def _credito():
        if not clave:
            raise RuntimeError("falta FRED_API_KEY")
        desde = (date.today() - timedelta(days=365 * ANIOS_CREDITO + 14)).isoformat()
        items, fallas = [], {}
        for id_, serie_fred, nombre, unidad in FRED_CREDITO:
            try:
                it = item_serie(id_, nombre, unidad, muestreo_semanal(fred_obs(serie_fred, clave, desde), 52 * ANIOS_CREDITO))
                if it:
                    items.append(it)
            except Exception as e:                      # noqa: BLE001
                fallas[id_] = type(e).__name__
        try:
            it = item_serie("move", "MOVE (volatilidad de bonos del Tesoro)", "pts", muestreo_semanal(move_semanal(ANIOS_CREDITO), 52 * ANIOS_CREDITO),
                            nota="Fuente no oficial (Yahoo Finance): el MOVE es de ICE/BofA y no está en FRED.")
            if it:
                items.append(it)
        except Exception as e:                          # noqa: BLE001
            fallas["move"] = type(e).__name__
        return {"items": items, "fallas": fallas} if items else None

    def _ofr():
        series = {}
        for id_, mnem, _n in OFR_MMF:
            try:
                series[id_] = ofr_serie(mnem)
            except Exception:                           # noqa: BLE001
                pass
        return armar_ofr(series)

    def _cot_ust():
        mercados = {}
        for tenor, nombre in COT_UST.items():
            m = armar_cot(cftc_filas(nombre, SEMANAS_COT))
            if m:
                mercados[tenor] = m
        return {"mercados": mercados} if mercados else None

    seccion("liquidez_neta", _liq)
    seccion("tasas", _tasas)
    seccion("cot", _cot)
    seccion("fondeo", _fondeo)
    seccion("credito", _credito)
    seccion("fondos_monetarios", _ofr)
    seccion("cot_ust", _cot_ust)
    if errores:
        out["errores"] = errores
        for k in errores:
            print(f"{ahora} contexto_macro: {k}: {errores[k]}", flush=True)
    if not any(k in out for k in SECCIONES):
        return 1                                # nada que escribir: se deja el archivo anterior
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, ruta)
    print(f"{ahora} contexto_macro: ok ({', '.join(k for k in SECCIONES if k in out)})"
          f"{' · con errores' if errores else ''}", flush=True)
    return 0 if not errores else 2


if __name__ == "__main__":
    sys.exit(main())
