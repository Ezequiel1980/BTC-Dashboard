#!/usr/bin/env python3
"""
informe/collector.py - Informe matutino BTC: macro + on-chain + derivados.

Corre cada 1 hora (cron `0 * * * *`, hasta 2026-08-28 corría cada 3h). Escribe
informe/data.json, que informe/index.html renderiza como una página estilo
chat — no manda nada por WhatsApp/Telegram, es autohospedado en la misma VM,
mismo patrón que btc_cycle/.

Dos fuentes de granularidad diaria se cachean para no triplicar su consumo
de cuota al pasar de 8 a 24 corridas/día (ver ETF_CACHE_PATH y
newsflow.TRANSLATION_CACHE_PATH): ETF flows (SoSoValue, un valor por día) y
traducción de titulares (MyMemory, cuota gratuita anónima ya ajustada).

COT sigue evaluándose sólo los lunes (semanal, no cambia intradía), así que
corre hasta 24 veces ese día sin necesidad — no hace daño (CFTC/Socrata no
tiene un límite de cuota agresivo como bitcoin-data.com) pero es sabido, no
un descuido.

REUTILIZA en vez de duplicar: btc_cycle/collector.py ya corre cada 30 min y
ya trae precio, chg24h, funding, OI, on-chain (MVRV/Z/NUPL/RP), DVOL/putCall
y FRED básico (us10y/dxyProxy). Pedirlos de nuevo acá cargaría el doble a
APIs con cuota escasa — bitcoin-data.com en particular castiga fuerte
(10 req/hora, 15/día, lo aprendimos gastando la cuota en otra sesión). Este
collector sólo pide lo que btc_cycle NO tiene: long/short ratio, liquidez
neta de la Fed, Fear&Greed de ayer, flujos de ETF, y COT los lunes.

REGLAS DURAS DEL SPEC, aplicadas literalmente:
- Nunca inventar datos: cada fuente que falla marca su campo en None y
  aparece como "sin dato" en el render, nunca se rellena con un valor
  recordado o estimado.
- Verificar unidades antes de calcular Liquidez Neta. WALCL y WTREGEN vienen
  en MILLONES de USD, RRPONTSYD en MILES DE MILLONES — confirmado contra la
  API de FRED, no asumido. Si el resultado normalizado cae fuera de
  $4T-$8T, se marca sospechoso en vez de reportarse como bueno.
- Si 3+ fuentes fallan, el informe se marca DEGRADADO.
"""

import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

import requests

import newsflow

DATA_DIR = Path(os.path.expanduser(os.environ.get("INFORME_DATA_DIR", "~/informe-collector")))
OUTPUT_PATH = DATA_DIR / "data.json"
LOG_PATH = DATA_DIR / "collector.log"

# El .env con FRED_API_KEY ya existe para btc_cycle — se reutiliza el mismo
# archivo en vez de duplicar el secreto en dos lugares.
CYCLE_DATA_DIR = Path(os.path.expanduser(os.environ.get("BTC_CYCLE_DATA_DIR", "~/btc-cycle-collector")))
CYCLE_ENV_PATH = CYCLE_DATA_DIR / ".env"
CYCLE_DATA_PATH = CYCLE_DATA_DIR / "data.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(LOG_PATH, encoding="utf-8"), logging.StreamHandler()],
)
logger = logging.getLogger(__name__)

ART = ZoneInfo("America/Argentina/Buenos_Aires")

# Umbral de sanidad para Liquidez Neta: si el cálculo normalizado cae fuera
# de este rango, algo está mal en las unidades y hay que decirlo, no
# reportar un número falso con cara de confianza.
NET_LIQ_SANE_RANGE = (4.0, 8.0)  # billones de USD (trillions en inglés)


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


load_env_file(CYCLE_ENV_PATH)


def get_json(url: str, params: dict = None, timeout: int = 15, retries: int = 2) -> Optional[dict]:
    """GET con reintentos. Devuelve None (nunca lanza) si las dos intentonas
    fallan — regla dura #1: si una fuente falla, se marca 'sin dato' y sigue,
    nunca se inventa ni se cuelga el informe entero por una sola fuente."""
    last_err = None
    for attempt in range(retries + 1):
        try:
            r = requests.get(url, params=params, headers={"User-Agent": "informe-btc/1.0"}, timeout=timeout)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            last_err = e
            if attempt < retries:
                time.sleep(2)
    logger.warning(f"Fuente falló tras {retries + 1} intentos ({url}): {last_err}")
    return None


# ============================================================================
# Datos que YA trae btc_cycle/collector.py — se leen, no se vuelven a pedir
# ============================================================================

# Edad máxima aceptable del data.json de btc_cycle. Su cron corre cada 30
# min, así que 2h = 4 corridas perdidas seguidas: algo está roto de verdad,
# no es un hipo puntual.
CYCLE_MAX_AGE_MIN = 120


