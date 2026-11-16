"""
El resumen diario. Lo que se lee a la mañana para saber si el bot sirve.

QUÉ INCLUYE, Y POR QUÉ ESE ORDEN
--------------------------------
Primero el estado (frenado o no, en qué modo), porque si el bot está frenado
el resto del mensaje es historia. Después lo que hizo. Al final, y es lo más
importante, **qué dice la evidencia** — y la respuesta de hoy es "nada
todavía".

Un resumen que arrancara con "+1,2R esta semana" invitaría a leer dos días
buenos como una estrategia que funciona. Por eso el veredicto del scorecard va
en el mensaje todos los días, incluso (sobre todo) cuando dice SIN EVIDENCIA:
el número de operaciones necesarias para saber algo es grande, y verlo subir
de a poco es la única defensa contra convencerse antes de tiempo.

LA ALERTA DE SESGO
------------------
Si en siete días todas las señales van para el mismo lado, el resumen avisa.
Puede ser un mercado en tendencia — o un filtro roto. El barrido de long_share
ya produjo 16 longs y 0 shorts por un filtro de percentil, y eso no se notó
hasta que alguien fue a buscarlo.
"""

from __future__ import annotations

import json
import logging
import os
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))

# Días de la ventana para la alerta de sesgo direccional, y mínimo de señales
# para que la alerta tenga sentido. Con 3 señales, que las 3 sean long pasa por
# azar una vez de cada ocho: no es información.
SESGO_DIAS = int(os.environ.get("BOT_SESGO_DIAS", "7"))
SESGO_MIN_SENALES = int(os.environ.get("BOT_SESGO_MIN_SENALES", "8"))

# A partir de cuántos días sin tomar una sola operación el resumen deja de
# decir "operando" y lo pone arriba. Dos días: uno puede ser un fin de semana
# tranquilo o un régimen de BTC que cerró las direcciones, dos ya es raro.
DIAS_SIN_OPERAR_AVISO = float(os.environ.get("BOT_DIAS_SIN_OPERAR_AVISO", "2"))


