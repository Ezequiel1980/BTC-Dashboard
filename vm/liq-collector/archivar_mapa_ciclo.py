#!/usr/bin/env python3
"""
archivar_mapa_ciclo.py — una foto por hora del mapa de liquidaciones POR EVENTOS (5m/15m/1h/4h/1d) de BTC y ETH, tal como lo mostró el sistema.

Por qué: el ciclo de 5 minutos REESCRIBE liq_eventos_mapa_<SIM>.json, así que el mapa "como se veía" a una hora pasada se pierde. Esas fotos son el set de
validación contra el que se mide la repetición intradía (qa/replay_intradia.py, que lo RECONSTRUYE con datos asentados: no es lo que se mostró) y sirven para
estudiar cuánto de lo que se mostró se cumplió, sin sesgo de anticipación.

Qué escribe, en LIQ_ARCHIVO_DIR (por defecto ~/liq-archivo/mapa_ciclo):
  <SIMBOLO>/AAAAMMDDTHHMMZ.json.xz     el JSON tal cual lo escribió el ciclo; el nombre es su `generado_at` (UTC), no la hora a la que corrió este script

Reglas:
  * Sólo LECTURA del colector: no toca el modelo, el bot ni Telegram.
  * No archiva un mapa viejo: si su `generado_at` tiene más de MAX_EDAD_MIN minutos (el ciclo está frenado), lo salta y avisa.
  * Cada copia se escribe atómica y se verifica releyéndola (mismo contenido que el original) antes de quedar.
  * Idempotente: si ese `generado_at` ya está archivado, no hace nada. Nunca sobrescribe.
  * ROTACIÓN: se borran las fotos de más de RETENER_DIAS días (60 por defecto), por la fecha del NOMBRE (no por mtime), SÓLO después de un archivo bueno de ese
    símbolo (un día sin mapa no vacía la carpeta) y sin tocar nada cuyo nombre no sea el de una foto.

    python archivar_mapa_ciclo.py                 # BTCUSDT y ETHUSDT
    python archivar_mapa_ciclo.py BTCUSDT         # sólo esos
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
ARCHIVO_DIR = Path(os.path.expanduser(os.environ.get("LIQ_ARCHIVO_DIR", "~/liq-archivo/mapa_ciclo")))
SIMBOLOS = [s.strip().upper() for s in os.environ.get("MAPA_CICLO_SIMBOLOS", "BTCUSDT,ETHUSDT").split(",") if s.strip()]
MAX_EDAD_MIN = float(os.environ.get("MAPA_CICLO_MAX_EDAD_MIN", "25"))
RETENER_DIAS = float(os.environ.get("MAPA_CICLO_RETENER_DIAS", "60"))
PRESET_XZ = 6
NOMBRE = re.compile(r"^(\d{8}T\d{4}Z)\.json\.xz$")


def _parsear(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def nombre_de(gen: datetime) -> str:
    return gen.strftime("%Y%m%dT%H%MZ") + ".json.xz"


def archivar_uno(simbolo: str, ahora: datetime | None = None) -> str:
    """'ok', 'ya' (ese generado_at ya estaba), 'viejo', 'sin_archivo' o 'ilegible'. Lanza si la copia no verifica."""
    ahora = ahora or datetime.now(timezone.utc)
    origen = DATA_DIR / f"liq_eventos_mapa_{simbolo}.json"
    if not origen.exists():
        return "sin_archivo"
    crudo = origen.read_bytes()
    try:
        gen = _parsear(json.loads(crudo)["generado_at"])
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
    print(f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} archivar_mapa_ciclo: {cuenta}" + (f" · rotadas {rotadas}" if rotadas else ""), flush=True)
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
