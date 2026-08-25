#!/usr/bin/env python3
"""
informe/collector.py - Informe matutino BTC: macro + on-chain + derivados.

Corre cada 3 horas (cron en horas UTC 11,14,17,20,23,2,5,8 — anclado a las
08:00 America/Argentina/Buenos_Aires y sumando de a 3h desde ahí, sin DST así
que el offset es fijo). Escribe informe/data.json, que informe/index.html
renderiza como una página estilo chat — no manda nada por WhatsApp/Telegram,
es autohospedado en la misma VM, mismo patrón que btc_cycle/.

COT sigue evaluándose sólo los lunes (semanal, no cambia intradía), así que
corre hasta 8 veces ese día sin necesidad — no hace daño (CFTC/Socrata no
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

def load_cycle_data() -> dict:
    if not CYCLE_DATA_PATH.exists():
        logger.warning(f"{CYCLE_DATA_PATH} no existe todavía (¿corrió btc_cycle al menos una vez?)")
        return {}
    try:
        return json.loads(CYCLE_DATA_PATH.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning(f"No se pudo leer {CYCLE_DATA_PATH}: {e}")
        return {}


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
    rrp = fred_series("RRPONTSYD", fred_key)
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
    if len(walcl) > 1 and len(wtregen) > 1 and len(rrp) > 1:
        prev = to_trillions_millones(walcl[1]) - to_trillions_millones(wtregen[1]) - to_trillions_billones(rrp[1])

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
# 3. Fear & Greed (hoy + ayer)
# ============================================================================

def get_fear_greed_2d() -> Optional[dict]:
    j = get_json("https://api.alternative.me/fng/", {"limit": 2})
    if not j or len(j.get("data", [])) < 2:
        return None
    today, yesterday = j["data"][0], j["data"][1]
    return {
        "value": int(today["value"]), "label": today["value_classification"],
        "value_yesterday": int(yesterday["value"]),
    }


# ============================================================================
# 4. Flujos ETF (SoSoValue) — Farside quedó descartado: confirmado bloqueado
# por Cloudflare (403, "cf-mitigated: challenge") a cualquier fetch de
# servidor, no intermitente. SoSoValue tiene API oficial para esto y el
# usuario se registró para conseguir una key propia (2026-08-25).
# ============================================================================

SOSOVALUE_URL = "https://api.sosovalue.xyz/openapi/v2/etf/historicalInflowChart"

# "Sostenido" para la rama RISK-ON del spec: no un solo día positivo (podría
# ser ruido de una sola creación grande), sino mayoría de la última semana.
ETF_SOSTENIDO_DIAS_POSITIVOS_MIN = 5   # de los últimos 7


def get_etf_flows(key: Optional[str]) -> Optional[dict]:
    """
    Verificado (2026-08-25) con key real: POST, header x-soso-api-key,
    body {"type": "us-btc-spot"}. Devuelve hasta 300 días, orden DESCENDENTE
    (data[0] es el más reciente) — ojo si algún día cambia el orden, romper
    silencioso ahí sería devolver el día equivocado como "hoy".
    """
    if not key:
        return None
    try:
        r = requests.post(SOSOVALUE_URL, headers={"x-soso-api-key": key},
                           json={"type": "us-btc-spot"}, timeout=15)
        r.raise_for_status()
        j = r.json()
        if j.get("code") != 0:
            raise RuntimeError(f"SoSoValue code={j.get('code')} msg={j.get('msg')}")
        data = j.get("data") or []
        if not data:
            return None

        last7 = data[:7]
        positive_days = sum(1 for row in last7 if row["totalNetInflow"] > 0)
        weekly_net = sum(row["totalNetInflow"] for row in last7)
        latest = data[0]

        return {
            "date": latest["date"],
            "daily_net_inflow_usd": latest["totalNetInflow"],
            "weekly_net_inflow_usd": weekly_net,
            "total_net_assets_usd": latest["totalNetAssets"],
            "positive_days_last7": positive_days,
            "sostenido": positive_days >= ETF_SOSTENIDO_DIAS_POSITIVOS_MIN and weekly_net > 0,
        }
    except Exception as e:
        logger.warning(f"SoSoValue falló: {e}")
        return None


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
    positivo sostenido + NUPL saliendo de capitulación (ninguna de las dos
    primeras condiciones se puede confirmar hoy: ETF no tiene dato, así que
    RISK-ON fuerte no se puede declarar mientras Farside siga bloqueado — se
    documenta esa limitación en vez de forzar una conclusión con datos a medias).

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


def collect() -> None:
    logger.info("=" * 60)
    logger.info("Iniciando informe matutino BTC")

    now_art = datetime.now(ART)
    cycle = load_cycle_data()
    fred_key = os.environ.get("FRED_API_KEY")

    d = {"generated_at": datetime.now(timezone.utc).isoformat(), "date_art": now_art.strftime("%Y-%m-%d"),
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

    d["price"] = market.get("price")
    d["chg24h"] = market.get("chg24h")
    d["sources"]["price"] = "ok (via btc_cycle)" if market.get("price") is not None else "sin dato"

    d["funding"] = {"fundingPct": futures.get("fundingPct"), "oiBtc": futures.get("oiBtc")}
    d["sources"]["funding"] = "ok (via btc_cycle)" if futures.get("fundingPct") is not None else "sin dato"

    d["onchain"] = {"mvrvZ": onchain_c.get("z"), "nupl": onchain_c.get("nupl"),
                     "realizedPrice": onchain_c.get("realizedPrice"),
                     "manual": onchain_c.get("manualDate") is not None}
    d["sources"]["onchain"] = "ok (via btc_cycle)" if onchain_c.get("nupl") is not None else "sin dato"

    d["derivs"] = {"dvol": derivs_c.get("dvol"), "putCall": derivs_c.get("putCall"),
                    "fundingPct": futures.get("fundingPct")}
    d["sources"]["derivs"] = "ok (via btc_cycle)" if derivs_c.get("dvol") is not None else "sin dato"

    # --- Nuevo, pedido acá ---
    safe("long_short", get_long_short_ratio)
    safe("spot_volume", get_spot_volume)
    safe("net_liquidity", lambda: get_net_liquidity(fred_key))
    safe("fng", get_fear_greed_2d)
    safe("etf_flows", lambda: get_etf_flows(os.environ.get("SOSOVALUE_API_KEY")))

    # Fallback si por algún motivo btc_cycle no tiene us10y/dxy frescos.
    if macro_c.get("us10y") is None or macro_c.get("dxyProxy") is None:
        safe("macro_fallback", lambda: get_fred_basic(fred_key))
        fb = d.pop("macro_fallback", None) or {}
        d["macro"] = {"us10y": macro_c.get("us10y") or fb.get("us10y"),
                       "dxyProxy": macro_c.get("dxyProxy") or fb.get("dxyProxy")}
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

    d["regime"] = classify_regime(d)
    d["tesis"] = classify_tesis(d, d["regime"])

    failed = sum(1 for v in d["sources"].values() if isinstance(v, str) and v.startswith("error"))
    missing = sum(1 for v in d["sources"].values() if v == "sin dato")
    d["degraded"] = (failed + missing) >= 3
    d["missing_sources"] = [k for k, v in d["sources"].items()
                             if v == "sin dato" or (isinstance(v, str) and v.startswith("error"))]

    save_json_atomic(OUTPUT_PATH, d)
    logger.info(f"Output guardado en {OUTPUT_PATH}. Régimen: {d['regime']['regime']}. "
                f"Degradado: {d['degraded']}. Fuentes: {d['sources']}")


if __name__ == "__main__":
    try:
        collect()
    except Exception as e:
        logger.exception(f"Error fatal: {e}")
        raise SystemExit(1)