def _leer(nombre: str) -> Dict:
    try:
        ruta = DATA_DIR / nombre
        if ruta.exists():
            return json.loads(ruta.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.debug(f"{nombre}: {e}")
    return {}


def _parsear(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return None


# Estados que no cuentan como operaciones del bot. `descartado_prueba` son
# trades colocados a mano para verificar el circuito: existen en el archivo
# para que quede el registro, pero contarlos mezclaría pruebas con señales.
ESTADOS_NO_OPERACION = ("descartado_prueba",)


def _trades_desde(desde: datetime) -> List[Dict]:
    return [
        t for t in (_leer("bot_trades.json").get("trades") or [])
        if t.get("estado") not in ESTADOS_NO_OPERACION
        and (_parsear(t.get("abierto_at")) or datetime.min.replace(
            tzinfo=timezone.utc)) >= desde
    ]


def _dias_sin_operar() -> Optional[float]:
    """
    Días desde la última operación que el bot tomó de verdad.

    None si nunca tomó ninguna. Las VIRTUAL no cuentan: son las señales que
    decidió NO tomar, y si contaran este número diría que el bot opera
    mientras no opera —que es exactamente lo que hay que detectar.

    Existe porque el resumen del 16 al 22/10 decía "🟢 operando · señales
    ejecutadas hoy: 0 · abiertas ahora: 2" todos los días, con el tope de
    posiciones primero en la lista de por qué no entró. El dato estaba: lo
    que faltaba era que dijera que eso no es normal.
    """
    from . import modos

    ultima = None
    for t in (_leer("bot_trades.json").get("trades") or []):
        if t.get("estado") in ESTADOS_NO_OPERACION:
            continue
        if not modos.es_resultado_del_bot(t):
            continue
        cuando = _parsear(t.get("abierto_at"))
        if cuando and (ultima is None or cuando > ultima):
            ultima = cuando

    if ultima is None:
        return None
    return round((datetime.now(timezone.utc) - ultima).total_seconds() / 86400, 1)


def revisar_sesgo_direccional() -> Optional[Dict]:
    """
    ¿Están todas las señales de la semana del mismo lado?

    Devuelve el detalle si el sesgo es total (100% de un lado) con muestra
    suficiente. No avisa por 80%: una tendencia real produce eso y el aviso
    perdería sentido por repetido.
    """
    desde = datetime.now(timezone.utc) - timedelta(days=SESGO_DIAS)
    trades = _trades_desde(desde)

    if len(trades) < SESGO_MIN_SENALES:
        return None

    lados = Counter(t.get("side") for t in trades if t.get("side"))
    if len(lados) != 1:
        return None

    lado, n = lados.most_common(1)[0]
    return {"dias": SESGO_DIAS, "n": n, "lado": lado, "pct": 100}


def _rechazos_del_dia() -> List[tuple]:
    """Los motivos de rechazo más frecuentes de las últimas 24 h."""
    ruta = DATA_DIR / "bot_decisiones.jsonl"
    if not ruta.exists():
        return []

    desde = datetime.now(timezone.utc) - timedelta(days=1)
    motivos: Counter = Counter()

    try:
        # Sólo el final del archivo: son 5.000 líneas como máximo, pero no
        # hace falta parsear las viejas para un resumen de 24 h.
        lineas = ruta.read_text(encoding="utf-8").splitlines()[-4000:]
    except Exception:  # noqa: BLE001
        return []

    for linea in lineas:
        try:
            d = json.loads(linea)
        except Exception:  # noqa: BLE001
            continue
        if (_parsear(d.get("ts")) or datetime.min.replace(tzinfo=timezone.utc)) < desde:
            continue
        for r in d.get("rechazos") or []:
            motivos[_categoria_de_rechazo(r)] += 1

    return motivos.most_common(6)


# Los rechazos traen números adentro ("R:R 1.22 < 3.0 al T1"), así que
# agrupar por el texto daría una línea por señal. Y cortar en el primer ":"
# da etiquetas inútiles: "R:R 1.22 < 3.0" se convertía en "R". Cada patrón
# mapea a una categoría legible.
_CATEGORIAS = [
    ("R:R", "R:R por debajo del mínimo"),
    ("fuera de horario", "fuera de la ventana operativa"),
    ("posiciones abiertas", "tope de posiciones simultáneas"),
    ("posiciones short en", "tope de correlacionadas"),
    ("posiciones long en", "tope de correlacionadas"),
    ("margen total", "tope de margen"),
    ("régimen", "dirección no permitida por el régimen de BTC"),
    ("BTC bajista", "BTC en contra"),
    ("BTC alcista", "BTC en contra"),
    ("zona estimada", "nivel estimado, no medido"),
    ("basis", "basis Binance-Bybit demasiado grande"),
    ("se ejecutaría al instante", "entrada del lado equivocado"),
    ("tamaño", "no se pudo dimensionar"),
    ("liquidación", "liquidación demasiado cerca del stop"),
    ("ATR", "stop por debajo del ATR mínimo"),
]


def _categoria_de_rechazo(texto: str) -> str:
    for patron, etiqueta in _CATEGORIAS:
        if patron in texto:
            return etiqueta
    return texto[:60]


# Sólo los setups que el bot opera y que el portón de LIVE consulta. El
# scorecard también publica subcortes (A-short, B-long, "todos") que sirven
# para investigar pero no deciden nada: meterlos en el resumen diario lo
# vuelve una tabla de seis líneas donde importan dos.
# Importado y no escrito a mano: la lista estaba repetida en cuatro
# archivos y agregar un setup pedía acordarse de todos.
from .modos import SETUPS as SETUPS_QUE_OPERAN  # noqa: E402


def _scorecard() -> Dict:
    """El scorecard v3 (simulador del bot LIVE, eventos, sólo desde el preregistro): el que decide el gating."""
    v = _leer("scorecard_bot.json").get("veredictos") or {}
    return {k: v[k] for k in SETUPS_QUE_OPERAN if k in v}


def _scorecard_bot() -> Dict:
    """El documento completo del scorecard v3: lo que decide, la referencia (no decide) y el paper viejo rotulado."""
    d = _leer("scorecard_bot.json")
    return {k: d.get(k) for k in ("generado_at", "corte_gating", "simulador", "decide", "referencia", "viejo_paper")} if d else {}


def _scorecard_subcortes() -> Dict:
    v = _leer("paper_trades.json").get("veredictos") or {}
    return {k: val for k, val in v.items() if k not in SETUPS_QUE_OPERAN}


def construir() -> Dict:
    """Arma el resumen como datos, antes de darle formato."""
    from . import kill_switch, modos, ordenes, pausas

    ahora = datetime.now(timezone.utc)
    hoy = modos.inicio_del_dia(ahora)   # día operativo, no medianoche UTC

    trades_hoy = _trades_desde(hoy)
    cerrados_hoy = [t for t in trades_hoy if t.get("estado") == "cerrado"]
    # "Ejecutadas" son las que el bot tomó. Las VIRTUAL se cuentan aparte:
    # meterlas en el mismo número decía que hubo actividad cuando no hubo.
    ejecutadas_hoy = [t for t in trades_hoy if modos.es_resultado_del_bot(t)]

    señales = _leer("bot_signals.json")
    ks = kill_switch.estado_legible()

    return {
        "fecha": ahora.strftime("%Y-%m-%d"),
        "kill_switch": ks,
        "pausa": pausas.estado_legible(),
        "modos": modos.resumen(),
        "r_hoy": round(kill_switch.r_del_periodo(hoy), 2),
        "r_semana": round(kill_switch.r_del_periodo(ahora - timedelta(days=7)), 2),
        "señales_hoy": len(ejecutadas_hoy),
        "virtuales_hoy": len(trades_hoy) - len(ejecutadas_hoy),
        "dias_sin_operar": _dias_sin_operar(),
        "cerrados_hoy": len(cerrados_hoy),
        "abiertos": len(ordenes.abiertos()),
        "ultima_corrida": señales.get("generado_at"),
        "evaluadas": (señales.get("resumen") or {}).get("evaluadas"),
        "validas_ultima": (señales.get("resumen") or {}).get("validas"),
        "regimen_btc": señales.get("regimen_btc"),
        "model_version": señales.get("model_version"),
        "rechazos": _rechazos_del_dia(),
        "scorecard": _scorecard(),
        "scorecard_bot": _scorecard_bot(),
        "sesgo": revisar_sesgo_direccional(),
    }


def formatear(d: Dict) -> str:
    """El mensaje de Telegram."""
    ks = d["kill_switch"]
    # Un bot que hace días que no toma nada no está "operando", y decirlo en
    # verde es lo que hizo que seis días sin una sola operación pasaran por
    # un resumen normal.
    dias = d.get("dias_sin_operar")
    # `None` es "nunca tomó ninguna", que no es lo mismo que cero días: es
    # peor. Si además el motor está corriendo —evaluó símbolos—, entonces el
    # bot mira el mercado y no entra nunca, y eso tiene que estar arriba.
    # Sin esto, los siete días desde que A y B pasaron a LIVE sin una sola
    # operación salieron en verde todas las mañanas.
    nunca = dias is None and d.get("evaluadas") is not None
    quieto = dias is not None and dias >= DIAS_SIN_OPERAR_AVISO
    if ks["frenado"]:
        estado = "🔴 FRENADO"
    elif nunca:
        estado = "🟡 todavía no tomó ninguna operación"
    elif quieto:
        estado = f"🟡 sin operar hace {dias:.0f} días"
    else:
        estado = "🟢 operando"

    lineas = [
        f"<b>LIQ-Bot · resumen del {d['fecha']}</b>",
        f"{estado} · entorno <b>{d['modos']['entorno']}</b> · "
        f"A:{d['modos']['modos'].get('A')} B:{d['modos']['modos'].get('B')}",
    ]

    if ks["frenado"]:
        lineas += ["", f"⚠️ {ks['motivo']}", f"desde {ks['desde']}"]

    if (quieto or nunca) and not ks["frenado"]:
        cuanto = (f"no toma una operación desde hace {dias} días"
                  if quieto else "todavía no tomó ninguna operación")
        lineas += ["", f"⚠️ <b>{cuanto}.</b> Si abajo el primer motivo es el "
                       f"tope de posiciones, mirá qué hay abierto: un trade "
                       f"que nadie cierra ocupa el lugar para siempre."]

    pausa = d.get("pausa") or {}
    if pausa.get("pausado"):
        lineas += ["", "⏸️ <b>entradas pausadas</b>: "
                       + " · ".join(pausa.get("motivos") or []),
                   "(se levanta sola cuando la condición deja de cumplirse)"]

    lineas += [
        "",
        "<b>Actividad</b>",
        f"señales ejecutadas hoy: {d['señales_hoy']} · cerradas: "
        f"{d['cerrados_hoy']} · abiertas ahora: {d['abiertos']}"
        + (f" · virtuales: {d['virtuales_hoy']}"
           if d.get("virtuales_hoy") else ""),
        f"R hoy: {d['r_hoy']:+.2f} · R últimos 7 días: {d['r_semana']:+.2f}",
        (f"capital del bot: {pausa.get('capital_actual')} USD"
         if pausa.get("capital_actual") else "capital del bot: sin leer"),
    ]
    # Qué mueve el capital: el saldo en USDT (lo que hace el bot) o el precio de las monedas de la billetera.
    if pausa.get("usdt_actual") is not None:
        lineas.append(f"  · saldo en USDT del bot: {pausa.get('usdt_actual'):,.2f} · drawdown de ese saldo "
                      f"{pausa.get('drawdown_pct')}% (tope {pausa.get('topes', {}).get('drawdown_pct')}%)")
        total_dd = pausa.get("drawdown_capital_total_pct")
        if total_dd:
            lineas.append(f"  · el capital total cayó {total_dd}% desde su máximo, pero eso incluye el "
                          f"precio del BTC y ETH de la billetera: no es resultado del bot")

    if d.get("evaluadas") is not None:
        lineas.append(f"última corrida: {d['evaluadas']} evaluadas, "
                      f"{d['validas_ultima']} válidas · BTC {d['regimen_btc']}")

    if d.get("rechazos"):
        lineas += ["", "<b>Por qué no entró</b>"]
        lineas += [f"• {motivo} ({n})" for motivo, n in d["rechazos"]]

    # El bloque que importa.
    lineas += ["", "<b>Qué dice la evidencia</b>"]
    sc = d.get("scorecard") or {}
    if not sc:
        lineas.append("sin scorecard todavía: no hay operaciones cerradas "
                      "suficientes para medir nada.")
    else:
        for setup in sorted(sc):
            v = sc[setup] or {}
            exp = (v.get("expectativa_r") or {})
            ic = exp.get("ic95")
            linea = (f"• Setup {setup}: <b>{v.get('veredicto', '?')}</b> "
                     f"· n efectivo {v.get('n_efectivo')}")
            if v.get("p_valor") is not None:
                linea += f" · p={v['p_valor']}"
            if exp.get("media") is not None:
                linea += f" · {exp['media']:+.3f}R"
            if ic:
                linea += f" IC95 [{ic[0]:+.2f}, {ic[1]:+.2f}]"
            lineas.append(linea)

        if all((sc[s] or {}).get("veredicto") != "edge_probable" for s in sc):
            lineas.append("")
            lineas.append("Ningún setup superó la tasa base todavía. "
                          "LIVE en mainnet sigue bloqueado por el scorecard.")

    if d.get("sesgo"):
        s = d["sesgo"]
        lineas += ["", f"⚠️ <b>Sesgo direccional</b>: las últimas {s['n']} "
                       f"señales ({s['dias']} días) son todas "
                       f"{'LONG' if s['lado'] == 'long' else 'SHORT'}. "
                       f"Puede ser tendencia o un filtro sesgado."]

    if d.get("model_version"):
        lineas += ["", f"<i>modelo {d['model_version']}</i>"]

    return "\n".join(lineas)


def enviar() -> Dict:
    """Arma el resumen, lo manda y devuelve lo que armó."""
    from . import avisos

    d = construir()
    texto = formatear(d)
    enviado = avisos.resumen_diario(texto)

    # Si hay sesgo total, se manda además como alarma aparte: el resumen se
    # puede leer en diagonal, una alarma no.
    if d.get("sesgo"):
        avisos.sesgo_direccional(d["sesgo"])

    ruta = DATA_DIR / "bot_resumen_diario.json"
    try:
        d["texto"] = texto
        d["enviado"] = enviado
        tmp = ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, ruta)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo guardar el resumen: {e}")

    return d


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    d = enviar()
    print(formatear(d).replace("<b>", "").replace("</b>", "")
          .replace("<i>", "").replace("</i>", ""))
