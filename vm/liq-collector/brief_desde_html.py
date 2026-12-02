#!/usr/bin/env python3
"""
brief_desde_html.py — convierte el HTML estático del artefacto «Mesa» (el que arma Claude web cada mañana) al JSON del brief que lee la plataforma.

Sin modelos, sin API, sin red: sólo lee el HTML con la biblioteca estándar. Lo usa brief_importar.py cuando la entrada no trae el bloque `brief-data`.
Se apoya en las clases del diseño de la «Mesa» (.verdict .regime .big/.sub, .bias, .setups .setup, .levels, table.group/.today/.imp, .news, .pos, ol.tail, .note).
Si un día el diseño cambia y falta una pieza esencial, `convertir` levanta ValueError con el motivo en vez de importar a medias.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any, Callable, Dict, List, Optional

_VOID = {"meta", "link", "br", "img", "hr", "input", "area", "base", "col", "embed", "source", "track", "wbr"}
_IGNORAR = {"style", "script", "head"}
_MESES = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8, "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12}


class Nodo:
    def __init__(self, tag: str, attrs: Dict[str, str], padre: Optional["Nodo"] = None) -> None:
        self.tag = tag
        self.attrs = attrs
        self.padre = padre
        self.hijos: List[Any] = []                       # Nodo o str

    @property
    def clases(self) -> List[str]:
        return (self.attrs.get("class") or "").split()

    def tiene(self, clase: str) -> bool:
        return clase in self.clases

    def texto(self) -> str:
        partes: List[str] = []

        def rec(n: "Nodo") -> None:
            for h in n.hijos:
                if isinstance(h, str):
                    partes.append(h)
                elif h.tag == "br":
                    partes.append(" ")
                else:
                    rec(h)
        rec(self)
        return re.sub(r"\s+", " ", "".join(partes)).strip()

    def buscar(self, pred: Callable[["Nodo"], bool]) -> List["Nodo"]:
        out: List["Nodo"] = []

        def rec(n: "Nodo") -> None:
            for h in n.hijos:
                if isinstance(h, Nodo):
                    if pred(h):
                        out.append(h)
                    rec(h)
        rec(self)
        return out

    def primero(self, pred: Callable[["Nodo"], bool]) -> Optional["Nodo"]:
        r = self.buscar(pred)
        return r[0] if r else None

    def hijos_nodo(self) -> List["Nodo"]:
        return [h for h in self.hijos if isinstance(h, Nodo)]


class _Arbol(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.raiz = Nodo("raiz", {})
        self._act = self.raiz
        self._ign = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in _IGNORAR:
            self._ign += 1
            return
        if self._ign:
            return
        n = Nodo(tag, {k: (v or "") for k, v in attrs}, self._act)
        self._act.hijos.append(n)
        if tag not in _VOID:
            self._act = n

    def handle_startendtag(self, tag: str, attrs: Any) -> None:
        if tag in _IGNORAR or self._ign:
            return
        self._act.hijos.append(Nodo(tag, {k: (v or "") for k, v in attrs}, self._act))

    def handle_endtag(self, tag: str) -> None:
        if tag in _IGNORAR:
            self._ign = max(0, self._ign - 1)
            return
        if self._ign or tag in _VOID:
            return
        n = self._act
        while n is not self.raiz and n.tag != tag:
            n = n.padre or self.raiz
        if n is not self.raiz:
            self._act = n.padre or self.raiz

    def handle_data(self, data: str) -> None:
        if not self._ign:
            self._act.hijos.append(data)


def _arbol(html: str) -> Nodo:
    p = _Arbol()
    p.feed(html)
    p.close()
    return p.raiz


def _t(n: Optional[Nodo]) -> str:
    return n.texto() if n else ""


def _tag(tag: str, clase: Optional[str] = None) -> Callable[[Nodo], bool]:
    return lambda n: n.tag == tag and (clase is None or n.tiene(clase))


def _cls(clase: str) -> Callable[[Nodo], bool]:
    return lambda n: n.tiene(clase)


def _seccion(raiz: Nodo, palabra: str) -> Optional[Nodo]:
    """La <section> cuyo <h2> contiene `palabra` (sin mayúsculas)."""
    for s in raiz.buscar(_tag("section")):
        h2 = s.primero(_tag("h2"))
        if h2 and palabra.lower() in h2.texto().lower():
            return s
    return None


def _mayuscula(t: str) -> str:
    return t[:1].upper() + t[1:] if t else t


def _sin_guion(t: str) -> str:
    t = t.strip()
    return "" if t in ("—", "–", "-") else t


# ---------------------------------------------------------------------------------------------------------------------- piezas

def _fecha(raiz: Nodo) -> Dict[str, str]:
    h1 = _t(raiz.primero(_tag("h1")))
    titulo = _t(raiz.primero(_tag("title")))
    m = re.search(r"(\d{1,2})\s*-\s*([A-Za-zñÑ]{3})[A-Za-zñÑ]*\s*-\s*(\d{4})", h1) or re.search(r"(\d{1,2})\s*-\s*([A-Za-zñÑ]{3})[A-Za-zñÑ]*\s*-\s*(\d{4})", titulo)
    if not m:
        raise ValueError("no encuentro la fecha del brief (esperaba «Martes 01-DIC-2026»)")
    dia_n, mes_t, anio = int(m.group(1)), m.group(2).lower(), int(m.group(3))
    mes = _MESES.get(mes_t)
    if not mes:
        raise ValueError(f"mes desconocido en la fecha: {m.group(2)}")
    dia_sem = re.match(r"\s*([A-Za-zÁÉÍÓÚáéíóúñÑ]+)\s+\d", h1)
    return {"fecha_iso": f"{anio:04d}-{mes:02d}-{dia_n:02d}", "dia": (dia_sem.group(1).capitalize() if dia_sem else ""), "fecha": f"{dia_n:02d}-{mes_t}-{anio}"}


def _veredicto(raiz: Nodo) -> Dict[str, Any]:
    reg = raiz.primero(_cls("regime"))
    if not reg:
        raise ValueError("no encuentro el régimen (.regime)")
    regimen = _t(reg.primero(_cls("big")))
    if not regimen:
        raise ValueError("el régimen está vacío")
    sub = _t(reg.primero(_cls("sub")))
    conviccion = "media"
    texto = sub
    m = re.match(r"convicci[oó]n\s+(baja|media|alta)\s*(?:[·\-–:]\s*)?(.*)$", sub, re.I)
    if m:
        conviccion, texto = m.group(1).lower(), m.group(2).strip()
    clases = []
    bias = raiz.primero(_cls("bias"))
    for d in (bias.hijos_nodo() if bias else []):
        clase, txt = _t(d.primero(_tag("b"))), _t(d.primero(_tag("span")))
        if clase and txt:
            sesgo = "bajista" if d.tiene("neg") else "alcista" if d.tiene("pos") else "neutral"
            clases.append({"clase": clase, "sesgo": sesgo, "texto": txt})
    return {"regimen": regimen, "conviccion": conviccion, "texto": _mayuscula(texto), "clases": clases}


def _oportunidades(raiz: Nodo) -> List[Dict[str, Any]]:
    out = []
    for a in raiz.buscar(lambda n: n.tag == "article" and n.tiene("setup")):
        activo = _t(a.primero(_tag("h3")))
        if not activo:
            continue
        direccion, condicional, horizonte = "", False, ""
        for p in a.buscar(_cls("pill")):
            t = _t(p)
            if p.tiene("cond"):
                condicional = True
            elif p.tiene("short") or p.tiene("long"):
                direccion = "short" if p.tiene("short") else "long"
                if t.lower() not in ("short", "long"):
                    horizonte = t
        entrada = invalidacion = objetivo = rr = ""
        for d in a.buscar(lambda n: n.tag == "div" and n.primero(_cls("lv")) is not None and n.primero(_cls("label")) is not None):
            etiqueta, valor = _t(d.primero(_cls("label"))), _t(d.primero(_cls("lv")))
            e = etiqueta.lower()
            if d.tiene("stop") or e.startswith(("stop", "invalid")):
                invalidacion = valor
            elif d.tiene("tp") or e.startswith(("tp", "objetivo", "target")):
                m = re.match(r"(TP\d*)\s*[·\-–]?\s*(.*)$", etiqueta, re.I)
                objetivo = f"{m.group(1)} {valor}" + (f" ({m.group(2)})" if m.group(2) else "") if m else valor
                r = re.search(r"(\d+(?:[.,]\d+)?)\s*R\b", etiqueta)
                if r and not rr:
                    rr = f"{r.group(1)}R"
            elif e.startswith(("entrada", "gatillo")):
                entrada = valor
        nota = _t(a.primero(_tag("p")))
        if not rr:
            r = re.search(r"R\s*/\s*R\s*[≈~=]?\s*(\d+(?:[.,]\d+)?)", nota)
            rr = r.group(1) if r else ""
        como = ""
        extra = []
        for d in a.buscar(_cls("dist")):
            partes = [_t(h) for h in d.hijos_nodo() if _t(h)]
            if partes and partes[0].lower().startswith("tamaño"):
                como = " ".join(partes)
            elif partes:
                extra.append(" · ".join(partes))
        if extra:
            nota = (nota + " " + " · ".join(extra)).strip()
        out.append({"activo": activo, "direccion": direccion, "condicional": condicional, "horizonte": horizonte, "catalizador": "", "entrada": entrada,
                    "invalidacion": invalidacion, "objetivo": objetivo, "rr": rr, "como": como, "nota": nota})
    return out


def _tablero(raiz: Nodo) -> List[Dict[str, Any]]:
    sec = _seccion(raiz, "tablero")
    if not sec:
        return []
    bloques: List[Dict[str, Any]] = []
    for tr in sec.buscar(_tag("tr")):
        if tr.tiene("group"):
            t = _t(tr)
            nombre, _, nota = t.partition("·")
            bloques.append({"bloque": nombre.strip(), "nota": nota.strip(), "items": []})
            continue
        celdas = [c for c in tr.hijos_nodo() if c.tag == "td"]
        if not celdas or not bloques or len(celdas) < 2:
            continue
        n, v = _t(celdas[0]), _t(celdas[1])
        c = _sin_guion(_t(celdas[2])) if len(celdas) > 2 else ""
        d = "flat"
        for cel in (celdas[2] if len(celdas) > 2 else None, celdas[1]):
            if cel is not None and (cel.tiene("up") or cel.tiene("down")):
                d = "up" if cel.tiene("up") else "down"
                break
        if n:
            bloques[-1]["items"].append({"n": n, "v": v or "s/d", "c": c, "d": d, "x": ""})
    return [b for b in bloques if b["items"]]


def _consenso(t: str) -> Dict[str, str]:
    t = t.strip()
    previo, consenso = "s/d", "s/d"
    m = re.search(r"\(?\s*prev\.?\s*([^)]*)\)?", t, re.I)
    if m:
        previo = m.group(1).strip() or "s/d"
        resto = (t[:m.start()] + t[m.end():]).strip(" ()")
        consenso = resto if resto and resto.lower() != "earnings" else "s/d"
    elif t and t.lower() not in ("s/d", "—", "earnings"):
        consenso = t
    return {"previo": previo, "consenso": consenso}


def _agenda(raiz: Nodo) -> Dict[str, Any]:
    sec = _seccion(raiz, "agenda")
    if not sec:
        return {"calendario": [], "earnings": [], "nota": "", "ventanas": []}
    cal, earn = [], []
    for tr in sec.buscar(_tag("tr")):
        celdas = [c for c in tr.hijos_nodo() if c.tag == "td"]
        if len(celdas) < 2:
            continue
        cuando, evento = _t(celdas[0]), _t(celdas[1])
        m = re.match(r"^(.*?)\s*(\d{1,2}:\d{2}|cierre)?$", cuando, re.I)
        dia, hora = (m.group(1).strip(), (m.group(2) or "")) if m else (cuando, "")
        if hora.lower() == "cierre":
            earn.append({"fecha": dia, "empresas": evento + (f" ({_t(celdas[2])})" if len(celdas) > 2 and re.search(r"[±%]", _t(celdas[2])) else ""),
                         "momento": "Al cierre"})
            continue
        imp = tr.primero(_cls("imp"))
        impacto = "alto" if imp and imp.tiene("hi") else "medio" if imp and imp.tiene("md") else "bajo"
        cons = _consenso(_t(celdas[2])) if len(celdas) > 2 else {"previo": "s/d", "consenso": "s/d"}
        cal.append({"hoy": tr.tiene("today"), "dia": dia, "hora": hora, "pais": "", "evento": evento, "previo": cons["previo"], "consenso": cons["consenso"],
                    "impacto": impacto, "sensibles": ""})
    nota = ""
    for p in sec.buscar(_tag("p")):
        nota = _t(p)
    nota = re.split(r"\s*No abrir", nota, maxsplit=1)[0].strip()
    ventanas = [_t(s) for s in sec.buscar(_cls("windows"))[0].buscar(_tag("span"))] if sec.buscar(_cls("windows")) else []
    return {"calendario": cal, "earnings": earn, "nota": nota, "ventanas": ventanas}


_BANDERAS_AR = {"AR", "ARG", "ARGENTINA"}


def _noticias(raiz: Nodo) -> Dict[str, Any]:
    glob, arg, fuentes_url = [], [], {}
    for li in raiz.buscar(lambda n: n.tag == "li" and n.padre is not None and n.padre.tiene("news")):
        b = li.primero(_tag("b"))
        if not b:
            continue
        flag = _t(b.primero(_cls("flag")))
        titulo = _t(b)
        if flag and titulo.startswith(flag):
            titulo = titulo[len(flag):].strip()
        if not titulo:
            continue
        spans = [s for s in li.buscar(_tag("span")) if not s.tiene("flag") and s.padre is li]
        a = li.primero(_tag("a"))
        fuente, url = _t(a), (a.attrs.get("href", "") if a else "")
        if fuente and url:
            fuentes_url[fuente.lower()] = url
        n = {"titulo": titulo, "porque": _t(spans[0]) if spans else "", "activos": flag.capitalize() if flag else "", "fuente": fuente, "url": url}
        (arg if flag.upper() in _BANDERAS_AR else glob).append(n)
    return {"global": glob, "argentina": arg, "urls": fuentes_url}


def _implicancias(raiz: Nodo) -> List[Dict[str, str]]:
    out = []
    for d in raiz.buscar(lambda n: n.tag == "div" and n.padre is not None and n.padre.tiene("pos")):
        t, p = _t(d.primero(_tag("h3"))), _t(d.primero(_tag("p")))
        if t and p:
            out.append({"titulo": t, "texto": p})
    return out


def _riesgos(raiz: Nodo) -> List[Dict[str, str]]:
    out = []
    for li in raiz.buscar(lambda n: n.tag == "li" and n.padre is not None and n.padre.tiene("tail")):
        b = li.primero(_tag("b"))
        titulo = _t(b).rstrip(".:").strip()
        completo = _t(li)
        texto = completo[len(_t(b)):].strip() if b and completo.startswith(_t(b)) else completo
        if titulo and texto:
            out.append({"titulo": titulo, "texto": texto})
    return out


def _fuentes(raiz: Nodo, urls: Dict[str, str]) -> Dict[str, Any]:
    """El texto del pie («… Fuentes: A, B, C.») -> aviso + lista de fuentes; las que tienen nota con enlace llevan su URL."""
    pie = ""
    for p in raiz.buscar(lambda n: n.tag == "p" and n.tiene("note")):
        t = _t(p)
        if re.search(r"fuentes\s*:", t, re.I):
            pie = t
    if not pie:
        return {"aviso": "", "fuentes": []}
    aviso, _, lista = re.split(r"(?i)(fuentes\s*:)", pie, maxsplit=1)[0], None, re.split(r"(?i)fuentes\s*:", pie, maxsplit=1)[1]
    nombres = [x.strip(" .") for x in re.split(r",\s*", lista.strip().rstrip(".")) if x.strip(" .")]
    fuentes = []
    for nom in nombres:
        url = ""
        for clave, u in urls.items():
            if clave in nom.lower() or nom.lower() in clave:
                url = u
                break
        fuentes.append({"nombre": nom, "url": url})
    return {"aviso": aviso.strip(), "fuentes": fuentes}


# ---------------------------------------------------------------------------------------------------------------------- entrada

def convertir(html: str) -> Dict[str, Any]:
    """HTML de la «Mesa» -> dict del brief (el mismo esquema que el bloque `brief-data`). ValueError si falta algo esencial."""
    raiz = _arbol(html or "")
    fecha = _fecha(raiz)
    veredicto = _veredicto(raiz)
    meta = _t(raiz.primero(lambda n: n.tag == "div" and n.tiene("meta")))
    hora = re.search(r"(\d{1,2}:\d{2})\s*ART", meta)
    agenda = _agenda(raiz)
    noticias = _noticias(raiz)
    pie = _fuentes(raiz, noticias.pop("urls"))
    implicancias = _implicancias(raiz)
    if agenda["ventanas"]:
        implicancias.append({"titulo": "No abrir trades nuevos", "texto": " · ".join(agenda["ventanas"])})
    proximo = ""
    for p in raiz.buscar(lambda n: n.tag == "p" and n.tiene("note")):
        m = re.match(r"pr[oó]ximo paso\s*:\s*(.*)$", _t(p), re.I)
        if m:
            proximo = m.group(1).strip()
    brief = {
        **fecha,
        "generado": f"{hora.group(1)} ART" if hora else "",
        "aviso": (pie["aviso"] + (" " + meta if meta else "")).strip(),
        "veredicto": veredicto,
        "noticias": noticias,
        "calendario": agenda["calendario"],
        "calendario_nota": agenda["nota"],
        "earnings": agenda["earnings"],
        "tablero": _tablero(raiz),
        "oportunidades": _oportunidades(raiz),
        "implicancias": implicancias,
        "riesgos": _riesgos(raiz),
        "proximo_paso": _mayuscula(proximo),
        "fuentes": pie["fuentes"],
    }
    if not (brief["tablero"] or brief["calendario"] or noticias["global"] or noticias["argentina"]):
        raise ValueError("el HTML no tiene tablero, agenda ni noticias reconocibles: ¿cambió el diseño de la Mesa?")
    return brief
