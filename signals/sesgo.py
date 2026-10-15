"""
Sesgo con histéresis, fuerza de tendencia, y las cuatro variantes de filtro.

EL UMBRAL ES UN MÚLTIPLO DE ATR, NO UN PORCENTAJE FIJO
------------------------------------------------------
Calibrado sobre 90 días de BTC, ETH y SOL: un umbral fijo de ±1% dejaba
"lateral" entre el 29% y el 66% del tiempo según el símbolo y el timeframe —
36 puntos de dispersión, o sea que el mismo parámetro significaba cosas
distintas en cada activo. Con 1,0 × ATR del propio timeframe la dispersión
baja a 12 puntos (29,6%–41,7%), con un solo número.

La diferencia práctica: el ATR de BTC en 1h es 0,49% y el de SOL 0,83%. Un
umbral de 1% es casi dos ATR para BTC y poco más de uno para SOL. Normalizar
hace que "tendencia" signifique lo mismo en los dos, y que siga significando
lo mismo cuando la volatilidad cambie.

HISTÉRESIS: ENTRA CON 1,0 Y VUELVE CON 0,7
------------------------------------------
Con un único umbral, una distancia que oscila alrededor de 1,0 ATR cambia el
estado en cada vela. Medido: 24,5 cambios por semana en BTC 1h. Eso no es
información sobre el mercado, es ruido con nombre — y en un filtro de
dirección se traduce en señales que se habilitan y se bloquean alternadamente
sin que haya pasado nada.

La banda entre 0,7 y 1,0 ATR es "sostener lo que había". Baja los cambios un
13-30% según el símbolo, y mueve la distribución 3 a 8 puntos: el estado dura
más, así que "lateral" pesa menos.

EL ESTADO SE GUARDA EN DISCO
----------------------------
La histéresis es path-dependent: el estado de ahora depende del anterior. El
bot corre como un proceso nuevo cada 15 minutos, así que sin persistir el
estado la histéresis no existiría — cada corrida arrancaría en "lateral" y el
primer cruce de 1,0 ATR definiría todo. Se guarda en `bot_sesgo_estado.json`.

LAS CUATRO VARIANTES
--------------------
    V1   sólo 4h a favor
    V2   sólo 1h a favor
    V3   1h a favor y 4h NO en tendencia fuerte en contra   ← activa en demo
    V4   1h y 4h alineados

Son una escalera de permisividad: V2 es la más laxa, V4 la más estricta, V3
está en medio. Las cuatro se evalúan en TODAS las señales; sólo V3 decide si
se ejecuta. Las otras tres quedan registradas como "habría entrado" y se
resuelven igual, para poder comparar cuatro estrategias con la misma muestra
en vez de elegir una a ojo.

ASIMETRÍA DELIBERADA ENTRE EL SÍMBOLO Y BTC
-------------------------------------------
Para el símbolo propio, la variante exige que el sesgo esté **a favor**.
Para BTC (en alts) exige sólo que **no esté en contra**, que es lo pedido.

No es una inconsistencia: son preguntas distintas. "¿Esta alt viene
subiendo?" es parte del setup. "¿BTC va a arrastrarla en contra?" es un veto.
Exigirle a BTC que esté a favor además recortaría la muestra sin que nadie
haya medido que eso ayude — y con n efectivo de 29 en el setup A, recortar la
muestra es lo último que conviene.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
ESTADO_PATH = DATA_DIR / "bot_sesgo_estado.json"

# Umbrales del sesgo, en múltiplos del ATR del propio timeframe.
ENTRADA_ATR = float(os.environ.get("BOT_SESGO_ENTRADA_ATR", "1.0"))
SALIDA_ATR = float(os.environ.get("BOT_SESGO_SALIDA_ATR", "0.7"))

# Umbrales de tendencia fuerte, sobre la pendiente de la EMA50 normalizada.
FUERTE_ENTRADA = float(os.environ.get("BOT_FUERTE_ENTRADA", "1.0"))
FUERTE_SALIDA = float(os.environ.get("BOT_FUERTE_SALIDA", "0.8"))

# Períodos de la media y barras sobre las que se mide su pendiente.
PERIODOS_MEDIA = int(os.environ.get("BOT_PERIODOS_MEDIA", "50"))
BARRAS_PENDIENTE = int(os.environ.get("BOT_BARRAS_PENDIENTE", "10"))

# La variante que decide la ejecución. Las otras tres se miden igual.
VARIANTE_ACTIVA = os.environ.get("BOT_VARIANTE_ACTIVA", "V3").upper()

VARIANTES = ("V1", "V2", "V3", "V4")

ALCISTA, BAJISTA, LATERAL, DESCONOCIDO = "alcista", "bajista", "lateral", "desconocido"


# ── Estado persistido ──────────────────────────────────────────────────────

def _leer_estado() -> Dict:
    try:
        if ESTADO_PATH.exists():
            return json.loads(ESTADO_PATH.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"estado de sesgo ilegible: {e}")
    return {}


def _guardar_estado(d: Dict) -> None:
    try:
        d["actualizado_at"] = datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
        tmp = ESTADO_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        os.replace(tmp, ESTADO_PATH)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo guardar el estado de sesgo: {e}")


# ── Cálculo ────────────────────────────────────────────────────────────────

def _ema(valores: List[float], periodos: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(valores)
    if len(valores) < periodos:
        return out
    k = 2 / (periodos + 1)
    actual = sum(valores[:periodos]) / periodos
    out[periodos - 1] = actual
    for i in range(periodos, len(valores)):
        actual = valores[i] * k + actual * (1 - k)
        out[i] = actual
    return out


def medir(symbol: str, intervalo: str) -> Optional[Dict]:
    """
    Distancia del precio a la EMA50 en ATR, y pendiente de la media.

    Devuelve None si no se pudo calcular: quien llama tiene que tratar eso
    como "no se sabe", no como lateral.
    """
    from .volatilidad import _klines, atr as calcular_atr

    # Suficientes velas para la EMA más el tramo de la pendiente.
    velas = _klines(symbol, intervalo, PERIODOS_MEDIA + BARRAS_PENDIENTE + 20)
    if len(velas) < PERIODOS_MEDIA + BARRAS_PENDIENTE:
        return None

    try:
        cierres = [float(v[4]) for v in velas]
    except (IndexError, TypeError, ValueError):
        return None

    medias = _ema(cierres, PERIODOS_MEDIA)
    if medias[-1] is None or medias[-1] <= 0:
        return None

    atr_valor = calcular_atr(symbol, intervalo)
    if not atr_valor:
        return None

    precio, media = cierres[-1], medias[-1]
    dist_pct = 100 * (precio - media) / media
    atr_pct = 100 * atr_valor / precio
    if atr_pct <= 0:
        return None

    # La distancia, en ATR. Es el número que compara contra los umbrales.
    dist_atr = dist_pct / atr_pct

    pendiente_atr = None
    j = len(medias) - 1 - BARRAS_PENDIENTE
    if j >= 0 and medias[j]:
        pendiente_atr = (media - medias[j]) / atr_valor

    return {
        "precio": precio,
        "media": round(media, 8),
        "dist_pct": round(dist_pct, 4),
        "atr_pct": round(atr_pct, 4),
        "dist_atr": round(dist_atr, 3),
        "pendiente_atr": round(pendiente_atr, 3) if pendiente_atr is not None else None,
    }


def _aplicar_histeresis(anterior: str, dist_atr: float) -> str:
    """
    El estado nuevo, dado el anterior y la distancia en ATR.

    Desde alcista se puede cruzar directo a bajista si el movimiento es
    grande: obligar a pasar por lateral primero retrasaría el cambio una vela
    sin ningún motivo, justo cuando el mercado se dio vuelta.
    """
    if anterior not in (ALCISTA, BAJISTA):
        anterior = LATERAL

    if anterior == LATERAL:
        if dist_atr >= ENTRADA_ATR:
            return ALCISTA
        if dist_atr <= -ENTRADA_ATR:
            return BAJISTA
        return LATERAL

    if anterior == ALCISTA:
        if dist_atr <= -ENTRADA_ATR:
            return BAJISTA
        if dist_atr < SALIDA_ATR:
            return LATERAL
        return ALCISTA

    # bajista
    if dist_atr >= ENTRADA_ATR:
        return ALCISTA
    if dist_atr > -SALIDA_ATR:
        return LATERAL
    return BAJISTA


def _aplicar_histeresis_fuerte(antes: bool, pendiente: Optional[float]) -> bool:
    if pendiente is None:
        return False
    v = abs(pendiente)
    if antes:
        return v >= FUERTE_SALIDA
    return v >= FUERTE_ENTRADA


def de(symbol: str, intervalo: str, persistir: bool = True) -> Dict:
    """
    El sesgo del símbolo en ese timeframe, con histéresis aplicada.

    `persistir=False` calcula sin tocar el estado guardado: sirve para
    reportar en el panel sin que una consulta de lectura mueva la histéresis.
    """
    m = medir(symbol, intervalo)
    if not m:
        return {"sesgo": DESCONOCIDO,
                "motivo": f"no se pudo medir {symbol} en {intervalo}"}

    estado = _leer_estado()
    clave = f"{symbol}|{intervalo}"
    guardado = (estado.get("sesgos") or {}).get(clave) or {}
    anterior = guardado.get("sesgo", LATERAL)

    nuevo = _aplicar_histeresis(anterior, m["dist_atr"])
    fuerte_antes = bool(guardado.get("fuerte", False))
    fuerte = _aplicar_histeresis_fuerte(fuerte_antes, m.get("pendiente_atr"))

    resultado = {
        "sesgo": nuevo,
        "anterior": anterior,
        "cambio": nuevo != anterior,
        "fuerte": fuerte,
        "fuerte_antes": fuerte_antes,
        **m,
        "umbrales": {"entrada_atr": ENTRADA_ATR, "salida_atr": SALIDA_ATR,
                     "fuerte_entrada": FUERTE_ENTRADA,
                     "fuerte_salida": FUERTE_SALIDA},
    }

    if persistir:
        estado.setdefault("sesgos", {})[clave] = {
            "sesgo": nuevo, "fuerte": fuerte,
            "dist_atr": m["dist_atr"],
            "visto_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        if nuevo != anterior:
            estado.setdefault("cambios", []).append({
                "clave": clave, "de": anterior, "a": nuevo,
                "dist_atr": m["dist_atr"],
                "cuando": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            })
            estado["cambios"] = estado["cambios"][-200:]
        _guardar_estado(estado)

    return resultado


# ── Variantes ──────────────────────────────────────────────────────────────

def _a_favor(sesgo: str, lado: str) -> bool:
    return (sesgo == ALCISTA and lado == "long") or \
           (sesgo == BAJISTA and lado == "short")


def _en_contra(sesgo: str, lado: str) -> bool:
    return (sesgo == BAJISTA and lado == "long") or \
           (sesgo == ALCISTA and lado == "short")


def evaluar_variantes(lado: str, s1h: Dict, s4h: Dict,
                      btc1h: Optional[Dict] = None,
                      btc4h: Optional[Dict] = None) -> Dict:
    """
    Las cuatro variantes para una señal. Cada una pasa o no, con el motivo.

    Si algún sesgo es DESCONOCIDO, todas las variantes que dependen de él dan
    False con el motivo: no se puede evaluar un filtro cuyo insumo no se pudo
    medir, y el default cerrado es el correcto.
    """
    sesgo1h, sesgo4h = s1h.get("sesgo"), s4h.get("sesgo")
    fuerte4h = bool(s4h.get("fuerte"))

    def falta(*ss):
        return any(s == DESCONOCIDO or s is None for s in ss)

    out: Dict[str, Dict] = {}

    # V1 — sólo 4h a favor
    if falta(sesgo4h):
        out["V1"] = {"pasa": False, "motivo": "sesgo 4h desconocido"}
    elif _a_favor(sesgo4h, lado):
        out["V1"] = {"pasa": True, "motivo": f"4h {sesgo4h} a favor"}
    else:
        out["V1"] = {"pasa": False, "motivo": f"4h {sesgo4h}, no a favor de {lado}"}

    # V2 — sólo 1h a favor
    if falta(sesgo1h):
        out["V2"] = {"pasa": False, "motivo": "sesgo 1h desconocido"}
    elif _a_favor(sesgo1h, lado):
        out["V2"] = {"pasa": True, "motivo": f"1h {sesgo1h} a favor"}
    else:
        out["V2"] = {"pasa": False, "motivo": f"1h {sesgo1h}, no a favor de {lado}"}

    # V3 — 1h a favor y 4h NO en tendencia fuerte en contra
    if falta(sesgo1h, sesgo4h):
        out["V3"] = {"pasa": False, "motivo": "sesgo 1h o 4h desconocido"}
    elif not _a_favor(sesgo1h, lado):
        out["V3"] = {"pasa": False, "motivo": f"1h {sesgo1h}, no a favor de {lado}"}
    elif fuerte4h and _en_contra(sesgo4h, lado):
        out["V3"] = {"pasa": False,
                     "motivo": f"4h {sesgo4h} en tendencia FUERTE en contra "
                               f"(pendiente {s4h.get('pendiente_atr')} ATR)"}
    else:
        detalle = "4h no en tendencia fuerte en contra"
        if _en_contra(sesgo4h, lado):
            detalle = f"4h {sesgo4h} en contra pero sin tendencia fuerte"
        out["V3"] = {"pasa": True, "motivo": f"1h {sesgo1h} a favor y {detalle}"}

    # V4 — 1h y 4h alineados
    if falta(sesgo1h, sesgo4h):
        out["V4"] = {"pasa": False, "motivo": "sesgo 1h o 4h desconocido"}
    elif _a_favor(sesgo1h, lado) and _a_favor(sesgo4h, lado):
        out["V4"] = {"pasa": True, "motivo": f"1h y 4h {sesgo1h} alineados"}
    else:
        out["V4"] = {"pasa": False,
                     "motivo": f"1h {sesgo1h} y 4h {sesgo4h} no alineados "
                               f"a favor de {lado}"}

    # Para alts, la misma variante sobre BTC, exigiendo sólo que NO esté en
    # contra. Ver la nota de asimetría en el docstring del módulo.
    if btc1h is not None and btc4h is not None:
        b1, b4 = btc1h.get("sesgo"), btc4h.get("sesgo")
        bfuerte = bool(btc4h.get("fuerte"))

        def btc_bloquea(variante: str) -> Optional[str]:
            if variante == "V1":
                if falta(b4):
                    return "sesgo 4h de BTC desconocido"
                return f"BTC 4h {b4} en contra" if _en_contra(b4, lado) else None
            if variante == "V2":
                if falta(b1):
                    return "sesgo 1h de BTC desconocido"
                return f"BTC 1h {b1} en contra" if _en_contra(b1, lado) else None
            if variante == "V3":
                if falta(b1, b4):
                    return "sesgo de BTC desconocido"
                if _en_contra(b1, lado):
                    return f"BTC 1h {b1} en contra"
                if bfuerte and _en_contra(b4, lado):
                    return f"BTC 4h {b4} en tendencia FUERTE en contra"
                return None
            # V4
            if falta(b1, b4):
                return "sesgo de BTC desconocido"
            if _en_contra(b1, lado) or _en_contra(b4, lado):
                return f"BTC 1h {b1} / 4h {b4} en contra"
            return None

        for v in VARIANTES:
            bloqueo = btc_bloquea(v)
            if bloqueo and out[v]["pasa"]:
                out[v] = {"pasa": False, "motivo": bloqueo, "bloqueo_btc": True}
            elif bloqueo:
                out[v]["motivo_btc"] = bloqueo

    return out


def contexto_de(symbol: str, lado: str) -> Dict:
    """
    Todo el contexto de sesgo de una señal: 1h, 4h, BTC y las variantes.

    Es lo que se guarda en cada señal para poder reconstruir después por qué
    cada variante dijo lo que dijo.
    """
    es_btc = symbol in ("BTCUSDT", "BTCUSDC")

    s1h = de(symbol, "1h")
    s4h = de(symbol, "4h")

    btc1h = btc4h = None
    if not es_btc:
        btc1h = de("BTCUSDT", "1h")
        btc4h = de("BTCUSDT", "4h")

    variantes = evaluar_variantes(lado, s1h, s4h, btc1h, btc4h)

    return {
        "symbol": {
            "1h": {k: s1h.get(k) for k in
                   ("sesgo", "dist_atr", "atr_pct", "fuerte", "cambio")},
            "4h": {k: s4h.get(k) for k in
                   ("sesgo", "dist_atr", "atr_pct", "pendiente_atr", "fuerte",
                    "cambio")},
        },
        "btc": None if es_btc else {
            "1h": {k: btc1h.get(k) for k in ("sesgo", "dist_atr", "fuerte")},
            "4h": {k: btc4h.get(k) for k in
                   ("sesgo", "dist_atr", "pendiente_atr", "fuerte")},
        },
        "variantes": variantes,
        "activa": VARIANTE_ACTIVA,
        "pasa_activa": variantes.get(VARIANTE_ACTIVA, {}).get("pasa", False),
    }


def resumen_estado() -> Dict:
    """Para el panel: el estado de sesgo de cada símbolo, sin moverlo."""
    e = _leer_estado()
    return {
        "umbrales": {"entrada_atr": ENTRADA_ATR, "salida_atr": SALIDA_ATR,
                     "fuerte_entrada": FUERTE_ENTRADA,
                     "fuerte_salida": FUERTE_SALIDA,
                     "periodos_media": PERIODOS_MEDIA,
                     "barras_pendiente": BARRAS_PENDIENTE},
        "variante_activa": VARIANTE_ACTIVA,
        "sesgos": e.get("sesgos") or {},
        "ultimos_cambios": (e.get("cambios") or [])[-10:],
        "actualizado_at": e.get("actualizado_at"),
    }
