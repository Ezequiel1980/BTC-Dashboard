#!/usr/bin/env python3
"""
whale_listener.py - Daemon de larga duración: detecta y sigue órdenes
grandes ("ballenas") en el book de Binance Spot y Futuros, por separado.

Mismo rol que liq_listener.py pero para el book en vez del stream de
liquidaciones: un proceso systemd que corre 24/7, porque esto no se puede
resolver con un cron. La razón está en whale_book.py — un snapshot REST
sólo cubre ±0.2-0.4% del precio; las paredes que importan (verificado:
niveles reales hasta -36% del precio en $50-70k redondos) sólo se ven
manteniendo el book completo actualizado en todo momento.

UMBRAL: $2.000.000 por nivel de precio. Calibrado (2026-08-26) contra la
distribución real de tamaños del book en vivo — sienta en el percentil ~99
de spot, no es una copia del $5M que usa Coinglass (que agrega 5 exchanges;
acá es sólo Binance, así que el umbral tiene que ser más bajo para
significar lo mismo). Ver whale_calibrate.py para repetir la medición.

QUÉ NO HACE (todavía, a propósito): no distingue "se canceló" de "se
ejecutó" cuando una pared desaparece — necesitaría cruzar contra el stream
de trades ejecutados en ese preciso nivel, que es una función aparte y no
bloquea lo esencial (saber que la pared existió y por cuánto tiempo).
"""

import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from whale_book import BookTracker

DATA_DIR = Path(os.path.expanduser(os.environ.get("WHALE_DATA_DIR", "~/whale-collector")))
STATE_PATH = DATA_DIR / "whale_state.json"
LOG_PATH = DATA_DIR / "whale_listener.log"
DATA_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(LOG_PATH, encoding="utf-8"), logging.StreamHandler()],
)
logger = logging.getLogger(__name__)

# Umbral POR MERCADO, no compartido. El book de futuros es estructuralmente
# más denso que el de spot en todo el rango de tamaños (calibración
# 2026-08-26: p99 spot=$1.75M vs futuros=$1.07M, pero p99.9 spot=$7.9M vs
# futuros=$5.4M con MUCHOS más niveles en el medio — 7037 niveles totales en
# futuros contra 2372 en spot). Un mismo $2M es percentil ~99 en spot pero
# deja pasar demasiado en futuros. $4M en futuros apunta a una rareza
# comparable (~p99.7-99.8 de esa distribución) en vez de copiar el número.
#
# HONESTO: esto sigue siendo provisorio. Los tests de calibración duraron
# minutos; la pregunta real — cuánto dura de verdad una pared antes de
# irse — necesita horas o días acumulados, igual que le pasó al scorecard
# de pools. Este número se revisa cuando haya datos reales del propio
# whale_state.json corriendo un tiempo.
WHALE_THRESHOLD_USD = {"spot": 2_000_000, "futures": 4_000_000}
SCAN_EVERY_S = 10          # cada cuánto se escanea el book en busca de ballenas
SAVE_EVERY_S = 15          # cada cuánto se persiste el estado a disco
GONE_GRACE_S = 30          # una pared "desaparecida" se confirma recién tras 2 escaneos seguidos sin verla

# CONFIRM_S: cuánto tiene que sobrevivir un nivel >= umbral ANTES de contar
# como una ballena real. Encontrado en la calibración (2026-08-26): en
# futuros aparecen niveles de $2-15M pegados al precio que se van solos en
# <1 minuto — es el market-making normal del top of book, no una pared
# deliberada. Filtrarlo por DISTANCIA al precio habría sido arbitrario (una
# pared real también puede estar cerca); filtrarlo por PERSISTENCIA ataca la
# causa real sin asumir dónde "debería" estar una ballena. Un candidato que
# desaparece antes de confirmarse ni se loguea ni se persiste — es ruido, no
# una ballena que "se fue".
CONFIRM_S = 90

