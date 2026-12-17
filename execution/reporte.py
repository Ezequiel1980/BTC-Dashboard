"""
Todo lo que pasó y está pasando con el bot, para poder verlo sin entrar a
Bybit.

LA FUENTE DE VERDAD ES EL EXCHANGE
----------------------------------
Las posiciones abiertas, las órdenes pendientes y el PnL realizado se leen de
Bybit, no del estado del bot. El estado del bot aporta lo que el exchange no
sabe: qué setup generó la operación, qué variante de sesgo la habría tomado,
cuál era la entrada *planeada*, qué decía el ATR.

Esa división es lo que permite medir slippage. El bot sabe a qué precio
quería entrar; el exchange sabe a cuál entró. La diferencia sólo existe si se
guardan los dos, y si alguno de los dos lados se reconstruye del otro, el
slippage sale cero por construcción.

LO QUE SE MUESTRA Y LO QUE SE OCULTA
------------------------------------
`BOT_PAGE_PUBLIC=false` (el default) muestra precios, tamaños e ids: el
terminal está en una red privada. Con `true` se omiten, para poder compartir
la pantalla sin exponer la operativa.

El flag NO oculta las métricas agregadas —R, acierto, drawdown— porque sin
ellas la página no sirve para nada. Oculta lo que identifica operaciones
concretas.
"""

from __future__ import annotations

import json
import logging
import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean, median
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
TRADES = DATA_DIR / "bot_trades.json"

PUBLICO = os.environ.get("BOT_PAGE_PUBLIC", "false").lower() in ("1", "true", "yes")

# OJO, SÓLO PARA MOSTRAR: el bot LIVE NO tiene cierre por tiempo. Una posición real vive hasta el stop o el objetivo que están en el exchange; las 24 h
# eran la regla de los virtuales y el paper hasta el corte del 2026-11-17 (ver seguimiento.CORTE_SIN_TIEMPO y docs/SIMULADORES.md). Los campos
# `time_stop_horas` y `horas_para_time_stop` se conservan por compatibilidad con el JSON ya publicado, pero la pantalla ya no los muestra como un cierre que va a ocurrir.
HORAS_MAX_POSICION = float(os.environ.get("BOT_HORAS_MAX_POSICION", "24"))
HORAS_VALIDEZ_ENTRADA = float(os.environ.get("BOT_HORAS_VALIDEZ_ENTRADA", "4"))

