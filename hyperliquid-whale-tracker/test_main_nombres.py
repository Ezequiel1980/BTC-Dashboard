"""
Ninguna función de main.py puede llamarse igual que un módulo o nombre importado: una función `positions`
pisó el módulo `positions` (2026-11-13) y rompió en silencio el consenso y el snapshot de posiciones.
    python3 test_main_nombres.py
"""
import ast
import sys
from pathlib import Path

arbol = ast.parse(Path("app/main.py").read_text(encoding="utf-8"))
importados = set()
for n in arbol.body:
    if isinstance(n, ast.ImportFrom) or isinstance(n, ast.Import):
        importados |= {(a.asname or a.name).split(".")[0] for a in n.names}
importados |= {t.id for n in arbol.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
funciones = [n.name for n in arbol.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
choques = sorted(set(funciones) & importados)
print(("  ok    " if not choques else "  FALLA ") + "ninguna función de main.py pisa un nombre importado" + (f"  {choques}" if choques else ""))
sys.exit(1 if choques else 0)