# MIN_DISTANCE_PCT: se ignoran niveles a menos de esta distancia del precio
# medio. Decisión revertida en vivo (2026-08-26): el diseño original NO
# filtraba por distancia a propósito ("una pared real también puede estar
# cerca"), pero dos calibraciones distintas lo contradijeron. Primero,
# tick-por-tick: niveles no-redondos como $76.666 o $77.036 aparecían y
# desaparecían en segundos (el market maker sigue al precio), mientras que
# $65.000 o $73.000 se quedaban clavados. Después probé agregar por buckets
# de $250 en vez de filtrar por distancia — peor: sumar TODO lo que cae cerca
# del precio da totales de $40-60M ahí simplemente porque el book siempre
# tiene mucha liquidez agregada cerca del touch, no porque haya una ballena.
# La exclusión por distancia coincide además con un hallazgo ya guardado en
# la memoria de este proyecto (binance-orderbook-cobertura-limitada.md): la
# profundidad real del book de Binance vive dentro de ±0.37% del precio —
# ES la zona de market-making normal, estructuralmente no puede haber ahí
# una pared deliberada en el sentido de Coinglass.
MIN_DISTANCE_PCT = 0.004  # 0.4%


class WhaleTracker:
    """
    Dos poblaciones separadas:

    - `candidates`: niveles que cruzaron el umbral pero todavía no llevan
      CONFIRM_S de vida. No se loguean ni se persisten — la mayoría del
      churn de futuros muere acá.
    - `walls`: confirmados. `first_seen` queda en el momento real en que
      apareció (cuando era candidato), no en el momento de la confirmación
      — la antigüedad mostrada tiene que ser la real.

    `missing_since` en los confirmados implementa el grace period de salida:
    una pared no se da de baja en el escaneo exacto en que deja de verse
    (podría ser un parpadeo de un tick), sino recién si sigue ausente
    GONE_GRACE_S después.
    """

    def __init__(self, market: str):
        self.market = market
        self.candidates: dict = {}
        self.walls: dict = {}

    def scan(self, book, now_iso: str, mid_price: float):
        now_ts = datetime.fromisoformat(now_iso)
        seen_now = {}
        min_dist = mid_price * MIN_DISTANCE_PCT if mid_price else 0
        threshold = WHALE_THRESHOLD_USD[self.market]
        for side, price, qty, usd in book.whale_levels(threshold):
            if mid_price and abs(price - mid_price) < min_dist:
                continue  # zona de market-making normal, ver MIN_DISTANCE_PCT
            key = f"{side}:{price}"
            seen_now[key] = (side, price, qty, usd)

        for key, (side, price, qty, usd) in seen_now.items():
            if key in self.walls:
                w = self.walls[key]
                w["last_seen"] = now_iso
                w["usd"] = usd
                w["qty"] = qty
                w["missing_since"] = None
                w["peak_usd"] = max(w.get("peak_usd", usd), usd)
                continue

            if key not in self.candidates:
                self.candidates[key] = {"side": side, "price": price, "first_seen": now_iso}
                continue

            c = self.candidates[key]
            if (now_ts - datetime.fromisoformat(c["first_seen"])).total_seconds() >= CONFIRM_S:
                self.walls[key] = {
                    "side": side, "price": price, "qty": qty, "usd": usd, "peak_usd": usd,
                    "first_seen": c["first_seen"], "last_seen": now_iso, "missing_since": None,
                    "status": "active",
                }
                del self.candidates[key]
                age_s = (now_ts - datetime.fromisoformat(c["first_seen"])).total_seconds()
                logger.info(f"[{self.market}] ballena CONFIRMADA (viva {age_s:.0f}s): "
                            f"{side} ${usd:,.0f} @ {price}")

        # Candidatos que ya no están: se descartan en silencio, es exactamente
        # el ruido que este mecanismo existe para filtrar.
        for key in list(self.candidates.keys()):
            if key not in seen_now:
                del self.candidates[key]

        for key, w in list(self.walls.items()):
            if key in seen_now:
                continue
            if w["status"] != "active":
                continue  # ya se dio de baja, no se vuelve a tocar
            if w["missing_since"] is None:
                w["missing_since"] = now_iso
            elif (now_ts - datetime.fromisoformat(w["missing_since"])).total_seconds() >= GONE_GRACE_S:
                w["status"] = "gone"
                w["gone_at"] = now_iso
                age_min = (now_ts - datetime.fromisoformat(w["first_seen"])).total_seconds() / 60
                logger.info(f"[{self.market}] ballena se fue tras {age_min:.0f} min: "
                            f"{w['side']} ${w['usd']:,.0f} @ {w['price']}")

    def prune(self, keep_gone_hours: float = 48):
        """Las paredes 'gone' se conservan un tiempo (para poder mostrar en
        el gráfico "esto estuvo acá y se fue"), no para siempre."""
        cutoff = time.time() - keep_gone_hours * 3600
        for key in list(self.walls.keys()):
            w = self.walls[key]
            if w["status"] == "gone":
                gone_ts = datetime.fromisoformat(w["gone_at"]).timestamp()
                if gone_ts < cutoff:
                    del self.walls[key]


