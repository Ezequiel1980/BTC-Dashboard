#!/usr/bin/env python3
"""
btc_colector.py — grandes movimientos de Bitcoin NATIVO (la cadena es pública), para el panel de flujos.

    python3 btc_colector.py            procesa los bloques nuevos (cron cada 5 min, con candado)

QUÉ SE VE Y QUÉ NO
------------------
Se ve todo: cada transacción con sus montos. NO se ve quién es cada dirección: Bitcoin no tiene cuentas, un
exchange usa miles de direcciones y las rota, y no hay una lista gratuita confiable de cuáles son. Por eso:

  * sin etiquetas, un movimiento grande NO se puede llamar "entrada a un exchange" ni "venta". Se muestra por lo que
    se ve en la transacción: monedas dormidas, consolidación (muchas entradas → pocas salidas), reparto (pocas
    entradas → muchas salidas) o transferencia;
  * el monto es lo que va a direcciones DISTINTAS de las de entrada. Con carteras modernas el cambio vuelve a una
    dirección nueva, así que el monto puede incluir cambio (una cadena 380 → 47 + 333 → 40,5 + 292,5 es la misma
    entidad moviendo su dinero);
  * si algún día hay etiquetas verificadas (btc_etiquetas.json, direcciones EXACTAS: las de base58 distinguen
    mayúsculas), las mismas transacciones pasan a clasificarse como entrada/salida de exchange.

COSTO
-----
La API pública (Blockstream/esplora) da 25 transacciones por página: un bloque de ~3.700 son ~150 páginas (unos 3 min).
Hay un bloque cada 10 min, así que alcanza, pero es una fuente pública que puede limitar: ante errores se corta el
ciclo y se reintenta en el siguiente sin perder bloques.

SALIDAS: las mismas que el colector de Ethereum (flujos_eventos.jsonl y flujos.json), con cadena "bitcoin" y activo "BTC".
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
from typing import Callable, Dict, List, Optional, Tuple

import flujos_colector as F

# Varias fuentes públicas compatibles (esplora): si una limita (429), se pasa a la siguiente y a la limitada se la deja
# descansar. blockstream.info cortó a los pocos minutos de leer bloques seguidos; mempool.emzy.de es una instancia
# comunitaria, así que se la trata con cuidado (pausa entre páginas).
BASES = [b.strip() for b in os.environ.get("BTC_API", "https://blockstream.info/api,https://mempool.emzy.de/api").split(",") if b.strip()]
DESCANSO_S = 600
ESTADO_FUENTES = F.DIR / "flujos_btc_fuentes.json"        # {base: hasta cuándo descansa (epoch s)}
CURSOR = F.DIR / "flujos_cursor_btc.json"          # propio: el de Ethereum se reescribe entero en cada ciclo
ETIQUETAS_BTC = F.DIR / "btc_etiquetas.json"       # {dirección EXACTA: [nombre, "exchange"]} — vacío hasta tener fuentes verificadas

UMBRAL_BTC = float(os.environ.get("BTC_UMBRAL_BTC", "300"))         # monto a otras direcciones (~US$ 20 M)
DORMIDA_MIN_BTC = float(os.environ.get("BTC_DORMIDA_MIN_BTC", "100"))
DORMIDA_MIN_ANIOS = float(os.environ.get("BTC_DORMIDA_MIN_ANIOS", "5"))
CONSOLIDACION_MIN_ENTRADAS = 10
REPARTO_MIN_SALIDAS = 10
MAX_BLOQUES_POR_CICLO = 4
MAX_ATRASO_BLOQUES = 6          # si las fuentes estuvieron caídas más que esto, se salta al presente: un aviso viejo no sirve
PAUSA = 0.3
SEGUNDOS_POR_ANIO = 365.25 * 86400


class ErrorApi(Exception):
    pass


def _abrir(url: str) -> str:
    """Una sola petición. Aparte para poder reemplazarla en los tests."""
    r = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "liq-flujos/1.0"}), timeout=40)
    return r.read().decode()


def _descansos() -> Dict[str, float]:
    try:
        return json.loads(ESTADO_FUENTES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _poner_a_descansar(base: str) -> None:
    d = _descansos()
    d[base] = time.time() + DESCANSO_S
    try:
        ESTADO_FUENTES.write_text(json.dumps(d), encoding="utf-8")
    except OSError:
        pass


def _get(ruta: str, texto: bool = False):
    """
    GET a la primera fuente que no esté descansando. Una que responde 429/503 se deja descansar DESCANSO_S y se prueba
    la siguiente en la MISMA petición. Si todas fallan, ErrorApi (el ciclo corta y reintenta después).
    """
    ultimo = None
    for base in BASES:
        if _descansos().get(base, 0) > time.time():
            continue
        for intento in range(2):
            try:
                time.sleep(PAUSA)
                cuerpo = _abrir(base + ruta)
                return cuerpo if texto else json.loads(cuerpo)
            except urllib.error.HTTPError as e:
                ultimo = e
                if e.code in (429, 503):
                    _poner_a_descansar(base)
                    break
                raise ErrorApi(f"HTTP {e.code} en {base}") from e
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                ultimo = e
                time.sleep(2 * (intento + 1))
        else:
            _poner_a_descansar(base)
    raise ErrorApi(f"ninguna fuente respondió: {ultimo!r}"[:200])


def cargar_etiquetas_btc(ruta: Path = ETIQUETAS_BTC) -> Dict[str, Tuple[str, str]]:
    try:
        return {a: tuple(v) for a, v in json.loads(ruta.read_text(encoding="utf-8")).items() if not a.startswith("_")}
    except (OSError, ValueError):
        return {}


# --- Análisis de una transacción ------------------------------------------------

def _direcciones_entrada(tx: Dict) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for i in tx.get("vin", []):
        p = i.get("prevout") or {}
        a = p.get("scriptpubkey_address")
        if a:
            out[a] = out.get(a, 0.0) + p.get("value", 0) / 1e8
    return out


def analizar_tx(tx: Dict, px_btc: float, etiquetas: Dict[str, Tuple[str, str]], ahora_s: int,
                edad_de: Optional[Callable[[Dict], Optional[float]]] = None) -> Optional[Dict]:
    """
    Devuelve un evento (dict, sin `id`/`t`) si la transacción es grande, o None. `edad_de(vin)` devuelve la edad en
    años de esa entrada (la consulta a la red; en los tests se inyecta).
    """
    if any(i.get("is_coinbase") for i in tx.get("vin", [])):
        return None
    entradas = _direcciones_entrada(tx)
    salidas = [(o.get("scriptpubkey_address"), o["value"] / 1e8) for o in tx.get("vout", []) if o.get("scriptpubkey_address")]
    a_otras = [(a, v) for a, v in salidas if a not in entradas]
    monto = sum(v for _, v in a_otras)
    n_in, n_out = len(tx.get("vin", [])), len(salidas)

    # Monedas dormidas: la entrada más grande es de un depósito viejo. Una sola consulta por transacción.
    dormida = None
    mayor_in = max(tx.get("vin", []), key=lambda i: (i.get("prevout") or {}).get("value", 0), default=None)
    if edad_de and mayor_in and (mayor_in.get("prevout") or {}).get("value", 0) / 1e8 >= DORMIDA_MIN_BTC and monto > 0:
        edad = edad_de(mayor_in)
        if edad is not None and edad >= DORMIDA_MIN_ANIOS:
            dormida = round(edad, 1)

    if monto < UMBRAL_BTC and dormida is None:
        return None
    if monto <= 0:
        return None                                   # todo vuelve a las mismas direcciones: es el mismo dueño

    de = max(entradas, key=entradas.get) if entradas else ""
    a = max(a_otras, key=lambda x: x[1])[0] if a_otras else ""
    nombre_de, tipo_de = etiquetas.get(de, (None, None))
    nombre_a, tipo_a = etiquetas.get(a, (None, None))
    if tipo_a == "exchange" and tipo_de == "exchange":
        tipo = "entre_exchanges"
    elif tipo_a == "exchange":
        tipo = "entrada_exchange"
    elif tipo_de == "exchange":
        tipo = "salida_exchange"
    elif dormida is not None:
        tipo = "btc_dormidas"
    elif n_in >= CONSOLIDACION_MIN_ENTRADAS and n_out <= 2:
        tipo = "btc_consolidacion"
    elif n_in <= 2 and n_out >= REPARTO_MIN_SALIDAS:
        tipo = "btc_reparto"
    else:
        tipo = "transferencia"
    ev = {"cadena": "bitcoin", "activo": "BTC", "monto": round(monto, 4), "usd": round(monto * px_btc),
          "de": de, "a": a, "tx": tx["txid"], "tipo": tipo, "de_nombre": nombre_de, "a_nombre": nombre_a,
          "n_entradas": n_in, "n_salidas": n_out}
    if dormida is not None:
        ev["edad_anios"] = dormida
    return ev


# --- Bloques ----------------------------------------------------------------------

def edad_de_entrada(vin: Dict) -> Optional[float]:
    """Años desde que se confirmó la transacción que creó esa entrada."""
    try:
        st = _get(f"/tx/{vin['txid']}/status")
        if st.get("block_time"):
            return (time.time() - st["block_time"]) / SEGUNDOS_POR_ANIO
    except ErrorApi:
        pass
    return None


def procesar_bloque(hash_bloque: str, n_tx: int, px_btc: float, etiquetas: Dict, edad_de=edad_de_entrada) -> List[Dict]:
    eventos: List[Dict] = []
    for ini in range(0, n_tx, 25):
        for tx in _get(f"/block/{hash_bloque}/txs/{ini}"):
            ev = analizar_tx(tx, px_btc, etiquetas, int(time.time()), edad_de)
            if ev:
                ts = datetime.fromtimestamp(tx["status"]["block_time"], timezone.utc)
                ev["t"] = ts.strftime("%Y-%m-%dT%H:%M:%SZ")
                ev["id"] = f"bitcoin:{tx['txid']}:0"
                eventos.append(ev)
    return eventos


def _cursor() -> Dict[str, int]:
    try:
        return json.loads(CURSOR.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def main() -> int:
    try:
        return _main()
    except (ErrorApi, urllib.error.URLError, OSError) as e:        # una fuente caída no es un error del cron
        print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M}Z bitcoin: sin datos este ciclo ({e}); se reintenta en el próximo")
        return 0


def _main() -> int:
    F.DIR.mkdir(parents=True, exist_ok=True)
    etiquetas_btc = cargar_etiquetas_btc()
    px = F.precios()["BTC"]
    cur = _cursor()
    altura = int(_get("/blocks/tip/height", texto=True))
    ultimo_listo = cur.get("bitcoin:bloque", altura - 2)          # primera vez: sólo los 2 últimos bloques, sin backfill
    if altura - ultimo_listo > MAX_ATRASO_BLOQUES:
        print(f"bitcoin: {altura - ultimo_listo} bloques de atraso (fuentes caídas): se salta al presente", file=sys.stderr)
        ultimo_listo = altura - 2
    nuevos = 0
    for h in range(ultimo_listo + 1, min(altura - 1, ultimo_listo + MAX_BLOQUES_POR_CICLO) + 1):   # un margen contra reorganizaciones
        try:
            hash_b = _get(f"/block-height/{h}", texto=True)
            n_tx = _get(f"/block/{hash_b}")["tx_count"]
            evs = procesar_bloque(hash_b, n_tx, px, etiquetas_btc)
        except ErrorApi as e:
            print(f"{datetime.now(timezone.utc):%H:%M}Z bloque {h}: {e} — se reintenta en el próximo ciclo", file=sys.stderr)
            break
        nuevos += len(F.agregar(evs))
        cur["bitcoin:bloque"] = h                                   # se avanza sólo con el bloque ENTERO leído
        CURSOR.write_text(json.dumps(cur), encoding="utf-8")
    F.publicar(F.cargar_etiquetas())
    print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M}Z bitcoin: hasta el bloque {cur.get('bitcoin:bloque')} (altura {altura}); eventos nuevos: {nuevos}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
