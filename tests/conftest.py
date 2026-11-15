"""
En la VM sólo se corren los tests de lo que está DESPLEGADO.

El deploy sube todos los `test_*.py`, pero no todos los módulos: los estudios de investigación (Fases 10 a 15) y sus tests viven sólo
en el repo. Antes el pytest de la VM fallaba en la colección ("No module named 'emision_usdt_estudio'") y el deploy decía "tests OK"
igual. Con `LIQ_TESTS_SOLO_DESPLEGADO=1` (lo pone deploy.sh) se ignoran, y se listan, los archivos de test cuyos imports de nivel
de módulo no se pueden resolver. Sin la variable (en el repo) no se ignora nada: un import roto sigue siendo un error.
"""

import ast
import importlib.util
import os
import sys

_IGNORADOS = []


def _modulos_que_importa(ruta):
    try:
        arbol = ast.parse(ruta.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return []
    mods = []
    for n in arbol.body:
        if isinstance(n, ast.Import):
            mods += [a.name.split(".")[0] for a in n.names]
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            mods.append(n.module.split(".")[0])
        elif isinstance(n, ast.Try):                       # `try: import x` opcionales
            continue
    return mods


def _faltantes(ruta):
    out = []
    for m in dict.fromkeys(_modulos_que_importa(ruta)):
        try:
            if importlib.util.find_spec(m) is None:
                out.append(m)
        except (ImportError, ValueError):
            out.append(m)
    return out


def pytest_ignore_collect(collection_path, config):
    if os.environ.get("LIQ_TESTS_SOLO_DESPLEGADO") != "1":
        return None
    if collection_path.suffix != ".py" or not collection_path.name.startswith("test_"):
        return None
    faltan = _faltantes(collection_path)
    if faltan:
        _IGNORADOS.append((collection_path.name, faltan))
        return True
    return None


def pytest_report_header(config):
    if os.environ.get("LIQ_TESTS_SOLO_DESPLEGADO") == "1":
        return "LIQ_TESTS_SOLO_DESPLEGADO=1: se ignoran los tests de módulos que no están desplegados"


def pytest_terminal_summary(terminalreporter):
    if _IGNORADOS:
        terminalreporter.write_sep("-", "tests ignorados por no estar desplegado su módulo")
        for nombre, faltan in sorted(_IGNORADOS):
            terminalreporter.write_line(f"  {nombre}: falta {', '.join(faltan)}")
