"""
Scorecard por variante de sesgo: cuatro estrategias, una sola muestra.

LA COMPARACIÓN QUE ESTO HACE POSIBLE
------------------------------------
Cada trade —real o virtual— guarda qué variantes lo habrían tomado. Así que
para cada variante se puede armar su curva usando sólo los trades que ella
habría operado, y las cuatro curvas salen de las mismas señales en el mismo
período. Es la diferencia entre comparar cuatro filtros y comparar cuatro
tramos distintos de mercado.

LO QUE SE MIDE, Y CONTRA QUÉ
----------------------------
n, acierto, expectativa en R con IC 95%, drawdown y trades por semana. El IC
no es decorativo: con 20 trades, una expectativa de +0,5R puede tener un
intervalo de [-0,4, +1,4], y elegir la variante de mayor media entre cuatro
intervalos que se solapan es elegir ruido.

Por eso la tabla ordena por media pero **marca cuál tiene evidencia**. Una
variante con 50 trades y IC que cruza el cero no es mejor que otra con 45 y
media más baja: las dos están sin resolver.

EL SESGO DE SELECCIÓN QUE NO SE PUEDE EVITAR
--------------------------------------------
Las cuatro variantes se miden sobre las señales que pasaron las reglas duras.
Si una regla dura está correlacionada con el sesgo —y la de R:R lo está, un
stop del lado de la tendencia suele dar R:R distinto— las cuatro variantes
heredan ese filtro. No invalida la comparación entre ellas, que es lo que
interesa, pero sí impide leer la expectativa de una variante como "lo que
daría esta estrategia suelta".
"""

from __future__ import annotations

import json
import logging
import math
import os
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
TRADES = DATA_DIR / "bot_trades.json"
AVISOS_PATH = DATA_DIR / "bot_variantes_avisos.json"

VARIANTES = ("V1", "V2", "V3", "V4")

# Cuántas señales resueltas hacen falta para avisar. Es el número que pidió
# Ezequiel, y conviene decir qué significa: 50 trades dan un IC 95% de ancho
# ±0,28R si la desviación es 1R. Suficiente para descartar una expectativa de
# +0,5R, no para distinguir +0,05 de +0,10.
UMBRAL_AVISO = int(os.environ.get("BOT_VARIANTES_AVISO_N", "50"))

ESTADOS_RESUELTOS = ("cerrado",)


def _leer_trades() -> List[Dict]:
    try:
        if TRADES.exists():
            return json.loads(TRADES.read_text(encoding="utf-8")).get("trades") or []
    except Exception as e:  # noqa: BLE001
        logger.error(f"bot_trades.json ilegible: {e}")
    return []


