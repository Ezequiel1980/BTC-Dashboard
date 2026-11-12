#!/usr/bin/env python3
"""
recalcular_r.py — pasa los trades SIMULADOS ya cerrados a R neto (signals/costos_r.py).

Antes de esta definición, los trades virtuales/paper guardaban R de precios (sin
comisiones ni deslizamiento) y los reales R neto: el scorecard mezclaba las dos. Esto
convierte lo que ya está guardado. Los trades REALES no se tocan: su R ya es neto.

    python3 recalcular_r.py            simulacro: dice qué cambiaría, no escribe nada
    python3 recalcular_r.py --aplicar  escribe, con backup al lado de cada archivo

No se puede aplicar dos veces: un trade convertido lleva `r_definicion` y se saltea.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from signals import costos_r  # noqa: E402

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
SIMULADOS = ("PAPER", "VIRTUAL")


def _convertir_bot(t: Dict) -> Optional[Dict]:
    """Un trade de bot_trades.json (virtual/paper), o None si no corresponde tocarlo."""
    if t.get("modo") not in SIMULADOS and not t.get("virtual"):
        return None
    if t.get("estado") != "cerrado" or t.get("r_multiple") is None or t.get("r_definicion"):
        return None
    stop = t.get("stop_inicial", t.get("stop"))
    try:
        entrada, stop = float(t["entry"]), float(stop)
    except (KeyError, TypeError, ValueError):
        return None
    if entrada == stop:      # break-even ya movido y sin el stop original: no hay distancia de riesgo
        return {"r_definicion": "bruto_sin_stop_original"}
    fraccion = 1.0 if str(t.get("motivo_cierre") or "").startswith("stop") else 0.0
    return costos_r.a_neto(t["r_multiple"], entrada, stop, fraccion)


def _convertir_paper(t: Dict) -> Optional[Dict]:
    """Un trade cerrado de paper_state.json (los setups A/B del seguidor viejo)."""
    if t.get("r_multiple") is None or t.get("r_definicion"):
        return None
    try:
        entrada, stop = float(t["entry_price"]), float(t["stop"])
    except (KeyError, TypeError, ValueError):
        return None
    fraccion = 0.0
    if t.get("exit_reason") == "stop":
        fraccion = 0.5 if t.get("t1_hit") else 1.0
    return costos_r.a_neto(t["r_multiple"], entrada, stop, fraccion)


def _cargar(ruta: Path):
    return json.loads(ruta.read_text(encoding="utf-8"))


def _lista_de(doc, clave: Optional[str]) -> List[Dict]:
    return doc if clave is None else doc.get(clave) or []


def procesar(ruta: Path, clave: Optional[str], convertir, aplicar: bool) -> Tuple[int, float, float]:
    """Devuelve (cuántos convertidos, R medio antes, R medio después)."""
    if not ruta.exists():
        return 0, 0.0, 0.0
    doc = _cargar(ruta)
    antes, despues, n = [], [], 0
    for t in _lista_de(doc, clave):
        nuevo = convertir(t)
        if nuevo is None:
            continue
        n += 1
        antes.append(float(t["r_multiple"]))
        if "r_bruto" in nuevo:
            t.update(nuevo)
        else:
            t["r_definicion"] = nuevo["r_definicion"]
        despues.append(float(t["r_multiple"]))
    if aplicar and n:
        respaldo = ruta.with_name(ruta.name + f".bak-r-{datetime.now(timezone.utc):%Y%m%d%H%M%S}")
        shutil.copy2(ruta, respaldo)
        ruta.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    media = lambda xs: sum(xs) / len(xs) if xs else 0.0   # noqa: E731
    return n, media(antes), media(despues)


def main(argv: List[str]) -> int:
    aplicar = "--aplicar" in argv
    trabajos = (
        ("bot_trades.json (virtual y paper)", DATA_DIR / "bot_trades.json", None, _convertir_bot),
        ("paper_state.json (setups A/B)", DATA_DIR / "paper_state.json", "closed_trades", _convertir_paper),
    )
    print(("APLICANDO" if aplicar else "SIMULACRO (no se escribe nada)") + f" sobre {DATA_DIR}")
    for nombre, ruta, clave, fn in trabajos:
        if ruta.exists() and clave is None and isinstance(_cargar(ruta), dict):
            clave = "trades"
        n, antes, despues = procesar(ruta, clave, fn, aplicar)
        print(f"  {nombre:36} convertidos {n:>4}   R medio {antes:+.3f} -> {despues:+.3f}"
              + (f"   (Δ {despues - antes:+.3f}R por trade)" if n else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
