"""
La versión de la configuración: un hash de todo lo que cambia los resultados.

PARA QUÉ SIRVE
--------------
Dentro de tres semanas va a haber ~80 operaciones cerradas y la pregunta va a
ser "¿esto funciona?". Esa pregunta sólo tiene respuesta si las 80 salieron
de la misma configuración. Si en el medio se tocó el umbral del sesgo, o el
margen por trade, o el mínimo de liquidez, entonces no hay 80 operaciones de
una estrategia: hay 30 de una y 50 de otra, y promediarlas no mide ninguna
de las dos.

El hash hace eso detectable sin confiar en la memoria de nadie. Cada trade
guarda la versión con la que se tomó, y el scorecard puede separar por
versión en vez de mezclar.

QUÉ ENTRA EN EL HASH
--------------------
Todo parámetro que puede cambiar qué operaciones se toman o de qué tamaño.
NO entran las credenciales, ni las rutas, ni el chat de Telegram: cambiar el
chat no cambia ninguna decisión, y meterlo haría que la versión salte por
motivos que no afectan a los resultados.

Tampoco entra `BOT_VARIANTE_ACTIVA`. Es deliberado: las cuatro variantes se
miden siempre sobre la misma muestra, así que cambiar cuál ejecuta no cambia
qué señales se registran ni cómo se resuelven. Lo que cambiaría los
resultados es tocar los umbrales del sesgo, y esos sí están.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
HISTORIAL_PATH = DATA_DIR / "bot_config_versions.json"

# Los parámetros que definen la estrategia, con su default. El default está
# acá y no sólo en cada módulo a propósito: si el hash leyera el valor
# efectivo de cada módulo, un cambio de default pasaría desapercibido.
# La versión de la LÓGICA, que se sube a mano cuando cambia el código de
# decisión sin que cambie ningún parámetro.
#
# Sin esto el hash no detectaba este tipo de cambio, y es el más peligroso de
# los dos: un parámetro distinto se ve en el .env, pero una regla reescrita no
# se ve en ninguna parte. El 2026-10-16 se arreglaron dos filtros del Setup B
# que el docstring prometía y el código no aplicaba —apalancamiento x25+ y
# percentil 80 real— y el hash de parámetros habría seguido diciendo v1
# mientras el bot tomaba otras operaciones.
#
# Historial:
#   1  Fase 4 inicial
#   2  Setup B: filtro de apalancamiento x25/x50/x100 y percentil 80 real
#      (antes no filtraba por apalancamiento y el percentil era
#      "tiene volumen > 0"), más liq_confirmada como confluencia
#   3  Setup B APAGADO. El scorecard con modelo nulo lo midió en 72
#      configuraciones y dio expectativa negativa en las 72, con IC 95% < 0
#      en todas. El código queda; sólo deja de generar señales.
#   4  Tres cambios que NO bumpearon la versión cuando se hicieron y se
#      agrupan acá, con sus fechas. Es el caso que este mecanismo existe para
#      evitar, y falló:
#        2026-10-29  Setup A apunta al pool MÁS GRANDE de la banda, no al más
#                    cercano, y los pools se miden contra el precio en vivo
#                    (descartando los que el precio ya cruzó)
#        2026-10-31  tope de riesgo de 55 USD por trade (BOT_RIESGO_MAX_USD):
#                    un stop ancho achica la posición
#        2026-11-01  piso del stop en porcentaje (BOT_MIN_STOP_PCT = 0,375%)
#      Los trades anteriores al 2026-10-29 son de la v3; los tomados entre esa
#      fecha y hoy son de la lógica nueva aunque el hash diga lo contrario.
#   5  DEFINICIÓN ÚNICA DE R (2026-11-12, signals/costos_r.py). No cambia qué
#      se opera: cambia cómo se MIDE. Los trades virtuales y paper pasan a R
#      neto (comisiones y deslizamiento), igual que los reales. Antes los
#      simulados medían sólo precios (un stop = -1,000R) y los reales R neto
#      (un stop = -1,2R): el scorecard que decide si un setup pasa a LIVE
#      mezclaba las dos y sobreestimaba ~0,18R por operación. El R de precios
#      queda en `r_bruto`. Los trades simulados cerrados antes de hoy se
#      convirtieron con recalcular_r.py (backup al lado).
#   6  EL CAPITAL SE CALCULA SOBRE EL SALDO EN USDT (2026-11-12). La cuenta demo tiene 1 BTC y 1 ETH:
#      con el 50% del equity total el tamaño de las posiciones subía y bajaba con el precio del BTC.
#      Ahora capital = saldo en USDT (BOT_BASE_CAPITAL=usdt, 100%) y margen por trade = 10% de ese
#      capital (antes 5% del 50% del equity: ~4.360 USD de margen; ahora ~4.960). El tope de riesgo
#      de 55 USD por trade (BOT_RIESGO_MAX_USD) no cambia.
#   7  LAS PÉRDIDAS EN R SON PAUSAS (2026-11-15, config v8 del historial). La pérdida diaria (3R) y la
#      semanal (8R) dejan de disparar el kill switch y pasan a pausar las entradas; se rearman solas al
#      cambiar el día operativo y el lunes (semana de calendario, no 7 días móviles). El kill switch queda
#      para: posición desconocida, posición sin stop, reconciliación, feed caído y 3 errores seguidos
#      (más el piso de la etapa micro). Los mismos topes, otro mecanismo: cambia cuánto tiempo opera el bot.
#      Mismo bump: una tarea independiente del ciclo (`cli vencidas`, cada 5 min) cancela las entradas límite
#      de más de 4 h. No cambia qué se opera (el ciclo ya las vencía), sólo que no depende de que el ciclo corra.
LOGICA_VERSION = "7"

PARAMETROS = {
    # La versión de la lógica entra al hash como un parámetro más.
    "__logica__": LOGICA_VERSION,

    # Sizing
    "BOT_BASE_CAPITAL": "usdt",
    "BOT_CAPITAL_PCT": "1.00",
    "BOT_MARGEN_POR_TRADE_PCT": "0.10",
    "BOT_APALANCAMIENTO": "3",
    "BOT_MULTIPLO_LIQUIDACION": "3",
    "BOT_RIESGO_MAX_USD": "55",
    # Opcionales: sólo entran al hash si están definidos (el bot demo no los define y su hash no cambia).
    "BOT_RIESGO_PCT_CAPITAL": None,
    "BOT_GATING_OVERRIDE": None,
    # Qué setups operan
    "BOT_SETUP_B": "off",
    # Reglas duras
    "BOT_MIN_RR": "3.0",
    "BOT_VETO_DESDE": "17",
    "BOT_VETO_HASTA": "21",
    "BOT_MAX_CORRELACIONADAS": "2",
    "BOT_MAX_POSICIONES": "2",
    "BOT_CORRELACION_UMBRAL": "0.5",
    # Volatilidad y stop
    "BOT_MIN_ATR_STOP": "1.0",
    "BOT_MIN_STOP_PCT": "0.375",
    "BOT_BUFFER_ATR": "0.25",
    # Sesgo
    "BOT_SESGO_ENTRADA_ATR": "1.0",
    "BOT_SESGO_SALIDA_ATR": "0.7",
    "BOT_FUERTE_ENTRADA": "1.0",
    "BOT_FUERTE_SALIDA": "0.8",
    "BOT_PERIODOS_MEDIA": "50",
    "BOT_BARRAS_PENDIENTE": "10",
    # Universo y liquidez
    "BOT_SYMBOLS": None,          # se resuelve de universo.WHITELIST
    "BOT_DIAS_OI_MINIMOS": "7",
    "BOT_VOLUMEN_24H_MIN_USD": "20000000",
    "BOT_SPREAD_MAX": "0.0005",
    "BOT_BANDA_PROFUNDIDAD": "0.005",
    "BOT_MULTIPLO_PROFUNDIDAD": "5",
    "BOT_VENTANA_LIQUIDEZ_MIN": "15",
    "BOT_MUESTRAS_MINIMAS": "5",
    # Salidas
    "BOT_HORAS_VALIDEZ_ENTRADA": "4",
    "BOT_HORAS_MAX_POSICION": "24",
    # Frenos
    "BOT_MAX_PERDIDA_DIARIA_R": "3.0",
    "BOT_MAX_PERDIDA_SEMANAL_R": "8.0",
    "BOT_MAX_PERDIDA_DIARIA_PCT": "2.0",
    "BOT_MAX_PERDIDA_SEMANAL_PCT": "5.0",
    "BOT_MAX_DRAWDOWN_PCT": "10.0",
    "BOT_ETAPA_MICRO_PISO_USD": "30",
    "BOT_MAX_FEED_SEGUNDOS": "300",
    "BOT_MAX_ERRORES_SEGUIDOS": "3",
    # Sólo el bot real lo define: sin esa variable no entra en la huella y el demo no cambia de versión.
    "BOT_ENFRIAMIENTO_TRAS_STOP_H": None,
}


OPCIONALES = ("BOT_RIESGO_PCT_CAPITAL", "BOT_GATING_OVERRIDE", "BOT_ENFRIAMIENTO_TRAS_STOP_H")


def valores() -> Dict[str, str]:
    """Los valores efectivos de cada parámetro, ordenados."""
    out = {}
    for clave, defecto in sorted(PARAMETROS.items()):
        if clave == "__logica__":
            # No sale del entorno: es una constante del código.
            out[clave] = LOGICA_VERSION
            continue
        if clave == "BOT_SYMBOLS":
            try:
                from signals.universo import WHITELIST
                out[clave] = ",".join(sorted(WHITELIST))
            except Exception:  # noqa: BLE001
                out[clave] = os.environ.get(clave, "") or ""
            continue
        if defecto is None and clave in OPCIONALES and not os.environ.get(clave):
            continue
        out[clave] = os.environ.get(clave, defecto if defecto is not None else "")
    return out


def hash_actual() -> str:
    """
    Los primeros 10 caracteres del SHA-256 de los parámetros.

    Diez caracteres son 40 bits: suficiente para que dos configuraciones
    distintas no choquen en la vida de este proyecto, y corto para leerlo en
    una pantalla.
    """
    crudo = json.dumps(valores(), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(crudo.encode()).hexdigest()[:10]


def _leer_historial() -> Dict:
    try:
        if HISTORIAL_PATH.exists():
            return json.loads(HISTORIAL_PATH.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"historial de versiones ilegible: {e}")
    return {"versiones": []}


def _guardar(d: Dict) -> None:
    try:
        tmp = HISTORIAL_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        os.replace(tmp, HISTORIAL_PATH)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo guardar el historial de versiones: {e}")


def congelar(nota: str = "") -> Dict:
    """
    Registra la configuración actual como una versión, si cambió.

    Idempotente: llamarla con la misma configuración no crea una versión
    nueva. Eso permite ponerla en cada ciclo sin que el historial crezca, y
    convierte al historial en exactamente la lista de cambios reales.
    """
    h = hash_actual()
    d = _leer_historial()
    versiones = d.setdefault("versiones", [])

    if versiones and versiones[-1].get("hash") == h:
        return {"nueva": False, "hash": h,
                "desde": versiones[-1].get("congelada_at"),
                "n_version": len(versiones)}

    vals = valores()
    diff = {}
    if versiones:
        antes = versiones[-1].get("valores") or {}
        for k, v in vals.items():
            if antes.get(k) != v:
                diff[k] = {"antes": antes.get(k), "ahora": v}

    entrada = {
        "hash": h,
        "n_version": len(versiones) + 1,
        "congelada_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "nota": nota,
        "valores": vals,
        "cambios_vs_anterior": diff or None,
    }
    versiones.append(entrada)
    d["versiones"] = versiones[-30:]
    d["actual"] = h
    _guardar(d)

    logger.warning(f"config_version {h} (v{entrada['n_version']})"
                   + (f" · {len(diff)} parámetros cambiaron" if diff else ""))
    return {"nueva": True, **entrada}


def estado() -> Dict:
    """Para /bot/: la versión activa, desde cuándo, y qué cambió la última vez."""
    h = hash_actual()
    d = _leer_historial()
    versiones = d.get("versiones") or []

    actual = next((v for v in reversed(versiones) if v.get("hash") == h), None)
    return {
        "hash": h,
        "n_version": actual.get("n_version") if actual else None,
        "congelada_at": actual.get("congelada_at") if actual else None,
        "nota": actual.get("nota") if actual else None,
        # True si los parámetros de ahora no coinciden con ninguna versión
        # registrada: alguien cambió algo y no se congeló todavía.
        "sin_congelar": actual is None,
        "cambios_ultima": actual.get("cambios_vs_anterior") if actual else None,
        "total_versiones": len(versiones),
        "parametros": valores(),
    }


def avisar_cambio() -> Optional[Dict]:
    """
    Congela y avisa si la configuración cambió.

    Se corre en cada ciclo. Un cambio de parámetros en medio de una ventana
    de medición es exactamente lo que invalida el scorecard, así que tiene
    que generar un aviso y no un renglón en un log.
    """
    from . import avisos

    r = congelar()
    if not r.get("nueva"):
        return None

    diff = r.get("cambios_vs_anterior") or {}
    cuerpo = [
        f"Versión <b>{r['hash']}</b> (v{r['n_version']}).",
    ]
    if diff:
        cuerpo += ["", "Cambió:"]
        cuerpo += [f"• {k}: {v['antes']} → {v['ahora']}" for k, v in diff.items()]
        cuerpo += ["", "El scorecard separa los resultados por versión: las "
                       "operaciones de antes y después de este cambio NO se "
                       "promedian entre sí."]
    else:
        cuerpo.append("Primera versión registrada.")

    avisos.alarma("Configuración del bot congelada", "\n".join(cuerpo))
    return r


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    print(json.dumps(estado(), ensure_ascii=False, indent=2))