def mid_price(book) -> float:
    best_bid = max(book.bids) if book.bids else None
    best_ask = min(book.asks) if book.asks else None
    if best_bid is None or best_ask is None:
        return None
    return (best_bid + best_ask) / 2


# Último momento en que cada mercado estuvo sincronizado. Lo consume
# healthcheck.py: con esta red, los books se desincronizan y recuperan cada
# pocos minutos (medido: el stream @depth de futuros sólo conecta ~3 de cada
# 6 intentos), así que preguntar "¿está sincronizado AHORA?" da un falso
# positivo cada vez que la muestra cae en un parpadeo. La pregunta útil es
# "¿hace cuánto que no logra sincronizar?", que sí distingue un parpadeo
# normal de un book trabado — que es la falla real (el book congelado que
# estuvo 44h sirviendo precio viejo).
_last_synced_at: dict = {}

# Arranque del daemon. Sin esto no se puede distinguir "este mercado nunca
# sincronizó porque el proceso arrancó hace 20 segundos" (normal) de "nunca
# sincronizó en dos horas" (roto) — en ambos casos `last_synced_at` es null.
_started_at = datetime.now(timezone.utc).isoformat()


def save_state(whale_trackers: dict, book_trackers: dict):
    now = datetime.now(timezone.utc).isoformat()

    for name, bt in book_trackers.items():
        if bt.book.synced:
            _last_synced_at[name] = now

    payload = {
        "updated_at": now,
        "started_at": _started_at,
        "threshold_usd": WHALE_THRESHOLD_USD,
        "confirm_seconds": CONFIRM_S,
        "markets": {
            name: {
                "mid_price": mid_price(book_trackers[name].book) if book_trackers[name].book.synced else None,
                "synced": book_trackers[name].book.synced,
                "last_synced_at": _last_synced_at.get(name),
                "resyncs": book_trackers[name].resyncs,
                "walls": list(t.walls.values()),
            }
            for name, t in whale_trackers.items()
        },
    }
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(tmp, STATE_PATH)


def main():
    thresholds_txt = ", ".join(f"{m}=${v:,.0f}" for m, v in WHALE_THRESHOLD_USD.items())
    logger.info(f"Iniciando whale_listener (umbrales: {thresholds_txt})")

    book_trackers = {
        "spot": BookTracker("spot", "BTCUSDT"),
        "futures": BookTracker("futures", "BTCUSDT"),
    }
    whale_trackers = {name: WhaleTracker(name) for name in book_trackers}

    for bt in book_trackers.values():
        bt.start()

    last_save = 0.0
    last_prune = 0.0

    while True:
        time.sleep(SCAN_EVERY_S)
        now_iso = datetime.now(timezone.utc).isoformat()

        for name, bt in book_trackers.items():
            if not bt.book.synced:
                continue
            whale_trackers[name].scan(bt.book, now_iso, mid_price(bt.book))

        if time.time() - last_save >= SAVE_EVERY_S:
            save_state(whale_trackers, book_trackers)
            last_save = time.time()

        if time.time() - last_prune >= 3600:
            for t in whale_trackers.values():
                t.prune()
            last_prune = time.time()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        logger.exception(f"Error fatal: {e}")
        raise SystemExit(1)
