"""
El freno de mano. Lo único que puede apagar el bot sin que nadie lo mire.

Son cinco condiciones de que el bot dejó de saber lo que está haciendo — y esas son
peores que perder, porque un bot que pierde al menos está operando la estrategia que se le pidió:

    1. FEED CAÍDO            más de 5 minutos sin datos frescos
    2. ERRORES SEGUIDOS      3 fallos de ejecución consecutivos
    3. POSICIÓN DESCONOCIDA  hay algo abierto que el bot no puso
    4. SIN PROTECCIÓN        una posición abierta sin stop en el exchange
    5. RECONCILIACIÓN        no se pudo consultar las posiciones del exchange

más el piso de la etapa micro (el equity cayó por debajo de un mínimo absoluto), que sigue acá a
propósito: no es una pérdida de la jornada sino un límite de supervivencia de la cuenta.

LAS PÉRDIDAS DIARIA (3R) Y SEMANAL (8R) YA NO FRENAN (config v8, 2026-11-15). Son pausas de
`pausas.py`: impiden entradas nuevas y se rearman solas al cambiar el día o la semana. El 13/11 tres
stops seguidos (−3,48R) dispararon el freno y hubo que reanudarlo a mano dos días después: un bot que
perdió operando como se le pidió no necesita un humano para volver mañana.

PARAR ES UNA DECISIÓN DEL CÓDIGO; ARRANCAR, UNA DECISIÓN DE UNA PERSONA
-----------------------------------------------------------------------
Una vez disparado, el switch **no se levanta solo**. Ni cuando el feed vuelve,
ni cuando el día cambia. Reanudar es un acto manual y deliberado, porque la
condición que lo disparó dice que algo que el bot creía no era cierto, y eso
hay que revisarlo con los ojos antes de volver a poner plata.

Esto se paga con molestia: el switch se va a disparar por cosas que después
resultan menores, y alguien va a tener que levantarlo a mano. Es el precio
correcto. La alternativa —un reinicio automático— es la que convierte un
problema chico en una cuenta vacía mientras nadie mira.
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
ESTADO_PATH = DATA_DIR / "bot_kill_switch.json"

# Los topes de pérdida en R (diario 3R, semanal 8R) viven en pausas.py desde la config v8.

# Piso de la etapa micro. Debajo de esto el bot para y la etapa se revisa.
ETAPA_MICRO_PISO_USD = float(os.environ.get("BOT_ETAPA_MICRO_PISO_USD", "30"))

# Antigüedad máxima del feed de liquidaciones.
MAX_FEED_SEGUNDOS = int(os.environ.get("BOT_MAX_FEED_SEGUNDOS", "300"))

# Errores de ejecución consecutivos tolerados.
MAX_ERRORES_SEGUIDOS = int(os.environ.get("BOT_MAX_ERRORES_SEGUIDOS", "3"))


def _ahora() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def leer() -> Dict:
    try:
        if ESTADO_PATH.exists():
            return json.loads(ESTADO_PATH.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        # Un estado ilegible se trata como switch DISPARADO: si no se puede
        # saber si el bot está habilitado, no está habilitado.
        logger.error(f"estado del kill switch ilegible ({e}) — se asume disparado")
        return {"disparado": True,
                "motivo": "el estado del kill switch no se pudo leer"}
    return {"disparado": False}


def _guardar(estado: Dict) -> None:
    tmp = ESTADO_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(estado, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, ESTADO_PATH)


def activo() -> bool:
    """True si el bot está frenado."""
    return bool(leer().get("disparado"))


def disparar(motivo: str, detalle: Optional[Dict] = None) -> Dict:
    """
    Frena el bot. Idempotente: si ya estaba disparado, conserva el motivo
    original — el primero es el que explica qué pasó.
    """
    estado = leer()
    if estado.get("disparado"):
        estado.setdefault("motivos_posteriores", []).append(
            {"motivo": motivo, "cuando": _ahora()})
        estado["motivos_posteriores"] = estado["motivos_posteriores"][-10:]
        _guardar(estado)
        return estado

    estado = {
        "disparado": True,
        "motivo": motivo,
        "detalle": detalle or {},
        "cuando": _ahora(),
        "reanudable": False,
    }
    _guardar(estado)
    logger.critical(f"KILL SWITCH: {motivo}")
    return estado


def reanudar(quien: str = "manual") -> Dict:
    """
    Levanta el freno. Sólo se llama desde una acción humana explícita.

    Deja registro de quién y cuándo, para que al revisar una racha mala se
    pueda ver si el switch se estuvo levantando sin mirar qué lo disparó.
    """
    anterior = leer()
    estado = {
        "disparado": False,
        "reanudado_por": quien,
        "reanudado_at": _ahora(),
        "disparo_anterior": {
            "motivo": anterior.get("motivo"),
            "cuando": anterior.get("cuando"),
        },
    }
    _guardar(estado)
    logger.warning(f"kill switch levantado por {quien} "
                   f"(había disparado por: {anterior.get('motivo')})")
    return estado


def registrar_error(descripcion: str) -> Dict:
    """
    Suma un error de ejecución y dispara al tercero consecutivo.

    Tres fallos seguidos no son mala suerte: es que algo cambió del otro lado
    (permisos, símbolo deslistado, API caída) y seguir mandando órdenes a
    ciegas no lo va a arreglar.
    """
    estado = leer()
    n = int(estado.get("errores_seguidos", 0) or 0) + 1
    estado["errores_seguidos"] = n
    estado.setdefault("ultimos_errores", []).append(
        {"error": descripcion, "cuando": _ahora()})
    estado["ultimos_errores"] = estado["ultimos_errores"][-10:]
    _guardar(estado)

    if n >= MAX_ERRORES_SEGUIDOS:
        return disparar(
            f"{n} errores de ejecución consecutivos; el último: {descripcion}",
            {"errores": estado["ultimos_errores"]},
        )
    logger.warning(f"error de ejecución {n}/{MAX_ERRORES_SEGUIDOS}: {descripcion}")
    return estado


def limpiar_errores() -> None:
    """Una ejecución exitosa reinicia el contador: lo que importa es la racha."""
    estado = leer()
    if estado.get("errores_seguidos"):
        estado["errores_seguidos"] = 0
        _guardar(estado)


# ── Las revisiones ─────────────────────────────────────────────────────────

def r_del_periodo(desde: datetime, estricto: bool = False) -> float:
    """
    Suma de R de los trades cerrados desde una fecha.

    Sólo los del bot: las VIRTUAL son señales que no se tomaron y frenar por
    ellas sería frenar por una hipótesis. Ver `modos.es_resultado_del_bot`.

    `estricto=True` levanta en vez de devolver 0.0 si el registro no se puede leer.
    """
    from . import modos

    if estricto:
        # Quien decide una PAUSA no puede tomar "no pude leer" por "no perdí nada":
        # levanta TradesIlegibles y que decida el que llama.
        from .bloqueo import leer_trades_estricto
        d = leer_trades_estricto(DATA_DIR / "bot_trades.json")
    else:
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
        if cerrado >= desde:
            total += float(t.get("r_multiple") or 0)
    return total


def revisar(*, reconciliar: bool = True,
            feed_edad_seg: Optional[float] = None,
            equity_usd: Optional[float] = None) -> Dict:
    """
    Corre las condiciones del freno. Devuelve qué disparó, si algo disparó.

    Se evalúan TODAS antes de disparar, igual que las reglas duras: si el feed
    está caído Y hay una posición sin stop, el aviso tiene que decir las dos
    cosas. Enterarse de un problema a la vez es cómo se tarda tres ciclos en
    entender que había tres.
    """
    ahora = datetime.now(timezone.utc)
    causas: List[str] = []
    detalle: Dict = {}

    # R de hoy y de la semana, sólo para mostrar en el aviso y el panel
    from . import modos
    r_hoy = r_del_periodo(modos.inicio_del_dia(ahora))
    r_semana = r_del_periodo(ahora - timedelta(days=7))
    detalle["r_hoy"] = round(r_hoy, 2)
    detalle["r_semana"] = round(r_semana, 2)

    # Informativos: ya NO frenan (ver el docstring del módulo). Los evalúa pausas.revisar.

    # 3 — piso de la etapa micro
    if equity_usd is not None:
        detalle["equity_usd"] = round(equity_usd, 2)
        if equity_usd < ETAPA_MICRO_PISO_USD:
            causas.append(f"equity {equity_usd:.2f} USD por debajo del piso de la "
                          f"etapa micro ({ETAPA_MICRO_PISO_USD:.0f} USD)")

    # 4 — feed
    if feed_edad_seg is not None:
        detalle["feed_edad_seg"] = round(feed_edad_seg)
        if feed_edad_seg > MAX_FEED_SEGUNDOS:
            causas.append(f"el feed de liquidaciones tiene {feed_edad_seg / 60:.1f} "
                          f"minutos de atraso (tope {MAX_FEED_SEGUNDOS / 60:.0f})")

    # 5 — errores de ejecución
    n_err = int(leer().get("errores_seguidos", 0) or 0)
    if n_err >= MAX_ERRORES_SEGUIDOS:
        causas.append(f"{n_err} errores de ejecución consecutivos")

    # 6 y 7 — reconciliación con el exchange
    #
    # De los cuatro desacuerdos que detecta reconciliacion.py, sólo dos frenan
    # el bot: una posición que el bot no abrió (`huerfana`) y una sin stop
    # (`sin_proteger`). Las otras dos son discrepancias de contabilidad que se
    # arreglan resincronizando — malas, pero no "el bot no sabe qué tiene
    # abierto". `sin_proteger` es la peor de todas: una posición apalancada sin
    # stop no tiene pérdida máxima definida.
    if reconciliar:
        try:
            from signals import reconciliacion
            rec = reconciliacion.reconciliar()
            detalle["reconciliacion"] = {
                "ok": rec.get("ok"),
                "posiciones_exchange": rec.get("posiciones_exchange"),
                "posiciones_bot": rec.get("posiciones_bot"),
                "desacuerdos": rec.get("desacuerdos"),
            }

            if rec.get("motivo") == "no se pudo consultar el exchange":
                causas.append("no se pudo consultar las posiciones del exchange")

            for d in rec.get("desacuerdos") or []:
                tipo = d.get("tipo")
                if tipo == "huerfana":
                    causas.append(f"hay una posición en {d.get('symbol')} que el "
                                  f"bot no abrió")
                elif tipo == "sin_proteger":
                    causas.append(f"la posición en {d.get('symbol')} está abierta "
                                  f"SIN STOP en el exchange")
        except Exception as e:  # noqa: BLE001
            logger.error(f"reconciliación: {e!r}")

    if causas:
        return disparar(" · ".join(causas), detalle)

    return {"disparado": activo(), "revisado_at": _ahora(), "detalle": detalle}


def estado_legible() -> Dict:
    """Para el panel y el resumen diario."""
    e = leer()
    return {
        "frenado": bool(e.get("disparado")),
        "motivo": e.get("motivo"),
        "desde": e.get("cuando"),
        "errores_seguidos": e.get("errores_seguidos", 0),
        "topes": {
            "piso_micro_usd": ETAPA_MICRO_PISO_USD,
            "feed_seg": MAX_FEED_SEGUNDOS,
            "errores": MAX_ERRORES_SEGUIDOS,
        },
    }
