"""
Cuánto capital maneja el bot. Se consulta, no se configura.

    capital del bot = totalEquity de la cuenta UNIFIED × BOT_CAPITAL_PCT

`totalEquity` incluye todo lo que hay en la cuenta unificada —USDT, USDC, BTC,
ETH— valuado en USD. La mitad es del bot; la otra mitad queda fuera de su
alcance, que es lo que convierte al porcentaje en un límite y no en una
etiqueta.

SE RECALCULA EN CADA ENTRADA
----------------------------
No se lee una vez al arrancar ni se cachea por un día: se consulta en el
momento de dimensionar cada operación. La consecuencia es que el tamaño sigue
al equity en las dos direcciones — crece cuando la cuenta crece y se achica
cuando pierde, sin que nadie toque un número. Es lo que se pidió, y es también
lo que hace que una racha mala reduzca la exposición por sí sola.

EL COSTO DE QUE SEA DINÁMICO
----------------------------
Una consulta de red en el camino crítico de cada señal. Si la consulta falla,
**no se dimensiona y la señal se rechaza**: el fallback obvio —usar el último
valor conocido— abriría posiciones calculadas contra un equity que ya no
existe, y eso es exactamente lo que no se quiere cuando la API del exchange
está rara.

El cache de 60 segundos existe sólo para que evaluar 21 símbolos en una
corrida no haga 21 llamadas idénticas. Un minuto no cambia el equity de forma
que importe al dimensionar, y al ciclo siguiente se vuelve a consultar.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Dict, Optional

logger = logging.getLogger(__name__)

# SOBRE QUÉ SE CALCULA EL CAPITAL DEL BOT.
#
#   "usdt"          el saldo en USDT de la billetera. Es lo que el bot gana y pierde: no se mueve con
#                   el precio del BTC ni del ETH que haya en la cuenta.
#   "equity_total"  el equity de toda la cuenta (el esquema anterior). En la cuenta demo incluye 1 BTC
#                   y 1 ETH, así que el tamaño de las posiciones subía y bajaba con el precio.
#
# Se cambió a "usdt" el 2026-11-12 (LOGICA_VERSION 6).
BASE_CAPITAL = os.environ.get("BOT_BASE_CAPITAL", "usdt").strip().lower()
if BASE_CAPITAL not in ("usdt", "equity_total"):
    raise ValueError(f"BOT_BASE_CAPITAL debe ser 'usdt' o 'equity_total', no {BASE_CAPITAL!r}")

# Qué fracción de esa base maneja el bot.
CAPITAL_PCT = float(os.environ.get("BOT_CAPITAL_PCT", "1.00" if BASE_CAPITAL == "usdt" else "0.50"))

# Cuánto margen compromete cada operación, como fracción del capital del bot.
MARGEN_POR_TRADE_PCT = float(os.environ.get("BOT_MARGEN_POR_TRADE_PCT",
                                            "0.10" if BASE_CAPITAL == "usdt" else "0.05"))

_CACHE: Dict[str, tuple] = {}
_TTL = 60


def equity_total(forzar: bool = False) -> Optional[float]:
    """
    `totalEquity` de la cuenta UNIFIED, en USD.

    Devuelve None si no se pudo consultar. Quien llama tiene que tratar ese
    None como "no se puede operar", no como cero ni como "usar el último
    valor".
    """
    guardado = _CACHE.get("equity")
    if not forzar and guardado and (time.time() - guardado[0]) < _TTL:
        return guardado[1]

    from .exchange import bybit_auth

    s = bybit_auth.saldo()
    if not s.get("ok"):
        logger.warning(f"no se pudo leer el equity: {s.get('motivo')}")
        return None

    eq = s.get("equity_total")
    if not eq:
        # Sin el total de la cuenta, el de la moneda de cotización es lo más
        # cercano — pero se avisa, porque deja afuera BTC y ETH.
        eq = ((s.get("monedas") or {}).get("USDT") or {}).get("equity")
        if eq:
            logger.warning("totalEquity vino vacío: se usa sólo el equity en "
                           "USDT, que no incluye BTC ni ETH")

    if not eq:
        return None

    valor = float(eq)
    _CACHE["equity"] = (time.time(), valor)
    _CACHE["saldo"] = (time.time(), s)
    return valor


# Monedas que NO se revalúan con el mercado: lo que hay en ellas sólo se mueve por lo que hace
# el bot (ganancias, pérdidas, comisiones, funding) o por quien deposita o retira.
ESTABLES = ("USDT", "USDC")


def composicion(forzar: bool = False) -> Optional[Dict]:
    """
    Qué hay en la billetera y cuánto vale, en USD.

    El capital del bot es el 50% del equity TOTAL de la cuenta, y la cuenta demo no tiene sólo
    USDT: tiene BTC, ETH y USDC. El BTC y el ETH se revalúan con el mercado, así que el
    capital sube y baja con su precio aunque el bot no abra ni una operación. Esto lo separa:
    el saldo en USDT es lo que mueve el bot; el resto es precio.
    """
    if equity_total(forzar=forzar) is None:
        return None
    s = (_CACHE.get("saldo") or (0, {}))[1]
    monedas = s.get("monedas") or {}
    total = float(s.get("equity_total") or 0)
    filas = []
    for nombre, c in monedas.items():
        usd = float(c.get("usd") or 0)
        if not usd and not c.get("saldo"):
            continue
        filas.append({"moneda": nombre, "cantidad": c.get("saldo"), "usd": round(usd, 2),
                      "pct": round(100 * usd / total, 1) if total else 0.0,
                      "se_revalua": nombre not in ESTABLES})
    filas.sort(key=lambda x: -x["usd"])
    usdt = float((monedas.get("USDT") or {}).get("equity") or 0)
    expuesto = sum(f["usd"] for f in filas if f["se_revalua"])
    btc = float((monedas.get("BTC") or {}).get("usd") or 0)
    return {"equity_total": round(total, 2), "usdt_equity": round(usdt, 2), "monedas": filas,
            "expuesto_a_precio_usd": round(expuesto, 2),
            "expuesto_a_precio_pct": round(100 * expuesto / total, 1) if total else 0.0,
            # Cuánto cambia el capital del bot si BTC y ETH se mueven 10% (los dos juntos).
            "capital_por_10pct": round(expuesto * 0.10 * CAPITAL_PCT, 2),
            "btc_usd": round(btc, 2)}


def saldo_usdt(forzar: bool = False) -> Optional[float]:
    """
    El saldo en USDT de la billetera (walletBalance, SIN el PnL no realizado de lo abierto).

    El sin-realizar queda afuera a propósito: con una posición abierta el capital cambiaría con cada
    tick y dos órdenes seguidas se dimensionarían distinto sin que haya pasado nada.
    """
    if equity_total(forzar=forzar) is None:
        return None
    s = (_CACHE.get("saldo") or (0, {}))[1]
    usdt = (s.get("monedas") or {}).get("USDT") or {}
    valor = usdt.get("saldo")
    return float(valor) if valor else None


def base_de_capital(forzar: bool = False) -> Optional[float]:
    """La base sobre la que se calcula el capital del bot, según BOT_BASE_CAPITAL."""
    if BASE_CAPITAL == "usdt":
        return saldo_usdt(forzar=forzar)
    return equity_total(forzar=forzar)


def capital_del_bot(forzar: bool = False) -> Optional[float]:
    base = base_de_capital(forzar=forzar)
    return base * CAPITAL_PCT if base else None


def margen_por_trade(forzar: bool = False) -> Optional[float]:
    cap = capital_del_bot(forzar=forzar)
    return cap * MARGEN_POR_TRADE_PCT if cap else None


def resumen(forzar: bool = False) -> Dict:
    """Los tres números, para el log y el panel."""
    eq = equity_total(forzar=forzar)
    if not eq:
        return {"ok": False, "motivo": "no se pudo leer el equity de la cuenta"}
    base = base_de_capital(forzar=forzar)
    if not base:
        return {"ok": False, "motivo": f"no se pudo leer la base del capital ({BASE_CAPITAL})"}

    cap = base * CAPITAL_PCT
    margen = cap * MARGEN_POR_TRADE_PCT
    from .tamano import APALANCAMIENTO
    return {
        "ok": True,
        "composicion": composicion(),
        "equity_total": round(eq, 2),
        "base": BASE_CAPITAL,
        "base_usd": round(base, 2),
        "capital_pct": CAPITAL_PCT,
        "capital_bot": round(cap, 2),
        "margen_pct": MARGEN_POR_TRADE_PCT,
        "margen_por_trade": round(margen, 2),
        "nocional_por_trade": round(margen * APALANCAMIENTO, 2),
        "apalancamiento": APALANCAMIENTO,
    }
