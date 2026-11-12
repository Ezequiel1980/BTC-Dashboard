"""
Reanudar el bot con chequeos: lo que hace el botón del panel.

POR QUÉ NO ES SIMPLEMENTE `kill_switch.reanudar()`
--------------------------------------------------
El freno de mano está diseñado para que **parar sea una decisión del código y arrancar una decisión de
una persona** (ver kill_switch.py): las causas más graves son que el bot dejó de saber lo que hace —hay
una posición que no abrió, o una sin stop— y eso hay que mirarlo antes de volver a poner plata.

Un botón facilita reanudar, y lo facilita para el caso malo también. Por eso, antes de levantar el freno
se verifica el estado REAL de la cuenta, en vivo:

  1. el bot está efectivamente frenado (no se reanuda lo que no está parado);
  2. Bybit y el bot coinciden en qué hay abierto, y toda posición tiene su stop
     (`reconciliacion.reconciliar()`: la misma comprobación que usa el ciclo);
  3. se puede leer el saldo en USDT (sin capital el bot no puede dimensionar una orden).

Si algo falla, NO se reanuda y se devuelve la lista de problemas. Si todo está bien se reanuda, se deja
registro de quién y cuándo (`bot_reanudaciones.jsonl`) y se avisa por Telegram.

Reanudar no es "seguir donde iba": el ciclo siguiente arranca de cero con las siete condiciones del kill
switch. Si la que lo disparó sigue presente, vuelve a frenar, que es lo que tiene que pasar.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
REGISTRO = DATA_DIR / "bot_reanudaciones.jsonl"


def _ahora() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _anotar(registro: Dict) -> None:
    try:
        with open(REGISTRO, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": _ahora(), **registro}, ensure_ascii=False, default=str) + "\n")
    except Exception as e:  # noqa: BLE001 — el registro nunca impide reanudar ni rechazar
        logger.warning(f"no se pudo anotar la reanudación: {e}")


def chequeos() -> List[str]:
    """Los problemas que impiden reanudar ahora. Lista vacía = se puede."""
    problemas: List[str] = []

    try:
        from signals import reconciliacion
        rec = reconciliacion.reconciliar()
        if not rec.get("puede_operar"):
            desac = rec.get("desacuerdos") or []
            if desac:
                for d in desac:
                    problemas.append(f"{d.get('tipo', 'desacuerdo')} · {d.get('symbol', '?')}: {d.get('detalle', '')}")
            else:
                problemas.append(rec.get("motivo") or "la reconciliación con Bybit no dio el visto bueno")
    except Exception as e:  # noqa: BLE001 — no poder verificar es razón para no reanudar
        problemas.append(f"no se pudo comparar el bot con Bybit: {e}")

    try:
        from signals import capital
        if capital.capital_del_bot(forzar=True) is None:
            problemas.append("no se pudo leer el saldo en USDT de la cuenta: sin capital el bot no puede dimensionar órdenes")
    except Exception as e:  # noqa: BLE001
        problemas.append(f"no se pudo leer el capital: {e}")

    return problemas


def reanudar_con_chequeos(quien: str = "panel") -> Dict:
    from . import avisos, kill_switch

    if not kill_switch.activo():
        return {"ok": False, "codigo": "no_frenado", "mensaje": "El bot no está frenado: no hay nada que reanudar."}

    anterior = kill_switch.leer()
    motivo = anterior.get("motivo")

    problemas = chequeos()
    if problemas:
        _anotar({"quien": quien, "ok": False, "motivo_freno": motivo, "problemas": problemas})
        return {"ok": False, "codigo": "chequeos", "motivo_freno": motivo, "problemas": problemas,
                "mensaje": "No se reanudó: hay que resolver esto primero, mirando la cuenta en Bybit."}

    kill_switch.reanudar(quien=quien)
    _anotar({"quien": quien, "ok": True, "motivo_freno": motivo})
    try:
        avisos.alarma("Bot reanudado",
                      f"Lo reanudó <b>{quien}</b>.\nHabía frenado por: {motivo}\n\n"
                      "El próximo ciclo revalida las siete condiciones del kill switch: si la que lo "
                      "disparó sigue presente, vuelve a frenar y te avisa.")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo avisar la reanudación: {e}")
    return {"ok": True, "codigo": "reanudado", "motivo_freno": motivo,
            "mensaje": "Bot reanudado. El próximo ciclo (cada 15 minutos) revalida todas las condiciones; "
                       "si el motivo del freno sigue presente, se vuelve a frenar y llega un aviso por Telegram."}
