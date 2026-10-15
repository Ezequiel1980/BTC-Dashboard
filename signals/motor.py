"""
El motor: de los niveles del día a señales listas para ejecutar.

Corre al cierre de cada vela de 15m y, para cada símbolo del universo:

    1. Carga los niveles medidos del día.
    2. Calcula el basis Binance-Bybit y lo deja en la señal.
    3. Busca gatillos (Setup B primero, A después).
    4. Aplica las reglas duras.
    5. Anota confluencias en las que pasaron.
    6. Guarda TODO — válidas y rechazadas, con el motivo.

Lo último es lo que convierte esto en algo auditable. Una señal rechazada con
su motivo contesta la pregunta de las ocho de la mañana: "¿por qué no entró
acá?". Sin ese registro, la única respuesta posible es "no sé".
"""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from . import bybit, contexto, reglas, setups, tamano
from .modelo import Signal

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
SALIDA = DATA_DIR / "bot_signals.json"
DECISIONES = DATA_DIR / "bot_decisiones.jsonl"

TESTNET = os.environ.get("BOT_TESTNET", "1") not in ("0", "false", "no")

# Cuántas decisiones se conservan en el archivo de log. A 4 corridas por hora
# y ~20 símbolos, 5.000 líneas son algo más de dos días: suficiente para
# revisar qué pasó sin que el archivo crezca sin control.
MAX_DECISIONES = 5000