TZ_LOCAL = os.environ.get("LIQ_TZ", "America/Argentina/Buenos_Aires")


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def _parsear(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return None


def _local(dt: Optional[datetime]) -> Optional[str]:
    """Hora de Argentina, que es la que usa Ezequiel para mirar gráficos."""
    if not dt:
        return None
    try:
        from zoneinfo import ZoneInfo
        return dt.astimezone(ZoneInfo(TZ_LOCAL)).strftime("%Y-%m-%d %H:%M")
    except Exception:  # noqa: BLE001
        return dt.strftime("%Y-%m-%d %H:%M") + " UTC"


def _trades() -> List[Dict]:
    try:
        if TRADES.exists():
            return json.loads(TRADES.read_text(encoding="utf-8")).get("trades") or []
    except Exception as e:  # noqa: BLE001
        logger.error(f"bot_trades.json ilegible: {e}")
    return []


def _oculto(valor):
    """None si la página está en modo público; el valor si no."""
    return None if PUBLICO else valor


# ── Resumen ────────────────────────────────────────────────────────────────

def _es_real(t: Dict) -> bool:
    """Un trade que movió plata de la cuenta (no virtual). Ver `modos.es_resultado_del_bot`."""
    from . import modos
    return modos.es_resultado_del_bot(t)


def _periodo(trades: List[Dict], desde: Optional[datetime]) -> Dict:
    """Métricas de los trades cerrados desde una fecha (None = todos)."""
    sel = []
    for t in trades:
        if t.get("estado") != "cerrado" or t.get("r_multiple") is None:
            continue
        if desde:
            c = _parsear(t.get("cerrado_at"))
            if not c or c < desde:
                continue
        sel.append(t)

    if not sel:
        return {"n": 0, "r": 0.0, "usd": 0.0}

    rs = [float(t["r_multiple"]) for t in sel]
    usd = 0.0
    for t in sel:
        pnl = t.get("pnl_usd")
        if pnl is None:
            riesgo = t.get("riesgo_usd")
            pnl = float(t["r_multiple"]) * float(riesgo) if riesgo else 0.0
        usd += float(pnl)

    return {"n": len(sel), "r": round(sum(rs), 3), "usd": round(usd, 2)}


RENDIMIENTO_MIN_DIAS = 30        # antes de esto no se muestra: un mes de datos no dice nada anualizado
RENDIMIENTO_MUESTRA_DIAS = 90    # por debajo de esto, o de N_MUESTRA operaciones, se marca como muestra corta
RENDIMIENTO_MUESTRA_N = 100


def _base_en(desde: datetime, filas: List[Dict]) -> Optional[Dict]:
    """
    Capital (saldo en USDT) con el que se mide el rendimiento: el de la primera fila del historial a partir de
    `desde` (la apertura del primer trade). Si el historial es más viejo que el primer trade se usa la fila más
    cercana por delante; si ya no hay ninguna posterior, la última con saldo. Devuelve {"usdt", "ts"} o None.
    """
    anterior = None
    for r in sorted(filas, key=lambda r: r.get("ts") or ""):
        u, ts = r.get("usdt"), _parsear(r.get("ts"))
        if not u or not ts or u <= 0:
            continue
        if ts >= desde:
            return {"usdt": float(u), "ts": r["ts"]}
        anterior = {"usdt": float(u), "ts": r["ts"]}
    return anterior


def rendimiento_anual(trades: List[Dict], pnl_usd: float, base_usd: Optional[float],
                      ahora: Optional[datetime] = None,
                      filas_historial: Optional[List[Dict]] = None) -> Optional[Dict]:
    """
    Ritmo anual aritmético con lo medido hasta hoy: P&L / capital inicial, llevado a 365 días.

    Es una extrapolación lineal SIN reinversión, no una predicción: supone que el próximo año
    rinde igual que el período medido. `trades` son los reales ya cerrados; `desde` es la apertura
    del primero. Devuelve None si no hay base de capital ni operaciones.

    La base es `base_usd` si se pasa; si no, el saldo del historial en el momento de `desde` (ver `_base_en`),
    para que el capital y la ventana midan lo mismo y el porcentaje no se infle si el historial arrancó tarde.
    """
    ahora = ahora or _ahora()
    inicios = [_parsear(t.get("abierto_at")) for t in trades
               if t.get("estado") == "cerrado" and t.get("r_multiple") is not None]
    inicios = [i for i in inicios if i]
    if not inicios:
        return None
    desde = min(inicios)
    base_ts = None
    if base_usd is None and filas_historial:
        b = _base_en(desde, filas_historial)
        if b:
            base_usd, base_ts = b["usdt"], b["ts"]
    if not base_usd or base_usd <= 0:
        return None
    dias = max((ahora - desde).total_seconds() / 86400, 0.0)
    pct = 100.0 * pnl_usd / base_usd
    disponible = dias >= RENDIMIENTO_MIN_DIAS
    return {
        "desde": desde.strftime("%Y-%m-%d"),
        "dias": round(dias, 1),
        "n": len(inicios),
        "base_usd": round(base_usd, 2),
        "base_ts": base_ts,
        "pnl_usd": round(pnl_usd, 2),
        "pct_periodo": round(pct, 2),
        "anual_pct": round(pct * 365.0 / dias, 1) if disponible else None,
        "disponible": disponible,
        "dias_min": RENDIMIENTO_MIN_DIAS,
        "muestra_corta": dias < RENDIMIENTO_MUESTRA_DIAS or len(inicios) < RENDIMIENTO_MUESTRA_N,
    }


def _historial_equity() -> List[Dict]:
    from . import pausas
    return pausas.historial()


def _drawdown(rs: List[float]) -> Dict:
    acum = pico = peor = 0.0
    for r in rs:
        acum += r
        pico = max(pico, acum)
        peor = min(peor, acum - pico)
    return {"maximo_r": round(abs(peor), 3), "actual_r": round(abs(acum - pico), 3)}


def _comisiones_y_funding() -> Dict:
    """
    Comisiones y funding pagados, del log de transacciones de Bybit.

    Se pide al exchange y no se estima: la comisión depende del tier de la
    cuenta y de si la orden fue maker o taker, y el funding depende de cuánto
    tiempo estuvo abierta la posición en cada ventana de 8 horas. Estimar
    cualquiera de los dos daría un número que parece preciso y no lo es.
    """
    from signals.exchange import bybit_auth

    params = {"accountType": "UNIFIED", "category": "linear", "limit": 200}
    from signals.exchange import es_bitunix
    if es_bitunix():
        # La cuenta de Bitunix tiene posiciones anteriores al bot: sólo cuentan los costos desde su primer trade.
        inicios = [t.get("abierto_at") for t in _trades() if _es_real(t) and t.get("abierto_at")]
        if inicios:
            primero = datetime.strptime(min(inicios), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            params["startTime"] = int(primero.timestamp() * 1000)
    resp = bybit_auth.get("/v5/account/transaction-log", params)
    if not resp.get("ok"):
        return {"ok": False, "motivo": resp.get("motivo")}

    comision = funding = 0.0
    n_com = n_fund = 0
    for fila in (resp.get("result") or {}).get("list") or []:
        tipo = (fila.get("type") or "").upper()
        try:
            fee = float(fila.get("fee") or 0)
            cambio = float(fila.get("cashFlow") or 0)
        except (TypeError, ValueError):
            continue

        if "FUNDING" in tipo or "SETTLEMENT" in tipo:
            funding += cambio
            n_fund += 1
        if fee:
            comision += fee
            n_com += 1

    return {
        "ok": True,
        # Las comisiones vienen positivas cuando se pagaron: se reportan en
        # negativo para que sumen con el PnL sin que nadie tenga que acordarse
        # del signo.
        "comisiones_usd": round(-abs(comision), 4),
        "funding_usd": round(funding, 4),
        "n_comisiones": n_com,
        "n_funding": n_fund,
    }


def resumen() -> Dict:
    """El bloque de arriba de /bot/."""
    from . import pausas
    from .ciclo import capital_completo

    trades = _trades()
    ahora = _ahora()
    hoy = ahora.replace(hour=0, minute=0, second=0, microsecond=0)

    # Reales y virtuales por separado. Un trade virtual es una señal que el bot NO tomó: no movió un
    # dólar de la cuenta. Antes se sumaban juntos, y el "P&L en USD" incluía los dólares teóricos de
    # los virtuales (R x riesgo): daba -74 USD cuando los trades reales habían perdido 230.
    todos_cerrados = [t for t in trades
                      if t.get("estado") == "cerrado" and t.get("r_multiple") is not None]
    cerrados = [t for t in todos_cerrados if _es_real(t)]
    virtuales = [t for t in todos_cerrados if not _es_real(t)]
    trades = [t for t in trades if _es_real(t)]
    rs = [float(t["r_multiple"]) for t in cerrados]
    ganadores = [r for r in rs if r > 0]
    perdedores = [r for r in rs if r < 0]

    suma_g, suma_p = sum(ganadores), abs(sum(perdedores))
    cap = capital_completo()
    costos = _comisiones_y_funding()

    total = _periodo(trades, None)
    pnl_bruto = total["usd"]
    costo_total = (costos.get("comisiones_usd", 0) or 0) + \
                  (costos.get("funding_usd", 0) or 0) if costos.get("ok") else 0

    rv = [float(t["r_multiple"]) for t in virtuales]
    cambio = None
    comp = (cap or {}).get("composicion") if isinstance(cap, dict) else None
    if comp and cap.get("equity_total"):
        cambio = pausas.cambio_desde(24, {"equity_total": cap["equity_total"], "usdt": comp["usdt_equity"]})

    return {
        "capital": cap,
        "cambio_24h": cambio,
        "virtuales": {"n": len(virtuales), "r": round(sum(rv), 3),
                      "ganadores": sum(1 for r in rv if r > 0),
                      "nota": "señales que el bot no tomó: no movieron plata, sólo miden la estrategia"},
        "pausa": pausas.estado_legible(),
        "pnl": {
            "hoy": _periodo(trades, hoy),
            "semana": _periodo(trades, ahora - timedelta(days=7)),
            "mes": _periodo(trades, ahora - timedelta(days=30)),
            "total": total,
        },
        "rendimiento": rendimiento_anual(trades, pnl_bruto, None, ahora, _historial_equity()),
        "estadisticas": {
            "trades": len(cerrados),
            "ganadores": len(ganadores),
            "perdedores": len(perdedores),
            "acierto_pct": round(100 * len(ganadores) / len(rs), 1) if rs else None,
            "expectativa_r": round(mean(rs), 3) if rs else None,
            "profit_factor": round(suma_g / suma_p, 3) if suma_p > 0 else None,
            "mejor_r": round(max(rs), 2) if rs else None,
            "peor_r": round(min(rs), 2) if rs else None,
            **({"drawdown": _drawdown(rs)} if rs else {"drawdown": None}),
        },
        "costos": {
            **costos,
            # Cuánto del resultado se fue en costos. Es el número que decide
            # si una estrategia de R:R 3 y 33% de acierto sobrevive: con
            # expectativa de +0,026R, comisiones del 10% del bruto se la
            # comen entera.
            "pct_del_pnl": round(100 * abs(costo_total) / abs(pnl_bruto), 1)
            if (costos.get("ok") and pnl_bruto) else None,
        },
        "publico": PUBLICO,
    }


# ── Posiciones abiertas, en vivo ───────────────────────────────────────────

def _pool_de(t: Dict, referencia) -> Dict:
    """El pool de liquidez al que apunta la operación (sólo para mostrar).

    Sale de la trazabilidad que el bot guardó al decidir: `nivel` es el pool objetivo (Setup A) o el nivel
    barrido (Setup B). La distancia se mide contra `referencia` (precio de marca o precio de la orden).
    """
    tr = (t or {}).get("trazabilidad") or {}
    nivel = tr.get("nivel")
    try:
        nivel = float(nivel) if nivel not in (None, '') else None
        ref = float(referencia) if referencia not in (None, '') else None
    except (TypeError, ValueError):
        return {}
    if not nivel:
        return {}
    return {
        "pool_objetivo": _oculto(nivel),
        "pool_medido": tr.get("nivel_medido"),
        "pool_dist_pct": round(100 * (nivel - ref) / ref, 3) if ref else None,
    }


def posiciones_vivas() -> List[Dict]:
    """
    Lo que hay abierto en Bybit, cruzado con lo que el bot sabe de cada una.

    El SL y el TP se marcan como verificados sólo si el EXCHANGE los
    reporta. Que el bot los haya mandado en la orden no prueba que estén: una
    orden puede haberse llenado y el stop haberse rechazado, y ésa es
    justamente la situación que hay que poder ver de un vistazo.
    """
    from signals.exchange import bybit_auth

    resp = bybit_auth.posiciones()
    if not resp.get("ok"):
        return []

    por_symbol: Dict[str, Dict] = {}
    for t in _trades():
        if t.get("estado") in ("pendiente", "colocada", "abierto"):
            por_symbol[t.get("symbol")] = t

    ahora = _ahora()
    out = []
    for p in (resp.get("result") or {}).get("list") or []:
        try:
            size = float(p.get("size") or 0)
        except (TypeError, ValueError):
            continue
        if size <= 0:
            continue

        symbol = p.get("symbol")
        t = por_symbol.get(symbol) or {}

        def f(clave, defecto=None):
            try:
                v = p.get(clave)
                return float(v) if v not in (None, "") else defecto
            except (TypeError, ValueError):
                return defecto

        entrada_real = f("avgPrice")
        marca = f("markPrice")
        sl = f("stopLoss")
        tp = f("takeProfit")
        liq = f("liqPrice")
        pnl = f("unrealisedPnl", 0.0)
        valor = f("positionValue")
        margen = f("positionIM")

        entrada_plan = t.get("entry")
        lado = "long" if (p.get("side") == "Buy") else "short"

        # Slippage de entrada: positivo = entró peor que lo planeado.
        slippage_pct = None
        if entrada_plan and entrada_real:
            bruto = (entrada_real - entrada_plan) / entrada_plan
            slippage_pct = round(100 * (bruto if lado == "long" else -bruto), 4)

        riesgo_usd = t.get("riesgo_usd")
        pnl_r = round(pnl / riesgo_usd, 3) if (riesgo_usd and pnl is not None) else None

        abierto = _parsear(t.get("llenado_at")) or _parsear(t.get("abierto_at"))
        horas = round((ahora - abierto).total_seconds() / 3600, 2) if abierto else None

        def dist(objetivo):
            if not (objetivo and marca):
                return None
            return round(100 * (objetivo - marca) / marca, 3)

        out.append({
            "symbol": symbol,
            "setup": t.get("setup"),
            "variantes": t.get("variantes") or {},
            "side": lado,
            "entrada_planeada": _oculto(entrada_plan),
            "entrada_real": _oculto(entrada_real),
            "slippage_entrada_pct": slippage_pct,
            "cantidad": _oculto(size),
            "nocional_usd": _oculto(round(valor, 2) if valor else None),
            "margen_usd": _oculto(round(margen, 2) if margen else None),
            "sl": _oculto(sl),
            "tp": _oculto(tp),
            # La marca que importa: ✅ sólo si el exchange los tiene.
            "sl_nativo": bool(sl),
            "tp_nativo": bool(tp),
            "precio_actual": _oculto(marca),
            "pnl_usd": round(pnl, 4) if pnl is not None else None,
            "pnl_r": pnl_r,
            "dist_sl_pct": dist(sl),
            "dist_tp_pct": dist(tp),
            "dist_liq_pct": dist(liq),
            "liquidacion": _oculto(liq),
            "horas_abierta": horas,
            "time_stop_horas": HORAS_MAX_POSICION,
            "horas_para_time_stop": round(HORAS_MAX_POSICION - horas, 2)
            if horas is not None else None,
            "conocida_por_el_bot": bool(t),
            **_pool_de(t, marca),
        })

    return out


def ordenes_pendientes() -> List[Dict]:
    """Límites y stops colocados que todavía no se ejecutaron."""
    from signals.exchange import bybit_auth

    resp = bybit_auth.ordenes_abiertas()
    if not resp.get("ok"):
        return []

    por_olid = {t.get("order_link_id"): t for t in _trades()}
    ahora = _ahora()
    out = []

    for o in (resp.get("result") or {}).get("list") or []:
        olid = o.get("orderLinkId")
        t = por_olid.get(olid) or {}
        creada = None
        try:
            # 0 o vacío = el exchange no informó la hora: no se inventa una (daba 1969-12-31 y 499.284 h de antigüedad).
            ms = int(o.get("createdTime") or 0)
            if ms > 0:
                creada = datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
        except (TypeError, ValueError, OverflowError, OSError):
            pass

        horas = round((ahora - creada).total_seconds() / 3600, 2) if creada else None
        out.append({
            "symbol": o.get("symbol"),
            "setup": t.get("setup"),
            "side": "long" if o.get("side") == "Buy" else "short",
            "tipo": o.get("orderType"),
            "precio": _oculto(o.get("price") or o.get("triggerPrice")),
            "cantidad": _oculto(o.get("qty")),
            "orden_id": _oculto(o.get("orderId")),
            "creada_at": _local(creada),
            "horas": horas,
            "vence_en_horas": round(HORAS_VALIDEZ_ENTRADA - horas, 2)
            if horas is not None else None,
            "motivo": f"entrada {t.get('entry_type') or o.get('orderType')} "
                      f"del setup {t.get('setup') or '?'}",
            "se_cancela": (f"a las {HORAS_VALIDEZ_ENTRADA:.0f} h sin llenarse"),
            **_pool_de(t, o.get("price") or o.get("triggerPrice")),
        })
    out.extend(_protecciones_bitunix(por_olid))
    return out


def _protecciones_bitunix(trades_por_olid: Dict) -> List[Dict]:
    """
    Stops y objetivos VIVOS de Bitunix, para el panel. En Bitunix no son órdenes comunes: viven en un listado aparte
    (TP/SL atados a la posición) y no salen en `ordenes_abiertas`, así que el panel del real los mostraba vacíos aunque
    estuvieran puestos en el exchange. Sólo se lee, y sólo para mostrar: NO se agregan a `ordenes_abiertas` porque ese
    listado lo usa la cancelación de entradas vencidas. Si algo falla devuelve [] (el panel sigue como antes).
    """
    try:
        from signals.exchange import es_bitunix
        if not es_bitunix():
            return []
        from signals import bitunix_auth as A
        pos = A.posiciones()
        tp = A.tpsl_pendientes()
        if not (pos.get("ok") and tp.get("ok")):
            return []
        lado_pos = {str(p["id"]): p.get("side") for p in pos["posiciones"]}
        # Sólo trades REALES y vivos (las virtuales y las entradas pendientes de otro setup no son la posición protegida);
        # si hay un abierto y uno colocado del mismo símbolo, gana el abierto.
        setup_por_simbolo = {}
        for estado in ("colocada", "abierto"):
            for t in trades_por_olid.values():
                if _es_real(t) and t.get("estado") == estado:
                    setup_por_simbolo[t.get("symbol")] = t.get("setup")
        filas = []
        for o in tp["ordenes"]:
            lado = lado_pos.get(str(o.get("position_id")))
            if lado not in ("long", "short"):
                continue                                         # sin posición viva no es una protección vigente
            for etiqueta, precio, cant in (("Stop loss", o.get("stop"), o.get("stop_qty")),
                                           ("Take profit", o.get("objetivo"), o.get("objetivo_qty"))):
                if not precio:
                    continue
                filas.append({
                    "symbol": o.get("symbol"),
                    "setup": setup_por_simbolo.get(o.get("symbol")),
                    "side": "short" if lado == "long" else "long",   # el lado de la orden que CIERRA, como en el demo
                    "tipo": etiqueta,
                    "precio": _oculto(precio),
                    "cantidad": _oculto(cant),
                    "orden_id": _oculto(o.get("id")),
                    "creada_at": None,
                    "horas": None,
                    "vence_en_horas": None,
                    "motivo": f"{etiqueta.lower()} nativo de la posición {lado}",
                    "se_cancela": "al cerrarse la posición",
                })
        return filas
    except Exception:
        logger.exception("no se pudieron leer los TP/SL de Bitunix para el panel")
        return []


# ── Historial ──────────────────────────────────────────────────────────────

def historial(limite: int = 300) -> List[Dict]:
    """
    Los trades cerrados, del más nuevo al más viejo.

    Incluye la señal completa en `detalle` para que la fila se pueda abrir
    sin otra llamada: el archivo entero pesa menos que una petición más, y
    así el detalle funciona aunque el bot esté caído.
    """
    cerrados = [t for t in _trades()
                if t.get("estado") in ("cerrado", "cancelado",
                                       "descartado_prueba")]

    def clave(t):
        return _parsear(t.get("cerrado_at")) or _parsear(t.get("abierto_at")) \
            or datetime.min.replace(tzinfo=timezone.utc)

    cerrados.sort(key=clave, reverse=True)
    out = []

    for t in cerrados[:limite]:
        ab, ce = _parsear(t.get("abierto_at")), _parsear(t.get("cerrado_at"))
        dur = round((ce - ab).total_seconds() / 3600, 2) if (ab and ce) else None

        entrada_plan = t.get("entry")
        entrada_real = t.get("entrada_real") or entrada_plan
        slip = None
        if entrada_plan and entrada_real and entrada_plan != entrada_real:
            bruto = (entrada_real - entrada_plan) / entrada_plan
            slip = round(100 * (bruto if t.get("side") == "long" else -bruto), 4)

        tr = t.get("trazabilidad") or {}
        sesgo = (tr.get("sesgo") or {}) if isinstance(tr.get("sesgo"), dict) else {}

        out.append({
            "id": t.get("order_link_id"),
            "abierto": _local(ab),
            "cerrado": _local(ce),
            "symbol": t.get("symbol"),
            "setup": t.get("setup"),
            "side": t.get("side"),
            "modo": t.get("modo"),
            "virtual": bool(t.get("virtual")),
            "variantes": t.get("variantes") or {},
            "entrada_planeada": _oculto(entrada_plan),
            "entrada_real": _oculto(entrada_real),
            "slippage_pct": slip,
            "salida": _oculto(t.get("salida")),
            "motivo_cierre": t.get("motivo_cierre"),
            "rr_planeado": t.get("rr_planeado"),
            "r_multiple": t.get("r_multiple"),
            "pnl_usd": t.get("pnl_usd"),
            "riesgo_usd": _oculto(t.get("riesgo_usd")),
            "duracion_horas": dur,
            # Lo que el bot ya guardaba del dimensionamiento y no se mostraba.
            "stop": _oculto(t.get("stop")),
            "objetivos": _oculto(t.get("targets")),
            "cantidad": _oculto(t.get("qty")),
            "nocional_usd": _oculto(t.get("notional_usd")),
            "margen_usd": _oculto(t.get("margen_usd")),
            "tipo_entrada": t.get("entry_type"),
            "config_version": t.get("config_version"),
            "model_version": t.get("model_version"),
            "detalle": {
                "atr": tr.get("atr"),
                "sesgo": tr.get("sesgo"),
                "sesgo_btc": tr.get("sesgo_btc"),
                "regimen_informe": tr.get("regimen_informe"),
                "nivel": _oculto(tr.get("nivel")),
                "nivel_medido": tr.get("nivel_medido"),
                "basis": tr.get("basis"),
                "correlacion_btc": tr.get("correlacion_btc"),
                "scorecard": tr.get("scorecard"),
                "confluencias": tr.get("confluencias"),
                "liquidez": tr.get("liquidez"),
                "libro_en_entrada": _oculto(tr.get("libro_en_entrada")),
                "tamano": tr.get("tamano"),
            },
        })
    return out


# ── Gráficos ───────────────────────────────────────────────────────────────

def series() -> Dict:
    """
    Las series para los gráficos: curva de equity, histograma y cortes.

    La curva va en R y en USD porque dicen cosas distintas: la de R mide el
    setup, la de USD mide la cuenta. Con margen fijo cada trade tiene su
    propio valor de R en USD, así que las dos curvas NO son la misma escalada
    — un trade de stop ancho mueve la de USD mucho más que la de R.
    """
    # Sólo trades que el bot ejecutó (LIVE, aunque sea en demo, y PAPER). Las virtuales son señales que no
    # tomó: no mueven la cuenta, y mezcladas daban -39,75 R cuando los trades reales iban en -0,58 R.
    # Las virtuales se comparan en su propio scorecard (variantes.tabla), que sí las necesita.
    cerrados = [t for t in _trades()
                if t.get("estado") == "cerrado" and t.get("r_multiple") is not None and _es_real(t)]
    cerrados.sort(key=lambda t: _parsear(t.get("cerrado_at"))
                  or datetime.min.replace(tzinfo=timezone.utc))

    curva, acum_r, acum_usd = [], 0.0, 0.0
    for t in cerrados:
        r = float(t["r_multiple"])
        pnl = t.get("pnl_usd")
        if pnl is None:
            riesgo = t.get("riesgo_usd")
            pnl = r * float(riesgo) if riesgo else 0.0
        acum_r += r
        acum_usd += float(pnl)
        curva.append({
            "t": _local(_parsear(t.get("cerrado_at"))),
            "r": round(acum_r, 3),
            "usd": round(acum_usd, 2),
            "symbol": t.get("symbol"),
        })

    # Histograma en cubetas de 0,5R. Los extremos se agrupan para que una
    # sola operación de +8R no estire el eje y aplaste el resto.
    cubetas: Dict[str, int] = defaultdict(int)
    for t in cerrados:
        r = float(t["r_multiple"])
        if r <= -2:
            cubetas["≤-2"] += 1
        elif r >= 4:
            cubetas["≥+4"] += 1
        else:
            piso = round(r * 2) / 2
            cubetas[f"{piso:+.1f}"] += 1

    def cortar(campo):
        g: Dict[str, List[float]] = defaultdict(list)
        for t in cerrados:
            clave = t.get(campo) or "?"
            g[str(clave)].append(float(t["r_multiple"]))
        return {
            k: {"n": len(v), "r_total": round(sum(v), 3),
                "r_medio": round(mean(v), 3),
                "acierto_pct": round(100 * sum(1 for x in v if x > 0) / len(v), 1)}
            for k, v in sorted(g.items())
        }

    por_variante: Dict[str, Dict] = {}
    for v in ("V1", "V2", "V3", "V4"):
        rs = [float(t["r_multiple"]) for t in cerrados
              if (t.get("variantes") or {}).get(v)]
        if rs:
            por_variante[v] = {
                "n": len(rs), "r_total": round(sum(rs), 3),
                "r_medio": round(mean(rs), 3),
                "acierto_pct": round(100 * sum(1 for x in rs if x > 0) / len(rs), 1),
            }

    # La cuenta hora a hora. El saldo en USDT es lo que hizo el bot (operaciones, comisiones, funding);
    # el equity total suma además BTC/ETH de la billetera demo, que se mueven con el precio.
    cuenta = []
    try:
        from . import pausas
        for r in pausas.historial():
            if r.get("usdt") is None:
                continue
            cuenta.append({"t": _local(_parsear(r.get("ts"))), "usdt": round(float(r["usdt"]), 2),
                           "equity_total": round(float(r.get("equity_total") or 0), 2)})
    except Exception as e:  # noqa: BLE001
        logger.warning(f"reporte · curva de la cuenta: {e!r}")

    return {
        "curva": curva,
        "cuenta": cuenta,
        "histograma": dict(sorted(cubetas.items(),
                                  key=lambda kv: (kv[0] == "≤-2" and -99)
                                  or (kv[0] == "≥+4" and 99)
                                  or float(kv[0]))),
        "por_setup": cortar("setup"),
        "por_symbol": cortar("symbol"),
        "por_lado": cortar("side"),
        "por_variante": por_variante,
    }


# ── Calidad de ejecución ───────────────────────────────────────────────────

def calidad_ejecucion() -> Dict:
    """
    Qué tan bien ejecuta el bot, independientemente de si acierta.

    Son dos cosas distintas y conviene no mezclarlas: una estrategia buena
    con ejecución mala pierde plata, y el scorecard no sabe distinguir una de
    otra. El slippage, los vencimientos y los stops faltantes son
    responsabilidad de la ejecución.

    `sin_sl_nativo` tiene que ser 0. Cualquier otro número es una posición
    apalancada sin pérdida máxima definida, y es la condición 7 del kill
    switch — si aparece acá y el bot no está frenado, hay un bug en el freno.
    """
    trades = _trades()

    slips_entrada = [t["slippage_entrada_pct"] for t in posiciones_vivas()
                     if t.get("slippage_entrada_pct") is not None]
    slips_hist = [h["slippage_pct"] for h in historial(500)
                  if h.get("slippage_pct") is not None]

    colocadas = [t for t in trades if t.get("modo") in ("LIVE",)]
    llenadas = [t for t in colocadas
                if t.get("estado") in ("abierto", "cerrado")]
    vencidas = [t for t in colocadas if t.get("estado") == "cancelado"]
    fallidas = [t for t in trades if t.get("estado") == "fallida"]

    vivas = posiciones_vivas()
    sin_sl = [p["symbol"] for p in vivas if not p.get("sl_nativo")]

    latencias = []
    try:
        from signals import salud
        est = json.loads((DATA_DIR / "bot_salud.json").read_text(encoding="utf-8"))
        if est.get("latencia_ms"):
            latencias.append(est["latencia_ms"])
    except Exception:  # noqa: BLE001
        pass

    total_ordenes = len(llenadas) + len(vencidas)
    return {
        "slippage_entrada_pct": {
            "mediana": round(median(slips_entrada + slips_hist), 4)
            if (slips_entrada + slips_hist) else None,
            "n": len(slips_entrada) + len(slips_hist),
        },
        "ordenes_limite": {
            "llenadas": len(llenadas),
            "vencidas": len(vencidas),
            "pct_llenadas": round(100 * len(llenadas) / total_ordenes, 1)
            if total_ordenes else None,
        },
        "fallidas": len(fallidas),
        "latencia_ms": latencias[0] if latencias else None,
        "sin_sl_nativo": len(sin_sl),
        "sin_sl_nativo_symbols": sin_sl,
        # La alerta roja. Se nombra explícito en el JSON para que la página no
        # tenga que inferirla de un conteo.
        "alerta_sl": bool(sin_sl),
    }


def completo() -> Dict:
    """Todo junto, para /api/bot-status.json."""
    partes: Dict = {"publico": PUBLICO}
    for nombre, fn in (
        ("resumen", resumen),
        ("posiciones", posiciones_vivas),
        ("pendientes", ordenes_pendientes),
        ("historial", historial),
        ("series", series),
        ("calidad", calidad_ejecucion),
    ):
        try:
            partes[nombre] = fn()
        except Exception as e:  # noqa: BLE001
            # Una parte que falla no tiene que vaciar la página: se reporta
            # el error en su lugar y el resto se sirve igual.
            logger.error(f"reporte · {nombre}: {e!r}")
            partes[nombre] = {"error": str(e)}
    return partes
