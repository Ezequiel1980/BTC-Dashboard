#!/usr/bin/env python3
"""
rescates_colector.py — rescates (redeems) y emisiones de stablecoins, con HISTORIAL de años.

    python3 rescates_colector.py        un ciclo: completa lo que falte desde la última corrida y publica rescates.json
                                        (la primera vez baja la historia entera, unos minutos; después es incremental)

QUÉ SE MIDE (y qué no)
----------------------
  USDC · Ethereum   rescates = quemas hechas por las direcciones de Circle (ver CIRCLE). En USDC sólo un minter autorizado
                    puede quemar; antes de 2023 TODAS las quemas eran de Circle, así que son rescates. Desde 2023 aparecen
                    otros quemadores (los puentes CCTP, p. ej. 0xc4922d…): NO se cuentan, porque quemar para pasar USDC a
                    otra cadena no es sacar dólares del sistema. Es sólo Ethereum: USDC vive en más de 160 cadenas.
  USDT · Ethereum   eventos Issue / Redeem del contrato. Son operaciones de la TESORERÍA de Tether (lotes de miles de
  USDT · TRON       millones), no rescates de clientes uno por uno: unas decenas por año.
  BTC               cierre diario (Binance), para mirar el precio al lado.

FUENTES (gratis, sin clave): el nodo público de Tenderly (acepta consultas históricas con rangos de 1 M de bloques; verificado
2026-11-15), TronGrid y Binance. La historia de la cadena no cambia: se baja una vez y se guarda; si una fuente falla, se
reintenta en el próximo ciclo desde donde quedó.

FECHAS: los rescates de USDC (decenas de miles de eventos) se fechan interpolando entre bloques de referencia cada 10.000
bloques (error de minutos, sin consecuencia al agrupar por día). Los eventos de USDT (pocos) llevan su hora exacta.
"""

from __future__ import annotations

import bisect
import json
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
ESTADO = DIR / "rescates_estado.json"
SALIDA = DIR / "rescates.json"

RPC_HISTORICO = os.environ.get("RESCATES_RPC", "https://gateway.tenderly.co/public/mainnet")
TRONGRID = "https://api.trongrid.io"
USDC = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
USDT = "0xdAC17F958D2ee523a2206206994597C13D831ec7"
USDT_TRON = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
ISSUE = "0xcb8241adb0c3fdb35b70c24ce35c5eb0c17af7431c99f827d44a445ca624176a"      # validados por sus datos (2026-11-15)
REDEEM = "0x702d5967f45f6513a38ffc42d6ba9bf230bd40e8f53b16363c7eb4fd2deb9a44"
CIRCLE = ("0xe7ab0dd2a069fa115c0d7878af6fd95ba0f9100a",     # 2019 – ~abr/2021
          "0x55fe002aeff02f77364de339a1292923a15844b8",     # desde ~may/2021
          "0x5b6122c109b78c6755486966148c1d70a50a47d7")     # la anterior de Circle, casi inactiva
CERO = "0x" + "0" * 64

BLOQUE_INICIO_USDC = 6_000_000                  # el contrato nace hacia el bloque 6,08 M (sep/2018)
BLOQUE_INICIO_USDT = 4_634_748                  # USDT en Ethereum (2017)
CHUNK_USDC = 500_000
CHUNK_USDT = 4_000_000
PASO_ANCLAS = 10_000
MARGEN_REORG = 64
PRIMER_DIA = date(2018, 9, 1)


class ErrorFuente(Exception):
    pass


# --- Red ----------------------------------------------------------------------

