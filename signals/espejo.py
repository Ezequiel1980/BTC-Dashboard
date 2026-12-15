"""
Espejo del demo: la instancia REAL coloca las MISMAS órdenes que el bot demo.

POR QUÉ
-------
Cada ciclo recalcula la entrada con el precio de ese momento (entrada = punto medio entre el precio y el nivel opuesto), así
que dos bots que corren con un minuto de diferencia ponen la orden en precios distintos aunque vean el mismo mapa. El 15/12/2026
el demo entró en 1393,11 y el real dejó su límite en 1394,18; el precio tocó el primero y nunca llegó al segundo. Para que las
dos operen igual hay que copiar la decisión, no recalcularla.

QUÉ SE COPIA Y QUÉ NO
---------------------
Se copia lo que DECIDIÓ el demo: símbolo, setup, lado, tipo de entrada, entrada, stop, objetivos y el contexto de trazabilidad.
No se vuelve a juzgar nada de la estrategia (R:R, liquidez, basis, horario, sesgo): ya lo hizo el demo, y recalcularlo con otro
precio es justo lo que se quiere evitar.

Lo que SÍ se evalúa con la cuenta REAL, porque depende de ella y no del demo:
  * que el símbolo esté en la whitelist del real;
  * que la entrada siga siendo colocable: una venta límite por debajo del precio (o una compra por encima) se ejecutaría al
    instante a mercado. Esa no se coloca, en vez de entrar peor que el demo;
  * la exposición: símbolo repetido, correlación y máximo de posiciones, contra las posiciones del REAL;
  * el tamaño: se calcula con el capital del real (tamano.dimensionar) y la distancia a la liquidación.
Y por encima de todo siguen el kill switch, las pausas, la salud y el permiso del modo (modos.puede_ejecutar) del ciclo.

QUÉ SE COPIA DEL DEMO
---------------------
Sólo las órdenes que el demo colocó en modo LIVE (no PAPER, no virtuales) y que siguen vivas (colocada/abierto), de los últimos
BOT_ESPEJO_MAX_MIN minutos (defecto 20: el ciclo corre cada 15). Una orden vieja no se copia: el precio ya no es el de la decisión.

NO SE DUPLICA
-------------
Cada copia queda registrada en el trade del real con `espejo_de` = order_link_id del demo. Una orden del demo ya copiada no se
vuelve a copiar, aunque el precio cambie y el id propio (que lleva la entrada y la vela) fuera distinto.

SEGURIDAD
---------
Sólo LEE el archivo del demo (nunca lo escribe). Si no se puede leer, no se copia nada. Se activa con BOT_ESPEJO_DEMO_DIR (la
carpeta de datos del demo); sin esa variable el motor se comporta como siempre.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from . import bybit, reglas, tamano
from .modelo import Signal

logger = logging.getLogger(__name__)

ESTADOS_COPIABLES = ("colocada", "abierto", "pendiente")


def carpeta_demo() -> Optional[Path]:
    d = os.environ.get("BOT_ESPEJO_DEMO_DIR", "").strip()
    return Path(os.path.expanduser(d)) if d else None


def activo() -> bool:
    return carpeta_demo() is not None


def _max_min() -> float:
    try:
        return float(os.environ.get("BOT_ESPEJO_MAX_MIN", "20"))
    except ValueError:
        return 20.0


def _leer_trades(ruta: Path) -> Optional[List[Dict]]:
    try:
        d = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    t = d.get("trades") if isinstance(d, dict) else None
    return t if isinstance(t, list) else None


def _edad_min(abierto_at: Optional[str], ahora: datetime) -> Optional[float]:
    try:
        t = datetime.strptime(abierto_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None
    return (ahora - t).total_seconds() / 60.0


def _propios() -> List[Dict]:
    from execution import ordenes
    return ordenes._leer_trades().get("trades") or []


def candidatas(ahora: Optional[datetime] = None) -> List[Dict]:
    """Órdenes del demo para copiar ahora: LIVE, vivas, recientes y todavía no copiadas."""
    base = carpeta_demo()
    if base is None:
        return []
    demo = _leer_trades(base / "bot_trades.json")
    if demo is None:
        logger.warning("espejo: no se pudo leer bot_trades.json del demo; no se copia nada")
        return []
    ahora = ahora or datetime.now(timezone.utc)
    copiadas = {t.get("espejo_de") for t in _propios() if t.get("espejo_de")}
    out = []
    for t in demo:
        if t.get("modo") != "LIVE" or t.get("virtual") or t.get("estado") not in ESTADOS_COPIABLES:
            continue
        if not t.get("order_link_id") or t["order_link_id"] in copiadas:
            continue
        edad = _edad_min(t.get("abierto_at"), ahora)
        if edad is None or edad > _max_min() or edad < 0:
            continue
        out.append(t)
    return out


def a_senal(t: Dict) -> Signal:
    """La señal del demo, con el contexto de trazabilidad en los nombres que espera el registro de trades."""
    tr = t.get("trazabilidad") or {}
    ctx = {
        "espejo_de": t["order_link_id"],
        "variantes": t.get("variantes") or {},
        "sesgo": tr.get("sesgo"), "volatilidad": tr.get("atr"), "sesgo_btc": tr.get("sesgo_btc"),
        "regimen_informe": tr.get("regimen_informe"), "basis": tr.get("basis"), "nivel_medido": tr.get("nivel_medido"),
        "nivel_objetivo": tr.get("nivel"), "correlacion_btc": tr.get("correlacion_btc"), "scorecard": tr.get("scorecard"),
        "liquidez": tr.get("liquidez"), "libro_en_entrada": tr.get("libro_en_entrada"),
    }
    return Signal(symbol=t["symbol"], setup=t.get("setup") or "", side=t["side"], entry=float(t["entry"]),
                  entry_type=t.get("entry_type") or "limit", stop=float(t["stop"]),
                  targets=[float(x) for x in (t.get("targets") or [])], rr=float(t.get("rr_planeado") or 0.0),
                  model_version=t.get("model_version"), confluences=list(tr.get("confluencias") or []), context=ctx)


def evaluar(symbol: str, posiciones: List[Dict]) -> List[Signal]:
    """Las órdenes del demo de este símbolo, juzgadas sólo con lo que depende de la cuenta real."""
    out = []
    for t in candidatas():
        if t.get("symbol") != symbol:
            continue
        try:
            s = a_senal(t)
        except (KeyError, TypeError, ValueError) as e:
            logger.error(f"espejo: orden del demo ilegible ({t.get('order_link_id')}): {e!r}")
            continue
        s.context["precio_actual"] = bybit.precio_bybit(symbol)
        if not s.context["precio_actual"]:
            s.rechazar("sin precio actual: no se puede comprobar que la entrada siga siendo colocable")   # falla cerrado
        for motivo in (reglas.regla_whitelist(s), reglas.regla_entrada_colocable(s),
                       reglas.regla_simbolo_repetido(s, posiciones), reglas.regla_correlacion(s, posiciones),
                       reglas.regla_max_posiciones(s, posiciones)):
            if motivo:
                s.rechazar(motivo)
        tamano.dimensionar(s)
        if not s.targets:
            s.rechazar("la orden del demo no trae objetivo")
        out.append(s)
    return out
