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

from . import bybit, contexto, espejo, reglas, sesgo as mod_sesgo, setups, tamano, volatilidad
from .modelo import Signal

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
SALIDA = DATA_DIR / "bot_signals.json"
DECISIONES = DATA_DIR / "bot_decisiones.jsonl"

TESTNET = os.environ.get("BOT_TESTNET", "1") not in ("0", "false", "no")

# Setup B apagado por default. Ver el comentario en `evaluar`.
SETUP_B_ACTIVO = os.environ.get("BOT_SETUP_B", "off").lower() in (
    "1", "on", "true", "yes", "si")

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

    Se arma desde los pools del día por POSICIÓN DE PRECIO: los que quedaron a
    menos de 0,25% del precio actual son los que la vela que acaba de cerrar
    pudo haber barrido. No se usan eventos de liquidación ejecutada en ningún
    momento — ni acá ni en `setups.detectar_b`, que confirma el barrido con la
    mecha y el cierre de la vela de Bybit.

    Eso tiene una consecuencia que conviene tener clara: un símbolo sin
    liquidaciones observadas en el feed (BNB, LTC y AVAX no tienen ninguna,
    porque sólo OKX entrega y ahí casi no se liquidan) es igual de operable
    para el Setup B que BTC. El barrido es un hecho del precio, no del feed.

    DOS FILTROS QUE EL DOCSTRING DEL SETUP PROMETÍA Y NO ESTABAN
    -----------------------------------------------------------
    `detectar_b` dice "un nivel medido x25/x50/x100 del percentil 80+" y hasta
    ahora no se cumplía ninguna de las dos cosas:

      - El apalancamiento no se filtraba. `NIVELES_SETUP_B` existe en
        setups.py pero sólo lo usa `_niveles_vivos`, que es del Setup A. Un
        pool x10 a 0,2% del precio generaba señal de reversión.

      - El percentil era `100 if volumen_btc > 0 else 0`, o sea "tiene algún
        volumen". Eso no es un percentil 80: con pools de volumen muy
        desparejo —y lo son, el mayor de BNB tiene 237 y el menor 42— dejaba
        pasar el más chico del día igual que el más grande.

    Las dos cosas cambian QUÉ señales se toman, así que esto es
    config_version v2.
    """
    precio = niveles.get("precio")
    if not precio:
        return []

    from .setups import NIVELES_SETUP_B, PERCENTIL_MINIMO

    # El percentil se calcula sobre los pools del símbolo que califican por
    # apalancamiento, no sobre todos: mezclar x10 —que son muchos y chicos—
    # bajaría el umbral y volvería a dejar pasar pools menores.
    candidatos = []
    for lado, items in (niveles.get("pools") or {}).items():
        for p in items:
            if p.get("medido") is False:
                continue
            if p.get("nivel") not in NIVELES_SETUP_B:
                continue
            candidatos.append(p)

    if not candidatos:
        return []

    volumenes = sorted(float(p.get("volumen_btc") or 0) for p in candidatos)
    n = len(volumenes)

    def percentil_de(v: float) -> float:
        """Qué percentil ocupa un volumen entre los pools del símbolo."""
        menores = sum(1 for x in volumenes if x < v)
        return 100.0 * menores / n if n else 0.0

    fuera = []
    for p in candidatos:
        d = p.get("distancia_pct", 0)
        # Un nivel a menos de 0,25% ya fue tocado o está por tocarse: es el
        # que puede haberse barrido en la vela que acaba de cerrar.
        if abs(d) > 0.25:
            continue

        vol = float(p.get("volumen_btc") or 0)
        pct = percentil_de(vol)

        fuera.append({
            "precio": p["precio"],
            "lado": p["lado"],
            "nivel": p["nivel"],
            "medido": p.get("medido", True),
            "percentil": round(pct, 1),
            "volumen_btc": vol,
            "pools_del_simbolo": n,
            "umbral_percentil": PERCENTIL_MINIMO,
        })
    return fuera


def _universo() -> List[str]:
    """
    Los símbolos que el bot opera: la whitelist, menos los que calientan.

    Antes salía del índice del mapa, que son 22 símbolos e incluye XPLUSDT,
    HYPEUSDT y ALGOUSDT. El mapa los sigue mostrando —mirar un activo no
    cuesta nada— pero operarlos con el nocional que produce el sizing por
    porcentaje mediría el slippage, no el setup.

    La liquidez NO se chequea acá: se chequea por señal, con el nocional ya
    calculado, en `reglas.aplicar_todas`. Hacerlo en este punto costaría doce
    consultas al libro antes de saber si hay alguna señal que las necesite.
    """
    from . import universo as mod_universo

    candidatos = mod_universo.WHITELIST
    estados = {s: mod_universo.estado_de(s, con_liquidez=False)
               for s in candidatos}

    en_bybit = [s for s in candidatos if bybit.existe(s, TESTNET)]
    no_en_bybit = sorted(set(candidatos) - set(en_bybit))
    if no_en_bybit:
        logger.warning("en la whitelist pero no en Bybit linear: "
                       + ", ".join(no_en_bybit))

    operables = [s for s in en_bybit
                 if estados[s]["estado"] == "operable"]

    calentando = [(s, estados[s].get("motivo")) for s in en_bybit
                  if estados[s]["estado"] == "calentando"]
    for s, motivo in calentando:
        logger.info(f"{s} calentando: {motivo}")

    logger.info(f"universo: {len(operables)} operables de "
                f"{len(candidatos)} en la whitelist "
                f"({len(calentando)} calentando)")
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

    # El B va primero cuando está prendido: una reversión confirmada es mejor
    # señal que una deriva al imán, y si el mismo símbolo da las dos, se
    # prefiere la de mayor R:R.
    #
    # Apagado por default desde el 2026-10-16. El scorecard con modelo nulo lo
    # midió en 72 configuraciones —12 símbolos × 2 modelos de pools × 3
    # percentiles, 28 días— y dio expectativa NEGATIVA en las 72, mediana
    # -0,59R, con el IC 95% enteramente por debajo de cero en todas. El
    # acierto va de 5,4% a 23,2% cuando el equilibrio con R:R 3 está en 25%.
    #
    # No se borra el código: la tesis puede volver con otro objetivo —el
    # problema medido es el T1 a 3R en 24 horas, no el modelo de pools— y
    # borrarlo obligaría a reescribirlo para probar eso.
    if SETUP_B_ACTIVO:
        señales += setups.detectar_b(symbol, niveles, basis,
                                     _barridos_recientes(symbol, niveles),
                                     TESTNET)
    señales += setups.detectar_a(symbol, niveles, basis, TESTNET)

    for s in señales:
        s.model_version = niveles.get("model_version") or _version_modelo()
        s.context.setdefault("regimen_btc", sesgo_btc)
        s.context.setdefault("timeframe_niveles", niveles.get("timeframe_niveles"))

        # El stop se corrige ANTES de evaluar las reglas: un stop que se aleja
        # empeora el R:R, y juzgar la señal con el R:R viejo sería aprobarla
        # por un número que ya no es el suyo.
        s.context["volatilidad"] = volatilidad.ajustar_stop(s)

        # Trazabilidad: todo lo que hace falta para entender la decisión sin
        # tener que reconstruir el estado del mercado de ese momento.
        s.context["regimen_informe"] = contexto.regimen_informe()
        s.context["scorecard_setup"] = _estado_scorecard(s.setup)
        s.context["correlacionado_btc"] = reglas.grupo_de(s.symbol) == "btc"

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


def _estado_scorecard(setup: str) -> Optional[Dict]:
    """
    Qué dice el scorecard de este setup hoy.

    Viaja en cada señal porque es lo que decide si el setup puede pasar a
    LIVE, y porque al revisar una operación meses después hay que poder saber
    con qué evidencia se tomó — no con la de hoy.
    """
    from . import scorecard_fuente
    v, _ = scorecard_fuente.leer(setup, DATA_DIR)
    if not v:
        return None
    return {
        "veredicto": v.get("veredicto"),
        "n": v.get("n"),
        "n_efectivo": v.get("n_efectivo"),
        "acierto": v.get("acierto"),
        "p_valor": v.get("p_valor"),
    }


def _version_modelo() -> Optional[str]:
    try:
        d = json.loads((DATA_DIR / "liq_levels.json").read_text(encoding="utf-8"))
        return d.get("model_version")
    except Exception:  # noqa: BLE001
        return None


def correr(saltear_horario: bool = False,
           symbols: Optional[List[str]] = None,
           posiciones: Optional[List[Dict]] = None) -> Dict:
    """
    Una pasada completa. Devuelve el resumen que se publica.

    `saltear_horario` existe para poder probar el motor fuera de la ventana
    operativa sin desactivar la regla en producción.

    `posiciones` son las abiertas de verdad, que aporta `execution.ciclo`. Sin
    ellas los límites de exposición y correlación sólo ven las señales de esta
    misma corrida, y el bot puede abrir una tercera posición correlacionada
    porque las dos anteriores son de hace una hora. Correr el motor suelto
    (sin execution) deja la lista vacía a propósito: ahí no se ejecuta nada.
    """
    t0 = time.time()
    sesgo = contexto.sesgo_btc_4h()
    permitidas = contexto.direcciones_permitidas(sesgo)

    # Un régimen que no se pudo calcular cierra el bot y avisa. Va acá y no en
    # execution/ porque el motor es el que lo detecta, y el aviso tiene que
    # salir aunque el motor se corra solo (sin el ciclo de ejecución).
    if not permitidas:
        logger.error(f"régimen de BTC {sesgo}: NO se abren operaciones nuevas")
        # Este corte sigue existiendo por encima de las variantes: si no se
        # puede calcular el sesgo de BTC, ninguna variante tiene insumos
        # confiables y no tiene sentido evaluar símbolo por símbolo.
        try:
            from execution import avisos
            avisos.alarma(
                "Régimen de BTC desconocido",
                "No se pudo calcular el sesgo de BTC en 4h, así que el bot "
                "NO va a abrir operaciones nuevas en este ciclo.\n\n"
                "Las posiciones abiertas siguen con su stop y su take "
                "profit.\n\n"
                "Se resuelve solo en cuanto las klines de Binance vuelvan a "
                "responder — no hay que reanudar nada a mano.",
            )
        except Exception as e:  # noqa: BLE001 — el aviso nunca tumba el motor
            logger.warning(f"no se pudo avisar del régimen desconocido: {e}")

    universo = symbols or _universo()
    posiciones = list(posiciones or [])

    validas: List[Dict] = []
    rechazadas: List[Dict] = []
    decisiones: List[Dict] = []

    copiando = espejo.activo()          # instancia REAL: copia las órdenes del demo en vez de recalcular (signals/espejo.py)

    for symbol in universo:
        try:
            origen = (espejo.evaluar(symbol, posiciones) if copiando
                      else evaluar(symbol, sesgo, posiciones, saltear_horario))
            for s in origen:
                if not copiando:
                    # El régimen filtra antes que nada: si la dirección no está
                    # permitida, la señal ni se considera.
                    # El filtro de dirección es la variante activa, que se
                    # evalúa por señal y no una vez por corrida: depende del
                    # sesgo DEL SÍMBOLO, no sólo del de BTC.
                    #
                    # Las cuatro variantes se guardan siempre. Las que no
                    # ejecutan se resuelven igual como trades virtuales, así que
                    # al final hay cuatro estrategias medidas sobre la MISMA
                    # muestra — que es la única forma de compararlas sin que la
                    # diferencia venga de haber visto mercados distintos.
                    ctx_sesgo = mod_sesgo.contexto_de(s.symbol, s.side)
                    s.context["sesgo"] = ctx_sesgo
                    s.context["variantes"] = {
                        v: d["pasa"] for v, d in ctx_sesgo["variantes"].items()
                    }

                    if not ctx_sesgo["pasa_activa"]:
                        activa = ctx_sesgo["activa"]
                        motivo = ctx_sesgo["variantes"][activa]["motivo"]
                        s.rechazar(f"{activa}: {motivo}")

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
