#!/usr/bin/env python3
"""
analisis_macro_plantilla.py — el análisis macro SEMANAL "con el código al volante": el código arma todo lo verificable y el modelo (opcional) sólo redacta frases cortas.

Por qué existe: probadas con el digest real del 2/12/2026, las dos LLM locales instaladas (qwen2.5:7b, deepseek-r1:8b) se contradecían, marcaban "sin dato" lo que sí estaba y predecían.
Con este diseño el modelo ya no decide nada: no elige estados, ni cifras, ni escenarios.

  El CÓDIGO decide (determinista, con tests):   estado de cada tema (favorable/neutral/adverso/mixto) con una regla escrita que se muestra en la pantalla; la evidencia (cada
                                                cifra con su fecha, tomada del digest); las tensiones (contradicciones detectadas por reglas); los escenarios (aritméticos o
                                                de umbral, "si X, entonces Y" sin decir si X ocurrirá); qué vigilar; los límites de los datos.
  El MODELO redacta (opcional):                 una `lectura` de 1-2 frases por tema y el `resumen`. Sólo ve las cifras de ese tema. Toda frase pasa por `validar_prosa`
                                                (cifras que existan en lo que se le dio, sin pronóstico, sin "no hay datos" falso, largo acotado); si no pasa, se usa la frase de plantilla.

Sin modelo (redactor=None) el análisis sale igual, completo, con frases de plantilla. No importa `anthropic`. Salida: el mismo esquema que analisis_macro_mensual.ESQUEMA.
"""
from __future__ import annotations

import json
import re
import urllib.request
from datetime import date, datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

# ───────────────────────────── reglas (todas visibles; la pantalla las muestra como "criterio") ─────────────────────────────
P_ALTO = 75.0                 # percentil desde el cual un indicador de estrés cuenta como "alto"
P_EXTREMO_ALTO = 95.0         # para el posicionamiento: extremo
P_EXTREMO_BAJO = 5.0
FONDEO_ADVERSO_PB = 10.0      # el spread SOFR-IORB está tantos pb por encima de su mediana de 60 días
FONDEO_MIXTO_PB = 5.0
ESTADOS = ("favorable", "neutral", "adverso", "mixto", "sin-dato")
IDS_ESTRES = ("hy", "ig", "vix", "stlfsi")           # los que cuentan para "crédito y volatilidad" (nfci y MOVE se muestran pero no cuentan)

PATRON_PRONOSTICO = re.compile(
    r"\b(subir[áa]n?|bajar[áa]n?|caer[áa]n?|alcanzar[áa]n?|llegar[áa]n? a|se (disparar|desplomar)[áa]n?|va(n)? a (subir|bajar|caer|aumentar|disminuir|llegar)|"
    r"precio objetivo|price target|te recomiendo|recomiendo (comprar|vender|mantener)|conviene (comprar|vender)|es probable que|probabilidad de que|"
    r"se espera|se esperar[ií]a|cabe esperar|podr[ií]a (subir|bajar|caer|aumentar|disminuir|corregir|presionar|limitar)|posible (correcci[oó]n|ca[ií]da|suba|baja)|"
    r"probablemente|tender[aá]|seguir[aá]n? |anticipa|pronostic|presagia|augura|anuncia)\w*", re.I)
PATRON_SIN_DATO = re.compile(r"\b(sin dato|no hay (datos|informaci[oó]n)|falta(n)? (datos|informaci[oó]n)|no se dispone)\b", re.I)
_NUM = re.compile(r"(?<![\w.])[-−+]?\d[\d.,]*\d|(?<![\w.])\d")
_FECHA = re.compile(r"\d{4}-\d{2}-\d{2}")


# ───────────────────────────── formato ─────────────────────────────

def fmt(x: Optional[float], dec: int = 2, signo: bool = False) -> str:
    """Número con coma decimal y sin separador de miles (para no confundir '1.234' con 1,234)."""
    if x is None:
        return "s/d"
    s = f"{x:+.{dec}f}" if signo else f"{x:.{dec}f}"
    return s.replace(".", ",").replace("-", "−") if x < 0 else s.replace(".", ",")


