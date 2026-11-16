"""
De dónde sale el veredicto que decide si un setup puede pasar a LIVE.

Los setups A y B del BOT se miden con el scorecard v3 (`scorecard_bot.py`: simulador único del bot LIVE, unidad = evento, sólo cuenta desde el preregistro del
2026-11-16). Los setups C y S tienen su propio paper y siguen leyendo `paper_trades.json`. El paper A/B original es OTRA estrategia (entra a mercado) y ya no decide nada.
"""

import json
from pathlib import Path
from typing import Dict, Optional, Tuple

SETUPS_DEL_BOT = ("A", "B")


def leer(setup: str, data_dir: Path) -> Tuple[Optional[Dict], str]:
    """(veredicto del setup o None, nombre del archivo del que salió)."""
    nombre = "scorecard_bot.json" if setup.upper() in SETUPS_DEL_BOT else "paper_trades.json"
    try:
        d = json.loads((Path(data_dir) / nombre).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None, nombre
    return (d.get("veredictos") or {}).get(setup), nombre
