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
desempeño del setup, y estos miden el daño a la cuenta. Desde la config v8 los topes en R también
son pausas (antes frenaban al bot y había que reanudarlo a mano): el diario se rearma al cambiar el
día operativo y el semanal el lunes (`modos.inicio_del_dia` / `inicio_de_semana`). Con margen fijo ya no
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

MAX_PERDIDA_DIARIA_R = float(os.environ.get("BOT_MAX_PERDIDA_DIARIA_R", "3.0"))
MAX_PERDIDA_SEMANAL_R = float(os.environ.get("BOT_MAX_PERDIDA_SEMANAL_R", "8.0"))
MAX_PERDIDA_DIARIA_PCT = float(os.environ.get("BOT_MAX_PERDIDA_DIARIA_PCT", "2.0"))
MAX_PERDIDA_SEMANAL_PCT = float(os.environ.get("BOT_MAX_PERDIDA_SEMANAL_PCT", "5.0"))
MAX_DRAWDOWN_PCT = float(os.environ.get("BOT_MAX_DRAWDOWN_PCT", "10.0"))

HISTORIAL_PATH = DATA_DIR / "bot_equity_historial.jsonl"
INTERVALO_HISTORIAL_MIN = 55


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


class EstadoIlegible(Exception):
    """bot_pausas.json existe pero no se puede leer: el máximo histórico se perdió."""