def _g(d: Any, *ruta: str) -> Any:
    for k in ruta:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def _fecha(s: Any) -> Optional[date]:
    try:
        return datetime.strptime(str(s)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _cerca_de_fin_de_mes_o_15(f: Optional[date]) -> bool:
    """El digest avisa que fin de mes y alrededor del 15 suelen traer picos normales en el repo."""
    return bool(f) and (f.day >= 29 or 14 <= f.day <= 16 or f.day <= 1)


# ───────────────────────────── los seis temas ─────────────────────────────

def _tema(nombre: str, estado: str, criterio: str, evidencia: List[str], matiz: List[str]) -> dict:
    return {"nombre": nombre, "estado": estado, "criterio": criterio, "evidencia": evidencia, "matiz_datos": matiz}


def tema_liquidez(d: dict) -> dict:
    crit = ("Favorable: la liquidez neta se expandió en las últimas 4 semanas y está en rango sano. Neutral: se contrajo pero sigue en rango sano. "
            "Adverso: fuera del rango sano.")
    r, n = _g(d, "liquidez_neta", "resumen"), _g(d, "liquidez_neta", "neta_t")
    if not r or not n:
        return _tema("Liquidez", "sin-dato", crit, [], ["El digest no trae la liquidez neta."])
    c = r.get("componentes") or {}
    f = r.get("fecha")
    ev = [f"Liquidez neta: {fmt(r['neta_t'], 4)} T USD ({f}); hace 4 semanas {fmt(n.get('hace_4_obs'), 4)}; cambio en 4 semanas {fmt(r.get('cambio_4s_t'), 3, True)} T.",
          f"Percentil {fmt(n.get('percentil'), 1)} de su historia; rango de 52 semanas {fmt(n.get('min_52'), 4)} a {fmt(n.get('max_52'), 4)} T ({f}).",
          f"Componentes ({f}): balance de la Fed {fmt(c.get('walcl_t'), 3)} T, cuenta del Tesoro {fmt(c.get('tga_t'), 3)} T, reverse repo {fmt(c.get('rrp_t'), 4)} T."]
    if not r.get("en_rango_sano", True):
        estado = "adverso"
    elif r.get("direccion_4s") == "expandiendo":
        estado = "favorable"
    else:
        estado = "neutral"
    return _tema("Liquidez", estado, crit, ev, ["La liquidez neta es semanal (balance de la Fed − cuenta del Tesoro − reverse repo)."])


def tema_fondeo(d: dict) -> dict:
    crit = (f"Adverso: el spread SOFR−IORB está {fmt(FONDEO_ADVERSO_PB, 0)} pb o más sobre su mediana de 60 días. Mixto: {fmt(FONDEO_MIXTO_PB, 0)} pb o más, "
            "o cuando la fecha cae en fin de mes o cerca del 15 (picos normales del repo, el estado no pasa de mixto). Neutral: menos de eso.")
    f = d.get("fondeo")
    if not f or f.get("sofr_iorb_pb") is None:
        return _tema("Fondeo", "sin-dato", crit, [], ["El digest no trae el mercado de fondeo."])
    med = _g(f, "mediana_ultimos_60_dias") or {}
    mx = _g(f, "max_ultimos_180_dias") or {}
    fe = f.get("fecha")
    s, m60 = f["sofr_iorb_pb"], med.get("sofr_iorb_pb")
    ev = [f"SOFR {fmt(f.get('sofr'), 2)} % e IORB {fmt(f.get('iorb'), 2)} % ({fe}): spread SOFR−IORB {fmt(s, 0, True)} pb; mediana de 60 días {fmt(m60, 1, True)} pb; máximo de 180 días {fmt(mx.get('sofr_iorb_pb'), 0, True)} pb.",
          f"Cola del 1 % que más paga (p99−IORB) {fmt(f.get('p99_iorb_pb'), 0, True)} pb; mediana de 60 días {fmt(med.get('p99_iorb_pb'), 0, True)} pb ({fe}).",
          f"Dispersión {fmt(f.get('dispersion_pb'), 0)} pb (mediana 60 días {fmt(med.get('dispersion_pb'), 0)}); volumen SOFR {fmt(f.get('volumen_sofr_mm'), 0)} millones USD, {fmt(f.get('volumen_vs_media60'), 2)} veces su media de 60 días ({fe})."]
    tension = (s - m60) if m60 is not None else 0.0
    estado = "adverso" if tension >= FONDEO_ADVERSO_PB else "mixto" if tension >= FONDEO_MIXTO_PB else "neutral"
    matiz = []
    if estado == "adverso" and _cerca_de_fin_de_mes_o_15(_fecha(fe)):
        estado = "mixto"
        matiz.append(f"La fecha del dato ({fe}) cae en fin de mes o cerca del 15, cuando el repo suele tener picos normales: por eso el estado no pasa de mixto.")
    return _tema("Fondeo", estado, crit, ev, matiz)


def tema_credito(d: dict) -> dict:
    crit = (f"Cuenta cuántos de estos cuatro indicadores están en el percentil {fmt(P_ALTO, 0)} o más de su historia: crédito high yield, crédito investment grade, VIX y estrés de "
            "St. Louis. Adverso: 3 o 4. Mixto: 1 o 2. Favorable: ninguno y todos por debajo del percentil 50. Neutral: ninguno pero alguno entre 50 y 75.")
    c = d.get("credito_y_estres") or {}
    items = [c[k] for k in IDS_ESTRES if isinstance(c.get(k), dict)]
    if not items:
        return _tema("Crédito y volatilidad", "sin-dato", crit, [], ["El digest no trae crédito ni volatilidad."])
    ev, matiz = [], []
    for k in ("hy", "ig", "vix", "stlfsi", "nfci", "move"):
        it = c.get(k)
        if not isinstance(it, dict):
            continue
        u = it.get("unidad", "")
        ev.append(f"{it['nombre']}: {fmt(it['ultimo'], 2 if abs(it['ultimo']) >= 1 else 3)} {u} ({it['fecha']}); hace 4 obs. {fmt(it.get('hace_4_obs'), 2 if abs(it['ultimo']) >= 1 else 3)}; "
                  f"percentil {fmt(it.get('percentil'), 1)}; rango 52 sem. {fmt(it.get('min_52'), 2)} a {fmt(it.get('max_52'), 2)}.")
        if it.get("nota"):
            matiz.append(f"{it['nombre']}: {it['nota']}")
    matiz.append("Los spreads de crédito (high yield e investment grade) traen unos 3 años de historia por la licencia de ICE: su percentil se calcula sobre esa ventana corta. "
                 "El índice de condiciones financieras (NFCI) y el de estrés de St. Louis son semanales y llegan con unos 5 días de atraso.")
    altos =[it for it in items if (it.get("percentil") or 0) >= P_ALTO]
    pcts = [it.get("percentil") for it in items if it.get("percentil") is not None]
    if len(altos) >= 3:
        estado = "adverso"
    elif altos:
        estado = "mixto"
    elif pcts and max(pcts) < 50:
        estado = "favorable"
    else:
        estado = "neutral"
    ev.append(f"Indicadores en el percentil {fmt(P_ALTO, 0)} o más: {len(altos)} de {len(items)} ({', '.join(it['nombre'].split(' (')[0] for it in altos) or 'ninguno'}).")
    t = _tema("Crédito y volatilidad", estado, crit, ev, matiz)

    def verificar(texto: str) -> Optional[str]:
        """Si el modelo cuenta indicadores ('3 indicadores'), el número tiene que ser el que contó el código."""
        for m in re.finditer(r"\b(\d+)\s+(?:de\s+(?:los\s+)?)?(?:\d+\s+)?indicadores", texto, re.I):
            if int(m.group(1)) not in (len(altos), len(items)):
                return f"dice {m.group(1)} indicadores y el código contó {len(altos)} de {len(items)}"
        return None
    t["verificar"] = verificar
    return t


def tema_dolar(d: dict) -> dict:
    crit = ("Convención de esta pantalla: un dólar fuerte aprieta las condiciones financieras fuera de EE. UU. Adverso: percentil 80 o más de su historia. "
            "Favorable: percentil 20 o menos. Neutral: en el medio.")
    it = _g(d, "credito_y_estres", "dolar")
    if not it:
        return _tema("Dólar", "sin-dato", crit, [], ["El digest no trae el dólar amplio."])
    sw = _g(d, "credito_y_estres", "swaps")
    ev = [f"Dólar amplio: {fmt(it['ultimo'], 2)} ({it['fecha']}); hace 4 obs. {fmt(it.get('hace_4_obs'), 2)}; hace 13 obs. {fmt(it.get('hace_13_obs'), 2)}; "
          f"percentil {fmt(it.get('percentil'), 1)}; máximo de 52 semanas {fmt(it.get('max_52'), 2)}."]
    if sw:
        ev.append(f"Líneas swap de la Fed: {fmt(sw['ultimo'], 0)} millones USD ({sw['fecha']}); hace 4 obs. {fmt(sw.get('hace_4_obs'), 0)}; percentil {fmt(sw.get('percentil'), 1)}.")
    p = it.get("percentil")
    estado = "adverso" if p is not None and p >= 80 else "favorable" if p is not None and p <= 20 else "neutral"
    return _tema("Dólar", estado, crit, ev, ["El dato del dólar tiene unos 5 días de atraso."])


def tema_fondos(d: dict) -> dict:
    crit = "Neutral: el total de fondos monetarios creció en 3 meses. Mixto: se contrajo. (Es efectivo estacionado: la cifra describe cuánto hay, no hacia dónde va.)"
    f = d.get("fondos_monetarios_ofr")
    if not f or not isinstance(f.get("total"), dict):
        return _tema("Fondos monetarios", "sin-dato", crit, [], ["El digest no trae los fondos monetarios."])
    ev = []
    for k, nom in (("total", "Total"), ("tesoros", "En bonos del Tesoro"), ("repos", "En repos")):
        v = f.get(k)
        if v:
            ev.append(f"{nom}: {fmt(v['ultimo_t'], 4)} T USD ({v['fecha']}); cambio en 3 meses {fmt(v['cambio_3m_t'], 4, True)} T; hace 12 meses {fmt(v.get('hace_12_meses_t'), 4)} T.")
    estado = "neutral" if (f["total"].get("cambio_3m_t") or 0) >= 0 else "mixto"
    return _tema("Fondos monetarios", estado, crit, ev, ["El dato es mensual (OFR), con casi un mes de retraso."])


def tema_apalancamiento(d: dict) -> dict:
    crit = (f"Mixto: al menos una serie de posicionamiento está en un extremo de su historia (percentil {fmt(P_EXTREMO_ALTO, 0)} o más, o {fmt(P_EXTREMO_BAJO, 0)} o menos). "
            "Neutral: ninguna. El posicionamiento describe quién está comprado o vendido, no si eso es bueno o malo.")
    bonos, cripto = d.get("posicionamiento_bonos_del_tesoro") or {}, d.get("posicionamiento_cme_cripto") or {}
    filas: List[Tuple[str, str, dict]] = []
    for tramo, v in bonos.items():
        if isinstance(v, dict):
            for cat, nom in (("fondos_apalancados", "fondos apalancados"), ("gestores_de_activos", "gestores de activos")):
                if isinstance(v.get(cat), dict):
                    filas.append((f"bonos del Tesoro a {tramo}", nom, v[cat]))
    for sym, v in cripto.items():
        if isinstance(v, dict):
            for cat, nom in (("fondos_apalancados", "fondos apalancados"), ("gestores_de_activos", "gestores de activos")):
                if isinstance(v.get(cat), dict):
                    filas.append((f"futuros CME de {sym}", nom, v[cat]))
    if not filas:
        return _tema("Apalancamiento", "sin-dato", crit, [], ["El digest no trae posicionamiento."])
    ev, clave = [], []
    for mercado, quien, x in filas:
        linea = f"{mercado}, {quien}: neto {fmt(x['neto_pct_oi'], 2, True)} % del interés abierto ({x['fecha']}); cambio en 4 semanas {fmt(x.get('cambio_4s_pp'), 2, True)} pp; percentil {fmt(x.get('percentil'), 1)}."
        ev.append(linea)
        p = x.get("percentil")
        if p is not None and (p >= P_EXTREMO_ALTO or p <= P_EXTREMO_BAJO):
            clave.append(linea)
    t = _tema("Apalancamiento", "mixto" if clave else "neutral", crit, ev,
              ["Los fondos apalancados cortos en futuros de bonos suelen ser la 'base trade' y no distinguen una apuesta direccional.", "El reporte COT es del martes y se publica el viernes."])
    # al modelo se le dan sólo las series en un extremo (y cuántas hay): resumir diez filas lo hacía afirmar cosas que no estaban
    t["hechos_clave"] = (clave or ev[:1]) + [f"Las otras {len(ev) - len(clave)} series de posicionamiento no están en un extremo (percentil entre 5 y 95)."]
    return t


# ───────────────────────────── tensiones, escenarios, qué vigilar, límites ─────────────────────────────

def _estres(d: dict, k: str) -> Optional[dict]:
    x = _g(d, "credito_y_estres", k)
    return x if isinstance(x, dict) else None


def tensiones(d: dict, temas: Dict[str, dict]) -> List[str]:
    out: List[str] = []
    liq = _g(d, "liquidez_neta", "resumen") or {}
    hy, vix, mv, dol, sw = _estres(d, "hy"), _estres(d, "vix"), _estres(d, "move"), _estres(d, "dolar"), _estres(d, "swaps")
    if liq.get("direccion_4s") == "expandiendo" and temas["Crédito y volatilidad"]["estado"] in ("adverso", "mixto") and hy and vix:
        out.append(f"La liquidez neta se expandió {fmt(liq.get('cambio_4s_t'), 3, True)} T en 4 semanas ({liq.get('fecha')}), pero el crédito high yield está en el percentil {fmt(hy.get('percentil'), 1)} "
                   f"({hy['fecha']}) y el VIX en el {fmt(vix.get('percentil'), 1)} ({vix['fecha']}): el estrés no acompaña a la liquidez.")
    if mv and vix and (vix.get("percentil") or 0) >= P_ALTO and (mv.get("percentil") or 100) <= 40:
        out.append(f"La volatilidad de acciones está alta (VIX percentil {fmt(vix.get('percentil'), 1)}, {vix['fecha']}) y la de bonos baja (MOVE percentil {fmt(mv.get('percentil'), 1)}, {mv['fecha']}): "
                   "los dos mercados no dicen lo mismo. El MOVE es de fuente no oficial.")
    if dol and sw and (dol.get("percentil") or 0) >= 80 and (sw.get("percentil") or 100) < 50:
        out.append(f"El dólar amplio está en el percentil {fmt(dol.get('percentil'), 1)} ({dol['fecha']}) pero las líneas swap de la Fed están en el {fmt(sw.get('percentil'), 1)} ({sw['fecha']}): "
                   "la fortaleza del dólar no viene con una demanda extra de dólares prestados por otros bancos centrales.")
    fo = temas["Fondeo"]
    if fo["estado"] in ("adverso", "mixto") and temas["Liquidez"]["estado"] in ("favorable", "neutral"):
        f = d["fondeo"]
        out.append(f"El fondeo muestra presión (spread SOFR−IORB {fmt(f.get('sofr_iorb_pb'), 0, True)} pb, {f.get('fecha')}) con la liquidez neta en rango sano ({liq.get('fecha')}): "
                   "no son lo mismo y conviene no leerlas como una sola señal.")
    ext = []
    for tramo_o_sym, v in list((d.get("posicionamiento_bonos_del_tesoro") or {}).items()) + list((d.get("posicionamiento_cme_cripto") or {}).items()):
        if isinstance(v, dict):
            for cat, nom in (("fondos_apalancados", "fondos apalancados"), ("gestores_de_activos", "gestores de activos")):
                x = v.get(cat)
                if isinstance(x, dict) and x.get("percentil") is not None and (x["percentil"] >= P_EXTREMO_ALTO or x["percentil"] <= P_EXTREMO_BAJO):
                    ext.append(f"{tramo_o_sym} ({nom}, percentil {fmt(x['percentil'], 1)}, {x['fecha']})")
    if ext:
        out.append("Posicionamientos en un extremo de su historia: " + "; ".join(ext) + ".")
    return out


def escenarios(d: dict) -> List[dict]:
    out: List[dict] = []
    liq = _g(d, "liquidez_neta", "resumen")
    tga_med = _g(d, "liquidez_neta", "tga_mediana_52_semanas_t")
    if liq and tga_med is not None and _g(liq, "componentes", "tga_t") is not None:
        tga, neta = liq["componentes"]["tga_t"], liq["neta_t"]
        delta = tga - tga_med
        out.append({"condicion": f"la cuenta del Tesoro (TGA) vuelve a su mediana de 52 semanas ({fmt(tga_med, 4)} T) desde {fmt(tga, 3)} T ({liq.get('fecha')}), con el resto sin cambios",
                    "efecto": f"la liquidez neta pasa de {fmt(neta, 4)} T a {fmt(neta + delta, 4)} T ({fmt(delta, 4, True)} T), porque neta = balance de la Fed − TGA − reverse repo",
                    "tipo": "aritmetico", "limite": "Es una cuenta contable: no dice si la TGA va a moverse."})
    f = d.get("fondeo")
    if f and _g(f, "mediana_ultimos_60_dias", "sofr_iorb_pb") is not None:
        m = f["mediana_ultimos_60_dias"]["sofr_iorb_pb"]
        out.append({"condicion": f"el spread SOFR−IORB vuelve a su mediana de 60 días ({fmt(m, 1, True)} pb) desde {fmt(f['sofr_iorb_pb'], 0, True)} pb ({f.get('fecha')})",
                    "efecto": f"la diferencia contra su mediana, que hoy es de {fmt(f['sofr_iorb_pb'] - m, 1, True)} pb, pasa a cero y el tema Fondeo deja de marcar tensión por esta regla",
                    "tipo": "umbral", "limite": "Fin de mes y alrededor del 15 suelen traer picos normales; no se sabe cuánto dura un pico."})
    c = d.get("credito_y_estres") or {}
    candidatos = sorted((x for k, x in c.items() if k in IDS_ESTRES and isinstance(x, dict) and x.get("max_52") is not None and (x.get("percentil") or 0) >= P_ALTO and x["ultimo"] < x["max_52"]),
                        key=lambda x: -(x.get("percentil") or 0))
    for x in candidatos[:2]:
        out.append({"condicion": f"{x['nombre'][:1].lower() + x['nombre'][1:]} supera su máximo de las últimas 52 semanas ({fmt(x['max_52'], 2)} {x.get('unidad', '')}) desde {fmt(x['ultimo'], 2)} ({x['fecha']})",
                    "efecto": f"el indicador pasa del percentil {fmt(x.get('percentil'), 1)} al máximo de su ventana y suma una lectura de estrés más extrema en Crédito y volatilidad",
                    "tipo": "umbral", "limite": "Es un umbral sobre el dato publicado: no dice cuándo ni si se cruza."})
    return out


def que_vigilar(d: dict) -> List[dict]:
    c = d.get("credito_y_estres") or {}
    filas = []
    for k, x in c.items():
        if isinstance(x, dict) and x.get("percentil") is not None and x.get("max_52") is not None:
            filas.append((max(x["percentil"], 100 - x["percentil"]), x))
    filas.sort(key=lambda t: -t[0])
    out = []
    for _, x in filas[:3]:
        arriba = x["percentil"] >= 50
        ref, nom_ref = (x["max_52"], "su máximo de 52 semanas") if arriba else (x["min_52"], "su mínimo de 52 semanas")
        out.append({"dato": x["nombre"], "por_que": f"Está en el percentil {fmt(x['percentil'], 1)} de su historia ({x['fecha']}), de los más extremos del digest.",
                    "umbral": f"{nom_ref}: {fmt(ref, 2)} {x.get('unidad', '')} (hoy {fmt(x['ultimo'], 2)})"})
    f = d.get("fondeo")
    if f and _g(f, "max_ultimos_180_dias", "p99_iorb_pb") is not None:
        out.append({"dato": "Cola del 1 % del repo (p99−IORB)", "por_que": f"Hoy {fmt(f.get('p99_iorb_pb'), 0, True)} pb contra una mediana de 60 días de {fmt(_g(f, 'mediana_ultimos_60_dias', 'p99_iorb_pb'), 0, True)} pb ({f.get('fecha')}).",
                    "umbral": f"su máximo de 180 días: {fmt(f['max_ultimos_180_dias']['p99_iorb_pb'], 0, True)} pb"})
    return out


def limites(d: dict, temas: Dict[str, dict]) -> List[str]:
    out = []
    base = _fecha(d.get("datos_generados_at"))
    for t in temas.values():
        out.extend(t["matiz_datos"])
    if base:
        vistos = set()
        for t in temas.values():
            for e in t["evidencia"]:
                for m in re.finditer(r"\((\d{4}-\d{2}-\d{2})\)", e):
                    f = _fecha(m.group(1))
                    if f and (base - f).days >= 6 and m.group(1) not in vistos:
                        vistos.add(m.group(1))
                        out.append(f"Hay datos del {m.group(1)}, {(base - f).days} días antes de generarse este análisis ({base.isoformat()}).")
    if d.get("faltantes_o_desactualizado"):
        out.append("Faltan o están desactualizados: " + ", ".join(d["faltantes_o_desactualizado"]) + ".")
    vistos_t, res = set(), []
    for x in out:
        if x not in vistos_t:
            vistos_t.add(x)
            res.append(x)
    return res


# ───────────────────────────── prosa: plantilla + modelo validado ─────────────────────────────

def lectura_plantilla(t: dict) -> str:
    if t["estado"] == "sin-dato":
        return f"El digest no trae datos de {t['nombre'].lower()} en este análisis."
    primera = _hechos(t)[0].split(";")[0].rstrip(".")
    return f"Estado {t['estado']} según el criterio de abajo. {primera}."


def cifras(texto: str) -> List[Tuple[float, int]]:
    out = []
    for m in _NUM.finditer(_FECHA.sub(" ", texto)):
        crudo = m.group(0).replace("−", "-").replace("+", "").strip(".,")
        if not crudo:
            continue
        if "," in crudo and "." in crudo:
            dec = "," if crudo.rfind(",") > crudo.rfind(".") else "."
            crudo = crudo.replace("." if dec == "," else ",", "").replace(dec, ".")
        elif "," in crudo:
            crudo = crudo.replace(",", ".")
        elif crudo.count(".") > 1:
            crudo = crudo.replace(".", "")
        try:
            v = float(crudo)
        except ValueError:
            continue
        dec_n = len(crudo.split(".")[-1]) if "." in crudo else 0
        out.append((v, dec_n))
    return out


PATRON_VALORACION = re.compile(r"\b(preocupant|alarmant|peligros|grave|cr[ií]tic[oa]|sospechos|saludable|excelente|terrible|riesgos[oa])\w*", re.I)
PATRON_ESTADO = re.compile(r"\b(favorable|neutral|adverso|mixto)(s|es)?\b", re.I)


def validar_prosa(texto: Any, hechos: List[str], estado: str, max_chars: int = 420, max_oraciones: int = 3, sin_estados: bool = False) -> Tuple[bool, str]:
    """El texto del modelo sólo vale si: es texto corto, no predice, no dice 'sin dato' cuando hay datos, TODA cifra que usa está en los hechos que se le dieron y,
    si nombra un estado (favorable/neutral/adverso/mixto), es el que el código decidió. Con `sin_estados=True` no puede nombrar ninguno (el conteo lo hace el código)."""
    if not isinstance(texto, str) or not texto.strip():
        return False, "vacío"
    for m in PATRON_ESTADO.finditer(texto):
        if sin_estados:
            return False, "nombra un estado y el conteo lo hace el código"
        if m.group(1).lower() != estado:
            return False, f"nombra el estado {m.group(1).lower()} y el decidido es {estado}"
    if len(texto) > max_chars:
        return False, "demasiado largo"
    if len([x for x in re.split(r"(?<=[.!?])\s+", texto.strip()) if x]) > max_oraciones:
        return False, "demasiadas oraciones"
    if PATRON_PRONOSTICO.search(texto):
        return False, "suena a pronóstico"
    if estado != "sin-dato" and PATRON_SIN_DATO.search(texto):
        return False, "dice que faltan datos y no es cierto"
    if PATRON_VALORACION.search(texto):
        return False, "valora (preocupante, peligroso...) en vez de describir"
    base = [v for t in hechos for v, _ in cifras(t)]
    for v, dec in cifras(texto):
        if dec == 0 and 2000 <= v <= 2100:                          # un año ("de 2026") no es una cifra de datos
            continue
        if not any(abs(round(b, dec) - v) < 1e-9 or abs(b - v) < 1e-9 for b in base):
            return False, f"cifra que no está en los hechos: {v}"
    return True, ""


Redactor = Callable[[str, str, dict], Optional[dict]]            # (sistema, usuario, esquema) -> dict | None

SISTEMA_PROSA = ("Escribís una o dos frases en español rioplatense, claras para quien no es del rubro, que describen el estado actual de un tema financiero. "
                 "Usá SOLAMENTE las cifras de la lista de hechos que te doy, tal cual están escritas. No calcules, no redondees y no agregues otras. "
                 "No predigas nada: nada de 'se espera', 'podría', 'probablemente' ni 'va a'. No recomiendes comprar ni vender. No digas que faltan datos. "
                 "Respondé solo el JSON pedido.")
ESQUEMA_PROSA = {"type": "object", "additionalProperties": False, "required": ["texto"], "properties": {"texto": {"type": "string"}}}


def _hechos(t: dict) -> List[str]:
    return t.get("hechos_clave") or t["evidencia"]


def _prompt_tema(t: dict) -> str:
    hechos = "\n".join(f"- {e}" for e in _hechos(t))
    return (f"Tema: {t['nombre']}\nEstado ya decidido (no lo cambies): {t['estado']}\nCriterio del estado: {t['criterio']}\n\nHechos:\n{hechos}\n\n"
            "Escribí una o dos frases (máximo 350 caracteres) que describan lo que muestran estos hechos y por qué el estado es ese. Citá al menos una cifra de los hechos. "
            "No menciones nada que no esté en los hechos.")


def _prompt_resumen(tens: List[str]) -> str:
    tt = "\n".join(f"- {x}" for x in tens)
    return (f"Tensiones detectadas entre indicadores:\n{tt}\n\nEscribí dos o tres oraciones (máximo 500 caracteres) que cuenten cuáles son las tensiones más importantes, "
            "con sus cifras. No nombres estados (favorable, adverso, neutral, mixto) ni cuentes temas.")


def resumen_conteo(temas: List[dict]) -> str:
    cuenta = {e: [t["nombre"] for t in temas if t["estado"] == e] for e in ESTADOS}
    partes = []
    for e, sing, plural in (("adverso", "adverso", "adversos"), ("mixto", "mixto", "mixtos"), ("neutral", "neutral", "neutrales"),
                            ("favorable", "favorable", "favorables"), ("sin-dato", "sin dato", "sin dato")):
        if cuenta[e]:
            partes.append(f"{len(cuenta[e])} {sing if len(cuenta[e]) == 1 else plural} ({', '.join(cuenta[e])})")
    return "Según las reglas de esta pantalla, los temas quedan así: " + "; ".join(partes) + "."


def resumen_plantilla(temas: List[dict], tens: List[str]) -> str:
    s = resumen_conteo(temas)
    s += f" Se detectaron {len(tens)} tensiones entre indicadores." if tens else " No se detectaron tensiones entre indicadores."
    return s


def armar(digest: dict, redactor: Optional[Redactor] = None) -> Tuple[dict, dict]:
    """Devuelve (analisis con el esquema de analisis_macro_mensual.ESQUEMA, informe de cómo salió la prosa)."""
    ts = [tema_liquidez(digest), tema_fondeo(digest), tema_credito(digest), tema_dolar(digest), tema_fondos(digest), tema_apalancamiento(digest)]
    por_nombre = {t["nombre"]: t for t in ts}
    tens = tensiones(digest, por_nombre)
    informe: Dict[str, Any] = {"temas": {}, "resumen": None}
    temas_out = []
    for t in ts:
        texto, origen, motivo = lectura_plantilla(t), "plantilla", None
        if redactor and t["estado"] != "sin-dato":
            r = redactor(SISTEMA_PROSA, _prompt_tema(t), ESQUEMA_PROSA)
            permitidas = _hechos(t) + [t["criterio"]]                      # las cifras del criterio (umbrales) también se le dieron
            ok, motivo = validar_prosa((r or {}).get("texto"), permitidas, t["estado"]) if r else (False, "sin respuesta")
            if ok and t.get("verificar"):
                motivo = t["verificar"](r["texto"])
                ok = motivo is None
            if ok:
                texto, origen, motivo = r["texto"].strip(), "modelo", None
        informe["temas"][t["nombre"]] = {"origen": origen, "rechazo": motivo}
        temas_out.append({"nombre": t["nombre"], "estado": t["estado"], "lectura": texto, "evidencia": t["evidencia"],
                          "matiz": " ".join(t["matiz_datos"] + [f"Criterio del estado: {t['criterio']}"])})
    resumen, origen_r, motivo_r = resumen_plantilla(ts, tens), "plantilla", None          # el conteo de estados lo escribe SIEMPRE el código
    if redactor and tens:
        r = redactor(SISTEMA_PROSA, _prompt_resumen(tens), ESQUEMA_PROSA)
        ok, motivo_r = validar_prosa((r or {}).get("texto"), tens, "neutral", max_chars=520, max_oraciones=3, sin_estados=True) if r else (False, "sin respuesta")
        if ok:
            resumen = resumen_conteo(ts) + " " + r["texto"].strip()
            origen_r, motivo_r = "modelo", None
    informe["resumen"] = {"origen": origen_r, "rechazo": motivo_r}
    f = _fecha(digest.get("datos_generados_at"))
    analisis = {"titulo": f"Contexto financiero · datos al {f.isoformat()}" if f else "Contexto financiero",
                "resumen": resumen, "temas": temas_out, "tensiones": tens, "escenarios_condicionales": escenarios(digest),
                "que_vigilar": que_vigilar(digest), "limites_de_los_datos": limites(digest, por_nombre)}
    return analisis, informe


# ───────────────────────────── Ollama (sólo la prosa) ─────────────────────────────

def redactor_ollama(modelo: str = "qwen2.5:7b", url: str = "http://localhost:11434", num_ctx: int = 4096, timeout: int = 600, think: Optional[bool] = None) -> Redactor:
    def _r(sistema: str, usuario: str, esquema: dict) -> Optional[dict]:
        cuerpo: Dict[str, Any] = {"model": modelo, "stream": False, "format": esquema, "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}],
                                  "options": {"num_ctx": num_ctx, "temperature": 0, "seed": 1, "num_predict": 600}}
        if think is not None:
            cuerpo["think"] = think
        try:
            req = urllib.request.Request(url + "/api/chat", data=json.dumps(cuerpo).encode(), headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(json.loads(resp.read())["message"]["content"])
        except Exception:                                                  # noqa: BLE001  - cualquier falla = sin respuesta: se usa la plantilla
            return None
    return _r
