"""
Enfriamiento después de un stop: no se colocan entradas nuevas durante N horas desde el último stop.

Existe sólo para el bot REAL (`BOT_ENFRIAMIENTO_TRAS_STOP_H` en ~/liq-real/.env). Sin esa variable, o en 0, no hace nada: el demo
y las sombras siguen exactamente igual.

No es una pausa. Las señales se siguen generando y registrando (la medición no se interrumpe) y no se cancela ni se avisa nada:
sólo se saltea la colocación. Por eso vive aparte de `pausas`, que cancela entradas pendientes y manda un aviso por Telegram.

Origen: el 15/12/2026 el real colocó dos órdenes 3 minutos después de dos stops seguidos. En 90 operaciones cerradas del demo,
las colocadas 1–4 h después de un stop promediaron entre −0,43 y −0,68 R contra +0,40 R en general (muestra chica, 14 variantes
probadas, dentro de la muestra): es una guarda provisoria que se revisa con las próximas 30 operaciones reales.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Optional

logger = logging.getLogger(__name__)

_FORMATO = "%Y-%m-%dT%H:%M:%SZ"


def horas() -> float:
    """Horas configuradas; 0 si no está o no se entiende (no se bloquea nada por un valor roto)."""
    try:
        return max(0.0, float(os.environ.get("BOT_ENFRIAMIENTO_TRAS_STOP_H", "0") or 0))
    except ValueError:
        return 0.0


def _es_stop(t: Dict) -> bool:
    """Un cierre por stop con pérdida. Un stop en break-even o un cierre por tiempo o por objetivo no cuentan."""
    motivo = str(t.get("motivo_cierre") or "").lower()
    try:
        r = float(t.get("r_multiple"))
    except (TypeError, ValueError):
        return False
    return motivo.startswith("stop") and r < 0


def vigente(ahora: Optional[datetime] = None, data_dir: Optional[Path] = None) -> Optional[Dict]:
    """
    Si hay un enfriamiento vigente devuelve {"hasta", "ultimo_stop", "symbol", "horas"}; si no, None.

    Cuenta los trades del bot (no las virtuales) cerrados por stop. Si el registro no se puede leer devuelve None: quien mide las
    pérdidas (`pausas.revisar`) ya pausa en ese caso, y esto es una guarda adicional, no la red de seguridad.
    """
    h = horas()
    if h <= 0:
        return None
    from . import modos
    from . import kill_switch
    ahora = ahora or datetime.now(timezone.utc)
    ruta = (data_dir or kill_switch.DATA_DIR) / "bot_trades.json"
    try:
        trades = json.loads(ruta.read_text(encoding="utf-8")).get("trades") or []
    except Exception as e:  # noqa: BLE001
        logger.warning(f"enfriamiento: no se pudo leer {ruta}: {e!r}")
        return None

    ultimo = None
    for t in trades:
        if t.get("estado") != "cerrado" or not modos.es_resultado_del_bot(t) or not _es_stop(t):
            continue
        try:
            cerrado = datetime.strptime(t["cerrado_at"], _FORMATO).replace(tzinfo=timezone.utc)
        except Exception:  # noqa: BLE001
            continue
        if ultimo is None or cerrado > ultimo[0]:
            ultimo = (cerrado, t.get("symbol"))
    if ultimo is None:
        return None
    hasta = ultimo[0] + timedelta(hours=h)
    if ahora >= hasta:
        return None
    return {"hasta": hasta.strftime(_FORMATO), "ultimo_stop": ultimo[0].strftime(_FORMATO),
            "symbol": ultimo[1], "horas": h}
