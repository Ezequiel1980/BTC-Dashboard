#!/usr/bin/env python3
"""
informe/newsflow.py - Módulo 8: newsflow político-monetario.

Google News RSS (por figura) + Fed press releases oficiales, filtrado,
deduplicado y clasificado. Nada de esto llama a un LLM: se evaluó (2026-08-24)
si había una API key de Anthropic reutilizable en la VM vía OpenClaw y no
había ninguna extraíble de forma limpia — reusar la sesión de otra
aplicación para una tarea no relacionada habría sido mezclar cosas que no
deberían mezclarse. En su lugar, un clasificador determinístico por
keywords, que de hecho implementa la "regla de humildad" del spec de forma
literal: sin match claro, cae en NEUTRAL. Auditable, sin costo, sin una
dependencia de red más de la que ya tiene este script.

REGLA DE HUMILDAD, aplicada en el diseño: se trabaja sólo con TITULARES.
Ninguna función acá "interpreta" un titular más allá de buscar patrones de
palabras — no hay inferencia de intención, no hay resumen que invente
matices que el titular no tiene.
"""

import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Optional
from urllib.parse import quote
from xml.etree import ElementTree

import requests

logger = logging.getLogger(__name__)

GOOGLE_NEWS_BASE = "https://news.google.com/rss/search"
FED_PRESS_URL = "https://www.federalreserve.gov/feeds/press_all.xml"

# Cada figura con su query. Trump ya viene acotado por tema en la query
# misma; Bessent y Warsh NO tienen filtro de tema en la URL que pide el
# spec (sólo "cuando: 1d"), así que cualquier mención suya en 24h entraría
# sin el filtro de impacto de mercado (regla de procesamiento #1) — se aplica
# ese filtro acá, a nivel de aplicación, para las 4 queries por igual.
FIGURES = {
    "Trump": '"Trump" (Fed OR rates OR tariffs OR bitcoin OR crypto OR dollar) when:1d',
    "Bessent": '"Scott Bessent" when:1d',
    "Warsh": '"Kevin Warsh" when:1d',
    "FOMC/Fed": 'FOMC OR "Federal Reserve" rates when:1d',
}

# Filtro de impacto de mercado (regla #1): política monetaria, fiscal,
# tarifas/comercio, regulación cripto, dólar. Todo lo demás (política
# electoral pura, escándalos, deportes que mencionan "crypto" de pasada) se
# descarta acá, sin importar de qué figura venga.
IMPACT_KEYWORDS = [
    "rate", "rates", "fomc", "fed ", "federal reserve", "powell", "warsh",
    "bessent", "yield", "inflation", "cpi", "pce", "qt", "qe", "balance sheet",
    "tariff", "trade war", "trade deal", "tax", "deficit", "treasury",
    "debt ceiling", "tga", "stimulus", "crypto", "bitcoin", "sec ", "cftc",
    "regulation", "dollar", "dxy", "currency",
]

# Ruido explícito a descartar aunque contenga alguna keyword de impacto
# (ej. "Trump golfs while..." mencionando "tariff" de pasada en un párrafo
# de color político, no en el titular central).
NOISE_PATTERNS = [
    "poll", "approval rating", "indictment", "lawsuit against", "divorce",
    "golf", "rally speech", "campaign", "endorse",
]

# Clasificación por keywords. Orden importa: se evalúa de arriba a abajo y
# se toma el primer match. HAWKISH/DOVISH son sobre política monetaria;
# RISK-ON/RISK-OFF cubren fiscal/comercio/regulación cripto, que no encajan
# en el eje hawkish-dovish pero sí tienen dirección de mercado clara.
CLASSIFY_RULES = [
    ("HAWKISH", [r"\brate hik", r"\bhawkish\b", r"\braise rates\b", r"\bhigher for longer\b",
                 r"\binflation (concern|risk|surg|jump)", r"\bdelay(ed)? rate cut",
                 r"\bpushes? back on (rate )?cuts?\b"]),
    ("DOVISH", [r"\brate cut", r"\bdovish\b", r"\bcut rates\b", r"\beasing\b", r"\bpause hikes?\b",
                r"\blower rates\b", r"\brate reduction\b", r"\bdovish pivot\b"]),
    ("RISK-OFF", [r"\btariff (hike|increase|escalat)", r"\btrade war\b", r"\bcrypto crackdown\b",
                   r"\bban(s|ned)? crypto\b", r"\bsec sues\b", r"\bnew sanctions\b",
                   r"\bcapital controls\b", r"\bdefault risk\b"]),
    ("RISK-ON", [r"\btariff (cut|reduc|rollback|pause|deal)", r"\btrade deal\b", r"\bcrypto[- ]friendly\b",
                  r"\bapproves? (bitcoin|crypto|etf)", r"\bdeal reached\b", r"\bstimulus package\b"]),
]


