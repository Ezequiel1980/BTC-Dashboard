#!/usr/bin/env python3
"""
healthcheck.py - Chequeo preventivo de los 4 collectors + 2 daemons.

Nace del incidente del 2026-09-02: whale_listener.py quedó con el book de
órdenes CONGELADO durante ~44 horas (un WebSocket que se cortó y nunca
reconectó) sin que nada lo marcara como error — el proceso seguía "activo"
para systemd, seguía escribiendo el archivo cada 15s, y `synced: true` seguía
en el JSON. "¿el proceso corre?" y "¿el archivo se actualiza?" no alcanzan:
ambos daban bien mientras el dato servido estaba stale hace dos días.

Lo que sí lo hubiera detectado al toque: los 4 collectors piden el precio de
BTC de forma independiente (Binance spot/futuros), y en operación normal
concuerdan dentro de un margen chico. Si uno se desvía fuerte del resto
mientras los demás concuerdan, es la firma de un dato congelado — no hace
falta saber CUÁL de los cuatro está roto, sólo que uno no encaja.

Corre por cron cada 1 hora. Si encuentra algo roto (o algo que se recuperó),
manda un mensaje por Telegram reusando el bot y el chat_id que ya tiene
configurado OpenClaw en este mismo servidor (~/.openclaw/openclaw.json) — no
hay que armar un canal de notificación nuevo desde cero. Si no hay nada nuevo
que reportar, no manda nada: alertar en cada corrida aunque no haya cambios
sería ruido que se termina ignorando, igual que un chequeo que nunca dice
nada tampoco sirve.
"""

import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

HOME = Path(os.path.expanduser("~"))
OPENCLAW_CONFIG_PATH = HOME / ".openclaw" / "openclaw.json"
STATE_PATH = HOME / "liq-collector" / "healthcheck_state.json"

LIQ_LEVELS_PATH = HOME / "liq-collector" / "liq_levels.json"
CYCLE_DATA_PATH = HOME / "btc-cycle-collector" / "data.json"
INFORME_DATA_PATH = HOME / "informe-collector" / "data.json"
WHALE_STATE_PATH = HOME / "whale-collector" / "whale_state.json"
LIQ_DIR = HOME / "liq-collector"

# Margen de staleness: cron + tiempo que tarda en correr + colchón, no el
# intervalo exacto — si fuera exacto, cualquier corrida un poco lenta
# dispararía un falso positivo cada vez.
LIQ_MAX_AGE_MIN = 25       # cron cada 15 min
CYCLE_MAX_AGE_MIN = 45     # cron cada 30 min
INFORME_MAX_AGE_MIN = 90   # cron cada 60 min
WHALE_MAX_AGE_MIN = 3      # daemon escribe cada 15s, no cron

# Cuántos días puede tener el DATO de un campo diario antes de ser stale.
# Es un chequeo distinto del de arriba: `informe-collector/data.json` se
# reescribe cada hora pase lo que pase —generated_at siempre es fresco—,
# pero eso no dice nada de si CADA fuente que lo compone llegó hoy. SoSoValue
# quedó bloqueado por Cloudflare (mismo síntoma que tuvo Farside, que por
# eso se descartó) y estuvo sirviendo el ETF del 2026-10-08 durante 14 días:
# `check_informe` decía OK en las 336 corridas de ese período porque el
# archivo SE REESCRIBÍA cada hora con el mismo dato viejo adentro. El
# dashboard mostraba ese número bajo el rótulo "hoy".
#
# 2 días y no 1: SoSoValue publica con hasta un día de atraso en operación
# normal (ver el comentario de `get_etf_flows_cached` en informe-
# collector/collector.py), así que 1 día dispararía todas las mañanas antes
# de que el dato de ayer esté disponible.
ETF_MAX_AGE_DIAS = 2

# Cuánto puede estar un book sin sincronizar antes de que sea un problema.
# Medido en esta red: el stream @depth de futuros conecta ~3 de cada 6
# intentos, y cuando falla el reconector tarda entre segundos y ~2 minutos en
# recuperarse. 20 minutos son un orden de magnitud más que eso: si no
# sincronizó en ese tiempo, no es la red rebotando, está trabado de verdad.
WHALE_STUCK_MIN = 20

