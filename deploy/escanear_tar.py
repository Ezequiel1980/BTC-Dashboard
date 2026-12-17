#!/usr/bin/env python3
"""
Busca los VALORES REALES de los .env dentro de un .tar que llega por la entrada estándar, ANTES de darlo por bueno.

    zstd -dc copia.tar.zst | escanear_tar.py --envs ARCHIVO.env ...

Es la versión para archivos grandes de deploy/escanear_secretos.py y a propósito busca MENOS: solo los valores reales de las variables secretas
de los .env que se le pasan (un hallazgo seguro) y nombres de archivo que no deberían estar en una copia (.env, panel_token, claves). No aplica las
formas genéricas (0x + 64 hex, "clave=valor"): en los datos del tracker hay miles de hashes de transacciones y esas reglas marcarían todo.

Sale con 1 si encuentra algo y NUNCA imprime lo encontrado: solo el nombre del archivo dentro del tar y el tipo. Solo lee archivos de texto por
extensión (los .db, .xz y .gz no se escanean: son binarios).
"""

from __future__ import annotations

import importlib.util
import os
import sys
import tarfile
from pathlib import Path
from typing import List, Tuple

EXT_TEXTO = {".json", ".jsonl", ".csv", ".txt", ".md", ".py", ".sh", ".yml", ".yaml", ".conf", ".ini", ".toml", ".cfg", ".html", ".js", ".bak"}
NOMBRES_PROHIBIDOS = {".env", "panel_token", "journal.key", "bitunix.env", "alertas.env", "openclaw.json"}

_aqui = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("escanear_secretos", _aqui / "escanear_secretos.py")
_es = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_es)


def nombre_prohibido(nombre: str) -> bool:
    base = os.path.basename(nombre)
    return base in NOMBRES_PROHIBIDOS or base.startswith(".env.") or base.endswith(".env") or base.endswith(".key") or base.endswith(".pem")


def escanear_tar(flujo, envs: List[Path]) -> Tuple[List[Tuple[str, str]], int]:
    """Devuelve ([(miembro, tipo)], cantidad de archivos de texto leídos). No devuelve nunca el texto encontrado."""
    secretos = [s.encode("utf-8") for s in _es.valores_secretos(envs)]
    hallazgos: List[Tuple[str, str]] = []
    leidos = 0
    with tarfile.open(fileobj=flujo, mode="r|") as tf:
        for m in tf:
            if not m.isfile():
                continue
            if nombre_prohibido(m.name):
                hallazgos.append((m.name, "archivo que no debe ir en una copia"))
                continue
            if os.path.splitext(m.name)[1].lower() not in EXT_TEXTO:
                continue
            f = tf.extractfile(m)
            if f is None:
                continue
            leidos += 1
            for linea in f:
                if any(s in linea for s in secretos):
                    hallazgos.append((m.name, "valor real de un .env"))
                    break
    return hallazgos, leidos


def main(argv: List[str]) -> int:
    envs: List[Path] = []
    if "--envs" in argv:
        i = argv.index("--envs")
        envs = [Path(os.path.expanduser(a)) for a in argv[i + 1:]]
    n_valores = len(_es.valores_secretos(envs))
    if n_valores == 0:
        print("escanear_tar: sin valores de .env para buscar: no se puede dar la copia por limpia", file=sys.stderr)
        return 2
    try:
        h, leidos = escanear_tar(sys.stdin.buffer, envs)
    except (tarfile.TarError, OSError) as e:
        print(f"escanear_tar: no se pudo leer el tar ({type(e).__name__})", file=sys.stderr)
        return 2
    for nombre, tipo in h:
        print(f"{nombre}: {tipo}")
    print(f"escaneados {leidos} archivos de texto con {n_valores} valores de .env: {'HALLAZGOS: ' + str(len(h)) if h else 'sin hallazgos'}")
    return 1 if h else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