def _leer_estricto() -> Dict:
    """
    Como `_leer`, pero un archivo presente y roto levanta en vez de devolver {}.

    Con {} el máximo histórico se "reinicia" al capital de hoy y el drawdown da 0:
    la pausa por drawdown se apaga en silencio justo cuando el bot venía perdiendo.
    """
    if not ESTADO_PATH.exists():
        return {}
    try:
        d = json.loads(ESTADO_PATH.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            raise ValueError("no es un objeto JSON")
        return d
    except Exception as e:  # noqa: BLE001
        copia = ESTADO_PATH.with_name(ESTADO_PATH.name + ".ilegible")
        try:
            if not copia.exists():
                import shutil
                shutil.copy2(ESTADO_PATH, copia)
        except Exception:  # noqa: BLE001
            pass
        logger.error(f"{ESTADO_PATH.name} ilegible ({e}); copia en {copia.name}")
        raise EstadoIlegible(f"{ESTADO_PATH.name} ilegible: {e}") from e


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

    # Estricto: un registro ilegible NO es "no perdí nada" (levanta TradesIlegibles).
    from .bloqueo import leer_trades_estricto
    d = leer_trades_estricto(DATA_DIR / "bot_trades.json")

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


def registrar_equity(capital_bot: Optional[float], equity_usdt: Optional[float] = None) -> Dict:
    """
    Anota el capital actual y actualiza los máximos históricos.

    El máximo es lo único que hace falta guardar para el drawdown, y se guarda
    porque no se puede reconstruir: el capital depende del equity de la cuenta
    en cada momento, y el exchange no da ese histórico.

    Dos máximos, porque miden cosas distintas: el del CAPITAL TOTAL (que se mueve con el
    precio del BTC y el ETH que hay en la billetera) y el del SALDO EN USDT (que sólo se
    mueve por lo que hace el bot). El drawdown que pausa las entradas usa el segundo.
    """
    d = _leer_estricto()
    if not capital_bot:
        return d

    if equity_usdt is not None:
        maximo_u = d.get("maximo_usdt")
        if maximo_u is None or equity_usdt > maximo_u:
            d["maximo_usdt"] = round(equity_usdt, 2)
            d["maximo_usdt_at"] = _ts(_ahora())
        d["usdt_actual"] = round(equity_usdt, 2)

    maximo = d.get("maximo_capital")
    if maximo is None or capital_bot > maximo:
        d["maximo_capital"] = round(capital_bot, 2)
        d["maximo_at"] = _ts(_ahora())
    d["capital_actual"] = round(capital_bot, 2)
    d["visto_at"] = _ts(_ahora())
    _guardar(d)
    return d


def _motivos_en_r(ahora: datetime) -> Dict:
    """Pérdida en R del día y de la semana de calendario, y los motivos de pausa si pasan el tope."""
    from . import kill_switch, modos
    r_hoy = kill_switch.r_del_periodo(modos.inicio_del_dia(ahora), estricto=True)
    r_semana = kill_switch.r_del_periodo(modos.inicio_de_semana(ahora), estricto=True)
    motivos: List[str] = []
    if r_hoy <= -MAX_PERDIDA_DIARIA_R:
        motivos.append(f"pérdida diaria {r_hoy:.2f}R (tope {-MAX_PERDIDA_DIARIA_R}R): se rearma al cambiar el día")
    if r_semana <= -MAX_PERDIDA_SEMANAL_R:
        motivos.append(f"pérdida semanal {r_semana:.2f}R (tope {-MAX_PERDIDA_SEMANAL_R}R): se rearma el lunes")
    return {"r_hoy": round(r_hoy, 2), "r_semana": round(r_semana, 2), "motivos": motivos}


def revisar(capital_bot: Optional[float], equity_usdt: Optional[float] = None) -> Dict:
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
    try:
        return _revisar(ahora, capital_bot, equity_usdt)
    except Exception as e:  # noqa: BLE001
        # No poder MEDIR no es "no hay nada que pausar": se pausan las entradas
        # hasta que se pueda medir. Se pausa, no se frena: no cierra posiciones.
        from .bloqueo import TradesIlegibles
        if not isinstance(e, (TradesIlegibles, EstadoIlegible)):
            logger.error(f"pausas.revisar falló: {e!r}")
        motivo = f"no se pueden medir las pérdidas ({e}): entradas pausadas hasta repararlo"
        logger.error(motivo)
        return {"pausado": True, "motivos": [motivo], "sin_evaluar": str(e),
                "revisado_at": _ts(ahora)}


def _revisar(ahora: datetime, capital_bot: Optional[float],
             equity_usdt: Optional[float]) -> Dict:
    en_r = _motivos_en_r(ahora)            # no necesita el capital: se evalúa siempre
    if not capital_bot:
        return {"pausado": bool(en_r["motivos"]), "motivos": en_r["motivos"],
                "r_hoy": en_r["r_hoy"], "r_semana": en_r["r_semana"],
                "sin_evaluar": "no se pudo leer el capital del bot"}

    d = registrar_equity(capital_bot, equity_usdt)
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
    drawdown_total = max(0.0, 100 * (maximo - capital_bot) / maximo) if maximo else 0.0
    # EL DRAWDOWN QUE PAUSA SE MIDE SOBRE EL SALDO EN USDT, no sobre el capital total.
    #
    # El capital total incluye el BTC y el ETH de la billetera (en demo, 1 BTC y 1 ETH reales),
    # que se revalúan con el mercado: un BTC que cae 9% daba un "drawdown" de ~5% sin que el bot
    # hubiera perdido un dólar, y a 66.500 hubiera pausado las entradas del bot de cortos justo
    # cuando el mercado cae. El saldo en USDT sólo se mueve por las operaciones, las comisiones y
    # el funding, que es el daño que este tope quiere medir. Se expresa en % del capital del bot
    # para que los topes (2% / 5% / 10%) sigan significando lo mismo que en la pérdida diaria y
    # semanal, que ya se miden en USD de trades sobre ese mismo capital.
    maximo_usdt = d.get("maximo_usdt")
    if equity_usdt is not None and maximo_usdt:
        drawdown = max(0.0, 100 * (maximo_usdt - equity_usdt) / capital_bot)
        base = "usdt"
    else:
        drawdown = drawdown_total
        base = "capital_total"

    motivos: List[str] = list(en_r["motivos"])
    if pct_dia <= -MAX_PERDIDA_DIARIA_PCT:
        motivos.append(f"pérdida diaria {pct_dia:.2f}% del capital "
                       f"(tope {MAX_PERDIDA_DIARIA_PCT}%)")
    if pct_semana <= -MAX_PERDIDA_SEMANAL_PCT:
        motivos.append(f"pérdida semanal {pct_semana:.2f}% del capital "
                       f"(tope {MAX_PERDIDA_SEMANAL_PCT}%)")
    if drawdown >= MAX_DRAWDOWN_PCT:
        if base == "usdt":
            motivos.append(f"drawdown {drawdown:.2f}% del capital: el saldo en USDT del bot bajó de "
                           f"{maximo_usdt:.2f} a {equity_usdt:.2f} (tope {MAX_DRAWDOWN_PCT}%)")
        else:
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
        "r_hoy": en_r["r_hoy"],
        "r_semana": en_r["r_semana"],
        "drawdown_pct": round(drawdown, 3),
        "drawdown_base": base,
        # Informativo: lo que cayó el capital TOTAL desde su máximo, incluido el precio del BTC/ETH.
        "drawdown_capital_total_pct": round(drawdown_total, 3),
        "maximo_usdt": d.get("maximo_usdt"),
        "usdt_actual": round(equity_usdt, 2) if equity_usdt is not None else None,
        "topes": {
            "diaria_r": MAX_PERDIDA_DIARIA_R,
            "semanal_r": MAX_PERDIDA_SEMANAL_R,
            "diaria_pct": MAX_PERDIDA_DIARIA_PCT,
            "semanal_pct": MAX_PERDIDA_SEMANAL_PCT,
            "drawdown_pct": MAX_DRAWDOWN_PCT,
        },
        "revisado_at": _ts(ahora),
    }

    d.update({k: estado[k] for k in ("pausado", "motivos", "drawdown_pct", "drawdown_base",
                                     "drawdown_capital_total_pct", "pnl_dia_pct", "pnl_semana_pct",
                                     "r_hoy", "r_semana")})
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
        "drawdown_base": d.get("drawdown_base"),
        "drawdown_capital_total_pct": d.get("drawdown_capital_total_pct"),
        "usdt_actual": d.get("usdt_actual"),
        "maximo_usdt": d.get("maximo_usdt"),
        "topes": {
            "diaria_r": MAX_PERDIDA_DIARIA_R,
            "semanal_r": MAX_PERDIDA_SEMANAL_R,
            "diaria_pct": MAX_PERDIDA_DIARIA_PCT,
            "semanal_pct": MAX_PERDIDA_SEMANAL_PCT,
            "drawdown_pct": MAX_DRAWDOWN_PCT,
        },
    }


