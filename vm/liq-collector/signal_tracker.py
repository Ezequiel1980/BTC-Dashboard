#!/usr/bin/env python3
"""
signal_tracker.py - Paper trading automático de los setups A y B.

Lee liq_levels.json (lo que escribe collector.py) cada 15 min, evalúa si se
cumplen las condiciones de alguno de los dos setups de la estrategia, y si es
así abre una posición VIRTUAL. En cada corrida siguiente revisa si esa
posición tocó stop, target, o venció por tiempo, y registra el resultado en
R (múltiplos de riesgo) — no hay capital real ni tamaño en dólares: R es la
unidad estándar, capital-agnóstica, para medir si una estrategia tiene edge
antes de arriesgar un peso.

Setup A - Deriva al imán (momentum):
    |I| >= 0.35, M en la misma dirección, pool mayor (P80+) a 1.5-4% de
    distancia en esa dirección. Entra en la dirección del imán, sale 0.3%
    antes del pool. Stop 1*ATR. Vence a las 48h (12 velas de 4h).

Setup B - Reversión post-barrido:
    Un nivel mayor fue barrido (lo publica collector.py en
    "new_major_sweeps") y el precio confirma cerrando de vuelta del lado
    original dentro de 3 velas (~12h). Entra contra el barrido. Stop en el
    extremo del barrido + 0.25*ATR. T1 = origen del impulso (cierra la
    mitad), T2 = pool mayor más cercano del lado opuesto. Vence a las 48h.
    Tamaño: la mitad de Setup A (weight 0.5, aplicado de verdad en
    stats_summary sobre expectativa, R acumulado y drawdown).

Simplificación deliberada: como máximo UNA posición abierta por setup a la
vez. Evita la complejidad de gestión de riesgo con posiciones superpuestas,
que no es lo que este script intenta responder — la pregunta es si las
REGLAS tienen edge, no cómo dimensionar una cartera.

No vuelve a pegarle a Binance: todo sale de liq_levels.json (precio, pools,
ATR, funding, velas recientes vía heatmap.ohlc). Así no duplica llamadas ni
la lógica de detección de niveles que ya vive en collector.py.

Uso:
    python3 signal_tracker.py              # una corrida (pensado para cron)
    python3 signal_tracker.py --dry-run     # muestra qué haría, no guarda
"""

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from signals import costos_r  # noqa: E402  (la definición única de R)

# El tracker lee liq_levels.json, que el collector arma SOLO para este símbolo (collector.SYMBOL). Se guarda en cada
# operación para que, si algún día mira otro activo, el panel lo muestre sin tocar nada más.
SYMBOL_DEL_MAPA = "BTCUSDT"

# ============================================================================
# CONFIGURACIÓN
# ============================================================================

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
LEVELS_PATH = DATA_DIR / "liq_levels.json"
STATE_PATH = DATA_DIR / "paper_state.json"
OUTPUT_PATH = DATA_DIR / "paper_trades.json"

# Versión del modelo que generó cada señal. Se lee del snapshot del collector
# en vez de recalcularla: así el paper y los pools no pueden divergir — si el
# collector cambió de configuración, el trade queda etiquetado con la que
# realmente produjo los niveles que lo dispararon.
def _version_del_modelo() -> Optional[str]:
    try:
        datos = json.loads((DATA_DIR / "liq_levels.json").read_text(encoding="utf-8"))
        return datos.get("model_version")
    except Exception:  # noqa: BLE001
        return None
LOG_PATH = DATA_DIR / "signal_tracker.log"

DATA_DIR.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(LOG_PATH, encoding="utf-8"), logging.StreamHandler()],
)
logger = logging.getLogger(__name__)

LEVERAGES = ["x3", "x5", "x10", "x25"]

# --- Setup A ---
SETUP_A_MIN_IMBALANCE = 0.35
SETUP_A_POOL_MIN_DIST = 0.015
SETUP_A_POOL_MAX_DIST = 0.04
SETUP_A_TARGET_MARGIN = 0.003     # sale 0.3% antes del pool
SETUP_A_MIN_STOP_DIST = 0.008     # si el ATR pone el stop a <0.8%, no hay trade
SETUP_A_TIME_STOP_HOURS = 48      # 12 velas de 4h

# ── Filtro de plan (vale para todos los setups) ───────────────────────────
#
# El paper trading existe para medir si la señal sirve. Si abre operaciones
# que el plan real jamás tomaría, mide otra cosa: mide la señal en condiciones
# que nunca se van a dar.
#
# R:R mínimo de 3 — la misma regla que el journal usa para marcar una
# operación como fuera de plan. Con payoff real de 0,73 medido en la cuenta,
# tomar setups de R:R 1,5 es perder despacio.
PLAN_MIN_RR = float(os.environ.get("LIQ_PLAN_MIN_RR", "3.0"))