# BTC puede moverse 1-2% en una hora en un día de noticias — de ahí el
# margen. 2.5% es suficiente para no confundir volatilidad real con un
# collector roto, y todavía hubiera detectado el incidente real (~3.1%).
PRICE_DIVERGENCE_PCT = 2.5

# Archivos de historia (lo que Binance borra y no se puede recuperar: ver oi_archivo.py y snapshot_pools.py).
# El del interés abierto corre una vez al día (04:50 UTC) y su última muestra tiene hasta ~24 h: 30 h de margen.
# Las fotos de pools se sacan cada 6 h: 8 h de margen. Un día perdido de archivo no vuelve, por eso se vigila.
ARCHIVO_OI_MAX_AGE_H = 30
ARCHIVO_POOLS_MAX_AGE_H = 8
DISCO_MIN_LIBRE_GB = 3.0

# Si algo sigue roto, no hay que mandar el mismo aviso cada hora para
# siempre — pero tampoco quedarse callado días. Recordatorio cada 6h.
REMINDER_HOURS = 6


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def read_json_safe(path: Path) -> Optional[dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def parse_iso(s: str) -> datetime:
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def age_minutes(iso_ts: Optional[str]) -> Optional[float]:
    if not iso_ts:
        return None
    try:
        return (utc_now() - parse_iso(iso_ts)).total_seconds() / 60
    except Exception:
        return None


def is_service_active(unit: str) -> bool:
    """
    `systemctl --user` necesita hablar con el bus de sesión del usuario, y
    eso requiere `XDG_RUNTIME_DIR` en el entorno — cron no lo define. Sin
    esto, cada corrida por cron fallaba con "Failed to connect to user scope
    bus" y lo reportaba como servicio caído aunque estuviera corriendo
    perfecto (confirmado en producción: alertó liq-listener y whale-listener
    caídos estando los dos activos). Mismo patrón que el bug que este script
    existe para atrapar — un chequeo que falla por su cuenta, no por lo que
    mide.
    """
    import subprocess

    env = dict(os.environ)
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    try:
        r = subprocess.run(
            ["systemctl", "--user", "is-active", unit],
            capture_output=True, text=True, timeout=10, env=env,
        )
        return r.stdout.strip() == "active"
    except Exception:
        return False


def median(values: list) -> float:
    s = sorted(values)
    n = len(s)
    mid = n // 2
    return s[mid] if n % 2 else (s[mid - 1] + s[mid]) / 2


# ============================================================================
# CHEQUEOS — cada uno devuelve (ok: bool, detail: str)
# ============================================================================

def check_liq() -> tuple:
    d = read_json_safe(LIQ_LEVELS_PATH)
    if d is None:
        return False, "liq_levels.json no existe o no parsea"
    age = age_minutes(d.get("timestamp"))
    if age is None:
        return False, "liq_levels.json sin timestamp"
    if age > LIQ_MAX_AGE_MIN:
        return False, f"liq_levels.json stale hace {age:.0f} min"
    if d.get("stale"):
        return False, "collector marcó stale=true (ver setup.log)"
    if not d.get("price"):
        return False, "sin precio"
    return True, f"OK, {age:.0f} min, ${d['price']:,.0f}"


def check_cycle() -> tuple:
    d = read_json_safe(CYCLE_DATA_PATH)
    if d is None:
        return False, "cycle data.json no existe o no parsea"
    age = age_minutes(d.get("updatedAt"))
    if age is None:
        return False, "cycle data.json sin updatedAt"
    if age > CYCLE_MAX_AGE_MIN:
        return False, f"cycle data.json stale hace {age:.0f} min"
    price = (d.get("market") or {}).get("price")
    if not price:
        return False, "sin precio de mercado"
    return True, f"OK, {age:.0f} min, ${price:,.0f}"


def check_informe() -> tuple:
    d = read_json_safe(INFORME_DATA_PATH)
    if d is None:
        return False, "informe data.json no existe o no parsea"
    age = age_minutes(d.get("generated_at"))
    if age is None:
        return False, "informe data.json sin generated_at"
    if age > INFORME_MAX_AGE_MIN:
        return False, f"informe data.json stale hace {age:.0f} min"
    if not d.get("price"):
        return False, "sin precio"
    return True, f"OK, {age:.0f} min, ${d['price']:,.0f}"


def check_etf_flows() -> tuple:
    """
    La fecha DEL DATO de SoSoValue, no la del archivo que lo contiene.

    `check_informe` ya confirma que el collector corre y escribe; este
    chequeo contesta la pregunta distinta que ese no puede contestar:
    ¿la fuente de ETF en particular sigue entregando, o el collector está
    sirviendo para siempre el último valor que logró traer?
    """
    d = read_json_safe(INFORME_DATA_PATH)
    if d is None:
        return False, "informe data.json no existe o no parsea"
    etf = d.get("etf_flows")
    if not etf or not etf.get("date"):
        return False, "sin dato de ETF en absoluto"
    try:
        fecha = datetime.strptime(etf["date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return False, f"fecha de ETF ilegible: {etf.get('date')!r}"
    dias = (utc_now() - fecha).total_seconds() / 86400
    if dias > ETF_MAX_AGE_DIAS:
        return False, f"ETF flows stale: dato del {etf['date']} ({dias:.0f} días)"
    return True, f"OK, dato del {etf['date']}"


def check_whale() -> tuple:
    d = read_json_safe(WHALE_STATE_PATH)
    if d is None:
        return False, "whale_state.json no existe o no parsea"
    age = age_minutes(d.get("updated_at"))
    if age is None:
        return False, "whale_state.json sin updated_at"
    if age > WHALE_MAX_AGE_MIN:
        return False, f"whale_state.json sin escribirse hace {age:.1f} min (daemon caído o colgado)"

    # NO se alerta por `synced: false` a secas. Con esta red los books se
    # desincronizan y recuperan cada pocos minutos (el stream @depth de
    # futuros conecta ~3 de cada 6 intentos), así que una muestra puntual
    # cae en un parpadeo con frecuencia y alertar por eso llenaría Telegram
    # de ruido — y una alerta que se ignora no sirve para nada. Lo que sí
    # importa es un book que NO logra recuperarse, que es la falla real que
    # dejó 44 horas de precio congelado.
    uptime_min = age_minutes(d.get("started_at"))
    stuck = []
    for name, m in (d.get("markets") or {}).items():
        if m.get("synced"):
            continue
        down_min = age_minutes(m.get("last_synced_at"))
        if down_min is None:
            # Nunca sincronizó desde que arrancó el daemon: normal si recién
            # arrancó, roto si lleva rato. Sin `started_at` (versión vieja del
            # listener) no hay forma de distinguirlo, así que no se alerta —
            # el chequeo de divergencia de precios cubre igual el caso grave.
            if uptime_min is not None and uptime_min > WHALE_STUCK_MIN:
                stuck.append(f"{name} nunca sincronizó en {uptime_min:.0f} min de uptime")
        elif down_min > WHALE_STUCK_MIN:
            stuck.append(f"{name} sin sincronizar hace {down_min:.0f} min")

    if stuck:
        return False, "; ".join(stuck)

    flapping = [n for n, m in (d.get("markets") or {}).items() if not m.get("synced")]
    if flapping:
        return True, f"OK, {age:.1f} min ({', '.join(flapping)} resincronizando, dentro de lo normal)"
    return True, f"OK, {age:.1f} min"


def check_price_divergence() -> tuple:
    """
    El chequeo que hubiera detectado el incidente real: no mira si cada
    collector individualmente "parece" sano, sino si todos están de acuerdo
    en qué precio es. Un book congelado sigue reportando `synced: true` y
    una edad de archivo baja (se re-escribe solo, con el precio viejo) — eso
    lo pasan los chequeos de arriba. Comparar contra el resto es lo que no
    se puede fingir sin que el número también esté mal.
    """
    prices = {}
    d = read_json_safe(LIQ_LEVELS_PATH)
    if d and d.get("price"):
        prices["liq"] = d["price"]
    d = read_json_safe(CYCLE_DATA_PATH)
    if d and (d.get("market") or {}).get("price"):
        prices["cycle"] = d["market"]["price"]
    d = read_json_safe(INFORME_DATA_PATH)
    if d and d.get("price"):
        prices["informe"] = d["price"]
    d = read_json_safe(WHALE_STATE_PATH)
    if d:
        for name, m in (d.get("markets") or {}).items():
            if m.get("mid_price"):
                prices[f"whale_{name}"] = m["mid_price"]

    if len(prices) < 2:
        return True, "no hay suficientes fuentes de precio para comparar"

    ref = median(prices.values())
    outliers = {
        k: v for k, v in prices.items()
        if abs(v / ref - 1) * 100 > PRICE_DIVERGENCE_PCT
    }
    if outliers:
        detail = ", ".join(f"{k}=${v:,.0f}" for k, v in outliers.items())
        return False, f"desvío >{PRICE_DIVERGENCE_PCT}% vs mediana ${ref:,.0f} — {detail}"
    return True, f"todas dentro de {PRICE_DIVERGENCE_PCT}% (mediana ${ref:,.0f}, {len(prices)} fuentes)"


def check_liq_listener() -> tuple:
    ok = is_service_active("liq-listener.service")
    return ok, "activo" if ok else "inactivo/caído"


def check_whale_listener() -> tuple:
    ok = is_service_active("whale-listener.service")
    return ok, "activo" if ok else "inactivo/caído"


def _ultima_linea(path: Path) -> Optional[str]:
    """Última línea no vacía de un archivo, leyendo sólo el final."""
    try:
        with path.open("rb") as fh:
            fh.seek(0, 2)
            tam = fh.tell()
            fh.seek(max(0, tam - 4096))
            lineas = [x for x in fh.read().decode("utf-8", "replace").splitlines() if x.strip()]
        return lineas[-1] if lineas else None
    except OSError:
        return None


def check_archivo_oi(base: Optional[Path] = None, ahora: Optional[datetime] = None) -> tuple:
    """
    El archivo del interés abierto (`oi_historico_<SYM>.jsonl`): ¿cada símbolo tiene una muestra reciente?
    Binance sólo retiene 29 días de OI de 5 min; lo que el archivo no guarda hoy no se puede recuperar mañana.
    """
    base = base or LIQ_DIR
    ahora = ahora or utc_now()
    archivos = sorted(base.glob("oi_historico_*.jsonl"))
    if not archivos:
        return False, "no hay archivos oi_historico_*.jsonl"
    viejos, edades, peso = [], [], 0
    for f in archivos:
        sym = f.stem.replace("oi_historico_", "")
        peso += f.stat().st_size
        try:
            t = json.loads(_ultima_linea(f) or "")["t"] / 1000
        except Exception:  # noqa: BLE001
            viejos.append(f"{sym} (ilegible)")
            continue
        edad_h = (ahora.timestamp() - t) / 3600
        edades.append(edad_h)
        if edad_h > ARCHIVO_OI_MAX_AGE_H:
            viejos.append(f"{sym} ({edad_h:.0f} h)")
    if viejos:
        return False, f"archivo de OI sin datos nuevos: {', '.join(viejos)}"
    return True, f"OK, {len(archivos)} símbolos, última muestra hace {min(edades):.1f}-{max(edades):.1f} h, {peso / 1e6:.1f} MB"


def check_archivo_pools(base: Optional[Path] = None, ahora: Optional[datetime] = None) -> tuple:
    """Las fotos de pools (`snapshots_pools/<SYM>/AAAAMMDDTHHMMZ.json.gz`): ¿la última de cada símbolo es reciente?"""
    base = (base or LIQ_DIR) / "snapshots_pools"
    ahora = ahora or utc_now()
    dirs = sorted(d for d in base.glob("*") if d.is_dir())
    if not dirs:
        return False, "no hay carpeta snapshots_pools con símbolos"
    viejos, edades, n, peso = [], [], 0, 0
    for d in dirs:
        fotos = sorted(d.glob("*.json.gz"))
        n += len(fotos)
        peso += sum(f.stat().st_size for f in fotos)
        if not fotos:
            viejos.append(f"{d.name} (sin fotos)")
            continue
        try:
            t = datetime.strptime(fotos[-1].name.split(".")[0], "%Y%m%dT%H%MZ").replace(tzinfo=timezone.utc)
        except ValueError:
            viejos.append(f"{d.name} (nombre ilegible)")
            continue
        edad_h = (ahora - t).total_seconds() / 3600
        edades.append(edad_h)
        if edad_h > ARCHIVO_POOLS_MAX_AGE_H:
            viejos.append(f"{d.name} ({edad_h:.0f} h)")
    if viejos:
        return False, f"fotos de pools sin novedades: {', '.join(viejos)}"
    return True, f"OK, {n} fotos, última hace {min(edades):.1f}-{max(edades):.1f} h, {peso / 1e6:.0f} MB"


def check_disco(base: Optional[Path] = None) -> tuple:
    """Espacio libre: los archivos de historia crecen para siempre (~0,8 GB por año)."""
    import shutil
    uso = shutil.disk_usage(base or HOME)
    libre = uso.free / 2**30
    if libre < DISCO_MIN_LIBRE_GB:
        return False, f"quedan {libre:.1f} GB libres (mínimo {DISCO_MIN_LIBRE_GB:.0f} GB)"
    return True, f"OK, {libre:.1f} GB libres ({uso.used / uso.total * 100:.0f}% usado)"


CHECKS = {
    "liq_collector": check_liq,
    "cycle_collector": check_cycle,
    "informe_collector": check_informe,
    "etf_flows": check_etf_flows,
    "whale_collector": check_whale,
    "price_divergence": check_price_divergence,
    "liq_listener": check_liq_listener,
    "whale_listener": check_whale_listener,
    "archivo_oi": check_archivo_oi,
    "archivo_pools": check_archivo_pools,
    "disco": check_disco,
}


# ============================================================================
# NOTIFICACIÓN — Telegram, reusando el bot que ya tiene OpenClaw configurado
# ============================================================================

def get_telegram_config() -> Optional[tuple]:
    cfg = read_json_safe(OPENCLAW_CONFIG_PATH)
    if not cfg:
        return None
    tg = (cfg.get("channels") or {}).get("telegram") or {}
    token = tg.get("botToken")
    allow_from = tg.get("allowFrom") or []
    if not token or not allow_from:
        return None
    return token, allow_from[0]


def send_telegram(text: str) -> None:
    creds = get_telegram_config()
    if not creds:
        logger.error("Sin config de Telegram (openclaw.json) — no se pudo avisar")
        return
    token, chat_id = creds
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text},
            timeout=10,
        )
        r.raise_for_status()
    except Exception as e:
        # El error de `requests` trae la URL completa, que incluye el token del bot: no va al log.
        import re
        logger.error("Falló el envío a Telegram: " + re.sub(r"bot\d{6,}:[A-Za-z0-9_-]{20,}", "bot<oculto>", str(e)))


# ============================================================================
# ORQUESTACIÓN — sólo avisa en transiciones, no en cada corrida
# ============================================================================

def load_state() -> dict:
    return read_json_safe(STATE_PATH) or {}


def save_state(state: dict) -> None:
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(tmp, STATE_PATH)


def run() -> None:
    prev_state = load_state()
    new_state = {}
    new_failures = []
    recoveries = []
    reminders = []

    now = utc_now()

    for name, fn in CHECKS.items():
        try:
            ok, detail = fn()
        except Exception as e:
            ok, detail = False, f"el chequeo mismo falló: {e}"

        prev = prev_state.get(name, {"failing": False, "since": None, "last_alerted": None})

        if ok:
            if prev["failing"]:
                recoveries.append((name, detail))
            new_state[name] = {"failing": False, "since": None, "last_alerted": None}
        else:
            if not prev["failing"]:
                new_failures.append((name, detail))
                new_state[name] = {"failing": True, "since": now.isoformat(), "last_alerted": now.isoformat()}
            else:
                last_alerted = prev.get("last_alerted")
                hours_since = (now - parse_iso(last_alerted)).total_seconds() / 3600 if last_alerted else 999
                if hours_since >= REMINDER_HOURS:
                    reminders.append((name, detail, prev.get("since")))
                    new_state[name] = {**prev, "last_alerted": now.isoformat()}
                else:
                    new_state[name] = prev

        logger.info(f"{name}: {'OK' if ok else 'FALLA'} — {detail}")

    save_state(new_state)

    if not (new_failures or recoveries or reminders):
        return

    lines = ["⚠️ Healthcheck del terminal"] if (new_failures or reminders) else ["✅ Healthcheck del terminal"]
    for name, detail in new_failures:
        lines.append(f"🔴 NUEVO: {name} — {detail}")
    for name, detail, since in reminders:
        since_h = (now - parse_iso(since)).total_seconds() / 3600 if since else None
        suffix = f" (roto hace {since_h:.0f}h)" if since_h else ""
        lines.append(f"🔴 SIGUE ROTO: {name} — {detail}{suffix}")
    for name, detail in recoveries:
        lines.append(f"🟢 RECUPERADO: {name} — {detail}")

    send_telegram("\n".join(lines))


if __name__ == "__main__":
    run()
