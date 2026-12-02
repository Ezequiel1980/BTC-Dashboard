#!/usr/bin/env python3
"""
brief_importar.py — carga en la plataforma el BRIEF MATINAL que genera la tarea de Claude web (artefacto "Brief Matinal Ezequiel").

NO llama a ningún modelo ni a ninguna API: sólo valida un JSON y lo guarda. (Se descartó generarlo en la VM con la API de Anthropic porque el uso de la API cuesta
y Ezequiel no quiere pagarlo, 2026-12-01; el brief lo sigue generando Claude web con su plan.)

Entrada: el HTML del artefacto (el brief vive en `<script type="application/json" id="brief-data">`) o directamente el JSON. `--archivo -` lee de stdin.
Salida (LIQ_DATA_DIR): brief_diario.json (nginx: /api/brief-diario.json) con el brief más reciente en `actual` y hasta 30 días anteriores, y una copia por día en
~/liq-archivo/brief_diario/AAAA-MM-DD.json. Importar dos veces el mismo día reemplaza; importar un día viejo no pisa al más nuevo (queda en `anteriores`).

    python brief_importar.py --archivo brief.html
    python brief_importar.py --archivo - < brief.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, List, Optional, Tuple

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
ARCHIVO_DIR = Path(os.path.expanduser(os.environ.get("BRIEF_ARCHIVO_DIR", "~/liq-archivo/brief_diario")))
SALIDA = "brief_diario.json"
MAX_ANTERIORES = 30
MAX_BYTES = 2_000_000
AVISO = "Brief de contexto para decisión propia, no asesoramiento financiero. Lo genera Claude web con noticias de la web; las oportunidades son CONDICIONALES y hay que validarlas en el gráfico y en el mapa."

_BLOQUE = re.compile(r'<script[^>]*\bid=["\']brief-data["\'][^>]*>(.*?)</script>', re.S | re.I)
_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def extraer_brief(texto: str) -> Any:
    """El JSON del brief: del bloque `brief-data` si la entrada es el HTML del artefacto, o la entrada entera si ya es JSON. ValueError si no hay ninguno válido."""
    m = _BLOQUE.search(texto or "")
    crudo = m.group(1) if m else (texto or "")
    try:
        return json.loads(crudo)
    except ValueError as e:
        if not m and re.search(r"<(!doctype|html|div|body)\b", texto or "", re.I):      # HTML estático de la «Mesa»: se lee con brief_desde_html
            try:
                try:
                    from brief_desde_html import convertir
                except ImportError:                                                      # ejecutado desde otra carpeta / como paquete
                    from vm.liq_collector.brief_desde_html import convertir              # type: ignore  # pragma: no cover
                return convertir(texto)
            except ImportError:
                pass
        raise ValueError(f"no hay un JSON de brief válido en la entrada: {e}") from e


def validar_brief(b: Any) -> Tuple[bool, str]:
    """Forma mínima que la pantalla necesita. Es tolerante con los campos de detalle (la pantalla los normaliza); exige lo que identifica y da sentido al brief."""
    if not isinstance(b, dict):
        return False, "no es un objeto"
    if not isinstance(b.get("fecha_iso"), str) or not _FECHA.match(b["fecha_iso"]):
        return False, "falta fecha_iso (AAAA-MM-DD)"
    v = b.get("veredicto")
    if not isinstance(v, dict) or not isinstance(v.get("regimen"), str) or not v["regimen"].strip():
        return False, "veredicto sin régimen"
    noticias = b.get("noticias") if isinstance(b.get("noticias"), dict) else {}
    if not (noticias.get("global") or noticias.get("argentina") or b.get("calendario") or b.get("tablero")):
        return False, "sin noticias, calendario ni tablero"
    for k in ("calendario", "earnings", "tablero", "oportunidades", "implicancias", "riesgos", "fuentes"):
        if k in b and not isinstance(b[k], list):
            return False, f"{k} no es una lista"
    return True, ""


def combinar(previo: dict, brief: dict, importado_at: str) -> dict:
    """Todos los días conocidos (los guardados + el nuevo, que gana si repite fecha), del más nuevo al más viejo: el primero es `actual`, siguen hasta MAX_ANTERIORES."""
    dias = {}
    for x in [(previo or {}).get("actual")] + list((previo or {}).get("anteriores") or []):
        if x and isinstance(x.get("fecha"), str) and x.get("brief"):
            dias[x["fecha"]] = {"fecha": x["fecha"], "importado_at": x.get("importado_at"), "brief": x["brief"]}
    dias[brief["fecha_iso"]] = {"fecha": brief["fecha_iso"], "importado_at": importado_at, "brief": brief}
    orden = [dias[f] for f in sorted(dias, reverse=True)]
    return {"aviso": AVISO, "estado": "ok", "actual": orden[0], "anteriores": orden[1:1 + MAX_ANTERIORES], "ultimo_error": None}


def _leer_json(ruta: Path) -> dict:
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except Exception:                                   # noqa: BLE001
        return {}


def _escribir_atomico(ruta: Path, obj: dict) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, ruta)


def main(argv: Optional[List[str]] = None, ahora_dt: Optional[datetime] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--archivo", required=True, help="HTML del artefacto o JSON del brief; '-' = stdin")
    args = ap.parse_args(argv)
    ahora = (ahora_dt or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        texto = sys.stdin.read() if args.archivo == "-" else Path(args.archivo).read_text(encoding="utf-8")
        if len(texto.encode("utf-8")) > MAX_BYTES:
            raise ValueError(f"la entrada pesa más de {MAX_BYTES} bytes")
        brief = extraer_brief(texto)
        ok, motivo = validar_brief(brief)
        if not ok:
            raise ValueError(f"brief inválido: {motivo}")
    except (OSError, ValueError) as e:
        print(f"{ahora} brief_importar: no se importó: {e}", flush=True)
        return 2                                          # no toca el archivo de salida: lo bueno que hubiera queda como estaba
    previo = _leer_json(DATA_DIR / SALIDA)
    nuevo = combinar(previo, brief, ahora)
    _escribir_atomico(DATA_DIR / SALIDA, nuevo)
    _escribir_atomico(ARCHIVO_DIR / f"{brief['fecha_iso']}.json", {"importado_at": ahora, "brief": brief})
    print(f"{ahora} brief_importar: ok ({brief['fecha_iso']}; actual={nuevo['actual']['fecha']}, anteriores={len(nuevo['anteriores'])})", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
