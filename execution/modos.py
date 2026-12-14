"""
Modos de operación por setup, y el portón que separa demo de plata real.

    OFF    el setup no opera. Las señales se registran igual.
    PAPER  se simula la ejecución y se mide. No toca el exchange.
    LIVE   se mandan órdenes de verdad.

EL PORTÓN
---------
Un setup sólo puede estar en LIVE si su scorecard dice EDGE PROBABLE. No es
una recomendación del código: es una condición que se verifica antes de cada
orden, y si el veredicto baja, el setup **vuelve solo a PAPER** y avisa.

El motivo es el que atraviesa todo este proyecto: hoy ninguna señal tiene
evidencia de superar al azar. Setup A da 33,3% de acierto con expectativa
+0,026R e IC [-0,48, +0,54]; el scorecard de barridos, p = 0,267 con n
efectivo 13. Dejar que algo así pase a LIVE porque "se ve bien esta semana"
es exactamente el error que el resto del sistema está construido para evitar.

EN DEMO EL PORTÓN NO APLICA
---------------------------
Con `BYBIT_ENV=demo` todos los setups pueden ejecutar: el objetivo ahí es
juntar muestra con ejecución real (slippage, rechazos, fills parciales), que
es justo lo que el paper no puede medir. El gating queda implementado y
testeado para mainnet, que es donde importa.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
ESTADO_PATH = DATA_DIR / "bot_modos.json"

OFF, PAPER, LIVE = "OFF", "PAPER", "LIVE"
MODOS = (OFF, PAPER, LIVE)

# VIRTUAL no es un modo de operación: es el modo con el que se GUARDA una
# señal que el bot decidió NO tomar, para poder medir qué habría hecho otra
# variante sobre la misma muestra. No se puede pasar un setup a VIRTUAL y por
# eso no está en MODOS.
VIRTUAL = "VIRTUAL"


# La zona en la que empieza y termina el "día" operativo. La misma que usa
# `reglas.regla_horario` para la veda horaria.
TZ_OPERATIVA = os.environ.get("LIQ_TZ", "America/Argentina/Buenos_Aires")


def inicio_del_dia(ahora):
    """
    La medianoche del día operativo en curso, en UTC.

    ESTABA EN MEDIANOCHE UTC, EN TRES LUGARES, Y ES UN DÍA DISTINTO DEL QUE
    USA EL RESTO DEL BOT. La veda horaria corre sobre hora de Argentina, así
    que el bot ya tenía una noción de día — y el tope diario de pérdida, la
    pausa del 2% y el resumen usaban otra.

    No es cosmético. El 23/10 tres operaciones cerraron entre las 01:26 y
    las 01:45 UTC, que son las 22:26 y 22:45 del 22/10 en Argentina: la
    noche anterior. Con el corte en UTC esas pérdidas se cobraron contra el
    presupuesto del 23 y dejaron el bot frenado durante casi toda la jornada
    argentina siguiente, por algo que había pasado el día anterior. Un tope
    "diario" que congela dos jornadas no es un tope diario.

    Si la zona no se puede resolver se cae a UTC, que es el comportamiento
    viejo: preferible un día corrido a reventar el chequeo que frena al bot.
    """
    from datetime import timezone
    try:
        from zoneinfo import ZoneInfo
        local = ahora.astimezone(ZoneInfo(TZ_OPERATIVA))
        return local.replace(hour=0, minute=0, second=0,
                             microsecond=0).astimezone(timezone.utc)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo resolver {TZ_OPERATIVA}, el día va en UTC: {e}")
        return ahora.replace(hour=0, minute=0, second=0, microsecond=0)


def inicio_de_semana(ahora):
    """
    El lunes 00:00 de la semana operativa en curso, en UTC (la misma zona que `inicio_del_dia`).

    La semana del tope de pérdida es de calendario y no "los últimos 7 días": así el tope se rearma de
    golpe el lunes, y no se va soltando de a poco a medida que cada pérdida cumple siete días.
    """
    from datetime import timedelta
    dia = inicio_del_dia(ahora)
    try:
        from zoneinfo import ZoneInfo
        wd = dia.astimezone(ZoneInfo(TZ_OPERATIVA)).weekday()
    except Exception:  # noqa: BLE001
        wd = dia.weekday()
    return dia - timedelta(days=wd)


def es_resultado_del_bot(trade: Dict) -> bool:
    """
    ¿Este trade cerrado es plata que el bot ganó o perdió?

    Está acá, en una sola función, porque la respuesta la necesitan dos
    lugares que deciden si el bot sigue operando —el kill switch (suma de R)
    y las pausas (PnL en USD)— y dos que sólo miden. Si cada uno la contesta
    por su cuenta, alcanza que uno se olvide para que el bot se frene por
    operaciones que nunca tomó.

    Pasó: los dos VIRTUAL trabados del 16/10 cerraron en -1R cada uno y
    aparecieron como -96,25 USD de pérdida semanal real. Con el tope diario
    en 2% del capital y el kill switch en R, cuatro virtuales perdedores
    alcanzan para frenar el bot de verdad —y el kill switch no se levanta
    solo.

    Las de PAPER sí cuentan. Son la estrategia que se está operando: su
    resultado es el que tiene que frenar el bot cuando va mal, que es todo el
    sentido de correr paper antes de poner plata.
    """
    return not (trade.get("modo") == VIRTUAL or trade.get("virtual"))

BYBIT_ENV = os.environ.get("BYBIT_ENV", "demo").lower()

# ANULACIÓN EXPLÍCITA DEL PORTÓN (sólo para la instancia paralela del bot real).
# Con BOT_GATING_OVERRIDE=1 el modo LIVE en mainnet NO exige EDGE PROBABLE y no se degrada a PAPER:
# esa instancia opera igual y los resultados se miran a mano. Es una decisión del dueño del bot,
# no un default: sin la variable todo sigue como antes. Queda a la vista en `resumen()`.
GATING_ANULADO = os.environ.get("BOT_GATING_OVERRIDE", "").strip().lower() in ("1", "true", "yes", "si")
if GATING_ANULADO:
    logger.warning("BOT_GATING_OVERRIDE activo: el portón del scorecard está ANULADO en esta instancia")


def gating_aplica() -> bool:
    """El portón del scorecard sólo se aplica en mainnet y mientras nadie lo haya anulado a propósito."""
    return BYBIT_ENV == "mainnet" and not GATING_ANULADO

def _modo_o_off(valor, donde: str) -> str:
    """
    Un modo que no sea exactamente OFF, PAPER o LIVE (un error de tipeo, 'PAPPER', una edición a mano de
    bot_modos.json) NO se interpreta: se trata como OFF, que no opera, y se deja un error en el log. Antes
    cualquier valor desconocido caía en la rama de LIVE de `puede_ejecutar` y mandaba órdenes reales.
    Mayúsculas/minúsculas y espacios sí se toleran: 'paper' es PAPER.
    """
    v = str(valor).strip().upper()
    if v in MODOS:
        return v
    logger.error(f"modo inválido {valor!r} en {donde}: se trata como OFF (el setup no opera)")
    return OFF


def _modo_defecto_desde_entorno() -> str:
    """
    El modo por defecto sólo puede ser OFF o PAPER. 'LIVE' como valor por defecto contradice la regla de abajo
    (se arranca en PAPER y se sube a LIVE con un comando explícito, nunca por defecto) y haría operar con plata
    real a todo setup que no tenga modo guardado: se rechaza y queda en OFF.
    """
    v = _modo_o_off(os.environ.get("BOT_MODO_DEFECTO", PAPER), "BOT_MODO_DEFECTO")
    if v == LIVE:
        logger.error("BOT_MODO_DEFECTO=LIVE no se admite (LIVE se fija siempre con `modo <setup> LIVE`): se trata como OFF")
        return OFF
    return v


# Modo por defecto de cada setup. En demo se arranca en PAPER y se sube a
# LIVE explícitamente; nunca al revés.
MODO_DEFECTO = _modo_defecto_desde_entorno()

# TODOS los setups que existen, en un solo lugar.
#
# Estaba escrito como ("A", "B") en cuatro archivos distintos. Agregar un
# setup requería acordarse de los cuatro, y olvidarse de uno no rompe nada
# visible: el setup simplemente no aparece en esa tabla. Es la forma de
# falla que este proyecto ya conoce —algo que no se ve en vez de algo que
# falla— así que ahora la lista vive acá y los demás la importan.
SETUPS = ("A", "B", "C", "S")

# Los setups NUEVOS arrancan apagados, no en el default.
#
# `MODO_DEFECTO` es PAPER, que registra Y simula resultados. Para un setup
# recién escrito eso ya es demasiado: todavía no se sabe si dispara cuando
# tiene que disparar. Arrancan en OFF y pasan a PAPER a mano cuando alguien
# miró que las señales que produce tengan sentido; recién después, y con el
# scorecard a favor, a LIVE.
MODO_INICIAL_SETUPS_NUEVOS = {"C": OFF, "S": OFF}

# Operaciones cerradas mínimas antes de habilitar LIVE, sobre el n EFECTIVO
# (el que descuenta las señales que se pisan entre sí y no aportan muestra
# independiente). Ver `puede_ir_live`.
MIN_SENALES_RESUELTAS = int(os.environ.get("BOT_MIN_SENALES_LIVE", "50"))


def _leer_estado() -> Dict:
    try:
        if ESTADO_PATH.exists():
            return json.loads(ESTADO_PATH.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"estado de modos ilegible: {e}")
    return {}


def _guardar_estado(estado: Dict) -> None:
    try:
        tmp = ESTADO_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(estado, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, ESTADO_PATH)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo guardar el estado de modos: {e}")


def modo_de(setup: str) -> str:
    por_defecto = MODO_INICIAL_SETUPS_NUEVOS.get(setup, MODO_DEFECTO)
    guardado = (_leer_estado().get("setups") or {}).get(setup)
    if guardado is None:
        return por_defecto
    return _modo_o_off(guardado, f"bot_modos.json[{setup}]")


def fijar_modo(setup: str, modo: str, motivo: str = "manual") -> Dict:
    """
    Cambia el modo de un setup.

    Subir a LIVE en mainnet exige EDGE PROBABLE; el cambio se rechaza si no
    lo tiene. Bajar nunca se rechaza: siempre se puede frenar.
    """
    modo = str(modo).strip().upper()
    if modo not in MODOS:
        return {"ok": False, "motivo": f"modo '{modo}' no existe"}
    # Sólo se exige que el setup exista para SUBIR a LIVE: bajar (a OFF o PAPER) no se rechaza nunca, ni siquiera para un
    # nombre raro que haya quedado guardado (siempre se tiene que poder frenar).
    if modo == LIVE and setup not in SETUPS:
        return {"ok": False, "motivo": f"setup '{setup}' no existe (hay {', '.join(SETUPS)})"}

    if modo == LIVE and gating_aplica():
        permiso = puede_ir_live(setup)
        if not permiso["ok"]:
            return {"ok": False, "motivo": permiso["motivo"]}

    estado = _leer_estado()
    setups = estado.setdefault("setups", {})
    anterior = modo_de(setup)
    setups[setup] = modo

    estado.setdefault("historial", []).append({
        "setup": setup, "de": anterior, "a": modo, "motivo": motivo,
        "cuando": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    })
    estado["historial"] = estado["historial"][-50:]
    _guardar_estado(estado)

    logger.info(f"modo de {setup}: {anterior} -> {modo} ({motivo})")
    return {"ok": True, "setup": setup, "de": anterior, "a": modo}


def puede_ir_live(setup: str) -> Dict:
    """
    ¿El scorecard habilita este setup para plata real?

    Tres condiciones, las tres del marco común:

      1. Muestra suficiente: al menos MIN_SENALES_RESUELTAS operaciones
         cerradas (n efectivo, que descuenta las que se pisan entre sí).
      2. Veredicto EDGE PROBABLE.
      3. Límite inferior del intervalo de confianza por encima de cero.

    La 3 no es redundante con la 2: un p-valor bajo con expectativa que
    cruza el cero significa que el acierto es distinto del azar pero el
    resultado en R todavía no.

    La 1 tampoco, y es la que faltaba. El veredicto ya exige significancia,
    pero con muestra chica un p-valor bajo es fácil de conseguir por suerte
    y difícil de interpretar. Es la diferencia entre "no puedo demostrar que
    funciona" y "demostré que funciona": con n chico las dos se ven igual
    desde el veredicto.
    """
    # A y B se miden con el scorecard v3 (simulador del bot LIVE, eventos, sólo desde el preregistro); C y S, con su paper. Ver signals/scorecard_fuente.py.
    from signals import scorecard_fuente
    v, fuente = scorecard_fuente.leer(setup, DATA_DIR)
    if v is None and not (DATA_DIR / fuente).exists():
        return {"ok": False, "motivo": "no se pudo leer el scorecard"}
    if not v:
        return {"ok": False, "motivo": f"el setup {setup} no tiene scorecard todavía"}

    efectivo = v.get("n_efectivo") or 0
    if efectivo < MIN_SENALES_RESUELTAS:
        return {
            "ok": False,
            "motivo": (f"{setup} tiene {efectivo} operaciones resueltas y hacen "
                       f"falta {MIN_SENALES_RESUELTAS} para decidir"),
            "n_efectivo": efectivo,
        }

    if v.get("veredicto") != "edge_probable":
        return {
            "ok": False,
            "motivo": (f"scorecard de {setup}: {v.get('veredicto')} "
                       f"(n efectivo {v.get('n_efectivo')}, p={v.get('p_valor')})"),
            "veredicto": v.get("veredicto"),
        }

    exp = v.get("expectativa_r") or {}
    ic = exp.get("ic95")
    if ic and ic[0] <= 0:
        return {
            "ok": False,
            "motivo": (f"la expectativa de {setup} es {exp.get('media')}R pero su "
                       f"IC 95% {ic} cruza el cero"),
        }

    return {"ok": True, "veredicto": "edge_probable",
            "expectativa_r": exp.get("media"), "ic95": ic}


def revisar_degradacion() -> list:
    """
    Baja a PAPER los setups en LIVE que perdieron el edge.

    Se corre en cada ciclo. Un setup que empeora no se queda operando hasta
    que alguien lo note: vuelve solo y avisa. En demo no hace nada, porque
    ahí el portón no aplica.
    """
    if not gating_aplica():
        return []

    cambios = []
    for setup in list((_leer_estado().get("setups") or {}).keys()):
        if modo_de(setup) != LIVE:           # con el modo normalizado: un 'live' escrito a mano también pasa por el portón
            continue
        permiso = puede_ir_live(setup)
        if not permiso["ok"]:
            r = fijar_modo(setup, PAPER, f"degradación automática: {permiso['motivo']}")
            if not r.get("ok"):
                # No debería pasar (bajar no se rechaza), pero si pasa el setup SIGUE en LIVE: que no quede dicho "bajó a PAPER".
                logger.error(f"{setup}: la degradación a PAPER NO se aplicó ({r.get('motivo')}); sigue en LIVE")
                continue
            cambios.append({"setup": setup, "motivo": permiso["motivo"]})
            logger.warning(f"{setup} bajó a PAPER: {permiso['motivo']}")
    return cambios


def puede_ejecutar(setup: str) -> Dict:
    """
    ¿Esta señal se ejecuta, y cómo?

    Es la única función que el resto del bot necesita llamar antes de operar.
    """
    modo = modo_de(setup)

    if modo == OFF:
        return {"ejecutar": False, "modo": OFF, "motivo": f"{setup} está en OFF"}

    if modo == PAPER:
        return {"ejecutar": True, "modo": PAPER, "real": False}

    # Sólo se llega acá con LIVE (modo_de ya devuelve únicamente OFF, PAPER o LIVE). Defensa en profundidad: lo que no sea
    # LIVE exacto no ejecuta, aunque alguien cambie modo_de.
    if modo != LIVE:
        return {"ejecutar": False, "modo": OFF, "motivo": f"{setup}: modo '{modo}' no reconocido"}

    # LIVE: en demo pasa siempre; en mainnet exige el portón.
    if not gating_aplica():
        return {"ejecutar": True, "modo": LIVE, "real": True, "entorno": BYBIT_ENV}

    permiso = puede_ir_live(setup)
    if not permiso["ok"]:
        return {"ejecutar": True, "modo": PAPER, "real": False,
                "degradado": True, "motivo": permiso["motivo"]}

    return {"ejecutar": True, "modo": LIVE, "real": True, "entorno": "mainnet"}


def resumen() -> Dict:
    estado = _leer_estado()
    setups = estado.get("setups") or {}
    return {
        "entorno": BYBIT_ENV,
        "modos": {s: modo_de(s) for s in SETUPS},
        "gating_activo": gating_aplica(),
        "gating_anulado": GATING_ANULADO,
        "ultimos_cambios": (estado.get("historial") or [])[-5:],
    }