def _matches_any(text: str, patterns: list) -> bool:
    return any(re.search(p, text, re.IGNORECASE) for p in patterns)


def classify_headline(title: str) -> str:
    """Sin match claro -> NEUTRAL. Esto ES la regla de humildad del spec,
    no un caso especial: un titular ambiguo simplemente no matchea nada."""
    for tag, patterns in CLASSIFY_RULES:
        if _matches_any(title, patterns):
            return tag
    return "NEUTRAL"


def _clean_title(raw_title: str, is_google_news: bool) -> tuple:
    """Google News formatea 'Titular - Medio'. Se separa la fuente para
    mostrarla aparte y para que el filtro de keywords no la vea (evita falsos
    positivos por el nombre del medio)."""
    if is_google_news and " - " in raw_title:
        headline, source = raw_title.rsplit(" - ", 1)
        return headline.strip(), source.strip()
    return raw_title.strip(), "Federal Reserve"


def _normalize_for_dedup(headline: str) -> str:
    """Clave de deduplicación: minúsculas, sin puntuación, colapsando
    espacios. No es NLP — es sólo para agrupar el mismo titular repetido
    palabra por palabra por varios medios, que es el caso común."""
    h = re.sub(r"[^\w\s]", "", headline.lower())
    return re.sub(r"\s+", " ", h).strip()


MYMEMORY_URL = "https://api.mymemory.translated.net/get"

# Cache de traducciones en disco. Al pasar el cron de cada 3h a cada 1h
# (2026-08-28) los mismos titulares reaparecen en 3x más corridas dentro de
# su ventana de 24h — sin cache eso triplica el consumo de la cuota
# gratuita anónima de MyMemory, que ya estaba al límite con 8 corridas/día
# (ver comentario en translate_headline). Clave: titular normalizado
# (mismo criterio que el dedup), así "Fed cuts rates" y "Fed Cuts Rates"
# comparten entrada.
TRANSLATION_CACHE_PATH = Path(
    os.path.expanduser(os.environ.get("INFORME_DATA_DIR", "~/informe-collector"))
) / "translation_cache.json"
TRANSLATION_CACHE_MAX_AGE_DAYS = 3  # de sobra para la ventana de 24h de newsflow


def _load_translation_cache() -> dict:
    try:
        raw = json.loads(TRANSLATION_CACHE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}
    cutoff = datetime.now(timezone.utc) - timedelta(days=TRANSLATION_CACHE_MAX_AGE_DAYS)
    pruned = {}
    for key, entry in raw.items():
        try:
            if datetime.fromisoformat(entry["ts"]) >= cutoff:
                pruned[key] = entry
        except Exception:
            continue
    return pruned


def _save_translation_cache(cache: dict) -> None:
    try:
        TRANSLATION_CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        logger.warning(f"No se pudo guardar translation_cache.json: {e}")


def translate_headline_cached(text: str, cache: dict) -> str:
    """Envoltorio de translate_headline() con cache en disco por titular
    normalizado. `cache` se muta in-place (agrega la entrada nueva) para que
    el caller la persista una sola vez al final, no en cada titular."""
    key = _normalize_for_dedup(text)
    entry = cache.get(key)
    if entry is not None:
        return entry["es"]
    translated = translate_headline(text)
    cache[key] = {"es": translated, "ts": datetime.now(timezone.utc).isoformat()}
    return translated


def translate_headline(text: str) -> str:
    """
    Traduce un titular a español vía MyMemory (gratis, sin API key). Se
    traduce sólo acá, al final, DESPUÉS de filtrar y clasificar — todas las
    reglas de arriba (IMPACT_KEYWORDS, CLASSIFY_RULES) están escritas en
    inglés porque los titulares llegan en inglés; traducir antes rompería
    ese matching.

    Si falla, devuelve el titular original en inglés en vez de romper el
    item — perder la traducción no es perder el dato (regla dura #1: nunca
    inventar, y mostrar el original sigue siendo honesto).
    """
    try:
        r = requests.get(MYMEMORY_URL, params={"q": text, "langpair": "en|es"}, timeout=10)
        r.raise_for_status()
        j = r.json()
        translated = j.get("responseData", {}).get("translatedText")
        # MyMemory devuelve sus mensajes de error DENTRO de translatedText,
        # con HTTP 200 — el más grave es el de cuota agotada ("MYMEMORY
        # WARNING: YOU USED ALL AVAILABLE FREE TRANSLATIONS..."), que sin
        # este filtro se mostraría como si fuera el titular. Con 8 corridas
        # diarias × 5 titulares el informe está cerca del límite gratuito
        # anónimo, así que no es teórico: va a pasar.
        error_markers = ("MYMEMORY", "QUERY LENGTH LIMIT", "PLEASE SELECT", "INVALID LANGUAGE")
        if (not translated
                or any(m in translated.upper() for m in error_markers)
                or translated.strip().upper() == text.strip().upper()):
            return text
        return translated
    except Exception as e:
        logger.info(f"Traducción falló para '{text[:50]}...': {e}")
        return text


