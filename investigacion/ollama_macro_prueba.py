#!/usr/bin/env python3
"""
ollama_macro_prueba.py — ¿puede un modelo LOCAL (Ollama) hacer el análisis macro con las mismas reglas que Opus? Banco de pruebas con controles automáticos.

Usa el MISMO digest, el mismo prompt y el mismo esquema JSON que vm/liq-collector/analisis_macro_mensual.py, pero llama a Ollama (`format` = esquema, así el JSON no se rompe).
No llama a ninguna API de pago: todo corre en la GPU local. Controles (todos automáticos, sobre cada salida):
  json_ok         el JSON cumple validar_analisis()
  n_temas         entre 4 y 7 (lo que pide el prompt)
  resumen_orac    3 a 5 oraciones
  pronostico      frases de pronóstico/consejo (PATRON_PRONOSTICO del script): debe ser 0
  si_entonces     condiciones/efectos que empiezan con "Si"/"Entonces" (el prompt lo prohíbe)
  cifras_ok       % de las cifras que cita el texto que existen en el digest (redondeadas a los decimales citados). Una cifra no respaldada NO siempre es inventada
                  (puede ser una resta que el modelo hizo), por eso además se listan para revisarlas a mano.
  evidencia_ok    % de las cifras de los campos `evidencia` respaldadas por el digest (ahí no debería haber cálculos propios)

    python investigacion/ollama_macro_prueba.py --prompt prompt.json --modelo qwen2.5:7b --num-ctx 12288
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Set

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "vm" / "liq-collector"))
import analisis_macro_mensual as A     # noqa: E402

OLLAMA = "http://localhost:11434"
_NUM = re.compile(r"(?<![\w.])[-−]?\d[\d.,]*\d|(?<![\w.])\d")
_FECHA = re.compile(r"\d{4}-\d{2}-\d{2}")
# Pronósticos que el filtro de producción (A.PATRON_PRONOSTICO) NO detecta pero la regla 1 del prompt prohíbe ("se espera ... posible corrección").
PRONOSTICO_EXTRA = re.compile(r"\b(se espera|se esperar[ií]a|cabe esperar|podr[ií]a (subir|bajar|caer|aumentar|disminuir|corregir)|posible (correcci[oó]n|ca[ií]da|suba|baja)|"
                              r"probablemente|tender[aá]|seguir[aá] (subiendo|bajando)|anticipa|pronostic)\w*", re.I)


def numeros_del_digest(o: Any, out: Set[float] | None = None) -> Set[float]:
    out = set() if out is None else out
    if isinstance(o, bool):
        return out
    if isinstance(o, (int, float)):
        out.add(float(o))
    elif isinstance(o, dict):
        for v in o.values():
            numeros_del_digest(v, out)
    elif isinstance(o, list):
        for v in o:
            numeros_del_digest(v, out)
    elif isinstance(o, str):
        for m in _NUM.finditer(_FECHA.sub(" ", o)):
            x = _a_float(m.group(0))
            if x is not None:
                out.add(x)
    return out


def _a_float(s: str):
    s = s.replace("−", "-").strip(".,")
    if not s:
        return None
    if "," in s and "." in s:                       # 1.234,56 (español) o 1,234.56 (inglés): el último separador es el decimal
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        s = s.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in s:
        s = s.replace(",", ".")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


def cifras(texto: str) -> List[tuple]:
    """(texto citado, valor, decimales). Se ignoran fechas, y los enteros chicos sueltos (conteos, 'hace 4 semanas') que no son datos."""
    out = []
    for m in _NUM.finditer(_FECHA.sub(" ", texto)):
        crudo = m.group(0)
        v = _a_float(crudo)
        if v is None:
            continue
        dec = len(re.split(r"[.,]", crudo)[-1]) if re.search(r"[.,]\d{1,2}$", crudo) else 0
        if dec == 0 and abs(v) < 100:
            continue
        out.append((crudo, v, dec))
    return out


def respaldada(v: float, dec: int, base: Set[float]) -> bool:
    for n in base:
        if round(n, dec) == round(v, dec) or abs(n - v) <= 1e-9 * max(1.0, abs(n)):
            return True
        if dec == 0 and abs(round(n) - v) < 1e-9:
            return True
        # el digest trae el valor en otra escala (% contra fracción)
        if abs(n * 100 - v) <= 0.5 * 10 ** (-dec) and dec > 0:
            return True
    return False


def controles(a: Any, digest: dict) -> Dict[str, Any]:
    ok, motivo = A.validar_analisis(a)
    res: Dict[str, Any] = {"json_ok": ok, "motivo": motivo}
    if not ok:
        return res
    base = numeros_del_digest(digest)
    res["n_temas"] = len(a["temas"])
    res["temas_4a7"] = 4 <= len(a["temas"]) <= 7
    oraciones = [x for x in re.split(r"(?<=[.!?])\s+", a["resumen"].strip()) if x]
    res["resumen_oraciones"] = len(oraciones)
    res["pronostico"] = A.advertencias(a)
    res["pronostico_extra"] = sorted({m.group(0).lower() for t in A._textos(a) for m in PRONOSTICO_EXTRA.finditer(t)})
    esc = a.get("escenarios_condicionales", [])
    res["si_entonces"] = sum(1 for e in esc if re.match(r"\s*(si|entonces)\b", str(e.get("condicion", "")), re.I) or re.match(r"\s*(si|entonces)\b", str(e.get("efecto", "")), re.I))
    todas = [c for t in A._textos(a) for c in cifras(t)]
    sin = [(c, v) for c, v, d in todas if not respaldada(v, d, base)]
    res["cifras_citadas"] = len(todas)
    res["cifras_ok"] = round(100 * (1 - len(sin) / len(todas)), 1) if todas else None
    res["cifras_sin_respaldo"] = [c for c, _ in sin][:25]
    ev = [c for t in a["temas"] for e in t.get("evidencia", []) if isinstance(e, str) for c in cifras(e)]
    sin_ev = [c for c, v, d in ev if not respaldada(v, d, base)]
    res["evidencia_ok"] = round(100 * (1 - len(sin_ev) / len(ev)), 1) if ev else None
    return res


def llamar(modelo: str, sistema: str, usuario: str, num_ctx: int, think, num_predict: int, timeout: int) -> Dict[str, Any]:
    cuerpo: Dict[str, Any] = {"model": modelo, "stream": False, "format": A.ESQUEMA,
                              "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}],
                              "options": {"num_ctx": num_ctx, "temperature": 0, "seed": 1, "num_predict": num_predict}}
    if think is not None:
        cuerpo["think"] = think
    req = urllib.request.Request(OLLAMA + "/api/chat", data=json.dumps(cuerpo).encode(), headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read())
    d["_segundos"] = round(time.time() - t0, 1)
    return d


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--modelo", required=True)
    ap.add_argument("--num-ctx", type=int, default=12288)
    ap.add_argument("--think", choices=["true", "false", "default"], default="default")
    ap.add_argument("--num-predict", type=int, default=6000)
    ap.add_argument("--timeout", type=int, default=3600)
    ap.add_argument("--salida", default=None)
    args = ap.parse_args()
    p = json.loads(Path(args.prompt).read_text(encoding="utf-8"))
    think = None if args.think == "default" else args.think == "true"
    d = llamar(args.modelo, p["sistema"], p["usuario"], args.num_ctx, think, args.num_predict, args.timeout)
    texto = d.get("message", {}).get("content", "")
    try:
        a = json.loads(texto)
    except ValueError:
        a = None
    res = {"modelo": args.modelo, "think": args.think, "num_ctx": args.num_ctx, "segundos": d["_segundos"], "tokens_prompt": d.get("prompt_eval_count"),
           "tokens_salida": d.get("eval_count"), "done_reason": d.get("done_reason"), "controles": controles(a, p["digest"]) if a is not None else {"json_ok": False, "motivo": "no es JSON"}}
    print(json.dumps(res, ensure_ascii=False, indent=1))
    if args.salida:
        Path(args.salida).write_text(json.dumps({"resultado": res, "analisis": a, "crudo": None if a is not None else texto}, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
