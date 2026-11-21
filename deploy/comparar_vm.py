#!/usr/bin/env python3
"""
comparar_vm.py - compara lo que hay en la VM con el repo (solo lectura de ambos lados).

Uso:
  ssh openclaw-vm2 'cd ~ && for d in liq-collector btc-cycle-collector informe-collector; do find $d -maxdepth 3 \\( -name venv -o -name __pycache__ \\) -prune -o -type f \\( -name "*.py" -o -name "*.sh" \\) -print0; done | xargs -0 sha256sum; sha256sum healthcheck.py dashboard_context.py' > vm_sha.txt
  python deploy/comparar_vm.py vm_sha.txt [--salida deploy/estado_vm/AAAA-MM-DD.md]

Para cada archivo de la VM busca su par en el repo (misma ruta relativa al directorio del colector, o el mismo nombre en cualquier carpeta del
repo) y compara sha256 IGNORANDO los fin de línea (el árbol de trabajo en Windows es CRLF; la VM, LF). Clasifica en IDENTICO, DIFERENTE,
SOLO_VM (no existe en el repo) y AMBIGUO (el nombre aparece en varias carpetas del repo y ninguna coincide).
No imprime contenidos ni toca secretos: solo rutas y hashes cortos.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
IGNORAR = {"venv", ".venv", "node_modules", "__pycache__", ".git", "dist", "archivo"}


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def indice_repo() -> dict[str, list[Path]]:
    por_nombre: dict[str, list[Path]] = {}
    for p in REPO.rglob("*"):
        if p.is_file() and p.suffix in (".py", ".sh") and not (set(p.relative_to(REPO).parts) & IGNORAR):
            por_nombre.setdefault(p.name, []).append(p)
    return por_nombre


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    salida = None
    if "--salida" in sys.argv:
        salida = Path(sys.argv[sys.argv.index("--salida") + 1])
        args = [a for a in args if a != str(salida)]
    vm = []
    for linea in Path(args[0]).read_text(encoding="utf-8").splitlines():
        partes = linea.split(None, 1)
        if len(partes) == 2 and len(partes[0]) == 64:
            vm.append((partes[0], partes[1].strip()))
    idx = indice_repo()
    res: dict[str, list[str]] = {"IDENTICO": [], "DIFERENTE": [], "SOLO_VM": [], "AMBIGUO": []}
    for h, ruta in sorted(vm, key=lambda t: t[1]):
        rel = Path(ruta)
        resto = Path(*rel.parts[1:]) if len(rel.parts) > 1 else rel          # sin el directorio de nivel 1 (liq-collector/...)
        cands = idx.get(rel.name, [])
        exacto = [c for c in cands if c.relative_to(REPO).as_posix().endswith(resto.as_posix())] or cands
        if not exacto:
            res["SOLO_VM"].append(ruta)
            continue
        iguales = [c for c in exacto if sha(c) == h]
        if iguales:
            res["IDENTICO"].append(ruta)
        elif len(exacto) == 1:
            res["DIFERENTE"].append(f"{ruta}  <->  {exacto[0].relative_to(REPO).as_posix()}")
        else:
            res["AMBIGUO"].append(f"{ruta}  <->  {', '.join(c.relative_to(REPO).as_posix() for c in exacto)}")
    out = [f"# Relevamiento VM vs repo ({len(vm)} archivos .py/.sh en la VM)", ""]
    for k, v in res.items():
        out.append(f"- {k}: {len(v)}")
    for k in ("DIFERENTE", "AMBIGUO", "SOLO_VM"):
        out += ["", f"## {k} ({len(res[k])})", ""] + [f"- {x}" for x in res[k]]
    texto = "\n".join(out) + "\n"
    if salida:
        salida.parent.mkdir(parents=True, exist_ok=True)
        salida.write_text(texto, encoding="utf-8")
    print(texto)
    return 1 if res["DIFERENTE"] else 0


if __name__ == "__main__":
    sys.exit(main())
