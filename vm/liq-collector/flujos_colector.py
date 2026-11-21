#!/usr/bin/env python3
"""
flujos_colector.py — cómo se mueve el dinero on-chain, al estilo Whale Alert (gratis, sin API key).

    python3 flujos_colector.py            un ciclo (cron cada 5 min)
    python3 flujos_colector.py --resumen  sólo reescribe flujos.json con lo ya guardado

QUÉ MIRA
--------
  Ethereum   transferencias grandes de USDT, USDC, WBTC y ETH nativo; mint y burn de USDT/USDC
  Arbitrum   depósitos y retiros de USDC hacia/desde el bridge de Hyperliquid: cuándo entra o sale plata
             de las ballenas que seguimos

LÍMITES (honestos)
------------------
  * Las etiquetas salen de una lista abierta (brianleect/etherscan-labels): unos cientos de direcciones de
    exchanges, con algunos años encima. Se ve "Binance 14 → billetera desconocida", pero NO "Galaxy Digital" o
    "Coinbase Institutional" como en Whale Alert, que paga sus etiquetas. Una billetera sin etiqueta no es
    "una ballena": es una dirección que no conocemos.
  * "Entrada a un exchange" es presión de venta POTENCIAL, no una venta: la plata puede quedarse ahí. Se
    reporta como lo que es (flujo), sin traducirlo a una señal.
  * BTC nativo no está (hacen falta indexadores y etiquetas que no hay gratis); sólo WBTC en Ethereum.

SALIDAS (en LIQ_DATA_DIR)
-------------------------
  flujos_eventos.jsonl   todos los eventos por encima del umbral, sólo se agrega, sin duplicados
  flujos_cursor.json     último bloque procesado por fuente
  flujos.json            los últimos eventos y el resumen de 24 h, lo que lee la página (nginx)
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
EVENTOS = DIR / "flujos_eventos.jsonl"
CURSOR = DIR / "flujos_cursor.json"
SALIDA = DIR / "flujos.json"
ETIQUETAS = DIR / "flujos_etiquetas.json"

UMBRAL_USD = float(os.environ.get("FLUJOS_UMBRAL_USD", "10000000"))
UMBRAL_HL_USD = float(os.environ.get("FLUJOS_UMBRAL_HL_USD", "1000000"))
# La página filtra en el navegador (activo, tipo, monto, exchange, ventana), así que recibe las últimas 48 h enteras y no
# sólo las últimas N: con ~650 movimientos por día son unos 500 KB.
HORAS_EN_PAGINA = 48
MAX_EVENTOS_EN_PAGINA = 4000
ETIQUETAS_URL = "https://raw.githubusercontent.com/brianleect/etherscan-labels/main/data/etherscan/combined/combinedAllLabels.json"
ETIQUETAS_MAX_DIAS = 7

ETH_RPC = os.environ.get("FLUJOS_ETH_RPC", "https://ethereum-rpc.publicnode.com")
ARB_RPC = os.environ.get("FLUJOS_ARB_RPC", "https://arb1.arbitrum.io/rpc")
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
CERO = "0x" + "0" * 40

# (cadena, símbolo, contrato, decimales, activo para el precio)
TOKENS_ETH = (
    ("USDT", "0xdAC17F958D2ee523a2206206994597C13D831ec7", 6, "usd"),
    ("USDC", "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48", 6, "usd"),
    ("WBTC", "0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599", 8, "BTC"),
)
USDC_ARB = "0xaf88d065e77c8cC2239327C5EDb3A432268e5831"
BRIDGE_HL = "0x2Df1c51E09aECF9cacB7bc98cB1742757f163dF7"
CONOCIDAS = {
    "0x5754284f345afc66a98fbb0a0afe71e0f007b949": ("Tether: Treasury", "tesoreria"),
    "0x55fe002aeff02f77364de339a1292923a15844b8": ("Circle", "tesoreria"),
    BRIDGE_HL.lower(): ("Hyperliquid: Bridge", "hyperliquid"),
}
EXCHANGES = {"binance", "binance-deposit", "huobi", "kucoin", "coinbase", "bitfinex", "kraken", "okx", "bitstamp",
             "gemini", "crypto-com", "bybit", "bitget", "mexc", "gate-io", "bitmex", "bittrex", "poloniex"}
MAX_BLOQUES_ETH = 600       # si el cron estuvo parado, no se pone al día más atrás que ~2 h
MAX_BLOQUES_ARB = 150_000   # ~10 h
CHUNK_ETH = 600
CHUNK_ARB = 100_000
PAUSA = 0.15


# --- RPC ----------------------------------------------------------------------

class ErrorRpc(Exception):
    pass


def rpc(url: str, metodo: str, params: list, intentos: int = 3):
    cuerpo = json.dumps({"jsonrpc": "2.0", "id": 1, "method": metodo, "params": params}).encode()
    ultimo = None
    for i in range(intentos):
        try:
            time.sleep(PAUSA)
            req = urllib.request.Request(url, data=cuerpo, headers={"Content-Type": "application/json",
                                                                    "User-Agent": "liq-flujos/1.0"})
            r = json.load(urllib.request.urlopen(req, timeout=40))
            if "error" in r:
                raise ErrorRpc(str(r["error"])[:200])
            return r["result"]
        except urllib.error.HTTPError as e:
            ultimo = e
            if e.code in (429, 503):
                time.sleep(5 * (i + 1))
                continue
            raise ErrorRpc(f"HTTP {e.code}") from e
        except (urllib.error.URLError, TimeoutError) as e:
            ultimo = e
            time.sleep(2 * (i + 1))
    raise ErrorRpc(f"sin respuesta: {ultimo!r}"[:200])


def _json_get(url: str, timeout: int = 30):
    return json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "liq-flujos/1.0"}),
                                            timeout=timeout))


def precios() -> Dict[str, float]:
    out = {"usd": 1.0}
    for sim in ("BTC", "ETH"):
        out[sim] = float(_json_get(f"https://fapi.binance.com/fapi/v1/ticker/price?symbol={sim}USDT")["price"])
    return out


# --- Etiquetas ----------------------------------------------------------------

def cargar_etiquetas(ruta: Path = ETIQUETAS, ahora: Optional[datetime] = None, bajar=None) -> Dict[str, Tuple[str, str]]:
    """{dirección en minúscula: (nombre, tipo)}; tipo = 'exchange' | 'tesoreria' | 'hyperliquid'. Se refresca cada semana."""
    ahora = ahora or datetime.now(timezone.utc)
    bajar = bajar or (lambda: _json_get(ETIQUETAS_URL, timeout=90))
    vieja = True
    try:
        vieja = (ahora.timestamp() - ruta.stat().st_mtime) > ETIQUETAS_MAX_DIAS * 86400
    except OSError:
        pass
    if vieja:
        try:
            crudo = bajar()
            filtrado = {}
            for a, v in crudo.items():
                labels = set(v.get("labels") or [])
                if labels & EXCHANGES:
                    filtrado[a.lower()] = [v.get("name") or sorted(labels & EXCHANGES)[0].capitalize(), "exchange"]
            ruta.write_text(json.dumps(filtrado), encoding="utf-8")
        except Exception as e:  # noqa: BLE001 — sin etiquetas se sigue con las que hay
            print(f"no se pudieron refrescar las etiquetas: {e!r}", file=sys.stderr)
    try:
        d = {a: tuple(v) for a, v in json.loads(ruta.read_text(encoding="utf-8")).items()}
    except (OSError, ValueError):
        d = {}
    d.update(CONOCIDAS)
    return d


def etiquetar(direccion: str, etiquetas: Dict[str, Tuple[str, str]]) -> Tuple[Optional[str], Optional[str]]:
    return etiquetas.get(direccion.lower(), (None, None))


# --- Clasificación ------------------------------------------------------------

def clasificar(de: str, a: str, activo: str, etiquetas: Dict[str, Tuple[str, str]]) -> Dict:
    """El tipo del movimiento y las etiquetas de cada extremo. Sin dar a entender más de lo que se sabe."""
    nde, tde = etiquetar(de, etiquetas)
    na, ta = etiquetar(a, etiquetas)
    if de.lower() == CERO:
        tipo = "mint"
    elif a.lower() == CERO:
        tipo = "burn"
    elif ta == "hyperliquid":
        tipo = "deposito_hyperliquid"
    elif tde == "hyperliquid":
        tipo = "retiro_hyperliquid"
    elif tde == "exchange" and ta == "exchange":
        tipo = "entre_exchanges"
    elif ta == "exchange":
        tipo = "entrada_exchange"
    elif tde == "exchange":
        tipo = "salida_exchange"
    elif tde == "tesoreria" or ta == "tesoreria":
        tipo = "tesoreria"
    else:
        tipo = "transferencia"
    return {"tipo": tipo, "de_nombre": nde, "a_nombre": na}


def decodificar_log(log: Dict, decimales: int) -> Dict:
    t = log["topics"]
    return {"de": "0x" + t[1][-40:], "a": "0x" + t[2][-40:], "monto": int(log["data"], 16) / 10 ** decimales,
            "bloque": int(log["blockNumber"], 16), "tx": log["transactionHash"], "idx": int(log["logIndex"], 16)}


def evento(cadena: str, activo: str, monto: float, usd: float, de: str, a: str, tx: str, idx: int,
           ts: datetime, etiquetas: Dict[str, Tuple[str, str]]) -> Dict:
    return {"id": f"{cadena}:{tx}:{idx}", "t": ts.strftime("%Y-%m-%dT%H:%M:%SZ"), "cadena": cadena, "activo": activo,
            "monto": round(monto, 4), "usd": round(usd), "de": de.lower(), "a": a.lower(), "tx": tx,
            **clasificar(de, a, activo, etiquetas)}


# --- Resumen ------------------------------------------------------------------

def resumen_24h(eventos: List[Dict], ahora: datetime) -> Dict:
    """
    Flujo neto de los exchanges conocidos y de Hyperliquid en las últimas 24 h. Entradas = plata que llegó a
    un exchange (venta POTENCIAL), salidas = plata que se fue (retiro a custodia propia). Los movimientos
    entre exchanges se cuentan aparte: no cambian lo que hay en el conjunto.
    """
    corte = (ahora - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rec = [e for e in eventos if e["t"] >= corte]
    clase = lambda e: "stable" if e["activo"] in ("USDT", "USDC") else ("BTC" if e["activo"] in ("BTC", "WBTC") else e["activo"])
    por_clase: Dict[str, Dict[str, float]] = {}
    por_exchange: Dict[str, Dict[str, float]] = {}
    hl = {"depositos_usd": 0.0, "retiros_usd": 0.0, "n_depositos": 0, "n_retiros": 0}
    mint = burn = 0.0
    for e in rec:
        c = por_clase.setdefault(clase(e), {"entradas_usd": 0.0, "salidas_usd": 0.0, "entre_exchanges_usd": 0.0})
        if e["tipo"] == "entrada_exchange":
            c["entradas_usd"] += e["usd"]
            x = por_exchange.setdefault(e["a_nombre"] or "?", {"entradas_usd": 0.0, "salidas_usd": 0.0})
            x["entradas_usd"] += e["usd"]
        elif e["tipo"] == "salida_exchange":
            c["salidas_usd"] += e["usd"]
            x = por_exchange.setdefault(e["de_nombre"] or "?", {"entradas_usd": 0.0, "salidas_usd": 0.0})
            x["salidas_usd"] += e["usd"]
        elif e["tipo"] == "entre_exchanges":
            c["entre_exchanges_usd"] += e["usd"]
        elif e["tipo"] == "deposito_hyperliquid":
            hl["depositos_usd"] += e["usd"]
            hl["n_depositos"] += 1
        elif e["tipo"] == "retiro_hyperliquid":
            hl["retiros_usd"] += e["usd"]
            hl["n_retiros"] += 1
        elif e["tipo"] == "mint":
            mint += e["usd"]
        elif e["tipo"] == "burn":
            burn += e["usd"]
    for c in por_clase.values():
        c["neto_usd"] = c["entradas_usd"] - c["salidas_usd"]
    for x in por_exchange.values():
        x["neto_usd"] = x["entradas_usd"] - x["salidas_usd"]
    hl["neto_usd"] = hl["depositos_usd"] - hl["retiros_usd"]
    return {"eventos": len(rec), "por_clase": por_clase, "hyperliquid": hl,
            "por_exchange": dict(sorted(por_exchange.items(), key=lambda kv: -abs(kv[1]["neto_usd"]))[:10]),
            "emision_stablecoins": {"mint_usd": mint, "burn_usd": burn, "neto_usd": mint - burn}}


# --- Almacenamiento -----------------------------------------------------------

def leer_eventos(ruta: Path = EVENTOS) -> List[Dict]:
    if not ruta.exists():
        return []
    out = []
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(linea))
        except ValueError:
            continue
    return out


def agregar(nuevos: List[Dict], ruta: Path = EVENTOS) -> List[Dict]:
    """Sólo agrega los que no estaban. Devuelve lo agregado. Con candado: lo escriben a la vez el colector de Ethereum y el de Bitcoin."""
    try:
        import fcntl
    except ImportError:                                    # Windows (tests): sin candado
        fcntl = None
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with open(str(ruta) + ".lock", "a") as candado:
        if fcntl:
            fcntl.flock(candado, fcntl.LOCK_EX)
        vistos = {e["id"] for e in leer_eventos(ruta)}
        nuevos = [e for e in nuevos if e["id"] not in vistos]
        if nuevos:
            with open(ruta, "a", encoding="utf-8", newline="\n") as f:
                for e in nuevos:
                    f.write(json.dumps(e, ensure_ascii=False) + "\n")
        return nuevos


def publicar(etiquetas: Dict, ahora: Optional[datetime] = None, salida: Path = SALIDA, eventos_ruta: Path = EVENTOS) -> Dict:
    ahora = ahora or datetime.now(timezone.utc)
    todos = sorted(leer_eventos(eventos_ruta), key=lambda e: e["t"], reverse=True)
    desde = (ahora - timedelta(hours=HORAS_EN_PAGINA)).strftime("%Y-%m-%dT%H:%M:%SZ")
    recientes = [e for e in todos if e["t"] >= desde][:MAX_EVENTOS_EN_PAGINA]
    doc = {"generado": ahora.strftime("%Y-%m-%dT%H:%M:%SZ"), "umbral_usd": UMBRAL_USD, "umbral_hl_usd": UMBRAL_HL_USD,
           "horas_en_pagina": HORAS_EN_PAGINA, "eventos": recientes, "resumen_24h": resumen_24h(todos, ahora),
           "cobertura": {"direcciones_etiquetadas": len(etiquetas),
                         "nota": "Etiquetas de una lista abierta (exchanges conocidos): una billetera sin etiqueta es una "
                                 "dirección que no conocemos, no necesariamente una ballena."}}
    tmp = salida.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, salida)
    try:
        os.chmod(salida, 0o644)
    except OSError:
        pass
    return doc


def _cursor() -> Dict[str, int]:
    try:
        return json.loads(CURSOR.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# --- Fuentes ------------------------------------------------------------------

def _ts_bloque(url: str, numero: int, cache: Dict[int, datetime]) -> datetime:
    if numero not in cache:
        b = rpc(url, "eth_getBlockByNumber", [hex(numero), False])
        cache[numero] = datetime.fromtimestamp(int(b["timestamp"], 16), timezone.utc)
    return cache[numero]


def _rango(cursor: Dict[str, int], clave: str, ultimo: int, maximo: int, inicial: int = 300) -> Optional[Tuple[int, int]]:
    hasta = ultimo - 2                                         # un margen contra reorganizaciones
    desde = cursor.get(clave, hasta - inicial) + 1
    if desde < hasta - maximo:
        print(f"{clave}: hueco de {hasta - desde} bloques, se salta a los últimos {maximo}", file=sys.stderr)
        desde = hasta - maximo
    return (desde, hasta) if desde <= hasta else None


def _logs(url: str, desde: int, hasta: int, chunk: int, filtro: Dict) -> List[Dict]:
    out, a = [], desde
    while a <= hasta:
        b = min(a + chunk - 1, hasta)
        out += rpc(url, "eth_getLogs", [{**filtro, "fromBlock": hex(a), "toBlock": hex(b)}])
        a = b + 1
    return out


def ciclo_ethereum(px: Dict[str, float], etiquetas: Dict, cursor: Dict[str, int]) -> List[Dict]:
    nuevos: List[Dict] = []
    ultimo = int(rpc(ETH_RPC, "eth_blockNumber", []), 16)
    cache: Dict[int, datetime] = {}
    for simbolo, contrato, dec, ref in TOKENS_ETH:
        clave = f"ethereum:{simbolo}"
        r = _rango(cursor, clave, ultimo, MAX_BLOQUES_ETH)
        if not r:
            continue
        for lg in _logs(ETH_RPC, r[0], r[1], CHUNK_ETH, {"address": contrato, "topics": [TRANSFER]}):
            if len(lg["topics"]) < 3:
                continue
            d = decodificar_log(lg, dec)
            usd = d["monto"] * px[ref]
            if usd >= UMBRAL_USD:
                nuevos.append(evento("ethereum", simbolo, d["monto"], usd, d["de"], d["a"], d["tx"], d["idx"],
                                     _ts_bloque(ETH_RPC, d["bloque"], cache), etiquetas))
        cursor[clave] = r[1]
    # ETH nativo: hay que mirar las transacciones de cada bloque
    r = _rango(cursor, "ethereum:ETH", ultimo, MAX_BLOQUES_ETH)
    if r:
        minimo_wei = UMBRAL_USD / px["ETH"] * 1e18
        for n in range(r[0], r[1] + 1):
            b = rpc(ETH_RPC, "eth_getBlockByNumber", [hex(n), True])
            ts = datetime.fromtimestamp(int(b["timestamp"], 16), timezone.utc)
            for i, t in enumerate(b["transactions"]):
                v = int(t["value"], 16)
                if v >= minimo_wei and t.get("to"):
                    monto = v / 1e18
                    nuevos.append(evento("ethereum", "ETH", monto, monto * px["ETH"], t["from"], t["to"], t["hash"],
                                         i, ts, etiquetas))
        cursor["ethereum:ETH"] = r[1]
    return nuevos


def ciclo_arbitrum(px: Dict[str, float], etiquetas: Dict, cursor: Dict[str, int]) -> List[Dict]:
    nuevos: List[Dict] = []
    ultimo = int(rpc(ARB_RPC, "eth_blockNumber", []), 16)
    r = _rango(cursor, "arbitrum:USDC-HL", ultimo, MAX_BLOQUES_ARB, inicial=40_000)   # ~3 h de arranque
    if not r:
        return nuevos
    pad = "0x" + BRIDGE_HL[2:].lower().rjust(64, "0")
    cache: Dict[int, datetime] = {}
    for topics in ([TRANSFER, None, pad], [TRANSFER, pad]):        # depósitos (a) y retiros (de)
        for lg in _logs(ARB_RPC, r[0], r[1], CHUNK_ARB, {"address": USDC_ARB, "topics": topics}):
            d = decodificar_log(lg, 6)
            if d["monto"] >= UMBRAL_HL_USD:
                nuevos.append(evento("arbitrum", "USDC", d["monto"], d["monto"], d["de"], d["a"], d["tx"], d["idx"],
                                     _ts_bloque(ARB_RPC, d["bloque"], cache), etiquetas))
    cursor["arbitrum:USDC-HL"] = r[1]
    return nuevos


def main(argv: List[str]) -> int:
    try:
        return _main(argv)
    except (ErrorRpc, urllib.error.URLError, OSError) as e:       # DNS caído, sin red: no es un error del cron
        print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M}Z flujos: sin datos este ciclo ({type(e).__name__}); se reintenta en el próximo")
        return 0


def _main(argv: List[str]) -> int:
    DIR.mkdir(parents=True, exist_ok=True)
    etiquetas = cargar_etiquetas()
    if "--resumen" in argv:
        publicar(etiquetas)
        return 0
    cursor = _cursor()
    px = precios()
    total = 0
    for nombre, f in (("ethereum", ciclo_ethereum), ("arbitrum", ciclo_arbitrum)):
        try:
            # Se guarda el cursor sólo si la fuente terminó entera: si falla a mitad, el próximo ciclo repite.
            copia = dict(cursor)
            nuevos = agregar(f(px, etiquetas, copia))
            cursor = copia
            total += len(nuevos)
        except ErrorRpc as e:
            print(f"{datetime.now(timezone.utc):%H:%M}Z {nombre}: {e}", file=sys.stderr)
    CURSOR.write_text(json.dumps(cursor), encoding="utf-8")
    publicar(etiquetas)
    print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M}Z eventos nuevos: {total}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