# Si el filtro está apagado, se registra igual cuántas señales HABRÍA
# filtrado: así se puede comparar sin perder el histórico.
PLAN_FILTER_ON = os.environ.get("LIQ_PLAN_FILTER", "1") not in ("0", "false", "no")
# Veto por funding: DESACTIVADO tras testearlo (None = sin veto).
#
# Era 0.0005, un número que inventé sin ningún dato detrás. Testeado con
# signal_test.py sobre 4.327 eventos de funding (2019-2026): entrar largo con
# el funding contradiciendo la dirección acertó 49.7% (n=183) contra 49.1%
# (n=4.121) sin funding extremo — diferencia +0.6%, p=0.880. O sea: ninguna
# diferencia, y el estimador puntual va levemente AL REVÉS de lo que el veto
# supone. Rechazaba ~4% de las señales largas a cambio de nada.
#
# El mismo test tampoco encontró poder direccional en el funding por sí solo
# (ver signal_test.py, ninguna variante pasó Bonferroni). Si algún día
# aparece evidencia, poner acá el umbral y el veto vuelve a funcionar solo.
SETUP_A_FUNDING_VETO = None

# --- Setup B ---
SETUP_B_CONFIRM_HOURS = 12        # ~3 velas de 4h para confirmar
SETUP_B_STOP_ATR_MULT = 0.25
SETUP_B_IMPULSE_LOOKBACK_CANDLES = 8
SETUP_B_SIZE_WEIGHT = 0.5         # mitad del tamaño de Setup A
# Setup B necesita su propio vencimiento por tiempo. Sin él, un trade cuyo T2
# quedó en None (no había pool mayor del lado opuesto) sólo podía cerrar por
# stop — y como hay UNA sola posición B a la vez, se quedaba abierto
# bloqueando todas las señales B futuras. Falla silenciosa y cara.
SETUP_B_TIME_STOP_HOURS = 48

MAJOR_PERCENTILE = 80             # mismo criterio que collector.py/backtest.py
CLOSED_TRADES_MAX_LEN = 200


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


# ============================================================================
# PERSISTENCIA
# ============================================================================

def load_json(path: Path) -> Optional[Dict]:
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"No se pudo cargar {path.name}: {e}")
    return None


