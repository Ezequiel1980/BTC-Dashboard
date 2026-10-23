"""
Pausas por pérdida, en porcentaje del capital del bot.

    pérdida diaria   ≥ 2%   del capital del bot
    pérdida semanal  ≥ 5%
    drawdown         ≥ 10%  desde el máximo de equity del bot

PAUSA NO ES FRENO, Y LA DIFERENCIA ES DELIBERADA
------------------------------------------------
Una pausa impide abrir posiciones nuevas y **se levanta sola** cuando la
condición deja de cumplirse: la diaria al cambiar el día, la semanal al salir
de la ventana de 7 días, el drawdown cuando el equity recupera. Nadie tiene
que tocar nada.

El kill switch de `kill_switch.py` es lo contrario: no se levanta solo nunca.
Esa asimetría no es inconsistencia. Las condiciones del kill switch dicen que
el bot **dejó de saber lo que está haciendo** —una posición que no abrió, una
sin stop, el feed caído— y eso hay que mirarlo con los ojos antes de volver a
poner plata. Una pérdida del 2% en un día dice algo distinto: el bot está
funcionando como se le pidió y el día salió mal. Exigir intervención manual
para eso entrenaría a levantar frenos sin leer, que es justo lo que arruina al
otro mecanismo.

Las dos capas conviven: los topes en R (3R diario, 8R semanal) miden el
desempeño del setup, y estos miden el daño a la cuenta. Con margen fijo ya no
son lo mismo — un trade con stop ancho puede costar 1R y 3% del capital a la
vez — así que hace falta que los dos estén.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
ESTADO_PATH = DATA_DIR / "bot_pausas.json"

MAX_PERDIDA_DIARIA_PCT = float(os.environ.get("BOT_MAX_PERDIDA_DIARIA_PCT", "2.0"))
MAX_PERDIDA_SEMANAL_PCT = float(os.environ.get("BOT_MAX_PERDIDA_SEMANAL_PCT", "5.0"))
MAX_DRAWDOWN_PCT = float(os.environ.get("BOT_MAX_DRAWDOWN_PCT", "10.0"))


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _leer() -> Dict:
    try:
        if ESTADO_PATH.exists():
            return json.loads(ESTADO_PATH.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"estado de pausas ilegible: {e}")
    return {}


def _guardar(d: Dict) -> None:
    try:
        tmp = ESTADO_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, ESTADO_PATH)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo guardar el estado de pausas: {e}")


def _pnl_usd_desde(desde: datetime) -> float:
    """
    PnL en USD de los trades cerrados desde una fecha.

    En USD y no en R: con margen fijo cada trade tiene su propio valor de R,
    así que sumar R no dice cuánta plata se perdió. El daño a la cuenta se
    mide en la moneda de la cuenta.

    Sólo los del bot: una VIRTUAL no movió un peso de la cuenta, y pausar las
    entradas por su resultado es pausar por algo que no pasó. Ver
    `modos.es_resultado_del_bot`.
    """
    from . import modos

    try:
        d = json.loads((DATA_DIR / "bot_trades.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return 0.0

    total = 0.0
    for t in d.get("trades") or []:
        if t.get("estado") != "cerrado" or not modos.es_resultado_del_bot(t):
            continue
        try:
            cerrado = datetime.strptime(
                t["cerrado_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except Exception:  # noqa: BLE001
            continue
        if cerrado < desde:
            continue

        # El PnL real del exchange si está; si no, se reconstruye del R por el
        # riesgo de ESE trade. El orden importa: `pnl_usd` incluye comisiones.
        pnl = t.get("pnl_usd")
        if pnl is None:
            r = t.get("r_multiple")
            riesgo = t.get("riesgo_usd")
            pnl = (float(r) * float(riesgo)) if (r is not None and riesgo) else 0.0
        total += float(pnl)
    return total


def registrar_equity(capital_bot: Optional[float]) -> Dict:
    """
    Anota el capital actual y actualiza el máximo histórico.

    El máximo es lo único que hace falta guardar para el drawdown, y se guarda
    porque no se puede reconstruir: el capital depende del equity de la cuenta
    en cada momento, y el exchange no da ese histórico.
    """
    d = _leer()
    if not capital_bot:
        return d

    maximo = d.get("maximo_capital")
    if maximo is None or capital_bot > maximo:
        d["maximo_capital"] = round(capital_bot, 2)
        d["maximo_at"] = _ts(_ahora())
    d["capital_actual"] = round(capital_bot, 2)
    d["visto_at"] = _ts(_ahora())
    _guardar(d)
    return d


def revisar(capital_bot: Optional[float]) -> Dict:
    """
    ¿Hay que pausar las entradas nuevas?

    Se evalúan las tres condiciones y se devuelven TODAS las que se cumplen,
    no la primera: un día que perdió 2% dentro de un drawdown del 10% son dos
    problemas, y el aviso tiene que decir los dos.

    Sin capital no se pausa por porcentaje: no se puede calcular. Eso no deja
    el bot sin red — el kill switch tiene sus propias condiciones, y una de
    ellas se dispara justo cuando no se puede leer la cuenta.
    """
    ahora = _ahora()
    if not capital_bot:
        return {"pausado": False, "motivos": [],
                "sin_evaluar": "no se pudo leer el capital del bot"}

    d = registrar_equity(capital_bot)
    maximo = d.get("maximo_capital") or capital_bot

    from . import modos
    hoy = modos.inicio_del_dia(ahora)   # día operativo, no medianoche UTC
    pnl_dia = _pnl_usd_desde(hoy)
    pnl_semana = _pnl_usd_desde(ahora - timedelta(days=7))

    pct_dia = 100 * pnl_dia / capital_bot
    pct_semana = 100 * pnl_semana / capital_bot
    # El máximo se guarda redondeado a dos decimales y el capital no, así que
    # cuando están en el mismo punto la resta puede dar un negativo mínimo.
    # Un drawdown negativo no existe: el capital por encima del máximo ES el
    # máximo nuevo.
    drawdown = max(0.0, 100 * (maximo - capital_bot) / maximo) if maximo else 0.0

    motivos: List[str] = []
    if pct_dia <= -MAX_PERDIDA_DIARIA_PCT:
        motivos.append(f"pérdida diaria {pct_dia:.2f}% del capital "
                       f"(tope {MAX_PERDIDA_DIARIA_PCT}%)")
    if pct_semana <= -MAX_PERDIDA_SEMANAL_PCT:
        motivos.append(f"pérdida semanal {pct_semana:.2f}% del capital "
                       f"(tope {MAX_PERDIDA_SEMANAL_PCT}%)")
    if drawdown >= MAX_DRAWDOWN_PCT:
        motivos.append(f"drawdown {drawdown:.2f}% desde el máximo de "
                       f"{maximo:.2f} USD (tope {MAX_DRAWDOWN_PCT}%)")

    estado = {
        "pausado": bool(motivos),
        "motivos": motivos,
        "capital_bot": round(capital_bot, 2),
        "maximo_capital": round(maximo, 2),
        "pnl_dia_usd": round(pnl_dia, 2),
        "pnl_dia_pct": round(pct_dia, 3),
        "pnl_semana_usd": round(pnl_semana, 2),
        "pnl_semana_pct": round(pct_semana, 3),
        "drawdown_pct": round(drawdown, 3),
        "topes": {
            "diaria_pct": MAX_PERDIDA_DIARIA_PCT,
            "semanal_pct": MAX_PERDIDA_SEMANAL_PCT,
            "drawdown_pct": MAX_DRAWDOWN_PCT,
        },
        "revisado_at": _ts(ahora),
    }

    d.update({k: estado[k] for k in ("pausado", "motivos", "drawdown_pct",
                                     "pnl_dia_pct", "pnl_semana_pct")})
    d["ultima_revision"] = _ts(ahora)
    _guardar(d)

    if motivos:
        logger.warning("entradas PAUSADAS: " + " · ".join(motivos))

    return estado


def estado_legible() -> Dict:
    d = _leer()
    return {
        "pausado": bool(d.get("pausado")),
        "motivos": d.get("motivos") or [],
        "capital_actual": d.get("capital_actual"),
        "maximo_capital": d.get("maximo_capital"),
        "drawdown_pct": d.get("drawdown_pct"),
        "topes": {
            "diaria_pct": MAX_PERDIDA_DIARIA_PCT,
            "semanal_pct": MAX_PERDIDA_SEMANAL_PCT,
            "drawdown_pct": MAX_DRAWDOWN_PCT,
        },
    }
