#!/usr/bin/env python3
"""Importa el brief matinal desde el artefacto de Claude web a la plataforma, sin API de pago.

Corre en la PC de Ezequiel (no en la VM: la VM no puede leer claude.ai). Flujo:
  1. Si el brief de hoy (hora de Argentina) ya se importó, no hace nada (no llama a Claude).
  2. Llama a `claude -p` (sesión del plan, sin API key) con UNA sola herramienta permitida: read_artifact.
     El modelo sólo pide la lectura; NO copia nada: el JSON se extrae acá, del resultado de la herramienta.
  3. Valida el JSON, arma el HTML mínimo que entiende brief_importar.py, lo sube por scp y lo importa en la VM.
El texto del artefacto se trata como dato: nunca se ejecuta ni se le pasa al modelo otra herramienta.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ARTEFACTO = "https://claude.ai/artifact/9qcMEA3brxQSNeURRexzES"
VM = "ubuntu@openclaw-vm2"
DIR = Path.home() / "brief-cron"
LOG = DIR / "brief_local.log"
ESTADO = DIR / "ultimo_importado.txt"
TRABAJO = DIR / "work"          # carpeta vacía: claude no carga el contexto del repo
SIN_VENTANA = 0x08000000 if sys.platform == "win32" else 0   # CREATE_NO_WINDOW: que no parpadee una consola
INTENTOS = 3
PAUSA_INTENTOS = 30   # segundos entre intentos
HERRAMIENTA = "mcp__claude-artifacts__read_artifact"
PROMPT = (
    f"Usá la herramienta read_artifact con slug {ARTEFACTO} y SIN offset ni limit. "
    "Si la respuesta trae next_offset y todavía no leíste el cierre </script> del bloque brief-data, "
    "seguí llamando con ese offset. No hagas nada más y no resumas: respondé solo 'listo'."
)


def log(msg: str) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    linea = f"{datetime.now().isoformat(timespec='seconds')} {msg}"
    print(linea)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(linea + "\n")


def hoy_art() -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=3)).date().isoformat()


def textos_de_herramienta(salida: str) -> list[str]:
    """Los resultados de tool_result del stream-json de claude, en orden."""
    out = []
    for linea in salida.splitlines():
        try:
            ev = json.loads(linea)
        except ValueError:
            continue
        if ev.get("type") != "user":
            continue
        cont = (ev.get("message") or {}).get("content")
        if not isinstance(cont, list):
            continue
        for c in cont:
            if isinstance(c, dict) and c.get("type") == "tool_result":
                t = c.get("content")
                if isinstance(t, list):
                    t = "".join(x.get("text", "") for x in t if isinstance(x, dict))
                if isinstance(t, str):
                    out.append(t)
    return out


def cuerpo(resultado: str) -> str:
    """El documento dentro del envoltorio <untrusted-document-ID>…</untrusted-document-ID> (el último par; el primero es el título)."""
    m = re.search(r"<untrusted-document-([0-9a-f]+)>", resultado)
    if not m:
        return ""
    tag = m.group(1)
    ini = resultado.rfind(f"<untrusted-document-{tag}>") + len(f"<untrusted-document-{tag}>")
    fin = resultado.rfind(f"</untrusted-document-{tag}>")
    return resultado[ini:fin] if fin > ini else ""


def extraer_json(salida: str) -> dict:
    # El CLI a veces devuelve el documento sin el envoltorio <untrusted-document-…>: en ese caso se usa el texto tal cual.
    doc = "".join(cuerpo(t) or t for t in textos_de_herramienta(salida))
    m = re.search(r'id="brief-data">\s*(.*?)\s*</script>', doc, re.S)
    if not m:
        raise ValueError("no encontré el bloque brief-data en lo que devolvió read_artifact")
    return json.loads(m.group(1))


def main() -> int:
    DIR.mkdir(parents=True, exist_ok=True)
    TRABAJO.mkdir(exist_ok=True)
    hoy = hoy_art()
    if ESTADO.exists() and ESTADO.read_text(encoding="utf-8").strip() == hoy:
        log(f"ya importado el de {hoy}: nada que hacer")
        return 0

    # La lectura falla de vez en cuando (el modelo no trae el bloque a la primera y
    # sí al reintentar): se reintenta acá mismo antes de dar el día por perdido.
    brief = None
    for intento in range(1, INTENTOS + 1):
        log(f"leyendo el artefacto con claude -p (intento {intento}/{INTENTOS})")
        r = subprocess.run(
            ["claude", "-p", PROMPT, "--allowedTools", HERRAMIENTA, "--model", "haiku",
             "--output-format", "stream-json", "--verbose"],
            cwd=TRABAJO, capture_output=True, creationflags=SIN_VENTANA, text=True, encoding="utf-8", timeout=600, shell=sys.platform == "win32",
        )
        if r.returncode != 0:
            log(f"claude falló ({r.returncode}): {r.stderr.strip()[:300]}")
        else:
            try:
                brief = extraer_json(r.stdout)
                break
            except Exception as e:  # noqa: BLE001 - se informa y se reintenta, no se importa nada a medias
                log(f"no se pudo extraer el brief: {e}")
                # Se guarda la salida cruda para diagnosticar después (14/12: 6 fallos seguidos sin causa visible).
                (DIR / f"fallo_{datetime.now():%Y%m%d_%H%M%S}_{intento}.jsonl").write_text(r.stdout, encoding="utf-8")
        if intento < INTENTOS:
            time.sleep(PAUSA_INTENTOS)
    if brief is None:
        return 1

    fecha = str(brief.get("fecha_iso", ""))
    if fecha != hoy:
        log(f"el artefacto todavía es del {fecha or '?'} (hoy es {hoy}): se reintenta más tarde")
        return 2

    with tempfile.TemporaryDirectory() as td:
        html = Path(td) / f"brief_{fecha}.html"
        html.write_text(
            '<!doctype html><html><head><meta charset="utf-8"></head><body>\n'
            '<script type="application/json" id="brief-data">\n'
            + json.dumps(brief, ensure_ascii=False, indent=1) + "\n</script>\n</body></html>\n", encoding="utf-8")
        destino = f"/tmp/brief_{fecha}.html"
        s = subprocess.run(["scp", "-q", str(html), f"{VM}:{destino}"], capture_output=True, creationflags=SIN_VENTANA, text=True, timeout=120)
        if s.returncode != 0:
            log(f"scp falló: {s.stderr.strip()[:300]}")
            return 1
    i = subprocess.run(
        ["ssh", VM, f"cd ~/liq-collector && ./venv/bin/python3 brief_importar.py --archivo {destino}"],
        capture_output=True, creationflags=SIN_VENTANA, text=True, timeout=120)
    salida = (i.stdout + i.stderr).strip()
    if i.returncode != 0 or "ok" not in salida:
        log(f"la importación falló ({i.returncode}): {salida[:300]}")
        return 1
    ESTADO.write_text(fecha, encoding="utf-8")
    log(f"importado {fecha}: {salida.splitlines()[-1] if salida else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