def save_json(path: Path, data: Dict, indent: Optional[int] = 2):
    """Escritura atómica, igual que collector.py: nunca dejar un JSON a medio escribir."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=indent)
        os.replace(tmp, path)
    except Exception as e:
        logger.error(f"Error guardando {path.name}: {e}")


def load_state() -> Dict:
    state = load_json(STATE_PATH)
    if not state:
        return {"open": {}, "pending_b": [], "closed_trades": []}
    state.setdefault("open", {})
    state.setdefault("pending_b", [])
    state.setdefault("closed_trades", [])
    return state


# ============================================================================
# LECTURA DEL MAPA (todo sale de liq_levels.json, cero llamadas a Binance)
# ============================================================================

def compute_imbalance(pools: Dict[str, List[Dict]], price: float) -> float:
    """I = (arriba - abajo) / (arriba + abajo). Mismo M1 que el dashboard."""
    above = below = 0.0
    for levels in pools.values():
        for lvl in levels:
            if lvl["price"] > price:
                above += lvl["volume"]
            else:
                below += lvl["volume"]
    total = above + below
    return (above - below) / total if total else 0.0


def all_levels_flat(pools: Dict[str, List[Dict]]) -> List[Dict]:
    return [lvl for levels in pools.values() for lvl in levels]


def major_threshold(pools: Dict[str, List[Dict]]) -> float:
    """P80 de volumen sobre los niveles YA agregados (bucket, post-decay) —
    la población que un trader realmente ve en el mapa, no las cohortes
    crudas internas del collector."""
    vols = [lvl["volume"] for lvl in all_levels_flat(pools)]
    return float(np.quantile(vols, MAJOR_PERCENTILE / 100)) if vols else 0.0


def find_nearest_pool(
    pools: Dict[str, List[Dict]], price: float, direction: str,
    min_dist: float, max_dist: float, threshold: float,
) -> Optional[Dict]:
    """direction: 'above' o 'below'. Pool mayor (>=threshold) más cercano
    dentro de [min_dist, max_dist] de distancia relativa al precio."""
    candidates = []
    for lvl in all_levels_flat(pools):
        if lvl["volume"] < threshold:
            continue
        dist = (lvl["price"] - price) / price
        if direction == "above" and not (0 < dist <= max_dist and dist >= min_dist):
            continue
        if direction == "below" and not (0 < -dist <= max_dist and -dist >= min_dist):
            continue
        candidates.append((abs(dist), lvl))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0])
    return candidates[0][1]


# ============================================================================
# SETUP A - DERIVA AL IMÁN
# ============================================================================

def try_open_setup_a(levels: Dict, state: Dict, now: datetime) -> Optional[Dict]:
    if "A" in state["open"]:
        return None  # ya hay una posición A abierta

    pools = levels["pools"]
    price = levels["price"]
    meta = levels["metadata"]
    atr = meta.get("atr_4h")
    if not atr:
        return None  # sin ATR no hay forma de fijar el stop

    I = compute_imbalance(pools, price)
    magnet_score = (meta.get("magnet") or {}).get("score")
    if magnet_score is None:
        return None

    if abs(I) < SETUP_A_MIN_IMBALANCE:
        return None
    if (I > 0) != (magnet_score > 0):
        return None  # imán y desbalance simple tienen que apuntar igual

    direction = "long" if I > 0 else "short"
    pool_side = "above" if direction == "long" else "below"
    threshold = major_threshold(pools)
    pool = find_nearest_pool(pools, price, pool_side, SETUP_A_POOL_MIN_DIST, SETUP_A_POOL_MAX_DIST, threshold)
    if pool is None:
        return None

    # Filtro de funding extremo en contra (desactivado: ver SETUP_A_FUNDING_VETO)
    funding = meta.get("funding_rate", 0.0)
    if SETUP_A_FUNDING_VETO is not None and abs(funding) > SETUP_A_FUNDING_VETO:
        contradicts = (direction == "short" and funding > 0) or (direction == "long" and funding < 0)
        if contradicts:
            logger.info(f"Setup A: funding {funding:.4%} contradice {direction}, se descarta")
            return None

    stop = price - atr if direction == "long" else price + atr
    stop_dist = abs(price - stop) / price
    if stop_dist < SETUP_A_MIN_STOP_DIST:
        logger.info(f"Setup A: stop a {stop_dist:.2%} es ruido (<{SETUP_A_MIN_STOP_DIST:.1%}), se descarta")
        return None

    margin = pool["price"] * SETUP_A_TARGET_MARGIN
    target = pool["price"] - margin if direction == "long" else pool["price"] + margin

    ok, rr, motivo = cumple_plan(price, stop, target, "A", state)
    if not ok:
        logger.info(f"Setup A DESCARTADO por plan: {motivo}")
        return None

    trade = {
        "setup": "A",
        "symbol": SYMBOL_DEL_MAPA,
        "model_version": _version_del_modelo(),
        "rr_planeado": round(rr, 2) if rr else None,
        "direction": direction,
        "entry_price": price,
        "entry_at": iso_z(now),
        "stop": round(stop, 2),
        "target": round(target, 2),
        "time_stop_at": iso_z(now + timedelta(hours=SETUP_A_TIME_STOP_HOURS)),
        "size_weight": 1.0,
        "context": {"I": round(I, 4), "magnet_score": round(magnet_score, 4), "pool_price": pool["price"]},
    }
    state["open"]["A"] = trade
    logger.info(
        f"Setup A ABIERTO: {direction} @ {price:,.2f} | stop {stop:,.2f} | "
        f"target {target:,.2f} | I={I:.2f} magnet={magnet_score:.2f}"
    )
    return trade


def cumple_plan(entry: float, stop: float, target: float, setup: str,
                state: Dict) -> tuple:
    """
    ¿Esta señal entra dentro del plan? Devuelve (bool, rr, motivo).

    Hoy mira una sola cosa, el R:R, porque es la única regla del plan que se
    puede evaluar desde acá con certeza. La otra —"entrada colocable como
    límite o stop"— ya se cumple por construcción: todos los setups entran a
    un precio fijo conocido de antemano, no "al cierre de la vela siguiente".

    El conteo de descartes se guarda en el estado aunque el filtro esté
    apagado: sin eso no habría forma de contestar cuántas señales cuesta el
    filtro.
    """
    riesgo = abs(entry - stop)
    premio = abs(target - entry)
    if riesgo <= 0:
        return False, None, "stop en el precio de entrada"

    rr = premio / riesgo
    stats = state.setdefault("plan_filter", {"evaluadas": 0, "descartadas": 0, "por_setup": {}})
    stats["evaluadas"] += 1

    if rr >= PLAN_MIN_RR:
        return True, rr, None

    stats["descartadas"] += 1
    por_setup = stats["por_setup"].setdefault(setup, {"evaluadas": 0, "descartadas": 0})
    por_setup["evaluadas"] += 1
    por_setup["descartadas"] += 1

    return (not PLAN_FILTER_ON), rr, f"R:R {rr:.2f} < {PLAN_MIN_RR}"


# ============================================================================
# SETUP B - REVERSIÓN POST-BARRIDO
# ============================================================================

def estimate_impulse_origin(ohlc: List[Dict], sweep_at: datetime, side: str) -> Optional[float]:
    """
    Aproxima "el origen del impulso que barrió el nivel": el extremo de
    precio más reciente ANTES del barrido, en el sentido opuesto al
    movimiento que lo generó.

    side='long' (barrido hacia abajo, se espera reversión hacia arriba):
    T1 = el cierre más alto en las velas previas al barrido — de ahí venía
    cayendo el precio.
    side='short': el cierre más bajo previo — de ahí venía subiendo.

    Simplificación deliberada: no detecta un swing point real (soportes/
    resistencias de estructura), sólo el extremo de la ventana reciente. Es
    una aproximación razonable, no un análisis técnico completo.
    """
    prior = [c for c in ohlc if parse_iso(c["t"]) < sweep_at]
    if not prior:
        return None
    window = prior[-SETUP_B_IMPULSE_LOOKBACK_CANDLES:]
    closes = [c["c"] for c in window]
    return max(closes) if side == "long" else min(closes)


def register_new_b_candidates(levels: Dict, state: Dict, now: datetime) -> int:
    """new_major_sweeps de esta corrida (publicado por collector.py) entran
    en una ventana de confirmación de SETUP_B_CONFIRM_HOURS."""
    added = 0
    known = {(p["side"], p["liq_price"]) for p in state["pending_b"]}
    for sweep in levels.get("new_major_sweeps", []):
        key = (sweep["side"], sweep["liq_price"])
        if key in known:
            continue
        state["pending_b"].append({
            **sweep,
            "confirm_by": iso_z(parse_iso(sweep["detected_at"]) + timedelta(hours=SETUP_B_CONFIRM_HOURS)),
        })
        added += 1
    return added


def process_pending_b(levels: Dict, state: Dict, now: datetime) -> Optional[Dict]:
    """
    Revisa las confirmaciones pendientes de Setup B. Confirma (y abre trade)
    si el precio cerró de vuelta del lado original dentro de la ventana;
    descarta si la ventana venció sin confirmar. Sólo una a la vez: si ya
    hay un Setup B abierto o varias confirman en la misma corrida, se toma
    la primera y el resto queda pendiente para la corrida siguiente.
    """
    price = levels["price"]
    pools = levels["pools"]
    meta = levels["metadata"]
    atr = meta.get("atr_4h")
    ohlc = (levels.get("heatmap") or {}).get("ohlc", [])

    still_pending = []
    opened = None

    for p in state["pending_b"]:
        confirm_by = parse_iso(p["confirm_by"])
        liq_price = p["liq_price"]
        side = p["side"]  # lado de la cohorte liquidada: 'long' barrida hacia abajo, 'short' hacia arriba

        confirmed = (side == "long" and price > liq_price) or (side == "short" and price < liq_price)

        if not confirmed:
            if now >= confirm_by:
                logger.info(f"Setup B descartado (no confirmó): {side} @ {liq_price:,.2f}")
                continue  # se descarta, no vuelve a la lista
            still_pending.append(p)
            continue

        # Sin ATR no se puede fijar el stop, pero eso es falta de dato, no un
        # veredicto sobre la señal: se re-encola para la corrida siguiente en
        # vez de descartar una oportunidad válida.
        if not atr:
            still_pending.append(p)
            continue

        # Ya hay una B abierta (o otra confirmó primero en esta misma
        # corrida): se pierde esta oportunidad. No se re-encola — confirmar
        # dos veces el mismo evento no tiene sentido.
        if opened is not None or "B" in state["open"]:
            continue

        direction = "long" if side == "long" else "short"
        sweep_extreme = p["sweep_extreme"]
        stop = (
            sweep_extreme - SETUP_B_STOP_ATR_MULT * atr if direction == "long"
            else sweep_extreme + SETUP_B_STOP_ATR_MULT * atr
        )

        t1 = estimate_impulse_origin(ohlc, parse_iso(p["detected_at"]), side)
        opp_side = "above" if direction == "long" else "below"
        t2_pool = find_nearest_pool(pools, price, opp_side, 0.0, 1.0, major_threshold(pools))
        t2 = t2_pool["price"] if t2_pool else None

        # Si la confirmación tardó (puede llevar hasta SETUP_B_CONFIRM_HOURS),
        # el precio ya pudo haber recuperado buena parte del camino hacia el
        # origen del impulso. Un "target" del lado equivocado de la entrada
        # es una contradicción — se descarta en vez de abrir un trade que ya
        # nacería con el objetivo superado.
        if t1 is not None and ((direction == "long" and t1 <= price) or (direction == "short" and t1 >= price)):
            logger.info(f"Setup B: T1={t1} ya quedó del lado equivocado de la entrada, se descarta")
            t1 = None
        if t2 is not None and ((direction == "long" and t2 <= price) or (direction == "short" and t2 >= price)):
            logger.info(f"Setup B: T2={t2} ya quedó del lado equivocado de la entrada, se descarta")
            t2 = None

        if t1 is None and t2 is None:
            logger.info("Setup B: sin T1 ni T2 válidos, se descarta")
            continue

        # El Setup B se mide contra T2 (el objetivo lejano): si ni siquiera
        # ese alcanza el R:R del plan, la operación no entra.
        objetivo = t2 if t2 is not None else t1
        ok, rr, motivo = cumple_plan(price, stop, objetivo, "B", state)
        if not ok:
            logger.info(f"Setup B DESCARTADO por plan: {motivo}")
            continue

        opened = {
            "setup": "B",
            "symbol": SYMBOL_DEL_MAPA,
            "model_version": _version_del_modelo(),
            "rr_planeado": round(rr, 2) if rr else None,
            "direction": direction,
            "entry_price": price,
            "entry_at": iso_z(now),
            "stop": round(stop, 2),
            "t1": round(t1, 2) if t1 is not None else None,
            "t2": round(t2, 2) if t2 is not None else None,
            "t1_hit": False,
            "time_stop_at": iso_z(now + timedelta(hours=SETUP_B_TIME_STOP_HOURS)),
            "size_weight": SETUP_B_SIZE_WEIGHT,
            "context": {"liq_price": liq_price, "sweep_extreme": sweep_extreme, "leverage": p.get("leverage")},
        }
        state["open"]["B"] = opened
        logger.info(
            f"Setup B ABIERTO: {direction} @ {price:,.2f} | stop {stop:,.2f} | "
            f"T1={opened['t1']} T2={opened['t2']}"
        )

    state["pending_b"] = still_pending
    return opened


def estadisticas_por_version(state: Dict) -> Dict:
    """
    Resultado del paper trading separado por versión del modelo.

    Los trades anteriores al versionado quedan en "desconocida" y NO se
    mezclan con la versión actual: son de otra configuración y asumir que son
    de la de hoy es justamente el error que esto evita.
    """
    try:
        import model_version as mv
        import signal_scorecard as S
    except ImportError:
        return {}

    cerrados = state.get("closed_trades") or []
    if not cerrados:
        return {}

    salida = {}
    for version, trades in mv.agrupar_por_version(cerrados).items():
        rs = [t.get("r_multiple") for t in trades if t.get("r_multiple") is not None]
        eventos = [
            {
                "acierto": (t.get("r_multiple") or 0) > 0,
                "direccion": t.get("direction"),
                "fecha": (t.get("exit_at") or t.get("entry_at") or "")[:10],
                "r": t.get("r_multiple"),
            }
            for t in trades
        ]
        resumen = S.evaluar_expectativa(eventos, nombre=version, por_regimen=False)
        salida[version] = {
            "n": len(trades),
            "n_efectivo": resumen.get("n_efectivo"),
            "win_rate": resumen.get("acierto"),
            "expectativa_r": resumen.get("expectativa_r"),
            "veredicto": resumen.get("veredicto"),
            "r_acumulado": round(sum(rs), 3) if rs else None,
            "por_setup": {
                st: sum(1 for t in trades if t.get("setup") == st)
                for st in sorted({t.get("setup") for t in trades if t.get("setup")})
            },
        }
    return salida


def _multiplo_objetivo(t: Dict) -> Optional[float]:
    """Cuántas veces el riesgo está el objetivo: |objetivo − entrada| ÷ |entrada − stop|. None si no se puede."""
    try:
        riesgo = abs(float(t["entry_price"]) - float(t["stop"]))
        premio = abs(float(t["target"]) - float(t["entry_price"]))
        return premio / riesgo if riesgo > 0 else None
    except (KeyError, TypeError, ValueError):
        return None


def evaluar_setups(state: Dict) -> Dict:
    """
    Evalúa cada setup, y cada setup POR DIRECCIÓN, con signal_scorecard.

    Separar long de short no es un refinamiento: es la única forma de ver si
    un setup tiene edge real o si está viviendo del sesgo direccional del
    mercado en la ventana medida. Un setup que sale 90% short en un mercado
    que cayó 90% del tiempo no demostró nada — habría ganado igual tirando
    una moneda cargada.

    DESDE EL 2026-11-15 EL VEREDICTO SALE DE LA EXPECTATIVA EN R NETO (> 0, bootstrap por clusters), no del acierto
    contra 0,5: con R:R 3 el equilibrio está cerca del 29% y esa tasa base medía otra cosa. Criterio preregistrado en
    docs/BOT.md. Se muestra el acierto de equilibrio de cada setup, (1 + c) / (1 + k).
    """
    try:
        import signal_scorecard as S
    except ImportError:
        return {}

    cerrados = state.get("closed_trades") or []
    if not cerrados:
        return {}

    def evento(t: Dict) -> Dict:
        return {
            # El campo es r_multiple, no result_r: el nombre importa porque
            # un get() que falla devuelve None en silencio y todo el panel
            # queda en 0% de acierto sin decir que falta el dato.
            "acierto": (t.get("r_multiple") or 0) > 0,
            "direccion": t.get("direction"),
            "fecha": (t.get("exit_at") or t.get("entry_at") or "")[:10],
            "r": t.get("r_multiple"),
            "regimen": t.get("regimen"),
            "k": _multiplo_objetivo(t),
            "c": ((t.get("costo_comisiones_r") or 0) + (t.get("costo_deslizamiento_r") or 0)
                  if t.get("r_definicion") == "neto" else None),
        }

    salida: Dict[str, Dict] = {}

    # Global, por setup, y por setup+dirección.
    salida["todos"] = S.evaluar_expectativa([evento(t) for t in cerrados], nombre="todos")

    setups = sorted({t.get("setup") for t in cerrados if t.get("setup")})
    for st in setups:
        del_setup = [t for t in cerrados if t.get("setup") == st]
        salida[st] = S.evaluar_expectativa([evento(t) for t in del_setup], nombre=f"Setup {st}")

        for direccion in ("long", "short"):
            subset = [t for t in del_setup if t.get("direction") == direccion]
            if subset:
                salida[f"{st}-{direccion}"] = S.evaluar_expectativa(
                    [evento(t) for t in subset], nombre=f"Setup {st} {direccion}", por_regimen=False,
                )

        # Por símbolo y por variante de sesgo.
        #
        # Con doce símbolos esto producía doce series que nunca juntaban n
        # suficiente y sólo ensuciaban la tabla. Con la whitelist en BTC y
        # ETH son dos, y la pregunta "¿este setup anda en los dos o vive de
        # uno?" sí se puede contestar. Lo mismo con las variantes: un setup
        # cuyo edge aparece sólo bajo V3 no tiene edge, tiene un filtro.
        for clave, campo in (("symbol", "symbol"), ("variante", "variante_activa")):
            valores = sorted({t.get(campo) for t in del_setup if t.get(campo)})
            for val in valores:
                subset = [t for t in del_setup if t.get(campo) == val]
                salida[f"{st}-{val}"] = S.evaluar_expectativa(
                    [evento(t) for t in subset], nombre=f"Setup {st} {val}", por_regimen=False,
                )

    return salida


# ============================================================================
# GESTIÓN DE POSICIONES ABIERTAS
# ============================================================================

def candles_since(ohlc: List[Dict], since: datetime) -> List[Dict]:
    return [c for c in ohlc if parse_iso(c["t"]) >= since]


def close_trade(state: Dict, key: str, trade: Dict, exit_price: float, exit_reason: str, now: datetime, r_multiple: float):
    trade["exit_price"] = round(exit_price, 2)
    trade["exit_at"] = iso_z(now)
    trade["exit_reason"] = exit_reason
    # R NETO, como los trades reales (ver signals/costos_r.py). `r_bruto` conserva el de precios.
    # Un stop con la mitad ya tomada en T1 sólo desliza en la otra mitad.
    fraccion_stop = 0.0
    if exit_reason == "stop":
        fraccion_stop = 0.5 if trade.get("t1_hit") else 1.0
    trade.update(costos_r.a_neto(r_multiple, trade["entry_price"], trade["stop"], fraccion_stop))
    r_multiple = trade["r_multiple"]
    state["closed_trades"].append(trade)
    state["closed_trades"] = state["closed_trades"][-CLOSED_TRADES_MAX_LEN:]
    del state["open"][key]
    logger.info(f"Setup {trade['setup']} CERRADO: {exit_reason} @ {exit_price:,.2f} | R={r_multiple:+.2f}")


def manage_setup_a(levels: Dict, state: Dict, now: datetime):
    if "A" not in state["open"]:
        return
    trade = state["open"]["A"]
    price = levels["price"]
    ohlc = candles_since((levels.get("heatmap") or {}).get("ohlc", []), parse_iso(trade["entry_at"]))
    is_long = trade["direction"] == "long"
    entry, stop, target = trade["entry_price"], trade["stop"], trade["target"]
    risk = abs(entry - stop)

    highs = [c["h"] for c in ohlc] + [price]
    lows = [c["l"] for c in ohlc] + [price]

    if is_long:
        if lows and min(lows) <= stop:
            close_trade(state, "A", trade, stop, "stop", now, -1.0)
            return
        if highs and max(highs) >= target:
            r = (target - entry) / risk
            close_trade(state, "A", trade, target, "target", now, r)
            return
    else:
        if highs and max(highs) >= stop:
            close_trade(state, "A", trade, stop, "stop", now, -1.0)
            return
        if lows and min(lows) <= target:
            r = (entry - target) / risk
            close_trade(state, "A", trade, target, "target", now, r)
            return

    if now >= parse_iso(trade["time_stop_at"]):
        r = ((price - entry) if is_long else (entry - price)) / risk
        close_trade(state, "A", trade, price, "time_stop", now, r)


def manage_setup_b(levels: Dict, state: Dict, now: datetime):
    if "B" not in state["open"]:
        return
    trade = state["open"]["B"]
    price = levels["price"]
    ohlc = candles_since((levels.get("heatmap") or {}).get("ohlc", []), parse_iso(trade["entry_at"]))
    is_long = trade["direction"] == "long"
    entry, stop = trade["entry_price"], trade["stop"]
    risk = abs(entry - stop)
    if risk <= 0:
        close_trade(state, "B", trade, price, "risk_invalido", now, 0.0)
        return

    highs = [c["h"] for c in ohlc] + [price]
    lows = [c["l"] for c in ohlc] + [price]

    # Stop siempre corta todo lo que quede, tocado antes o después de T1
    stop_hit = (min(lows) <= stop) if is_long else (max(highs) >= stop)
    if stop_hit:
        # Si ya se cerró la mitad en T1, ese tramo no se revierte: el R
        # final pondera ambas mitades por lo que efectivamente pasó en cada una.
        r_stop = -1.0
        if trade["t1_hit"]:
            r_total = 0.5 * trade["t1_r"] + 0.5 * r_stop
        else:
            r_total = r_stop
        close_trade(state, "B", trade, stop, "stop", now, r_total)
        return

    # T1: cierra la mitad, sigue con la otra hacia T2
    if not trade["t1_hit"] and trade["t1"] is not None:
        t1_hit_now = (max(highs) >= trade["t1"]) if is_long else (min(lows) <= trade["t1"])
        if t1_hit_now:
            trade["t1_hit"] = True
            trade["t1_r"] = (trade["t1"] - entry) / risk if is_long else (entry - trade["t1"]) / risk
            logger.info(f"Setup B: T1 tocado @ {trade['t1']}, cierra mitad (R parcial {trade['t1_r']:+.2f})")

    # T2: cierra el resto (o todo, si nunca hubo T1)
    if trade["t2"] is not None:
        t2_hit = (max(highs) >= trade["t2"]) if is_long else (min(lows) <= trade["t2"])
        if t2_hit:
            r_t2 = (trade["t2"] - entry) / risk if is_long else (entry - trade["t2"]) / risk
            r_total = (0.5 * trade["t1_r"] + 0.5 * r_t2) if trade["t1_hit"] else r_t2
            close_trade(state, "B", trade, trade["t2"], "target_t2", now, r_total)
            return

    # Vencimiento por tiempo: cierra a mercado lo que quede abierto. Los
    # trades viejos existen (t2 puede ser None, o simplemente no llegar
    # nunca) y sin esto bloquean el único slot de Setup B para siempre.
    # `time_stop_at` puede faltar en trades abiertos por una versión previa
    # del script: en ese caso se cuenta desde la entrada.
    deadline = parse_iso(
        trade.get("time_stop_at")
        or iso_z(parse_iso(trade["entry_at"]) + timedelta(hours=SETUP_B_TIME_STOP_HOURS))
    )
    if now >= deadline:
        r_open = ((price - entry) if is_long else (entry - price)) / risk
        r_total = (0.5 * trade["t1_r"] + 0.5 * r_open) if trade["t1_hit"] else r_open
        close_trade(state, "B", trade, price, "time_stop", now, r_total)


# ============================================================================
# ESTADÍSTICAS
# ============================================================================

def stats_summary(state: Dict) -> Dict:
    """
    Expectativa, R acumulado y drawdown se calculan sobre el R PONDERADO por
    size_weight (Setup B entra con la mitad del tamaño de Setup A). Antes el
    campo se guardaba en cada trade y no se usaba en ningún lado, así que un
    trade B pesaba igual que uno A y las estadísticas contradecían al
    docstring del módulo.

    win_rate queda SIN ponderar a propósito: es la frecuencia de aciertos de
    la regla, y esa pregunta no depende de con cuánto tamaño se entró.
    """
    trades = state["closed_trades"]
    n = len(trades)
    if n == 0:
        return {
            "n": 0, "win_rate": None, "expectancy_r": None, "max_drawdown_r": None,
            "open_positions": list(state["open"].keys()),
        }

    wins = [t for t in trades if t["r_multiple"] > 0]
    r_values = [t["r_multiple"] * t.get("size_weight", 1.0) for t in trades]

    equity = 0.0
    peak = 0.0
    max_dd = 0.0
    for r in r_values:
        equity += r
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)

    return {
        "n": n,
        "win_rate": round(len(wins) / n, 4),
        "expectancy_r": round(sum(r_values) / n, 4),
        "cumulative_r": round(equity, 4),
        "max_drawdown_r": round(max_dd, 4),
        "open_positions": list(state["open"].keys()),
        "by_setup": {
            s: {
                "n": len([t for t in trades if t["setup"] == s]),
                "win_rate": round(
                    len([t for t in trades if t["setup"] == s and t["r_multiple"] > 0])
                    / max(1, len([t for t in trades if t["setup"] == s])), 4
                ),
            }
            for s in ("A", "B")
            if any(t["setup"] == s for t in trades)
        },
    }


# ============================================================================
# MAIN
# ============================================================================

def run(dry_run: bool = False):
    now = utc_now()
    levels = load_json(LEVELS_PATH)
    if not levels:
        logger.error(f"No se pudo leer {LEVELS_PATH}. ¿Corrió collector.py alguna vez?")
        return

    if levels.get("stale"):
        logger.warning("liq_levels.json está stale (collector sin actualizar). No se opera esta corrida.")
        return

    state = load_state()

    # 1. Gestiona lo abierto primero: hay que saber si algo se cerró antes
    #    de decidir si hay lugar para una posición nueva.
    manage_setup_a(levels, state, now)
    manage_setup_b(levels, state, now)

    # 2. Setup B: nuevas confirmaciones pendientes, resuelve las vencidas
    added_b = register_new_b_candidates(levels, state, now)
    if added_b:
        logger.info(f"Setup B: {added_b} candidato(s) nuevo(s) en ventana de confirmación")
    process_pending_b(levels, state, now)

    # 3. Setup A: evalúa la condición de entrada
    try_open_setup_a(levels, state, now)

    stats = stats_summary(state)
    logger.info(
        f"Stats: {stats['n']} trades cerrados | "
        f"win_rate={stats['win_rate']} | expectancy={stats['expectancy_r']}R | "
        f"abiertas: {stats['open_positions']}"
    )

    # Cuándo fue la última señal, de cualquier setup. Es lo que distingue
    # "el motor está caído" de "no hubo señales": sin esta fecha, las dos
    # situaciones se ven idénticas desde el dashboard.
    #   `state["open"]` es un dict indexado por setup, no una lista: hay que
    #   normalizar antes de recorrer las dos colecciones juntas.
    abiertas = state["open"]
    abiertas = list(abiertas.values()) if isinstance(abiertas, dict) else list(abiertas)

    ultima_senal = None
    for t in list(state["closed_trades"]) + abiertas:
        if not isinstance(t, dict):
            continue
        cuando = t.get("entry_at")
        if cuando and (ultima_senal is None or cuando > ultima_senal):
            ultima_senal = cuando

    output = {
        "timestamp": iso_z(now),
        # Cada setup y cada dirección, evaluados por separado con el marco
        # común (ver evaluar_setups).
        "veredictos": evaluar_setups(state),
        # Las mismas métricas, separadas por configuración del modelo.
        # Mezclar versiones promedia dos modelos distintos y no describe a
        # ninguno: un cambio que mejora puede verse peor durante meses sólo
        # por arrastrar el historial del anterior.
        "por_version": estadisticas_por_version(state),
        "model_version": _version_del_modelo(),
        "stats": stats,
        "open": state["open"],
        "recent_closed": state["closed_trades"][-20:],
        "plan_filter": {
            **(state.get("plan_filter") or {"evaluadas": 0, "descartadas": 0}),
            "activo": PLAN_FILTER_ON,
            "min_rr": PLAN_MIN_RR,
        },
        "heartbeat": {
            "ultimo_ciclo": iso_z(now),
            "ultima_senal": ultima_senal,
            "trades_cerrados": len(state["closed_trades"]),
            "posiciones_abiertas": len(abiertas),
        },
    }

    if not dry_run:
        save_json(STATE_PATH, state)
        save_json(OUTPUT_PATH, output)
    else:
        print(json.dumps(output, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="no guarda estado, sólo muestra qué haría")
    args = ap.parse_args()
    try:
        run(dry_run=args.dry_run)
    except Exception as e:
        logger.exception(f"Error fatal: {e}")
        sys.exit(1)
