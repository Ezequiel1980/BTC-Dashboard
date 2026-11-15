#!/usr/bin/env python3
"""
Escanea archivos en busca de secretos ANTES de subirlos a un repositorio.

    escanear_secretos.py ARCHIVO... [--envs ARCHIVO.env ...]

Sale con 1 si encuentra algo, y NUNCA imprime lo encontrado: sólo archivo, línea y tipo. Imprimir el secreto en el aviso lo
dejaría en un log, que es justo lo que se quiere evitar.

Qué busca:
  * los VALORES REALES de las variables secretas de los .env que se le pasan (token, clave, secreto, URL, contraseña, key): si el
    valor aparece en cualquier archivo, es un hallazgo seguro;
  * formas conocidas: token de bot de Telegram, URL de healthchecks, bloques de clave privada, claves de AWS, pares
    `clave = valor` con nombre sospechoso, clave privada de Ethereum (0x + 64 hex, que también es la forma de un hash de
    transacción: se marca como "revisar").
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Iterable, List, Tuple

NOMBRE_SECRETO = re.compile(r"(token|secret|secreto|passw|clave|api[_-]?key|private|credencial|auth|url|webhook|key)", re.I)
NO_SECRETOS = {"demo", "testnet", "mainnet", "true", "false", "on", "off", "usdt", "v1", "v2", "v3", "v4", "1", "0", ""}

PATRONES: List[Tuple[str, "re.Pattern[str]"]] = [
    ("token de bot de Telegram", re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b")),
    ("URL de healthchecks", re.compile(r"hc-ping\.com/[A-Za-z0-9-]{8,}", re.I)),
    ("bloque de clave privada", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("clave de acceso de AWS", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("token de GitHub", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("par clave=valor con nombre sospechoso",
     re.compile(r"(api[_-]?key|api[_-]?secret|secret|token|passw(?:or)?d|authorization|bearer)[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9_\-/+=]{16,}", re.I)),
    ("posible clave privada de Ethereum (o hash de tx): revisar", re.compile(r"\b0x[0-9a-fA-F]{64}\b")),
]


def valores_secretos(envs: Iterable[Path]) -> List[str]:
    """Los valores de las variables de nombre sospechoso de cada .env (lo bastante largos para no dar falsos positivos)."""
    out: List[str] = []
    for ruta in envs:
        try:
            lineas = Path(ruta).read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            continue
        for ln in lineas:
            ln = ln.strip()
            if not ln or ln.startswith("#"):
                continue
            if "=" not in ln:                      # un archivo que es SOLO el secreto (p. ej. panel_token)
                if len(ln) >= 16 and " " not in ln and "{" not in ln:
                    out.append(ln)
                continue
            nombre, valor = ln.split("=", 1)
            valor = valor.strip().strip("'\"")
            if NOMBRE_SECRETO.search(nombre) and len(valor) >= 8 and valor.lower() not in NO_SECRETOS:
                out.append(valor)
    return list(dict.fromkeys(out))


def escanear(archivos: Iterable[Path], envs: Iterable[Path] = ()) -> List[Tuple[str, int, str]]:
    """Devuelve [(archivo, línea, tipo)]. Nunca devuelve el texto encontrado."""
    secretos = valores_secretos(envs)
    hallazgos: List[Tuple[str, int, str]] = []
    for ruta in archivos:
        try:
            with open(ruta, "r", encoding="utf-8", errors="ignore") as f:
                for n, linea in enumerate(f, 1):
                    for s in secretos:
                        if s in linea:
                            hallazgos.append((str(ruta), n, "valor real de un .env"))
                            break
                    for tipo, pat in PATRONES:
                        if pat.search(linea):
                            hallazgos.append((str(ruta), n, tipo))
        except OSError as e:
            hallazgos.append((str(ruta), 0, f"no se pudo leer ({type(e).__name__})"))
    return hallazgos


def main(argv: List[str]) -> int:
    archivos: List[Path] = []
    envs: List[Path] = []
    destino = archivos
    for a in argv:
        if a == "--envs":
            destino = envs
        else:
            destino.append(Path(os.path.expanduser(a)))
    if not archivos:
        print("uso: escanear_secretos.py ARCHIVO... [--envs ARCHIVO.env ...]", file=sys.stderr)
        return 2
    h = escanear(archivos, envs)
    for ruta, n, tipo in h:
        print(f"{ruta}:{n}: {tipo}")
    print(f"escaneados {len(archivos)} archivos con {len(valores_secretos(envs))} valores de .env: "
          f"{'HALLAZGOS: ' + str(len(h)) if h else 'sin hallazgos'}")
    return 1 if h else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