def fetch_rss(url: str, timeout: int = 15) -> list:
    """Devuelve [] en cualquier falla — una fuente de newsflow caída no
    puede tumbar el informe entero (regla dura #1 del spec, igual que el
    resto de las fuentes)."""
    try:
        r = requests.get(url, headers={"User-Agent": "informe-btc/1.0"}, timeout=timeout)
        r.raise_for_status()
        root = ElementTree.fromstring(r.content)
        return root.findall(".//item")
    except Exception as e:
        logger.warning(f"RSS falló ({url}): {e}")
        return []


def _parse_pubdate(item) -> Optional[datetime]:
    el = item.find("pubDate")
    if el is None or not el.text:
        return None
    try:
        dt = parsedate_to_datetime(el.text.strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def collect_items(figure: str, url: str, cutoff: datetime, is_google_news: bool = True) -> list:
    items = []
    for item in fetch_rss(url):
        title_el = item.find("title")
        if title_el is None or not title_el.text:
            continue
        pub = _parse_pubdate(item)
        if pub is None or pub < cutoff:
            continue

        headline, source = _clean_title(title_el.text, is_google_news)
        low = headline.lower()

        if _matches_any(low, NOISE_PATTERNS):
            continue
        if not _matches_any(low, IMPACT_KEYWORDS):
            continue

        link_el = item.find("link")
        items.append({
            "figure": figure, "headline": headline, "source": source,
            "pub_date": pub.isoformat(), "link": (link_el.text or "").strip() if link_el is not None else "",
            "tag": classify_headline(headline),
        })
    return items


def get_newsflow(hours: int = 24, max_items: int = 5) -> dict:
    """
    Orquesta las 5 fuentes (4 Google News + Fed oficial), filtra, dedupe,
    clasifica, ordena por impacto y recorta a `max_items`.

    'Impacto' para el ranking: los comunicados oficiales de la Fed pesan más
    que una nota de prensa sobre alguien hablando de la Fed (fuente primaria
    > cobertura secundaria), y dentro de eso, HAWKISH/DOVISH/RISK-ON/RISK-OFF
    pesan más que NEUTRAL (que por definición no aporta señal).
    """
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    all_items = []

    for figure, query in FIGURES.items():
        url = f"{GOOGLE_NEWS_BASE}?q={quote(query)}&hl=en-US&gl=US&ceid=US:en"
        all_items += collect_items(figure, url, cutoff, is_google_news=True)

    all_items += collect_items("Fed (oficial)", FED_PRESS_URL, cutoff, is_google_news=False)

    # Dedupe: mismo titular normalizado, se queda con el primero (más nuevo,
    # porque Google News ya los devuelve así) y se descartan las repeticiones
    # de otros medios cubriendo la misma declaración.
    seen = set()
    deduped = []
    for it in all_items:
        key = _normalize_for_dedup(it["headline"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(it)

    def impact_score(it):
        source_score = 2 if it["figure"] == "Fed (oficial)" else 0
        tag_score = 0 if it["tag"] == "NEUTRAL" else 1
        return source_score + tag_score

    deduped.sort(key=impact_score, reverse=True)

    # Tope de 2 items por figura. Motivado por un caso real (2026-08-24): la
    # escalada arancelaria con Canadá llenó los 5 lugares con la misma
    # historia desde ángulos distintos, todos Trump — el dedup por titular
    # exacto no agarra "misma declaración, distinta redacción" (regla #2 del
    # spec), y un solo evento terminó definiendo el balance completo. Sin
    # NLP no se puede clusterizar redacciones con confianza; el tope por
    # figura es el proxy honesto: fuerza diversidad de voces sin pretender
    # entender el contenido.
    top, per_figure = [], {}
    for it in deduped:
        if per_figure.get(it["figure"], 0) >= 2:
            continue
        top.append(it)
        per_figure[it["figure"]] = per_figure.get(it["figure"], 0) + 1
        if len(top) >= max_items:
            break

    # Traducción sólo de los finalistas (máx `max_items`, no los ~200
    # candidatos que se bajan) — no tiene sentido gastar llamadas al
    # traductor en titulares que ni se van a mostrar. Cacheada en disco: el
    # mismo titular reaparece en varias corridas dentro de su ventana de
    # 24h (más aún corriendo cada hora), y no tiene sentido re-traducirlo.
    translation_cache = _load_translation_cache()
    for it in top:
        it["headline_es"] = translate_headline_cached(it["headline"], translation_cache)
    _save_translation_cache(translation_cache)

    # Tensión Ejecutivo-Fed (regla de procesamiento #6): Trump/Bessent
    # empujando en una dirección y Warsh/Fed en la contraria, entre los items
    # seleccionados. Se mide sólo sobre tags direccionales (no NEUTRAL).
    exec_dir = [it["tag"] for it in top if it["figure"] in ("Trump", "Bessent") and it["tag"] != "NEUTRAL"]
    fed_dir = [it["tag"] for it in top if it["figure"] in ("Warsh", "FOMC/Fed", "Fed (oficial)") and it["tag"] != "NEUTRAL"]
    dovish_ish = {"DOVISH", "RISK-ON"}
    hawkish_ish = {"HAWKISH", "RISK-OFF"}
    exec_lean = "dovish" if any(t in dovish_ish for t in exec_dir) and not any(t in hawkish_ish for t in exec_dir) \
        else "hawkish" if any(t in hawkish_ish for t in exec_dir) and not any(t in dovish_ish for t in exec_dir) else None
    fed_lean = "dovish" if any(t in dovish_ish for t in fed_dir) and not any(t in hawkish_ish for t in fed_dir) \
        else "hawkish" if any(t in hawkish_ish for t in fed_dir) and not any(t in dovish_ish for t in fed_dir) else None
    tension = exec_lean is not None and fed_lean is not None and exec_lean != fed_lean

    # Balance general del set seleccionado (no de todo lo bajado: lo que se
    # muestra es lo que cuenta, por transparencia con el usuario).
    dovish_n = sum(1 for it in top if it["tag"] in dovish_ish)
    hawkish_n = sum(1 for it in top if it["tag"] in hawkish_ish)
    if dovish_n == 0 and hawkish_n == 0:
        balance = "SIN SEÑAL" if top else "SIN DATO"
    elif dovish_n > hawkish_n:
        balance = "DOVISH"
    elif hawkish_n > dovish_n:
        balance = "HAWKISH"
    else:
        balance = "MIXTO"

    # ¿El balance direccional sale de UNA sola figura? Con el tope de 2 por
    # figura ya no puede monopolizar los 5 lugares, pero 2 items de la misma
    # voz igual pueden decidir el balance. Se marca para que el lector (y la
    # nota de régimen) sepa que la "señal" tiene una sola fuente de origen.
    directional_figures = {it["figure"] for it in top if it["tag"] != "NEUTRAL"}
    balance_single_figure = balance in ("DOVISH", "HAWKISH") and len(directional_figures) == 1

    # Nota para la sección TESIS: sólo se arma si hay algo directamente
    # relevante a un giro dovish de la Fed (riesgo de invalidación de la
    # tesis) o una escalada de tarifas (refuerzo). Es informativa, NUNCA
    # cambia el status de la tesis (regla dura #7) — eso se hace en
    # collector.py leyendo sólo datos duros, sin mirar este campo.
    thesis_relevant = [it for it in top if it["figure"] in ("Warsh", "Fed (oficial)", "FOMC/Fed")
                        and it["tag"] in ("DOVISH", "HAWKISH")]
    thesis_note = None
    if thesis_relevant:
        it = thesis_relevant[0]
        if it["tag"] == "DOVISH":
            thesis_note = f"{it['figure']} con señal DOVISH hoy — vigilar, un giro dovish creíble tensiona la tesis de piso."
        else:
            thesis_note = f"{it['figure']} con señal HAWKISH hoy — consistente con la tesis, sin cambiarla por esto solo."

    return {
        "items": top,
        "balance": balance,
        "balance_single_figure": balance_single_figure,
        "tension_ejecutivo_fed": tension,
        "thesis_note": thesis_note,
        "total_candidates": len(deduped),
    }