def _cargar_niveles(symbol: str) -> Optional[Dict]:
    ruta = DATA_DIR / f"niveles_del_dia_{symbol}.json"
    try:
        if ruta.exists():
            return json.loads(ruta.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.debug(f"{ruta.name}: {e}")
    return None


def _barridos_recientes(symbol: str, niveles: Dict) -> List[Dict]:
    """
    Niveles que el precio cruzó hace poco y son candidatos a reversión.

    Se arma desde los pools del día: los que quedaron del lado por el que el
    precio ya pasó. No se usan los `new_major_sweeps` del collector porque
    esos son sólo de BTCUSDT y el motor trabaja sobre todo el universo.
    """
    precio = niveles.get("precio")
    if not precio:
        return []

    fuera = []
    for lado, items in (niveles.get("pools") or {}).items():
        for p in items:
            d = p.get("distancia_pct", 0)
            # Un nivel a menos de 0,25% ya fue tocado o está por tocarse: es
            # el que puede haberse barrido en la vela que acaba de cerrar.
            if abs(d) <= 0.25:
                fuera.append({
                    "precio": p["precio"],
                    "lado": p["lado"],
                    "nivel": p["nivel"],
                    "medido": p.get("medido", True),
                    "percentil": 100 if p.get("volumen_btc", 0) > 0 else 0,
                    "volumen_btc": p.get("volumen_btc"),
                })
    return fuera


def _universo() -> List[str]:
    """Los símbolos del mapa que además se pueden operar en Bybit."""
    indice = DATA_DIR / "liq_heatmap_index.json"
    try:
        if indice.exists():
            datos = json.loads(indice.read_text(encoding="utf-8"))
            candidatos = [s["symbol"] for s in datos.get("symbols", [])]
        else:
            candidatos = ["BTCUSDT"]
    except Exception:  # noqa: BLE001
        candidatos = ["BTCUSDT"]

    operables = [s for s in candidatos if bybit.existe(s, TESTNET)]
    descartados = set(candidatos) - set(operables)
    if descartados:
        logger.info(f"fuera del universo (no están en Bybit): {', '.join(sorted(descartados))}")
    return operables


def _registrar(decisiones: List[Dict]) -> None:
    """Agrega las decisiones al log, podando lo viejo."""
    try:
        previas = []
        if DECISIONES.exists():
            previas = DECISIONES.read_text(encoding="utf-8").splitlines()
        nuevas = [json.dumps(d, ensure_ascii=False) for d in decisiones]
        todas = (previas + nuevas)[-MAX_DECISIONES:]
        tmp = DECISIONES.with_suffix(".tmp")
        tmp.write_text("\n".join(todas) + "\n", encoding="utf-8")
        os.replace(tmp, DECISIONES)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo escribir el log de decisiones: {e}")


def evaluar(symbol: str, sesgo_btc: Optional[str],
            posiciones_abiertas: List[Dict],
            saltear_horario: bool = False) -> List[Signal]:
    """Todas las señales de un símbolo, válidas y rechazadas."""
    niveles = _cargar_niveles(symbol)
    if not niveles:
        return []

    basis = bybit.calcular_basis(symbol, TESTNET)
    if not basis:
        logger.info(f"{symbol}: sin basis (¿está en Bybit?), se saltea")
        return []

    señales: List[Signal] = []

    # El B va primero: una reversión confirmada es mejor señal que una deriva
    # al imán, y si el mismo símbolo da las dos, se prefiere la de mayor R:R.
    señales += setups.detectar_b(symbol, niveles, basis,
                                 _barridos_recientes(symbol, niveles), TESTNET)
    señales += setups.detectar_a(symbol, niveles, basis, TESTNET)

    for s in señales:
        s.model_version = niveles.get("model_version") or _version_modelo()
        s.context.setdefault("regimen_btc", sesgo_btc)
        s.context.setdefault("timeframe_niveles", niveles.get("timeframe_niveles"))

        reglas.aplicar_todas(
            s, sesgo_btc=sesgo_btc,
            posiciones_abiertas=posiciones_abiertas,
            saltear_horario=saltear_horario,
        )

        # El tamaño y la distancia a liquidación se calculan DESPUÉS de las
        # reglas pero sobre todas las señales, incluidas las ya rechazadas:
        # saber que además el mínimo del exchange no entraba es información
        # útil para el log, no ruido.
        tamano.dimensionar(s)

        # Las confluencias se buscan sólo en las que pasaron: consultarlas
        # para una señal ya rechazada gasta tres requests por nada.
        if s.valida:
            s.confluences = contexto.confluencias_de(s)

    return señales


def _version_modelo() -> Optional[str]:
    try:
        d = json.loads((DATA_DIR / "liq_levels.json").read_text(encoding="utf-8"))
        return d.get("model_version")
    except Exception:  # noqa: BLE001
        return None


def correr(saltear_horario: bool = False,
           symbols: Optional[List[str]] = None) -> Dict:
    """
    Una pasada completa. Devuelve el resumen que se publica.

    `saltear_horario` existe para poder probar el motor fuera de la ventana
    operativa sin desactivar la regla en producción.
    """
    t0 = time.time()
    sesgo = contexto.sesgo_btc_4h()
    permitidas = contexto.direcciones_permitidas(sesgo)

    universo = symbols or _universo()
    posiciones: List[Dict] = []   # las abiertas las aporta execution/ en Fase 4

    validas: List[Dict] = []
    rechazadas: List[Dict] = []
    decisiones: List[Dict] = []

    for symbol in universo:
        try:
            for s in evaluar(symbol, sesgo, posiciones, saltear_horario):
                # El régimen filtra antes que nada: si la dirección no está
                # permitida, la señal ni se considera.
                if s.side not in permitidas:
                    s.rechazar(f"régimen: con BTC {sesgo} sólo se opera {', '.join(permitidas)}")

                d = s.to_dict()
                decisiones.append(d)
                (validas if s.valida else rechazadas).append(d)

                if s.valida:
                    logger.info(f"SEÑAL · {s.resumen()}")
                    # Una válida ocupa un lugar: la siguiente del mismo grupo
                    # ya compite contra ella por el límite de correlación.
                    posiciones.append({"symbol": s.symbol, "side": s.side})
                else:
                    logger.info(f"descartada · {s.resumen()}")
        except Exception as e:  # noqa: BLE001 — un símbolo no tumba la corrida
            logger.error(f"{symbol}: {e!r}")

    salida = {
        "generado_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "testnet": TESTNET,
        "model_version": _version_modelo(),
        "regimen_btc": sesgo,
        "direcciones_permitidas": permitidas,
        "universo": len(universo),
        "señales": validas,
        "rechazadas": rechazadas,
        "resumen": {
            "evaluadas": len(validas) + len(rechazadas),
            "validas": len(validas),
            "rechazadas": len(rechazadas),
            "segundos": round(time.time() - t0, 1),
        },
    }

    tmp = SALIDA.with_suffix(".tmp")
    tmp.write_text(json.dumps(salida, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, SALIDA)
    _registrar(decisiones)

    logger.info(
        f"motor: {len(universo)} símbolos, {len(validas)} señales válidas, "
        f"{len(rechazadas)} descartadas en {salida['resumen']['segundos']}s"
    )
    return salida
