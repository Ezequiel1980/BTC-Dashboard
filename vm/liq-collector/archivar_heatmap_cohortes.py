#!/usr/bin/env python3
"""
archivar_heatmap_cohortes.py — una foto por hora del mapa de COHORTES (liq_heatmap_<SIM>.json) de BTC y ETH, tal como lo leyó el bot.

Por qué: el bot decide con el modelo de cohortes (niveles_del_dia.py lee liq_heatmap_<SIM>.json), y ese archivo se REESCRIBE cada 5 minutos: el mapa "como lo vio el bot"
a una hora pasada se pierde. Hasta hoy lo único que quedaba era `nivel_objetivo` en las decisiones. Estas fotos permiten estudiar el modelo de cohortes con datos
as-of, sin reconstruir el pasado (la reconstrucción tiene anticipación; ver investigacion/rebote_pools.py).

Qué escribe, en LIQ_ARCHIVO_DIR (por defecto ~/liq-archivo/heatmap_cohortes):
  <SIMBOLO>/AAAAMMDDTHHMMZ.json.xz     el JSON tal cual lo escribió liq_heatmap.py; el nombre es su `generated_at` (UTC), no la hora a la que corrió este script

Reglas (las mismas que archivar_mapa_ciclo.py):
  * Sólo LECTURA del colector: no toca el modelo, el bot ni Telegram, ni hace pedidos a ningún exchange.
  * No archiva un mapa viejo: si su `generated_at` tiene más de MAX_EDAD_MIN minutos (liq_heatmap.py está frenado), lo salta y avisa.
  * Cada copia se escribe atómica y se verifica releyéndola antes de quedar. Idempotente. Nunca sobrescribe.
  * ROTACIÓN: se borran las fotos de más de RETENER_DIAS días (90 por defecto; 0 = no borrar nunca), por la fecha del NOMBRE, SÓLO después de un archivo bueno de ese
    símbolo y sin tocar nada cuyo nombre no sea el de una foto.

    python archivar_heatmap_cohortes.py                 # BTCUSDT y ETHUSDT
    python archivar_heatmap_cohortes.py BTCUSDT         # sólo esos
"""
from __future__ import annotations

import json
import lzma
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
ARCHIVO_DIR = Path(os.path.expanduser(os.environ.get("LIQ_ARCHIVO_DIR", "~/liq-archivo/heatmap_cohortes")))
SIMBOLOS = [s.strip().upper() for s in os.environ.get("HEATMAP_COHORTES_SIMBOLOS", "BTCUSDT,ETHUSDT").split(",") if s.strip()]
MAX_EDAD_MIN = float(os.environ.get("HEATMAP_COHORTES_MAX_EDAD_MIN", "25"))
RETENER_DIAS = float(os.environ.get("HEATMAP_COHORTES_RETENER_DIAS", "90"))
PRESET_XZ = 6
NOMBRE = re.compile(r"^(\d{8}T\d{4}Z)\.json\.xz$")


def _parsear(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def nombre_de(gen: datetime) -> str:
    return gen.strftime("%Y%m%dT%H%MZ") + ".json.xz"


def archivar_uno(simbolo: str, ahora: datetime | None = None) -> str:
    """'ok', 'ya' (ese generado_at ya estaba), 'viejo', 'sin_archivo' o 'ilegible'. Lanza si la copia no verifica."""
    ahora = ahora or datetime.now(timezone.utc)
    origen = DATA_DIR / f"liq_heatmap_{simbolo}.json"
    if not origen.exists():
        return "sin_archivo"
    crudo = origen.read_bytes()
    try:
        gen = _parsear(json.loads(crudo)["generated_at"])
    except Exception:                                   # noqa: BLE001
        return "ilegible"
    if (ahora - gen).total_seconds() > MAX_EDAD_MIN * 60:
        return "viejo"
    carpeta = ARCHIVO_DIR / simbolo
    carpeta.mkdir(parents=True, exist_ok=True)
    destino = carpeta / nombre_de(gen)
    if destino.exists():
        return "ya"
    comprimido = lzma.compress(crudo, preset=PRESET_XZ)
    if lzma.decompress(comprimido) != crudo:
        raise RuntimeError(f"{destino.name}: la copia no coincide con el original")
    tmp = destino.with_name(destino.name + ".tmp")
    tmp.write_bytes(comprimido)
    os.replace(tmp, destino)
    return "ok"


def rotar(simbolo: str, ahora: datetime | None = None) -> int:
    """Borra las fotos de más de RETENER_DIAS días (por el nombre). Devuelve cuántas. No toca nada que no tenga el nombre de una foto."""
    ahora = ahora or datetime.now(timezone.utc)
    corte = ahora - timedelta(days=RETENER_DIAS)
    carpeta = ARCHIVO_DIR / simbolo
    borradas = 0
    for f in carpeta.glob("*"):
        m = NOMBRE.match(f.name)
        if not m:
            continue
        try:
            t = datetime.strptime(m.group(1), "%Y%m%dT%H%MZ").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if t < corte:
            f.unlink()
            borradas += 1
    return borradas


def main(argv: list[str]) -> int:
    simbolos = [a.upper() for a in argv] or SIMBOLOS
    cuenta: dict[str, int] = {}
    fallos = 0
    rotadas = 0
    for s in simbolos:
        try:
            r = archivar_uno(s)
        except Exception as e:                          # noqa: BLE001
            r, fallos = f"FALLO ({e})", fallos + 1
        clave = r.split(" ")[0]
        cuenta[clave] = cuenta.get(clave, 0) + 1
        if r not in ("ok", "ya"):
            print(f"{s}: {r}", flush=True)
        elif RETENER_DIAS > 0:
            rotadas += rotar(s)                         # sólo después de un archivo bueno de ESTE símbolo
    print(f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} archivar_heatmap_cohortes: {cuenta}" + (f" · rotadas {rotadas}" if rotadas else ""), flush=True)
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