def _post(url: str, cuerpo, intentos: int = 4):
    ultimo = None
    for i in range(intentos):
        try:
            req = urllib.request.Request(url, data=json.dumps(cuerpo).encode(),
                                         headers={"Content-Type": "application/json", "User-Agent": "liq-rescates/1.0"})
            return json.load(urllib.request.urlopen(req, timeout=60))
        except urllib.error.HTTPError as e:
            ultimo = e
            if e.code in (429, 503, 502):
                time.sleep(8 * (i + 1))
                continue
            raise ErrorFuente(f"HTTP {e.code} en {url.split('/')[2]}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            ultimo = e
            time.sleep(3 * (i + 1))
    raise ErrorFuente(f"sin respuesta de {url.split('/')[2]}: {ultimo!r}"[:200])


def _get(url: str, intentos: int = 4):
    ultimo = None
    for i in range(intentos):
        try:
            return json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "liq-rescates/1.0"}), timeout=60))
        except urllib.error.HTTPError as e:
            ultimo = e
            if e.code in (429, 503):
                time.sleep(8 * (i + 1))
                continue
            raise ErrorFuente(f"HTTP {e.code} en {url.split('/')[2]}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            ultimo = e
            time.sleep(3 * (i + 1))
    raise ErrorFuente(f"sin respuesta de {url.split('/')[2]}: {ultimo!r}"[:200])


def rpc(metodo: str, params: list):
    r = _post(RPC_HISTORICO, {"jsonrpc": "2.0", "id": 1, "method": metodo, "params": params})
    if "error" in r:
        raise ErrorFuente(f"{metodo}: {str(r['error'])[:120]}")
    return r["result"]


# --- Tiempo: bloque -> fecha --------------------------------------------------------

def ts_de_bloque(bloque: int, anclas: Dict[int, int], claves: Optional[List[int]] = None) -> float:
    """Interpola linealmente entre los dos bloques de referencia que lo rodean. `claves` = anclas ordenadas (se pasa ya
    calculado cuando son decenas de miles de eventos)."""
    claves = claves if claves is not None else sorted(anclas)
    i = bisect.bisect_left(claves, bloque)
    if i < len(claves) and claves[i] == bloque:
        return anclas[bloque]
    if i == 0:
        return anclas[claves[0]] - (claves[0] - bloque) * 12.0
    if i == len(claves):
        return anclas[claves[-1]] + (bloque - claves[-1]) * 12.0
    a, b = claves[i - 1], claves[i]
    return anclas[a] + (anclas[b] - anclas[a]) * (bloque - a) / (b - a)


def dia_de(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


def _timestamp_de(bloque: int) -> Optional[int]:
    r = rpc("eth_getBlockByNumber", [hex(bloque), False])
    return int(r["timestamp"], 16) if r else None


def completar_anclas(anclas: Dict[int, int], desde: int, hasta: int, hilos: int = 4) -> None:
    """
    Bloques de referencia (uno cada PASO_ANCLAS) para fechar los eventos. Se piden de a uno y en paralelo: Tenderly rechaza
    las peticiones por lotes (JSON-RPC batch) con 429, y probarlas primero costaba ~100 s por tramo.
    """
    faltan = [b for b in range(desde - desde % PASO_ANCLAS, hasta + PASO_ANCLAS, PASO_ANCLAS) if b not in anclas]
    if hasta not in anclas:
        faltan.append(hasta)
    with ThreadPoolExecutor(max_workers=hilos) as pool:
        for b, ts in zip(faltan, pool.map(_timestamp_de, faltan)):
            if ts:
                anclas[b] = ts


# --- Rescates de USDC (Ethereum) ---------------------------------------------------

def _topic(a: str) -> str:
    return "0x" + a[2:].lower().rjust(64, "0")


def logs_rescates_usdc(desde: int, hasta: int) -> List[Dict]:
    """Quemas (Transfer a la dirección cero) hechas por las direcciones de Circle, en [desde, hasta]. Se parte el rango si es demasiado grande."""
    try:
        return rpc("eth_getLogs", [{"address": USDC, "fromBlock": hex(desde), "toBlock": hex(hasta),
                                    "topics": [TRANSFER, [_topic(a) for a in CIRCLE], CERO]}])
    except ErrorFuente:
        if hasta - desde < 20_000:
            raise
        medio = (desde + hasta) // 2
        return logs_rescates_usdc(desde, medio) + logs_rescates_usdc(medio + 1, hasta)


def agregar_por_dia(logs: List[Dict], anclas: Dict[int, int], dias: Dict[str, List[float]], decimales: int = 6) -> int:
    claves = sorted(anclas)
    for lg in logs:
        d = dia_de(ts_de_bloque(int(lg["blockNumber"], 16), anclas, claves))
        v = int(lg["data"], 16) / 10 ** decimales
        cur = dias.setdefault(d, [0.0, 0])
        cur[0] += v
        cur[1] += 1
    return len(logs)


def actualizar_usdc(estado: Dict, tip: int) -> int:
    e = estado.setdefault("usdc", {"ultimo_bloque": BLOQUE_INICIO_USDC - 1, "dias": {}})
    anclas = {int(k): v for k, v in estado.setdefault("anclas", {}).items()}
    hasta_total = tip - MARGEN_REORG
    nuevos = 0
    a = e["ultimo_bloque"] + 1
    while a <= hasta_total:
        b = min(a + CHUNK_USDC - 1, hasta_total)
        completar_anclas(anclas, a, b)
        nuevos += agregar_por_dia(logs_rescates_usdc(a, b), anclas, e["dias"])
        e["ultimo_bloque"] = b
        estado["anclas"] = {str(k): v for k, v in anclas.items()}
        guardar_estado(estado)                       # se avanza por tramos: si se corta, el próximo ciclo sigue desde acá
        a = b + 1
    return nuevos


# --- USDT: eventos Issue / Redeem ----------------------------------------------------

def actualizar_usdt_ethereum(estado: Dict, tip: int) -> int:
    e = estado.setdefault("usdt_eth", {"ultimo_bloque": BLOQUE_INICIO_USDT - 1, "eventos": []})
    hasta_total = tip - MARGEN_REORG
    nuevos = 0
    a = e["ultimo_bloque"] + 1
    while a <= hasta_total:
        b = min(a + CHUNK_USDT - 1, hasta_total)
        for tipo, tema in (("issue", ISSUE), ("redeem", REDEEM)):
            for lg in rpc("eth_getLogs", [{"address": USDT, "topics": [tema], "fromBlock": hex(a), "toBlock": hex(b)}]):
                blq = rpc("eth_getBlockByNumber", [lg["blockNumber"], False])
                e["eventos"].append({"t": datetime.fromtimestamp(int(blq["timestamp"], 16), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                     "cadena": "ethereum", "tipo": tipo, "usd": int(lg["data"], 16) / 1e6, "tx": lg["transactionHash"]})
                nuevos += 1
        e["ultimo_bloque"] = b
        guardar_estado(estado)
        a = b + 1
    return nuevos


def actualizar_tron(estado: Dict) -> int:
    e = estado.setdefault("tron", {"ultimo_ts": 0, "eventos": []})
    vistos = {x["tx"] + x["tipo"] for x in e["eventos"]}
    nuevos, ts_max = 0, e["ultimo_ts"]
    for tipo, nombre in (("issue", "Issue"), ("redeem", "Redeem")):
        url = (f"{TRONGRID}/v1/contracts/{USDT_TRON}/events?event_name={nombre}&only_confirmed=true&limit=200"
               f"&order_by=block_timestamp,asc&min_block_timestamp={e['ultimo_ts'] + 1}")
        while url:
            r = _get(url)
            for ev in r.get("data", []):
                clave = ev["transaction_id"] + tipo
                if clave in vistos:
                    continue
                vistos.add(clave)
                monto = int((ev.get("result") or {}).get("amount") or 0) / 1e6
                e["eventos"].append({"t": datetime.fromtimestamp(ev["block_timestamp"] / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                     "cadena": "tron", "tipo": tipo, "usd": monto, "tx": ev["transaction_id"]})
                ts_max = max(ts_max, ev["block_timestamp"])
                nuevos += 1
            fp = (r.get("meta") or {}).get("fingerprint")
            url = (f"{TRONGRID}/v1/contracts/{USDT_TRON}/events?event_name={nombre}&only_confirmed=true&limit=200"
                   f"&order_by=block_timestamp,asc&min_block_timestamp={e['ultimo_ts'] + 1}&fingerprint={fp}") if fp else None
            time.sleep(0.4)
    e["ultimo_ts"] = ts_max
    return nuevos


def cierres_btc() -> Dict[str, float]:
    out: Dict[str, float] = {}
    cur = int(datetime(2018, 8, 1, tzinfo=timezone.utc).timestamp() * 1000)
    while True:
        k = _get(f"https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1d&startTime={cur}&limit=1000")
        if not k:
            break
        for x in k:
            out[dia_de(x[0] / 1000)] = float(x[4])
        cur = k[-1][0] + 86_400_000
        if len(k) < 1000:
            break
    return out


# --- Publicación (pura) ------------------------------------------------------------------

def _suma(arr: List[float], n: int, desplazamiento: int = 0) -> Optional[float]:
    fin = len(arr) - desplazamiento
    return sum(arr[fin - n:fin]) if fin - n >= 0 else None


def construir(estado: Dict, btc: Dict[str, float], hoy: Optional[date] = None, generado: Optional[datetime] = None) -> Dict:
    hoy = hoy or datetime.now(timezone.utc).date()
    fechas = [(PRIMER_DIA + timedelta(days=i)).isoformat() for i in range((hoy - PRIMER_DIA).days + 1)]
    dias = (estado.get("usdc") or {}).get("dias", {})
    redeem = [round(dias.get(f, [0.0, 0])[0]) for f in fechas]
    n = [dias.get(f, [0.0, 0])[1] for f in fechas]
    eventos = sorted(((estado.get("usdt_eth") or {}).get("eventos", [])) + ((estado.get("tron") or {}).get("eventos", [])), key=lambda x: x["t"], reverse=True)

    def ventana(k):
        a, b = _suma(redeem, k), _suma(redeem, k, k)
        return {"usd": a, "anterior_usd": b, "cambio_pct": None if not b else round(100 * (a / b - 1), 1)} if a is not None else None

    hace365 = (hoy - timedelta(days=365)).isoformat()
    usdt = {}
    for cadena in ("ethereum", "tron"):
        ev = [x for x in eventos if x["cadena"] == cadena]
        usdt[cadena] = {
            "issue_365d": round(sum(x["usd"] for x in ev if x["tipo"] == "issue" and x["t"][:10] >= hace365)),
            "redeem_365d": round(sum(x["usd"] for x in ev if x["tipo"] == "redeem" and x["t"][:10] >= hace365)),
            "issue_total": round(sum(x["usd"] for x in ev if x["tipo"] == "issue")),
            "redeem_total": round(sum(x["usd"] for x in ev if x["tipo"] == "redeem")),
            "eventos": len(ev),
        }
    mayor = max(range(len(redeem)), key=lambda i: redeem[i]) if redeem else None
    return {
        "generado": (generado or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "fechas": fechas, "usdc_redeem": redeem, "usdc_eventos": n,
        "btc_cierre": [round(btc[f], 2) if f in btc else None for f in fechas],
        "usdt_eventos": eventos,
        "resumen": {"usdc": {"d30": ventana(30), "d90": ventana(90), "d365": ventana(365),
                             "total": sum(redeem), "mayor_dia": {"fecha": fechas[mayor], "usd": redeem[mayor]} if mayor is not None else None,
                             "dias_con_rescate_365": sum(1 for x in redeem[-365:] if x > 0)},
                    "usdt": usdt},
        "cobertura": {"usdc_hasta_bloque": (estado.get("usdc") or {}).get("ultimo_bloque"),
                      "nota": "USDC: sólo Ethereum y sólo quemas de las direcciones de Circle (los puentes no cuentan). USDT: eventos de la tesorería "
                              "de Tether en Ethereum y TRON, no rescates de clientes uno por uno."},
    }


# --- Estado y ciclo ---------------------------------------------------------------------

def leer_estado() -> Dict:
    try:
        return json.loads(ESTADO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def guardar_estado(estado: Dict) -> None:
    tmp = ESTADO.with_suffix(".tmp")
    tmp.write_text(json.dumps(estado), encoding="utf-8")
    os.replace(tmp, ESTADO)


def main() -> int:
    DIR.mkdir(parents=True, exist_ok=True)
    estado = leer_estado()
    avisos: List[str] = []
    try:
        tip = int(rpc("eth_blockNumber", []), 16)
        for nombre, f in (("USDC", lambda: actualizar_usdc(estado, tip)), ("USDT Ethereum", lambda: actualizar_usdt_ethereum(estado, tip))):
            try:
                print(f"{nombre}: {f()} eventos nuevos", flush=True)
            except ErrorFuente as e:
                avisos.append(f"{nombre}: {e}")
    except ErrorFuente as e:
        avisos.append(f"Ethereum: {e}")
    try:
        print(f"USDT TRON: {actualizar_tron(estado)} eventos nuevos", flush=True)
    except ErrorFuente as e:
        avisos.append(f"TRON: {e}")
    guardar_estado(estado)
    try:
        btc = cierres_btc()
    except ErrorFuente as e:
        avisos.append(f"BTC: {e}")
        btc = (estado.get("btc_cache") or {})
    else:
        estado["btc_cache"] = btc
        guardar_estado(estado)
    if not estado.get("usdc"):
        print("sin datos todavía: " + "; ".join(avisos))
        return 0
    doc = construir(estado, btc)
    if avisos:
        doc["avisos"] = avisos
    tmp = SALIDA.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, SALIDA)
    os.chmod(SALIDA, 0o644)
    r = doc["resumen"]["usdc"]
    print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M}Z rescates: {len(doc['fechas'])} días; USDC 30 d {r['d30']['usd'] / 1e6:,.0f} M "
          f"({r['d30']['cambio_pct']}% vs 30 d antes)" + (f" · avisos: {avisos}" if avisos else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