# ── Historial del equity, para explicar el cambio de un día al otro ────────────────────────

def _lineas_historial() -> List[Dict]:
    try:
        if HISTORIAL_PATH.exists():
            return [json.loads(x) for x in HISTORIAL_PATH.read_text(encoding="utf-8").splitlines() if x.strip()]
    except Exception as e:  # noqa: BLE001
        logger.warning(f"historial de equity ilegible: {e}")
    return []


def historial() -> List[Dict]:
    """Los registros horarios de equity (para la curva de la cuenta del panel)."""
    return _lineas_historial()


def _parse_ts(t: str) -> datetime:
    return datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def anotar_historial(detalle: Dict) -> bool:
    """
    Una línea por hora con el equity total, el saldo en USDT y lo expuesto al precio.

    Sin esto no hay forma de contestar "¿por qué bajó el capital?": el exchange no da el
    histórico del equity. Sólo se agrega; nunca se reescribe.
    """
    ahora = _ahora()
    previas = _lineas_historial()
    if previas:
        try:
            if (ahora - _parse_ts(previas[-1]["ts"])).total_seconds() < INTERVALO_HISTORIAL_MIN * 60:
                return False
        except Exception:  # noqa: BLE001
            pass
    try:
        with open(HISTORIAL_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": _ts(ahora), **detalle}, ensure_ascii=False) + "\n")
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo anotar el historial de equity: {e}")
        return False


def cambio_desde(horas: float, actual: Dict, ahora: Optional[datetime] = None) -> Optional[Dict]:
    """
    Cuánto cambió el capital en las últimas `horas` y de dónde salió.

    `actual` trae `equity_total` y `usdt`. Se compara contra el registro más cercano a
    `ahora - horas` (que tenga al menos el 75% de esa antigüedad). El cambio del saldo en USDT es
    lo que hizo el bot (operaciones, comisiones, funding); el resto del cambio es precio.
    Devuelve None si todavía no hay historial tan viejo.
    """
    ahora = ahora or _ahora()
    objetivo = ahora - timedelta(hours=horas)
    candidatos = []
    for r in _lineas_historial():
        try:
            t = _parse_ts(r["ts"])
        except Exception:  # noqa: BLE001
            continue
        if (ahora - t).total_seconds() >= 0.75 * horas * 3600:
            candidatos.append((abs((t - objetivo).total_seconds()), t, r))
    if not candidatos:
        return None
    _, t, r = min(candidatos, key=lambda x: x[0])
    total = float(actual["equity_total"]) - float(r["equity_total"])
    bot = float(actual["usdt"]) - float(r["usdt"])
    return {"desde": r["ts"], "horas": round((ahora - t).total_seconds() / 3600, 1),
            "total": round(total, 2), "bot_usdt": round(bot, 2), "precio_y_otros": round(total - bot, 2)}