def _parsear(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return None


def _ic95_media(valores: List[float]) -> Optional[Tuple[float, float]]:
    """
    IC 95% de la media por el error estándar.

    Con n < 10 no se devuelve nada: el error estándar de una muestra chica
    subestima la incertidumbre de forma que el intervalo miente, y un
    intervalo que miente es peor que ningún intervalo.
    """
    n = len(valores)
    if n < 10:
        return None
    media = sum(valores) / n
    var = sum((v - media) ** 2 for v in valores) / (n - 1)
    ee = math.sqrt(var / n)
    return (round(media - 1.96 * ee, 3), round(media + 1.96 * ee, 3))


def _drawdown(serie_r: List[float]) -> Dict:
    """
    Drawdown máximo de la curva acumulada en R, y el actual.

    Se calcula sobre la suma acumulada y no sobre el equity en USD: con margen
    fijo cada trade tiene su propio valor de R en USD, así que una curva en
    USD mezcla el desempeño del setup con el tamaño de cada operación.
    """
    acum = 0.0
    pico = 0.0
    peor = 0.0
    for r in serie_r:
        acum += r
        pico = max(pico, acum)
        peor = min(peor, acum - pico)
    return {"maximo_r": round(abs(peor), 3),
            "actual_r": round(abs(acum - pico), 3),
            "final_r": round(acum, 3)}


def _metricas(trades: List[Dict]) -> Dict:
    """Las métricas de un conjunto de trades resueltos."""
    rs = [float(t["r_multiple"]) for t in trades
          if t.get("r_multiple") is not None]
    n = len(rs)
    if not n:
        return {"n": 0, "sin_datos": True}

    ganadores = [r for r in rs if r > 0]
    perdedores = [r for r in rs if r < 0]
    media = sum(rs) / n
    ic = _ic95_media(rs)

    # Profit factor: cuánto gana por cada unidad que pierde. Con cero pérdidas
    # no es infinito, es indefinido — y reportar infinito invita a creer en
    # una racha de tres trades.
    suma_g = sum(ganadores)
    suma_p = abs(sum(perdedores))
    pf = round(suma_g / suma_p, 3) if suma_p > 0 else None

    fechas = [_parsear(t.get("cerrado_at")) for t in trades]
    fechas = [f for f in fechas if f]
    semanas = None
    if len(fechas) >= 2:
        dias = (max(fechas) - min(fechas)).total_seconds() / 86400
        semanas = max(dias / 7, 1 / 7)

    return {
        "n": n,
        "ganadores": len(ganadores),
        "perdedores": len(perdedores),
        "acierto_pct": round(100 * len(ganadores) / n, 1),
        "expectativa_r": round(media, 3),
        "ic95": list(ic) if ic else None,
        "evidencia": bool(ic and ic[0] > 0),
        "profit_factor": pf,
        "mejor_r": round(max(rs), 2),
        "peor_r": round(min(rs), 2),
        "drawdown": _drawdown(rs),
        "trades_por_semana": round(n / semanas, 2) if semanas else None,
        "primer_cierre": min(fechas).strftime("%Y-%m-%d") if fechas else None,
        "ultimo_cierre": max(fechas).strftime("%Y-%m-%d") if fechas else None,
    }


def tabla() -> Dict:
    """
    El scorecard completo: por variante, y cada variante por setup.

    Un trade cuenta para una variante si su campo `variantes` dice que esa
    variante lo habría tomado. Un trade sin ese campo —de antes de que
    existieran las variantes— no cuenta para ninguna: atribuirlo a todas
    inflaría las cuatro con la misma muestra vieja.
    """
    trades = _leer_trades()
    # Las virtuales duplicadas (misma idea registrada en ciclos sucesivos, ver
    # marcar_virtuales_duplicadas.py) se conservan en el archivo pero no cuentan.
    resueltos = [t for t in trades
                 if t.get("estado") in ESTADOS_RESUELTOS
                 and t.get("r_multiple") is not None
                 and not t.get("duplicada_de")]

    por_variante: Dict[str, List[Dict]] = defaultdict(list)
    por_variante_setup: Dict[str, Dict[str, List[Dict]]] = defaultdict(
        lambda: defaultdict(list))

    sin_variantes = 0
    for t in resueltos:
        v = t.get("variantes") or {}
        if not v:
            sin_variantes += 1
            continue
        for nombre in VARIANTES:
            if v.get(nombre):
                por_variante[nombre].append(t)
                por_variante_setup[nombre][t.get("setup") or "?"].append(t)

    from . import seguimiento

    filas = {}
    for nombre in VARIANTES:
        m = _metricas(por_variante[nombre])
        # Los virtuales/paper colocados antes del 2026-11-17 se resolvieron con cierre por tiempo a las 24 h; los demás (LIVE y lo posterior), como LIVE.
        # Se muestran aparte para no mezclar dos reglas en un promedio.
        m["por_regla"] = {
            "24h": _metricas([t for t in por_variante[nombre] if seguimiento.regla_de_salida(t) == "24h"]),
            "sin_tiempo": _metricas([t for t in por_variante[nombre] if seguimiento.regla_de_salida(t) == "sin_tiempo"]),
        }
        m["por_setup"] = {
            setup: _metricas(ts)
            for setup, ts in sorted(por_variante_setup[nombre].items())
        }
        m["activa"] = nombre == os.environ.get("BOT_VARIANTE_ACTIVA", "V3").upper()
        filas[nombre] = m

    # Las pendientes: cuántas señales tiene cada variante todavía sin
    # resolver. Sirve para saber cuánto falta para el aviso de 50.
    abiertos = [t for t in trades
                if t.get("estado") in ("pendiente", "colocada", "abierto",
                                       "abierto_paper")]
    pendientes = {v: sum(1 for t in abiertos if (t.get("variantes") or {}).get(v))
                  for v in VARIANTES}

    return {
        "generado_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "umbral_aviso": UMBRAL_AVISO,
        "total_resueltos": len(resueltos),
        "sin_campo_variantes": sin_variantes,
        "variantes": filas,
        "corte_regla_de_salida": datetime.fromtimestamp(
            __import__("execution.seguimiento", fromlist=["CORTE_SIN_TIEMPO"]).CORTE_SIN_TIEMPO, timezone.utc).strftime("%Y-%m-%d"),
        "pendientes": pendientes,
        # Ninguna variante con evidencia es el estado esperado al principio.
        # Se dice explícito para que la tabla no se lea como un ranking.
        "alguna_con_evidencia": any(f.get("evidencia") for f in filas.values()),
    }


def revisar_avisos() -> List[Dict]:
    """
    Avisa cuando una variante llega a 50 señales resueltas.

    Avisa UNA sola vez por variante: el umbral es un hito, no un estado. Si
    avisara en cada ciclo a partir de los 50, el aviso se volvería ruido
    exactamente cuando empieza a haber algo que mirar.
    """
    from . import avisos

    t = tabla()
    try:
        ya = json.loads(AVISOS_PATH.read_text(encoding="utf-8")) if \
            AVISOS_PATH.exists() else {}
    except Exception:  # noqa: BLE001
        ya = {}

    nuevos = []
    for nombre, m in t["variantes"].items():
        if m.get("n", 0) < UMBRAL_AVISO or ya.get(nombre):
            continue

        ic = m.get("ic95")
        cuerpo = [
            f"La variante <b>{nombre}</b> llegó a {m['n']} señales resueltas.",
            "",
            f"acierto {m['acierto_pct']}% · expectativa "
            f"{m['expectativa_r']:+.3f}R",
        ]
        if ic:
            cuerpo.append(f"IC 95% [{ic[0]:+.2f}, {ic[1]:+.2f}] — "
                          + ("NO cruza el cero" if ic[0] > 0
                             else "cruza el cero, todavía sin evidencia"))
        cuerpo += [
            f"drawdown máximo {m['drawdown']['maximo_r']}R · "
            f"{m['trades_por_semana']} trades/semana",
            "",
            "Las cuatro variantes en /bot/.",
        ]
        avisos.alarma(f"{nombre}: {UMBRAL_AVISO} señales resueltas",
                      "\n".join(cuerpo))

        ya[nombre] = {"n": m["n"],
                      "cuando": datetime.now(timezone.utc).strftime(
                          "%Y-%m-%dT%H:%M:%SZ")}
        nuevos.append({"variante": nombre, "n": m["n"]})

    if nuevos:
        try:
            tmp = AVISOS_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(ya, ensure_ascii=False, indent=1),
                           encoding="utf-8")
            os.replace(tmp, AVISOS_PATH)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"no se pudo guardar el aviso de variantes: {e}")

    return nuevos


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    print(json.dumps(tabla(), ensure_ascii=False, indent=2))