def load_cycle_data() -> tuple:
    """
    Devuelve (data, age_min). El chequeo de edad existe por una lección ya
    vivida en este proyecto: cuando el host Windows se suspende, la VM entera
    se pausa y los crons no corren — sin este chequeo, el informe reportaría
    precio y on-chain de hace días con cara de "ok (via btc_cycle)", que es
    exactamente lo que la regla dura #1 (nunca inventar datos) prohíbe. Un
    dato viejo presentado como fresco es un dato inventado.
    """
    if not CYCLE_DATA_PATH.exists():
        logger.warning(f"{CYCLE_DATA_PATH} no existe todavía (¿corrió btc_cycle al menos una vez?)")
        return {}, None
    try:
        data = json.loads(CYCLE_DATA_PATH.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning(f"No se pudo leer {CYCLE_DATA_PATH}: {e}")
        return {}, None

    age_min = None
    try:
        updated = datetime.fromisoformat(data.get("updatedAt", ""))
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        age_min = (datetime.now(timezone.utc) - updated).total_seconds() / 60
    except Exception:
        pass

    if age_min is not None and age_min > CYCLE_MAX_AGE_MIN:
        logger.warning(f"btc_cycle data.json tiene {age_min/60:.1f}h de antigüedad "
                        f"(umbral: {CYCLE_MAX_AGE_MIN} min) — se marca como desactualizado")
    return data, age_min


# ============================================================================
# 1. Long/Short ratio (Binance) — lo único de futuros que btc_cycle no trae
# ============================================================================

def get_spot_volume() -> Optional[dict]:
    """
    Volumen spot desde Coinbase Exchange (público, sin API key — verificado
    2026-08-25). No es todo el volumen spot del mercado (falta Binance,
    Kraken, etc.), pero Coinbase es la referencia más citada para "flujo
    institucional/US real" en contraste con el volumen apalancado de futuros
    que ya cubre la sección de Derivados — por eso se muestra aparte, no se
    suma a nada.
    """
    j = get_json("https://api.exchange.coinbase.com/products/BTC-USD/stats")
    if not j:
        return None
    return {"volume24h": float(j["volume"]), "volume30d": float(j["volume_30day"])}


def get_price_directo() -> Optional[dict]:
    """
    Precio y variación 24h pedidos a Binance, sin pasar por btc_cycle.

    Es el RESPALDO de lo que normalmente trae btc_cycle. Existe por un caso
    concreto (2026-10-15): el cron del informe corre en punto y el de
    btc_cycle también, así que el informe llegó a leer el data.json nueve
    segundos antes de que btc_cycle lo reescribiera. Con btc_cycle arrastrando
    un bloqueo previo de Binance, el precio quedó "sin dato" durante una hora
    entera — con el precio perfectamente disponible a un request de distancia.

    El precio es el dato del que cuelga media lectura del informe (la tesis,
    las zonas, el contexto). Que falte por un problema de orden entre dos
    crons es evitable.
    """
    j = get_json("https://fapi.binance.com/fapi/v1/ticker/24hr", {"symbol": "BTCUSDT"})
    if not j:
        return None
    try:
        return {
            "price": float(j["lastPrice"]),
            "chg24h": float(j["priceChangePercent"]) / 100,
        }
    except (KeyError, TypeError, ValueError):
        return None


def get_funding_directo() -> Optional[dict]:
    """Funding e interés abierto desde Binance. Mismo motivo que el precio."""
    prem = get_json("https://fapi.binance.com/fapi/v1/premiumIndex", {"symbol": "BTCUSDT"})
    oi = get_json("https://fapi.binance.com/fapi/v1/openInterest", {"symbol": "BTCUSDT"})
    if not prem:
        return None
    try:
        return {
            "fundingPct": float(prem["lastFundingRate"]),
            "oiBtc": float(oi["openInterest"]) if oi else None,
        }
    except (KeyError, TypeError, ValueError):
        return None


def get_long_short_ratio() -> Optional[dict]:
    j = get_json("https://fapi.binance.com/futures/data/globalLongShortAccountRatio",
                 {"symbol": "BTCUSDT", "period": "1d", "limit": 2})
    if not j:
        return None
    latest = j[-1]
    return {"longAccount": float(latest["longAccount"]), "shortAccount": float(latest["shortAccount"]),
            "ratio": float(latest["longShortRatio"])}


# ============================================================================
# 2. Liquidez Neta de la Fed: WALCL - WTREGEN - RRPONTSYD
# ============================================================================

def fred_series(series_id: str, key: str, limit: int = 2) -> list:
    """Últimas `limit` observaciones (más reciente primero), saltando "." que
    FRED usa para dato faltante."""
    j = get_json("https://api.stlouisfed.org/fred/series/observations", {
        "series_id": series_id, "sort_order": "desc", "limit": limit,
        "file_type": "json", "api_key": key,
    })
    if not j:
        return []
    out = []
    for obs in j.get("observations", []):
        if obs["value"] != ".":
            out.append({"date": obs["date"], "value": float(obs["value"])})
    return out


def get_net_liquidity(fred_key: Optional[str]) -> Optional[dict]:
    if not fred_key:
        return None

    # Unidades verificadas contra /fred/series (no asumidas): WALCL y
    # WTREGEN vienen en MILLONES de USD; RRPONTSYD en MILES DE MILLONES.
    # Todo se normaliza a billones (trillions) antes de operar.
    walcl = fred_series("WALCL", fred_key)
    wtregen = fred_series("WTREGEN", fred_key)
    # RRP es DIARIO mientras WALCL/WTREGEN son semanales. Para la dirección
    # "vs semana anterior" hace falta el RRP de la MISMA fecha que el WALCL
    # previo — usar el RRP de ayer contra el WALCL de la semana pasada
    # mezclaría deltas de escalas distintas. Hoy es inocuo (RRP ≈ 0) pero si
    # el RRP vuelve a los cientos de miles de millones, la dirección saldría
    # mal calculada en silencio. Por eso se piden 10 observaciones y se
    # alinea por fecha.
    rrp = fred_series("RRPONTSYD", fred_key, limit=10)
    if not (walcl and wtregen and rrp):
        return None

    def to_trillions_millones(obs):
        return obs["value"] / 1_000_000

    def to_trillions_billones(obs):
        return obs["value"] / 1_000

    walcl_t = to_trillions_millones(walcl[0])
    wtregen_t = to_trillions_millones(wtregen[0])
    rrp_t = to_trillions_billones(rrp[0])
    net_liq = walcl_t - wtregen_t - rrp_t

    sane = NET_LIQ_SANE_RANGE[0] <= net_liq <= NET_LIQ_SANE_RANGE[1]
    if not sane:
        logger.warning(f"Liquidez Neta fuera de rango sano: {net_liq:.2f}T "
                        f"(WALCL={walcl_t:.2f}T WTREGEN={wtregen_t:.2f}T RRP={rrp_t:.2f}T)")

    prev = None
    if len(walcl) > 1 and len(wtregen) > 1:
        prev_date = walcl[1]["date"]
        # rrp viene en orden descendente: el primero con fecha <= prev_date
        # es la observación diaria vigente en esa fecha.
        rrp_prev = next((o for o in rrp if o["date"] <= prev_date), None)
        if rrp_prev is not None:
            prev = (to_trillions_millones(walcl[1]) - to_trillions_millones(wtregen[1])
                    - to_trillions_billones(rrp_prev))

    direction = None
    if prev is not None:
        direction = "expandiendo" if net_liq > prev else ("contrayendo" if net_liq < prev else "estable")

    # Rezago real: WALCL/WTREGEN son semanales (miércoles), RRP es diario. La
    # fecha del dato más viejo es la que manda — reportarla es obligatorio
    # (regla dura #4), no un detalle opcional.
    as_of = min(walcl[0]["date"], wtregen[0]["date"], rrp[0]["date"])

    return {
        "value_t": round(net_liq, 3), "sane": sane, "direction": direction,
        "prev_t": round(prev, 3) if prev is not None else None,
        "as_of": as_of,
        "components": {"walcl_t": round(walcl_t, 3), "wtregen_t": round(wtregen_t, 3), "rrp_t": round(rrp_t, 3)},
    }


def get_fred_basic(fred_key: Optional[str]) -> Optional[dict]:
    """Fallback si btc_cycle no tiene us10y/dxyProxy frescos por algún motivo."""
    if not fred_key:
        return None
    us10y = fred_series("DGS10", fred_key, limit=1)
    dxy = fred_series("DTWEXBGS", fred_key, limit=1)
    return {
        "us10y": us10y[0]["value"] if us10y else None,
        "dxyProxy": dxy[0]["value"] if dxy else None,
    }


# ============================================================================
# 3. Fear & Greed (hoy + ayer + historial para el gráfico)
# ============================================================================

# Historial para el gráfico de sentimiento (pedido 2026-08-29, estilo
# CoinMarketCap). A diferencia de SoSoValue, alternative.me no tiene cuota
# agresiva conocida y devuelve todo el historial pedido en una sola
# llamada — no hace falta el cache diario que sí necesita el ETF; se pide
# fresco en cada corrida y se persiste tal cual, sin acumular entre
# corridas.
FNG_HISTORY_PATH = DATA_DIR / "fng_history.json"
FNG_HISTORY_DAYS = 180  # mismo horizonte que el historial de ETF


def _save_fng_history(rows: list) -> None:
    # timestamp de alternative.me es epoch en segundos, como string.
    history = [
        {"date": datetime.fromtimestamp(int(row["timestamp"]), tz=timezone.utc).strftime("%Y-%m-%d"),
         "value": int(row["value"])}
        for row in reversed(rows)  # la API los da más nuevo primero; el gráfico quiere ascendente
    ]
    try:
        FNG_HISTORY_PATH.write_text(json.dumps(history, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        logger.warning(f"No se pudo guardar fng_history.json: {e}")


def load_fng_history() -> list:
    try:
        raw = json.loads(FNG_HISTORY_PATH.read_text(encoding="utf-8"))
        return raw if isinstance(raw, list) else []
    except Exception:
        return []


def get_fear_greed_2d() -> Optional[dict]:
    j = get_json("https://api.alternative.me/fng/", {"limit": FNG_HISTORY_DAYS})
    if not j or len(j.get("data", [])) < 2:
        return None
    data = j["data"]
    today, yesterday = data[0], data[1]
    _save_fng_history(data)
    return {
        "value": int(today["value"]), "label": today["value_classification"],
        "value_yesterday": int(yesterday["value"]),
    }


# ============================================================================
# 4. Flujos ETF (SoSoValue) — Farside quedó descartado: confirmado bloqueado
# por Cloudflare (403, "cf-mitigated: challenge") a cualquier fetch de
# servidor, no intermitente. SoSoValue tiene API oficial para esto y el
# usuario se registró para conseguir una key propia (2026-08-25).
#
# SOSOVALUE TAMBIÉN QUEDÓ BLOQUEADO POR CLOUDFLARE (confirmado 2026-10-22).
# Mismo síntoma exacto que tuvo Farside: cualquier request a api.sosovalue.xyz
# desde la IP de la VM —con la key válida, con o sin User-Agent de navegador,
# incluso a la raíz del dominio sin autenticar— devuelve un 403 con la
# página "Attention Required! | Cloudflare", nunca llega a la lógica de la
# API. No es la key (se probó explícitamente) ni un límite de cuota: es un
# bloqueo de IP o de red a nivel de Cloudflare, igual de persistente que el
# de Farside. Empezó en algún momento entre el 2026-10-08 (último dato que
# se consiguió) y el 2026-10-18 (primer 403 en los logs rotados).
#
# `get_etf_flows_cached` sirvió ese mismo dato del 08/10 durante 14 días
# bajo la fecha real pero el dashboard lo mostraba con el rótulo "hoy" sin
# avisar que estaba stale — healthcheck.py tampoco lo detectaba porque sólo
# miraba `generated_at` del archivo completo, que se reescribe cada hora
# pase lo que pase. Las dos cosas se corrigieron (healthcheck.py tiene
# `check_etf_flows` que mira la fecha DEL DATO, y el frontend muestra un
# aviso de "sin actualizar" en vez de "hoy" cuando el dato tiene más de 2
# días) pero NO hay arreglo de código para el bloqueo en sí: un challenge de
# Cloudflare no se resuelve con requests, necesita un navegador real
# ejecutando JS. Si esto vuelve a pasar, no hace falta re-diagnosticar —
# repetir las pruebas de arriba sólo confirma lo mismo. Opciones reales si
# hace falta retomar esto: un proxy residencial, o pedirle a SoSoValue por
# soporte que whiteliste la IP de la VM.
#
# REEMPLAZADO POR CRYPTOETF.TODAY (2026-10-22). No hay forma de código de
# resolver un bloqueo de Cloudflare — se buscó una fuente nueva. Probadas
# desde la VM antes de elegir: DefiLlama (el endpoint de ETFs es de pago),
# CoinGlass (no está bloqueada, pero sin plan pago —mínimo US$29/mes— no
# contesta nada), CryptoETF.today (responde limpio, sin Cloudflare,
# key gratis sin tarjeta). Es un desarrollador independiente y no una casa
# de datos establecida como SoSoValue —ver el aviso en el repo al elegirla—
# pero es la única fuente gratuita que efectivamente respondió.
# ============================================================================

CRYPTOETF_BASE_URL = "https://api.cryptoetf.today/api/v1"
CRYPTOETF_FLOWS_URL = f"{CRYPTOETF_BASE_URL}/flows/btc"
CRYPTOETF_FUNDS_URL = f"{CRYPTOETF_BASE_URL}/funds"

# "Sostenido" para la rama RISK-ON del spec: no un solo día positivo (podría
# ser ruido de una sola creación grande), sino mayoría de la última semana.
ETF_SOSTENIDO_DIAS_POSITIVOS_MIN = 5   # de los últimos 7

# Historial diario para el gráfico de flujos (pedido 2026-08-29, estilo
# trading-different/Farside). CryptoETF.today devuelve hasta 30 días en la
# MISMA llamada que se hace igual para el resumen de "hoy" — no hace falta
# pedir nada extra. Se persiste acumulando por fecha (no se pisa todo el
# archivo con lo que venga en cada respuesta) para no perder días viejos si
# alguna vez la ventana que devuelve la API se acorta.
ETF_HISTORY_PATH = DATA_DIR / "etf_history.json"
ETF_HISTORY_MAX_DAYS = 180  # ~6 meses, mismo default que el gráfico de referencia


def _update_etf_history(daily_rows: list) -> None:
    try:
        existing = json.loads(ETF_HISTORY_PATH.read_text(encoding="utf-8"))
        if not isinstance(existing, dict):
            existing = {}
    except Exception:
        existing = {}
    for row in daily_rows:
        existing[row["date"]] = row["totalNetInflow"]
    # Recorte por antigüedad, no por cantidad de entradas: si un día falta
    # (feriado, hipo de la API) no se corre la ventana de golpe.
    cutoff = (datetime.now(timezone.utc) - timedelta(days=ETF_HISTORY_MAX_DAYS)).strftime("%Y-%m-%d")
    trimmed = {d: v for d, v in existing.items() if d >= cutoff}
    try:
        ETF_HISTORY_PATH.write_text(json.dumps(trimmed, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        logger.warning(f"No se pudo guardar etf_history.json: {e}")


def load_etf_history() -> list:
    """Lista [{date, net_inflow_usd}] ordenada ascendente por fecha, para el
    gráfico. Vive aparte de etf_history.json en disco para que el resto de
    collect() no tenga que saber del formato interno del archivo."""
    try:
        raw = json.loads(ETF_HISTORY_PATH.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return []
    except Exception:
        return []
    return [{"date": d, "net_inflow_usd": raw[d]} for d in sorted(raw.keys())]


def get_etf_flows(key: Optional[str]) -> Optional[dict]:
    """
    Dos llamadas: /flows/btc (30 días de flujo diario) y /funds (AUM actual
    por fondo, de donde se saca la fila de BTC).

    EL ÚLTIMO DÍA DE LA RESPUESTA ES UN PLACEHOLDER, NO UN DATO
    -------------------------------------------------------------
    Verificado el 2026-10-22 mirando 31 días con su día de la semana: sábado
    y domingo dan 0 (correcto, no hay trading) pero un JUEVES —día hábil—
    también daba 0 mientras el resto de los días hábiles del mes tenían
    valores reales. La documentación de la API lo confirma: el dato de un
    día "aparece la mañana siguiente (UTC), antes de la apertura de EE.UU.".
    O sea que la entrada de HOY en la respuesta es un casillero vacío que
    se va a llenar recién mañana — tratarla como el dato del día repetiría,
    con otra forma, el mismo error de origen que tuvo SoSoValue: mostrar
    "hoy" algo que no es el dato de hoy.

    Fix: se descarta la última entrada si su fecha es la de hoy (UTC) y se
    usa la anterior como "la más reciente publicada". /funds trae la misma
    fecha en su propia respuesta (el AUM tiene el mismo retraso), así que
    no hace falta adivinar — se usa esa fecha como ancla y, si por algún
    motivo no coincidiera con el último día de /flows, se loguea para
    poder mirarlo en vez de mezclar dos fechas en el mismo resultado.
    """
    if not key:
        return None
    headers = {"Authorization": f"Bearer {key}"}
    try:
        r = requests.get(CRYPTOETF_FLOWS_URL, headers=headers, timeout=15)
        r.raise_for_status()
        dias = sorted((r.json().get("days") or []), key=lambda d: d["date"])
        if not dias:
            return None

        r2 = requests.get(CRYPTOETF_FUNDS_URL, headers=headers, timeout=15)
        r2.raise_for_status()
        fondos_btc = [a for a in (r2.json().get("assets") or [])
                     if a.get("symbol") == "BTC"]
        if not fondos_btc:
            raise RuntimeError("sin fila de BTC en /funds")
        aum = fondos_btc[0]

        hoy_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        completos = [d for d in dias if d["date"] != hoy_utc] or dias

        if completos[-1]["date"] != aum.get("date"):
            logger.warning(
                f"CryptoETF: /flows último día {completos[-1]['date']} no "
                f"coincide con /funds {aum.get('date')} — se usa igual el "
                f"de /flows, pero revisar si pasa seguido")

        # netFlowUsdM/totalNetAssetsUsdM vienen en millones; el resto del
        # informe trabaja en USD crudos (mismo convenio que tenía SoSoValue).
        historial = [{"date": d["date"], "totalNetInflow": d["netFlowUsdM"] * 1e6}
                    for d in completos]
        _update_etf_history(historial)

        last7 = historial[-7:]
        positive_days = sum(1 for row in last7 if row["totalNetInflow"] > 0)
        weekly_net = sum(row["totalNetInflow"] for row in last7)
        latest = historial[-1]

        return {
            "date": latest["date"],
            "daily_net_inflow_usd": latest["totalNetInflow"],
            "weekly_net_inflow_usd": weekly_net,
            "total_net_assets_usd": aum["totalNetAssetsUsdM"] * 1e6,
            "positive_days_last7": positive_days,
            "sostenido": positive_days >= ETF_SOSTENIDO_DIAS_POSITIVOS_MIN and weekly_net > 0,
        }
    except Exception as e:
        logger.warning(f"CryptoETF.today falló: {e}")
        return None


# Sin la complejidad de cache-por-fecha-del-dato que tenía SoSoValue: esa
# existía porque SoSoValue publicaba el valor de HOY con actualizaciones
# intradía, así que había que seguir reintentando durante el día sin repetir
# de más. CryptoETF.today no hace eso —el dato de hoy no existe hasta
# mañana, se descarta arriba— así que no hay nada que "esperar durante el
# día": alcanza con pedir fresco en cada corrida (el free tier permite 120
# req/min, el cron corre una vez por hora) y, si la fuente dice que revisó
# el valor del día anterior más tarde (algo que sí avisan que puede pasar),
# la próxima corrida lo trae solo. El cache queda nada más como respaldo
# ante un fallo de red: mejor servir el último dato bueno, con su fecha
# real, que "sin dato" por un hipo puntual.
ETF_CACHE_PATH = DATA_DIR / "etf_cache.json"


def get_etf_flows_cached(key: Optional[str]) -> Optional[dict]:
    fresh = get_etf_flows(key)
    if fresh is not None:
        try:
            ETF_CACHE_PATH.write_text(json.dumps({"data": fresh}, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            logger.warning(f"No se pudo guardar etf_cache.json: {e}")
        return fresh

    try:
        cached = json.loads(ETF_CACHE_PATH.read_text(encoding="utf-8"))
    except Exception:
        cached = None
    return cached.get("data") if cached else None


# ============================================================================
# 5. COT (CFTC, Traders in Financial Futures) — SÓLO LOS LUNES, semanal
# ============================================================================

COT_DATASET = "gpe5-46if"  # TFF Futures Only. OJO: 6dca-aqww (legacy) NO tiene "leveraged funds".


def get_cot_leveraged_funds() -> Optional[dict]:
    j = get_json(f"https://publicreporting.cftc.gov/resource/{COT_DATASET}.json", {
        "market_and_exchange_names": "BITCOIN - CHICAGO MERCANTILE EXCHANGE",
        "$order": "report_date_as_yyyy_mm_dd DESC",
        "$limit": 2,
    })
    if not j or len(j) < 1:
        return None

    def net(row):
        return int(row["lev_money_positions_long"]) - int(row["lev_money_positions_short"])

    latest = j[0]
    net_now = net(latest)
    net_prev = net(j[1]) if len(j) > 1 else None

    return {
        "net": net_now, "long": int(latest["lev_money_positions_long"]),
        "short": int(latest["lev_money_positions_short"]),
        "change_weekly": (net_now - net_prev) if net_prev is not None else None,
        "report_date": latest["report_date_as_yyyy_mm_dd"][:10],
    }


# ============================================================================
# Régimen y tesis — reglas del spec, aplicadas explícitamente
# ============================================================================

def classify_regime(d: dict) -> dict:
    """
    Cuatro capas: macro, on-chain, derivados (datos duros) y newsflow. Las
    tres primeras, cada una bajista/alcista/neutral con un criterio explícito
    (el spec da la fórmula general, no la definición exacta de "capa
    bajista" — se fija acá para que sea auditable y no una caja negra):

    - MACRO bajista: liquidez neta contrayendo.
    - ON-CHAIN bajista: precio bajo el Realized Price, o NUPL < 0.
    - DERIVADOS bajista: funding negativo, o Put/Call > 1 (miedo).

    RISK-OFF si se cumple la combinación fuerte del spec (liquidez
    contrayendo + (funding negativo o F&G<30) + precio bajo RP) O si 2 de
    las 3 capas DURAS están bajistas. RISK-ON si liquidez expande + ETF
    positivo sostenido + NUPL saliendo de capitulación — las tres patas
    confirmables desde 2026-08-25 (ETF vía SoSoValue; antes Farside estaba
    bloqueado y esta rama nunca podía completarse).

    NEWSFLOW (4ª capa) NUNCA determina el régimen por sí solo — regla dura
    del spec. Se implementa literal: sólo puede actuar quando ya hay 1 capa
    dura bajista (un caso borderline, ni RISK-OFF ni limpiamente NEUTRAL) y
    el newsflow es HAWKISH, para TIPEAR ese borderline a RISK-OFF. Con 0
    capas duras bajistas, newsflow jamás empuja a RISK-OFF por sí mismo —
    aunque sea HAWKISH unánime. Mismo criterio, más débil, del lado RISK-ON:
    nunca sustituye al ETF que falta, sólo se anota como contexto.
    """
    macro = d.get("net_liquidity") or {}
    onchain = d.get("onchain") or {}
    derivs = d.get("derivs") or {}
    fng = d.get("fng") or {}
    price = d.get("price")

    macro_bear = macro.get("direction") == "contrayendo"
    macro_known = macro.get("direction") is not None

    rp = onchain.get("realizedPrice")
    nupl = onchain.get("nupl")
    onchain_bear = (rp is not None and price is not None and price < rp) or (nupl is not None and nupl < 0)
    onchain_known = rp is not None or nupl is not None

    funding = derivs.get("fundingPct")
    put_call = derivs.get("putCall")
    derivs_bear = (funding is not None and funding < 0) or (put_call is not None and put_call > 1)
    derivs_known = funding is not None or put_call is not None

    bearish_layers = sum([macro_bear, onchain_bear, derivs_bear])
    known_layers = sum([macro_known, onchain_known, derivs_known])

    strong_risk_off = (
        macro_bear
        and ((funding is not None and funding < 0) or (fng.get("value") is not None and fng["value"] < 30))
        and (rp is not None and price is not None and price < rp)
    )

    # RISK-ON del spec: liquidez expandiendo + ETF sostenido + NUPL saliendo
    # de capitulación. Con SoSoValue ya se puede confirmar la pata que antes
    # faltaba (Farside bloqueado) — "sostenido" es explícito y auditable:
    # ver ETF_SOSTENIDO_DIAS_POSITIVOS_MIN en get_etf_flows(), no un solo
    # día positivo (podría ser ruido de una creación grande puntual).
    etf = d.get("etf_flows")
    nupl_saliendo_capitulacion = nupl is not None and -0.1 < nupl < 0.25  # saliendo de <0, todavía no eufórico
    macro_expandiendo = macro.get("direction") == "expandiendo"
    risk_on_parcial = macro_expandiendo and nupl_saliendo_capitulacion

    nf = d.get("newsflow") or {}
    nf_balance = nf.get("balance")
    nf_confirmed_off = False  # sólo True si newsflow de verdad tipeó un borderline

    if known_layers < 2:
        regime = "INDETERMINADO"
        note = "faltan demasiadas fuentes para clasificar el régimen con confianza."
    elif strong_risk_off or bearish_layers >= 2:
        regime = "RISK-OFF"
        note = f"{bearish_layers}/{known_layers} capas duras evaluadas en bajista."
    elif bearish_layers == 1 and nf_balance == "HAWKISH":
        # El único caso en que newsflow pesa en la decisión: ya había 1 capa
        # dura bajista (borderline real, no un NEUTRAL limpio) y el newsflow
        # confirma esa dirección. Nunca dispara con 0 capas duras bajistas,
        # sin importar cuán hawkish sea el newsflow — así se cumple "nunca
        # determina el régimen por sí solo" de forma literal, no como frase.
        regime = "RISK-OFF"
        note = f"1/{known_layers} capa dura bajista + newsflow HAWKISH confirma → RISK-OFF."
        nf_confirmed_off = True
    elif risk_on_parcial and etf is not None and etf["sostenido"]:
        regime = "RISK-ON"
        note = (f"liquidez expandiendo + NUPL saliendo de capitulación + ETF con flujo sostenido "
                f"({etf['positive_days_last7']}/7 días positivos, +${etf['weekly_net_inflow_usd']/1e6:,.0f}M "
                f"en la semana) → combo completo de RISK-ON.")
    elif risk_on_parcial and etf is not None and not etf["sostenido"]:
        regime = "NEUTRAL"
        note = (f"liquidez expandiendo y NUPL saliendo de capitulación, pero los flujos de ETF NO confirman "
                f"({etf['positive_days_last7']}/7 días positivos) — no se declara RISK-ON.")
    elif risk_on_parcial and etf is None:
        regime = "NEUTRAL"
        note = "liquidez expandiendo y NUPL saliendo de capitulación, pero RISK-ON pleno requiere flujos de ETF sostenidos — sin dato (falló SoSoValue). No se declara RISK-ON con esa pata coja."
        if nf_balance == "DOVISH":
            note += " Newsflow DOVISH acompaña, pero no reemplaza al dato de ETF que falta."
    elif bearish_layers == 0 and known_layers >= 2:
        regime = "NEUTRAL"
        note = "ninguna capa dura evaluada es bajista, pero tampoco se confirma el combo completo de RISK-ON."
    else:
        regime = "NEUTRAL"
        note = "señales mixtas entre capas duras."

    if nf_balance and nf_balance not in ("SIN DATO", "SIN SEÑAL") and not nf_confirmed_off:
        note += f" (newsflow: {nf_balance}, no alteró el régimen — sólo confirma/duda con capas duras ya inclinadas)"

    return {"regime": regime, "note": note, "bearish_layers": bearish_layers, "known_layers": known_layers,
            "newsflow_balance": nf_balance, "newsflow_tipped_regime": nf_confirmed_off}


def classify_tesis(d: dict, regime: dict) -> dict:
    """
    Tesis del usuario: piso de ciclo $40k-$50k, short abierto. Esto NO es una
    recomendación de trade (regla dura #3) — es una lectura de si la
    evidencia de hoy tensiona o sostiene esa tesis específica.

    `newsflow_note` es deliberadamente un campo APARTE de `status`: regla
    dura #7 del spec prohíbe cambiar el estado de la tesis sólo por
    newsflow sin confirmación en precio/datos. `status` de acá abajo nunca
    lee `d.get("newsflow")` — así la separación es estructural, no una
    promesa que se pueda romper por accidente en un cambio futuro.
    """
    price = d.get("price")
    onchain = d.get("onchain") or {}
    nupl = onchain.get("nupl")

    if price is None:
        return {"status": "SIN DATO", "note": "falta el precio, no se puede evaluar la tesis."}

    # La tesis es de PISO ($40-50k). Un régimen RISK-ON sostenido con NUPL
    # subiendo y precio muy por encima de esa banda es lo que la pondría en
    # duda; un RISK-OFF con precio cayendo hacia la banda la refuerza.
    far_above_band = price > 60000  # bien lejos de $40-50k

    if regime["regime"] == "RISK-OFF":
        status = "VIGENTE"
        note = "el régimen de hoy es RISK-OFF — consistente con la tesis de piso todavía no alcanzado."
    elif regime["regime"] == "RISK-ON" and far_above_band and nupl is not None and nupl > 0.5:
        status = "EN DUDA"
        note = (f"precio (${price:,.0f}) muy por encima de la banda $40-50k con RISK-ON confirmado "
                f"y NUPL {nupl:.2f} en zona de creencia/euforia — vale la pena revisar la tesis.")
    elif far_above_band:
        status = "EN DUDA"
        note = f"precio (${price:,.0f}) está lejos de la banda $40-50k; sin RISK-OFF claro que lo sostenga."
    else:
        status = "VIGENTE"
        note = "sin señales que la contradigan hoy."

    nf = d.get("newsflow") or {}
    return {"status": status, "note": note, "newsflow_note": nf.get("thesis_note")}


# ============================================================================
# Orquestación
# ============================================================================

def save_json_atomic(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


HISTORY_PATH = DATA_DIR / "history.jsonl"


def append_history(d: dict) -> None:
    """
    Una línea compacta por corrida, APPEND — data.json se pisa en cada
    corrida y sin esto no queda registro de nada. La lección central de toda
    la semana de auditoría fue que cada señal de esta plataforma que se pudo
    testear contra datos históricos resultó no superar al azar — y la única
    razón por la que se PUDO testear es que había historia guardada. El
    régimen RISK-ON/OFF/NEUTRAL que este informe emite 8 veces por día es
    una señal más: sin acumular sus emisiones con los valores que las
    justificaron, dentro de seis meses va a ser imposible preguntarle a
    signal_test.py si significó algo. Esto es la materia prima de ese test
    futuro. No se rota (history.jsonl no matchea *.log a propósito): a ~8
    líneas/día son ~350 KB/año, un costo irrelevante contra su valor.
    """
    etf = d.get("etf_flows") or {}
    nl = d.get("net_liquidity") or {}
    row = {
        "ts": d["generated_at"],
        "price": d.get("price"),
        "funding_pct": (d.get("funding") or {}).get("fundingPct"),
        "oi_btc": (d.get("funding") or {}).get("oiBtc"),
        "ls_ratio": (d.get("long_short") or {}).get("ratio"),
        "spot_vol_24h": (d.get("spot_volume") or {}).get("volume24h"),
        "net_liq_t": nl.get("value_t"),
        "net_liq_dir": nl.get("direction"),
        "us10y": (d.get("macro") or {}).get("us10y"),
        "dxy": (d.get("macro") or {}).get("dxyProxy"),
        "mvrv_z": (d.get("onchain") or {}).get("mvrvZ"),
        "nupl": (d.get("onchain") or {}).get("nupl"),
        "realized_price": (d.get("onchain") or {}).get("realizedPrice"),
        "dvol": (d.get("derivs") or {}).get("dvol"),
        "put_call": (d.get("derivs") or {}).get("putCall"),
        "fng": (d.get("fng") or {}).get("value"),
        "etf_daily_usd": etf.get("daily_net_inflow_usd"),
        "etf_pos_days_7": etf.get("positive_days_last7"),
        "etf_sostenido": etf.get("sostenido"),
        "nf_balance": (d.get("newsflow") or {}).get("balance"),
        "regime": (d.get("regime") or {}).get("regime"),
        "bearish_layers": (d.get("regime") or {}).get("bearish_layers"),
        "tesis": (d.get("tesis") or {}).get("status"),
        "degraded": d.get("degraded"),
    }
    try:
        with open(HISTORY_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception as e:
        logger.warning(f"No se pudo escribir history.jsonl: {e}")


def collect() -> None:
    logger.info("=" * 60)
    logger.info("Iniciando informe matutino BTC")

    now_art = datetime.now(ART)
    cycle, cycle_age_min = load_cycle_data()
    cycle_stale = cycle_age_min is not None and cycle_age_min > CYCLE_MAX_AGE_MIN

    # La etiqueta de fuente para todo lo que viene de btc_cycle: si el dato
    # está viejo, se muestra viejo — nunca "ok". El dato igual se publica
    # (transparencia: se ve el valor Y su edad), pero cuenta como faltante
    # para el flag de INFORME DEGRADADO.
    def cycle_label(has_value: bool) -> str:
        if not has_value:
            return "sin dato"
        if cycle_stale:
            return f"desactualizado (btc_cycle no corre hace {cycle_age_min/60:.1f}h)"
        return "ok (via btc_cycle)"

    fred_key = os.environ.get("FRED_API_KEY")

    d = {"generated_at": datetime.now(timezone.utc).isoformat(), "date_art": now_art.strftime("%Y-%m-%d"),
         "cycle_age_min": round(cycle_age_min, 1) if cycle_age_min is not None else None,
         "sources": {}}

    def safe(key, fn):
        try:
            val = fn()
            d[key] = val
            d["sources"][key] = "ok" if val is not None else "sin dato"
        except Exception as e:
            d[key] = None
            d["sources"][key] = f"error: {e}"
            logger.warning(f"'{key}' falló: {e}")

    # --- Reutilizado de btc_cycle (no se vuelve a pedir) ---
    market = cycle.get("market") or {}
    futures = cycle.get("futures") or {}
    onchain_c = cycle.get("onchain") or {}
    derivs_c = cycle.get("derivs") or {}
    macro_c = cycle.get("macro") or {}

    # Precio: de btc_cycle si lo tiene fresco; si no, directo de Binance.
    # El respaldo NO maquilla el origen: la fuente dice de dónde salió, para
    # que un dato de respaldo nunca se lea como si viniera del ciclo normal.
    if market.get("price") is not None and cycle_label(True) == "ok (via btc_cycle)":
        d["price"] = market.get("price")
        d["chg24h"] = market.get("chg24h")
        d["sources"]["price"] = cycle_label(True)
    else:
        respaldo = get_price_directo()
        if respaldo:
            d["price"] = respaldo["price"]
            d["chg24h"] = respaldo["chg24h"]
            d["sources"]["price"] = "ok (respaldo directo de Binance)"
            logger.info("precio tomado del respaldo directo (btc_cycle no lo tenía fresco)")
        else:
            d["price"] = market.get("price")
            d["chg24h"] = market.get("chg24h")
            d["sources"]["price"] = cycle_label(market.get("price") is not None)

    if futures.get("fundingPct") is not None and cycle_label(True) == "ok (via btc_cycle)":
        d["funding"] = {"fundingPct": futures.get("fundingPct"), "oiBtc": futures.get("oiBtc")}
        d["sources"]["funding"] = cycle_label(True)
    else:
        respaldo_f = get_funding_directo()
        if respaldo_f:
            d["funding"] = respaldo_f
            d["sources"]["funding"] = "ok (respaldo directo de Binance)"
        else:
            d["funding"] = {"fundingPct": futures.get("fundingPct"), "oiBtc": futures.get("oiBtc")}
            d["sources"]["funding"] = cycle_label(futures.get("fundingPct") is not None)

    d["onchain"] = {"mvrvZ": onchain_c.get("z"), "nupl": onchain_c.get("nupl"),
                     "realizedPrice": onchain_c.get("realizedPrice"),
                     "manual": onchain_c.get("manualDate") is not None}
    d["sources"]["onchain"] = cycle_label(onchain_c.get("nupl") is not None)

    d["derivs"] = {"dvol": derivs_c.get("dvol"), "putCall": derivs_c.get("putCall"),
                    "fundingPct": futures.get("fundingPct")}
    d["sources"]["derivs"] = cycle_label(derivs_c.get("dvol") is not None)

    # --- Nuevo, pedido acá ---
    safe("long_short", get_long_short_ratio)
    safe("spot_volume", get_spot_volume)
    safe("net_liquidity", lambda: get_net_liquidity(fred_key))
    safe("fng", get_fear_greed_2d)
    safe("etf_flows", lambda: get_etf_flows_cached(os.environ.get("CRYPTOETF_API_KEY")))

    # Historiales para los gráficos del render — se cargan de disco siempre
    # (no dependen de que la corrida de HOY haya tenido éxito): un hipo
    # puntual en una fuente no debe vaciar meses de historial ya guardado.
    d["etf_history"] = load_etf_history()
    d["fng_history"] = load_fng_history()

    # Fallback si por algún motivo btc_cycle no tiene us10y/dxy frescos (o
    # los tiene viejos). La entrada de sources es SIEMPRE "macro" — antes el
    # camino de fallback registraba "macro_fallback" y dejaba "macro" sin
    # entrada, así que el footer de fuentes mostraba una clave interna cruda
    # y el conteo de degradación contaba una fuente fantasma.
    if cycle_stale or macro_c.get("us10y") is None or macro_c.get("dxyProxy") is None:
        try:
            fb = get_fred_basic(fred_key) or {}
        except Exception as e:
            logger.warning(f"macro fallback falló: {e}")
            fb = {}
        d["macro"] = {"us10y": fb.get("us10y") if cycle_stale else (macro_c.get("us10y") or fb.get("us10y")),
                       "dxyProxy": fb.get("dxyProxy") if cycle_stale else (macro_c.get("dxyProxy") or fb.get("dxyProxy"))}
        has_any = d["macro"]["us10y"] is not None or d["macro"]["dxyProxy"] is not None
        d["sources"]["macro"] = "ok (directo de FRED)" if has_any else "sin dato"
    else:
        d["macro"] = {"us10y": macro_c.get("us10y"), "dxyProxy": macro_c.get("dxyProxy")}
        d["sources"]["macro"] = "ok (via btc_cycle)"

    # Módulo 8: newsflow político-monetario. safe() ya cubre "una fuente
    # falla y el informe sigue"; acá adentro newsflow.get_newsflow() aplica
    # lo mismo por cada uno de sus 5 feeds internos (nunca lanza, degrada a
    # lista vacía por feed). Va ANTES de classify_regime/classify_tesis:
    # ambas leen d["newsflow"] para la regla de "confirma, no decide".
    safe("newsflow", newsflow.get_newsflow)

    # COT sólo los lunes (hora de Argentina, coincide con la corrida de las 08:00 ART)
    if now_art.weekday() == 0:  # lunes
        safe("cot", get_cot_leveraged_funds)
    else:
        d["cot"] = None
        d["sources"]["cot"] = "no aplica hoy (sólo lunes)"

    if cycle_stale:
        # Con precio/on-chain/derivados viejos no se clasifica nada: un
        # régimen calculado sobre datos de hace horas es una afirmación
        # inventada con cara de análisis. Los valores igual se publican
        # (con su etiqueta de edad), pero el veredicto se abstiene.
        age_h = cycle_age_min / 60
        d["regime"] = {"regime": "INDETERMINADO",
                        "note": f"los datos base tienen {age_h:.1f}h de antigüedad (btc_cycle no está corriendo) — no se clasifica régimen con datos viejos.",
                        "bearish_layers": 0, "known_layers": 0,
                        "newsflow_balance": (d.get("newsflow") or {}).get("balance"),
                        "newsflow_tipped_regime": False}
        d["tesis"] = {"status": "SIN DATO",
                       "note": f"sin precio fresco ({age_h:.1f}h de rezago) no se evalúa la tesis.",
                       "newsflow_note": (d.get("newsflow") or {}).get("thesis_note")}
    else:
        d["regime"] = classify_regime(d)
        d["tesis"] = classify_tesis(d, d["regime"])

    def source_bad(v):
        return v == "sin dato" or (isinstance(v, str) and (v.startswith("error") or v.startswith("desactualizado")))

    failed_or_missing = sum(1 for v in d["sources"].values() if source_bad(v))
    d["degraded"] = failed_or_missing >= 3
    d["missing_sources"] = [k for k, v in d["sources"].items() if source_bad(v)]

    save_json_atomic(OUTPUT_PATH, d)
    append_history(d)
    logger.info(f"Output guardado en {OUTPUT_PATH}. Régimen: {d['regime']['regime']}. "
                f"Degradado: {d['degraded']}. Fuentes: {d['sources']}")


if __name__ == "__main__":
    try:
        collect()
    except Exception as e:
        logger.exception(f"Error fatal: {e}")
        raise SystemExit(1)
