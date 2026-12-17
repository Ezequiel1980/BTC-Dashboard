"""
medir_escala.py — una línea por día con lo que hace falta para saber si la plataforma sigue entrando en la VM.

Solo MIDE y agrega una línea a `~/liq-collector/escala_historial.jsonl` (≈1 KB por día). No avisa por Telegram, no borra ni
mueve nada, y no toca ningún archivo del bot ni de sus datos: solo los lee (tamaños y la fecha de modificación).

Qué registra:
  * `ciclo_eventos`: el último ciclo del modelo (`.liq_eventos_ciclo.json`): total, modelo, render y el tope. Con 12 símbolos eran
    211 s sobre 270 s (17/12/2026); cada símbolo nuevo suma unos 17,6 s. Con una línea por día se ve la tendencia en vez de un punto.
  * `disco`: usado, libre y total de `/`.
  * `carpetas_mb`: tamaño de las carpetas que crecen (archivos del mapa, snapshots, backups, datos del real).
  * `archivos_kb`: los JSON que el panel baja completos (`bot_status.json` del demo y del real) y los registros que solo crecen.
  * `volumenes_docker_mb`: los volúmenes de Docker (la base del tracker y la del Journal); `null` si Docker no responde.

Una medición que falla queda en `null` y NO corta las demás: lo contrario sería perder la línea del día por un solo dato.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

HOME = Path(os.path.expanduser(os.environ.get("LIQ_ESCALA_HOME", "~")))
SALIDA = HOME / "liq-collector" / "escala_historial.jsonl"

CARPETAS = {
    "mapa_ciclo": "liq-archivo/mapa_ciclo",
    "mapa_largo": "liq-archivo/mapa_largo",
    "replay": "liq-archivo/replay",
    "liquidaciones": "liq-archivo/liquidaciones",
    "snapshots_pools": "liq-collector/snapshots_pools",
    "cache_modelo": "liq-collector/cache_modelo",
    "liq_real": "liq-real",
    "backups": "backups",
}

ARCHIVOS = {
    "bot_status_demo": "liq-collector/bot_status.json",
    "bot_status_real": "liq-real/bot_status.json",
    "bot_trades_demo": "liq-collector/bot_trades.json",
    "bot_trades_real": "liq-real/bot_trades.json",
    "iman_bitacora": "liq-collector/iman_bitacora.jsonl",
    "flujos_eventos": "liq-collector/flujos_eventos.jsonl",
    "bot_decisiones": "liq-collector/bot_decisiones.jsonl",
}


def tamano_carpeta(ruta: Path) -> Optional[float]:
    """MB de todo lo que hay bajo `ruta` (sin seguir enlaces). None si no existe o no se puede leer."""
    if not ruta.is_dir():
        return None
    total = 0
    try:
        for base, _dirs, files in os.walk(ruta, followlinks=False):
            for f in files:
                try:
                    total += os.lstat(os.path.join(base, f)).st_size
                except OSError:
                    pass
    except OSError:
        return None
    return round(total / 1048576, 1)


def tamano_archivo(ruta: Path) -> Optional[float]:
    try:
        return round(ruta.stat().st_size / 1024, 1)
    except OSError:
        return None


def ciclo_eventos(home: Path) -> Optional[Dict]:
    try:
        d = json.loads((home / "liq-collector" / ".liq_eventos_ciclo.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return {k: d.get(k) for k in ("total", "modelo", "render", "tope")} | {
        "medido_at": datetime.fromtimestamp(d["t"], tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if d.get("t") else None}


_MEDIDAS = {"B": 1 / 1048576, "kB": 1 / 1024, "MB": 1, "GB": 1024, "TB": 1048576}


def _a_mb(texto: str) -> Optional[float]:
    m = re.fullmatch(r"([\d.]+)\s*([kKMGT]?B)", texto.strip())
    if not m:
        return None
    unidad = m.group(2).replace("K", "k")
    return round(float(m.group(1)) * _MEDIDAS.get(unidad, 0), 1)


def volumenes_docker() -> Optional[Dict[str, float]]:
    """De `docker system df -v`: la sección 'Local Volumes'. None si Docker no responde o el formato cambió."""
    try:
        r = subprocess.run(["docker", "system", "df", "-v"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    out: Dict[str, float] = {}
    en_volumenes = False
    for linea in r.stdout.splitlines():
        if linea.startswith("Local Volumes space usage"):
            en_volumenes = True
            continue
        if en_volumenes:
            if not linea.strip():
                if out:
                    break
                continue
            partes = linea.split()
            if partes[0] == "VOLUME" or len(partes) < 3:
                continue
            mb = _a_mb(partes[-1])
            if mb is not None:
                out[partes[0]] = mb
    return out or None


def medir(home: Optional[Path] = None, con_docker: bool = True) -> Dict:
    home = home or HOME
    try:
        du = shutil.disk_usage(home)
        disco = {"usado_gb": round(du.used / 2**30, 2), "libre_gb": round(du.free / 2**30, 2),
                 "total_gb": round(du.total / 2**30, 2)}
    except OSError:
        disco = None
    return {
        "fecha": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ciclo_eventos": ciclo_eventos(home),
        "disco": disco,
        "carpetas_mb": {k: tamano_carpeta(home / v) for k, v in CARPETAS.items()},
        "archivos_kb": {k: tamano_archivo(home / v) for k, v in ARCHIVOS.items()},
        "volumenes_docker_mb": volumenes_docker() if con_docker else None,
    }


def main() -> int:
    linea = medir()
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    with open(SALIDA, "a", encoding="utf-8") as f:
        f.write(json.dumps(linea, ensure_ascii=False) + "\n")
    print(json.dumps(linea, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
