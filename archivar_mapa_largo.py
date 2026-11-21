#!/usr/bin/env python3
"""
archivar_mapa_largo.py — guarda una copia diaria del mapa largo (1D, 365 días) de cada símbolo.

Por qué: mapa_largo_cron.py REESCRIBE cada madrugada el mismo archivo (liq_eventos_mapa_<SIM>LARGO.json), así que el mapa "como se veía"
un día pasado se pierde. Sin esa foto no se puede hacer una repetición (replay) exacta del mapa 1D ni medir sin sesgo de anticipación.

Qué escribe, en LIQ_ARCHIVO_DIR (por defecto ~/liq-archivo/mapa_largo):
  <SIMBOLO>/AAAA-MM-DD.json.gz        el JSON tal cual lo escribió el cron (el día es el de su `generado_at`, en UTC)
  <SIMBOLO>/AAAA-MM-DD.estado.json    la entrada de mapa_largo_estado.json de ese símbolo (trae el exponente `f` del día)

Reglas:
  * Sólo LECTURA del colector: no toca el mapa, el modelo ni el bot. Corre después del cron del mapa (03:40).
  * No archiva un archivo viejo: si su `generado_at` tiene más de MAX_EDAD_H horas (el cron falló y quedó el de ayer), lo salta y avisa.
  * Cada copia se escribe atómica y se verifica releyéndola (gz íntegro, mismo contenido que el original) antes de dejarla en su lugar.
  * Idempotente: si el día ya está archivado, no hace nada. Nunca borra ni sobrescribe un archivo existente.

    python archivar_mapa_largo.py            # todos los LARGO que haya en el directorio del colector
    python archivar_mapa_largo.py BTCUSDT    # sólo esos
"""
from __future__ import annotations

import gzip
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
ARCHIVO_DIR = Path(os.path.expanduser(os.environ.get("LIQ_ARCHIVO_DIR", "~/liq-archivo/mapa_largo")))
MAX_EDAD_H = float(os.environ.get("MAPA_LARGO_ARCHIVO_MAX_EDAD_H", "30"))
SUFIJO = "LARGO.json"
PREFIJO = "liq_eventos_mapa_"


def _parsear(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _escribir_atomico(destino: Path, datos: bytes, verificar) -> None:
    tmp = destino.with_name(destino.name + ".tmp")
    tmp.write_bytes(datos)
    try:
        verificar(tmp)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, destino)


def archivar_uno(simbolo: str, estado: dict, ahora: datetime | None = None) -> str:
    """Devuelve 'ok', 'ya' (ya estaba archivado), 'viejo', 'sin_archivo' o 'ilegible'. Lanza si la copia no verifica."""
    ahora = ahora or datetime.now(timezone.utc)
    origen = DATA_DIR / f"{PREFIJO}{simbolo}{SUFIJO}"
    if not origen.exists():
        return "sin_archivo"
    crudo = origen.read_bytes()
    try:
        gen = _parsear(json.loads(crudo)["generado_at"])
    except Exception:                                   # noqa: BLE001
        return "ilegible"
    if (ahora - gen).total_seconds() > MAX_EDAD_H * 3600:
        return "viejo"
    dia = gen.strftime("%Y-%m-%d")
    carpeta = ARCHIVO_DIR / simbolo
    carpeta.mkdir(parents=True, exist_ok=True)
    destino = carpeta / f"{dia}.json.gz"
    if destino.exists():
        return "ya"

    def _verifica(p: Path) -> None:
        if gzip.decompress(p.read_bytes()) != crudo:
            raise RuntimeError(f"{p.name}: la copia no coincide con el original")

    _escribir_atomico(destino, gzip.compress(crudo, 9, mtime=0), _verifica)
    est = estado.get(simbolo)
    if est is not None:
        ruta_est = carpeta / f"{dia}.estado.json"
        if not ruta_est.exists():
            _escribir_atomico(ruta_est, json.dumps(est, indent=1, ensure_ascii=False).encode("utf-8"),
                              lambda p: json.loads(p.read_text(encoding="utf-8")))
    return "ok"


def main(argv: list[str]) -> int:
    simbolos = argv or sorted(p.name[len(PREFIJO):-len(SUFIJO)] for p in DATA_DIR.glob(f"{PREFIJO}*{SUFIJO}"))
    try:
        estado = json.loads((DATA_DIR / "mapa_largo_estado.json").read_text(encoding="utf-8"))
    except Exception:                                   # noqa: BLE001
        estado = {}
    cuenta: dict[str, int] = {}
    fallos = 0
    for s in simbolos:
        try:
            r = archivar_uno(s, estado)
        except Exception as e:                          # noqa: BLE001
            r, fallos = f"FALLO ({e})", fallos + 1
        clave = r.split(" ")[0]
        cuenta[clave] = cuenta.get(clave, 0) + 1
        if r not in ("ok", "ya"):
            print(f"{s}: {r}", flush=True)
    print(f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} archivar_mapa_largo: {cuenta}", flush=True)
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
