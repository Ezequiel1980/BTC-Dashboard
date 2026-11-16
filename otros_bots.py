#!/usr/bin/env python3
"""
otros_bots.py — el estado de los bots que NO operan en el exchange, para el panel del LIQ-Bot.

Publica `otros_bots.json` (nginx: /api/otros-bots.json). Cubre tres sistemas que corren en
paralelo, todos con R NETO (signals/costos_r.py), para que se lean con la misma vara que el bot:

  paper_ab         el seguidor original de los setups A y B (paper_state.json). Simula entradas y
                   salidas con velas; no manda órdenes.
  tendencia        las 3 mejores configuraciones de tendencia de la Fase 11, hacia adelante y sin
                   dinero (tendencia_sombra.py).
  sombra_volatiles las señales del motor sobre otras 10 monedas del mapa (lista elegida a mano el 24/10; Fase 9).

LA SOMBRA DE MONEDAS VOLÁTILES MUESTRA CADA OPERACIÓN, NUNCA UN PROMEDIO. Su preregistro dice que la
evaluación de reglas es una sola vez (≥ 250 señales, ≥ 45 días, desde 2027-01-15). A pedido del usuario
(2026-11-13) el panel sigue la evolución de cada operación virtual (sombra_seguimiento.py), pero no
calcula R medio, tasa de acierto ni curva acumulada: con pocas operaciones no dicen nada y son lo que
invita a ajustar reglas. Mirar cada operación no cambia las reglas ni la muestra de la evaluación.

    python3 otros_bots.py        escribe ~/liq-collector/otros_bots.json
"""

from __future__ import annotations

import json
import os
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
SOMBRA_DIR = Path(os.path.expanduser(os.environ.get("SOMBRA_DIR", "~/liq-sombra")))
ULTIMAS_OPERACIONES = 25
# Los trades del paper A/B anteriores a 2026-11-13 no guardaban el símbolo: el tracker sólo lee el mapa de BTC.
SYMBOL_LEGADO = "BTCUSDT"


def _ahora() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _leer_json(ruta: Path, defecto):
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return defecto


def _parsear(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    try:
        return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _metricas_r(rs: List[float], pesos: Optional[List[float]] = None) -> Dict:
    """R medio, acierto, profit factor y drawdown de una lista de resultados en R."""
    n = len(rs)
    if not n:
        return {"n": 0}
    pesos = pesos or [1.0] * n
    pond = [r * w for r, w in zip(rs, pesos)]
    ganadores = [r for r in pond if r > 0]
    perdedores = [r for r in pond if r < 0]
    acum = pico = peor = 0.0
    for r in pond:
        acum += r
        pico = max(pico, acum)
        peor = min(peor, acum - pico)
    return {
        "n": n,
        "ganadores": sum(1 for r in rs if r > 0),
        "perdedores": sum(1 for r in rs if r < 0),
        "acierto_pct": round(100 * sum(1 for r in rs if r > 0) / n, 1),
        "r_total": round(sum(pond), 2),
        "r_medio": round(sum(pond) / n, 3),
        "profit_factor": round(sum(ganadores) / abs(sum(perdedores)), 2) if perdedores else None,
        "drawdown_r": round(abs(peor), 2),
    }


# --- Paper A/B -----------------------------------------------------------------------

def paper_ab(estado: Dict, ahora: Optional[datetime] = None) -> Dict:
    """El seguidor original de A y B. Los totales ponderan por `size_weight` (B opera con la mitad)."""
    ahora = ahora or datetime.now(timezone.utc)
    cerrados = [t for t in estado.get("closed_trades") or [] if t.get("r_multiple") is not None]
    cerrados.sort(key=lambda t: t.get("exit_at") or "")
    rs = [float(t["r_multiple"]) for t in cerrados]
    pesos = [float(t.get("size_weight", 1.0)) for t in cerrados]

    por_setup = {}
    for setup in sorted({t.get("setup") or "?" for t in cerrados}):
        sel = [t for t in cerrados if (t.get("setup") or "?") == setup]
        por_setup[setup] = _metricas_r([float(t["r_multiple"]) for t in sel],
                                       [float(t.get("size_weight", 1.0)) for t in sel])

    desde = ahora - timedelta(days=7)
    semana = [t for t in cerrados if (_parsear(t.get("exit_at")) or ahora) >= desde]
    acum, curva = 0.0, []
    for t, w in zip(cerrados, pesos):
        acum += float(t["r_multiple"]) * w
        curva.append({"t": t.get("exit_at"), "r": round(acum, 3)})

    operaciones = []
    for t in reversed(cerrados[-ULTIMAS_OPERACIONES:]):
        operaciones.append({
            "symbol": t.get("symbol") or SYMBOL_LEGADO, "setup": t.get("setup"), "lado": t.get("direction"),
            "entrada": t.get("entry_price"), "salida": t.get("exit_price"),
            "motivo": t.get("exit_reason"), "r": t.get("r_multiple"), "r_bruto": t.get("r_bruto"),
            "peso": t.get("size_weight", 1.0), "rr_planeado": t.get("rr_planeado"),
            "abierto_at": t.get("entry_at"), "cerrado_at": t.get("exit_at"),
        })

    abiertas = []
    for clave, t in (estado.get("open") or {}).items():
        abiertas.append({"symbol": t.get("symbol") or SYMBOL_LEGADO, "setup": t.get("setup") or clave, "lado": t.get("direction"),
                         "entrada": t.get("entry_price"), "stop": t.get("stop"),
                         "objetivo": t.get("target") or t.get("t2") or t.get("t1"),
                         "t1_tomado": bool(t.get("t1_hit")), "abierto_at": t.get("entry_at")})

    return {
        "id": "paper_ab", "nombre": "Paper A/B (otra estrategia, histórico)", "estado": "activo",
        "dinero": "simulado",
        "descripcion": "OTRA ESTRATEGIA, no el bot: el paper A entra a mercado en el precio de la señal (el bot, con orden límite que vence a las 4 h), con stop de 1 ATR de 4h "
                       "y cierre por tiempo a las 48 h (el bot no tiene cierre por tiempo). Es el seguimiento histórico de los setups A (imán de liquidez) y B (reversión tras barrido) con velas de "
                       "15 min; ya no decide el gating (lo decide el scorecard v3, con el simulador del bot). No manda órdenes.",
        "resumen": _metricas_r(rs, pesos),
        "ultimos_7_dias": _metricas_r([float(t["r_multiple"]) for t in semana],
                                      [float(t.get("size_weight", 1.0)) for t in semana]),
        "por_setup": por_setup,
        "operaciones": operaciones, "abiertas": abiertas,
        "candidatas_b_esperando": len(estado.get("pending_b") or []),
        "curva_r": curva[-120:],
        "sin_convertir_a_neto": sum(1 for t in cerrados if t.get("r_definicion") != "neto"),
        "nota": "R neto de comisiones y deslizamiento, como los trades reales del LIQ-Bot. B opera con la "
                "mitad del tamaño, por eso sus R pesan la mitad en los totales.",
    }


# --- Tendencia (sombra) --------------------------------------------------------------

def _operaciones_de_tendencia(log: List[Dict]) -> List[Dict]:
    """Cada cambio de posición de cada config, a partir del registro diario."""
    ops: List[Dict] = []
    previo: Dict[str, Dict[str, float]] = {}
    for r in sorted(log, key=lambda x: (x["config"], x["fecha"])):
        p = previo.setdefault(r["config"], {"btc": 0.0, "eth": 0.0})
        for k in ("btc", "eth"):
            nuevo = float(r.get("pos_" + k) or 0.0)
            if abs(nuevo - p[k]) > 1e-9:
                ops.append({"fecha": r["fecha"], "config": r["config"], "activo": k.upper(),
                            "de": round(p[k], 2), "a": round(nuevo, 2), "precio": r.get("cierre_" + k)})
            p[k] = nuevo
    ops.sort(key=lambda o: o["fecha"], reverse=True)
    return ops[:ULTIMAS_OPERACIONES]


def tendencia(log: List[Dict], datos: Optional[Dict] = None, fb: Optional[Dict] = None,
              fe: Optional[Dict] = None) -> Dict:
    """
    Las 3 configs de tendencia. `datos`/`fb`/`fe` (cierres y funding) se pasan en los tests; en uso real
    los baja `construir()`. Sin precios sólo se muestra lo registrado.
    """
    import tendencia_sombra as TS
    import numpy as np

    out: Dict = {
        "id": "tendencia", "nombre": "Tendencia diaria (sombra)", "dinero": "ninguno",
        "descripcion": "Las 3 mejores configuraciones de tendencia de la ronda 1 (Donchian 20 y 55 días, y "
                       "retorno de 50 días), largo o fuera, con volatilidad objetivo, sobre BTC y ETH 50/50. "
                       "Se registra una posición por día, desde el 13/11/2026.",
        "primer_registro": "2026-11-13 00:12 UTC",
        "veredicto": "Sin veredicto hasta 180 días de datos (12/05/2027): con menos, el error del Sharpe es "
                     "mayor que el efecto que se busca.",
        "configs": [],
    }
    posiciones_hoy = {}
    if datos is not None:
        for cid in TS.CONFIGS:
            p = TS.posiciones_de(cid, datos)
            posiciones_hoy[cid] = {"btc": round(float(p["btc"][-1]), 2), "eth": round(float(p["eth"][-1]), 2)}
        out["ultimo_cierre"] = TS._fecha(int(datos["dias"][-1])).isoformat()

    if not log:
        out["estado"] = "esperando_primer_dato"
        for cid in TS.CONFIGS:
            out["configs"].append({"id": cid, "dias": 0, "posicion_hoy": posiciones_hoy.get(cid)})
        out["operaciones"] = []
        return out

    out["estado"] = "registrando"
    out["operaciones"] = _operaciones_de_tendencia(log)
    for cid in TS.CONFIGS:
        fila: Dict = {"id": cid, "dias": 0, "posicion_hoy": posiciones_hoy.get(cid)}
        if datos is not None and fb is not None and fe is not None:
            rr = TS.retornos_registrados(log, cid, datos, fb, fe)
            r = rr["r"]
            if len(r):
                bh = TS.referencia_bh(datos, rr["fechas"][0], len(r))
                eq = np.cumprod(1.0 + r)
                fila.update({
                    "dias": int(len(r)),
                    "retorno_pct": round(100 * float(eq[-1] - 1.0), 2),
                    "drawdown_pct": round(100 * TS.T.max_drawdown(r), 2),
                    "referencia_bh_pct": round(100 * float(np.prod(1.0 + bh) - 1.0), 2) if len(bh) else None,
                    "referencia_bh_dd_pct": round(100 * TS.T.max_drawdown(bh), 2) if len(bh) else None,
                    "curva": [{"t": f.isoformat(), "pct": round(100 * float(e - 1.0), 2)}
                              for f, e in zip(rr["fechas"], eq)][-120:],
                })
        out["configs"].append(fila)
    return out


# --- Sombra de monedas volátiles ---------------------------------------------------------

def sombra_volatiles(filas: List[Dict], ultima_corrida: Optional[str] = None, velas_fn=None,
                     ahora: Optional[int] = None) -> Dict:
    """Conteos, últimas señales y el seguimiento de cada operación virtual (sin promedios: ver el docstring)."""
    import sombra_evaluar as SE

    ex = SE.extraer(filas, SE.SOMBRA_SIMBOLOS)
    validas = ex["senales"]
    operaciones, operaciones_error = None, None
    ahora_s = ahora or int(datetime.now(timezone.utc).timestamp())
    velas_por_sym: Dict[str, list] = {}
    if velas_fn is not None and validas:
        try:
            import sombra_seguimiento as SS
            por_sym: Dict[str, List[Dict]] = {}
            for sg in validas:
                por_sym.setdefault(sg["symbol"], []).append(sg)
            velas_por_sym = velas_fn(por_sym, ahora_s)
            operaciones = SS.seguir_todas(validas, velas_por_sym, ahora_s, SE._costos)[:ULTIMAS_OPERACIONES]
        except Exception as e:  # noqa: BLE001 — sin velas (red caída) se muestran las señales igual
            operaciones_error = f"no se pudieron bajar las velas: {e}"
            print(f"sombra volátiles · seguimiento: {e}", file=sys.stderr)
    # Enmienda 1 a la Fase 9 (2026-11-16): la unidad de evaluación es el EVENTO (ver docs/INVESTIGACION_ESTRATEGIAS.md). Sólo conteos y la tasa de
    # llenado, que depende de precios y tiempos: ningún resultado.
    evs = SE.eventos(validas, velas_por_sym, ahora_s)
    res_ev = SE.resumen_eventos(evs)
    deciden = SE.aplicar_tope([e for e in evs if e["llenado"] is True])["deciden"]
    dias_ev = {datetime.fromtimestamp(e["t0"], timezone.utc).strftime("%Y-%m-%d") for e in deciden}
    antes = [f for f in filas if (_parsear(f.get("ts")) or datetime.now(timezone.utc)).timestamp() < SE.INICIO]
    por_simbolo = Counter(s["symbol"] for s in validas)

    vistos, ultimas = set(), []
    for f in sorted(filas, key=lambda x: x.get("ts") or "", reverse=True):
        clave = (f.get("symbol"), f.get("side"), round(float(f.get("entry") or 0), 4))
        if clave in vistos:
            continue
        vistos.add(clave)
        ultimas.append({
            "symbol": f.get("symbol"), "lado": f.get("side"), "entrada": f.get("entry"), "stop": f.get("stop"),
            "objetivo": (f.get("targets") or [None])[0], "rr": f.get("rr"), "ts": f.get("ts"),
            "cuenta": (_parsear(f.get("ts")) is not None and _parsear(f.get("ts")).timestamp() >= SE.INICIO),
            "rechazos": (f.get("rechazos") or [])[:2],
        })
        if len(ultimas) >= 12:
            break

    return {
        "id": "sombra_volatiles", "nombre": "Sombra de otras 10 monedas del mapa", "estado": "recolectando",
        "dinero": "ninguno",
        "descripcion": "El mismo motor de señales del LIQ-Bot corre sobre AAVE, ARB, BNB, HYPE, NEAR, RUNE, SOL, "
                       "XAUT, XRP y ZEC (las otras diez de la lista del mapa, elegida a mano el 24/10), sin credenciales "
                       "ni órdenes. No son las \"más volátiles\": XAUT es la de menor volatilidad. Sirve para juntar una "
                       "muestra más grande y probar reglas de salida con costos ajustados a cada moneda. Mide señales, "
                       "no una cartera: no replica el tope de 2 posiciones ni el de correlación del bot real.",
        "senales_validas_para_evaluar": len(validas),
        "por_simbolo": dict(por_simbolo.most_common()),
        # Un evento junta las re-emisiones de la misma oportunidad (el motor corre cada 15 min); es la unidad de evaluación.
        "eventos": res_ev["total"],
        "eventos_por_simbolo": res_ev["por_simbolo"],
        "eventos_que_deciden": len(deciden),
        "dias_con_eventos_llenados": len(dias_ev),
        "filas_antes_de_empezar": len(antes),
        "excluidas_por_liquidez": ex["excluidas_liquidez"],
        "ultima_corrida": ultima_corrida,
        "ultimas_senales": ultimas,
        "operaciones": operaciones,
        "operaciones_error": operaciones_error,
        "sin_promedios": True,
        "veredicto": "Acá se sigue cada operación virtual con la regla actual del bot y costos ajustados a la "
                     "volatilidad. No hay promedios a propósito: con pocas operaciones no significan nada y "
                     "empujan a cambiar reglas. La evaluación de las reglas sigue siendo UNA sola vez (preregistro "
                     f"Fase 9 y su Enmienda 1): al menos {SE.EVENTOS_MIN} eventos llenados (máximo {SE.TOPE_POR_MONEDA} por moneda), "
                     f"{SE.DIAS_MIN} días distintos y no antes del {SE.FECHA_MIN:%d/%m/%Y}.",
        "requisitos": {"eventos": SE.EVENTOS_MIN, "tope_por_moneda": SE.TOPE_POR_MONEDA, "dias": SE.DIAS_MIN,
                       "fecha": f"{SE.FECHA_MIN:%Y-%m-%d}"},
        "cuentan_desde": "2026-11-13",
    }


def carry_cruzado(log: List[Dict], hoy: Optional[date] = None) -> Dict:
    """
    El carry cruzado (C7 y C30), Fase 12b. Muestra qué se registró y cuándo se evalúa; resultados no hay
    hasta que cierre la primera semana, y el veredicto es a las 26 semanas (preregistro).
    """
    import carry_sombra as CS

    hoy = hoy or datetime.now(timezone.utc).date()
    semanas = sorted(log, key=lambda r: r["fecha"])
    ultima = semanas[-1] if semanas else None
    cerradas = sum(1 for r in semanas if date.fromisoformat(r["fecha"]) + timedelta(days=7) < hoy)
    return {
        "id": "carry_cruzado", "nombre": "Carry cruzado (sombra)", "dinero": "ninguno",
        "estado": "registrando" if semanas else f"esperando el primer domingo ({CS.PRIMERA_FECHA})",
        "descripcion": "Cada domingo se ordenan los 20 perpetuos de mayor volumen por su funding de los últimos 7 y 30 días: "
                       "largo en los 4 de funding más bajo y corto en los 4 de funding más alto, neutral al mercado. "
                       "Es una hipótesis que en el desarrollo (2021-2024) rindió casi todo en 2021: sólo cuenta lo que pase desde ahora.",
        "primera_fecha": str(CS.PRIMERA_FECHA), "semanas_registradas": len(semanas), "semanas_cerradas": cerradas,
        "semanas_para_veredicto": CS.SEMANAS_MIN_VEREDICTO,
        "veredicto_desde": str(CS.PRIMERA_FECHA + timedelta(days=7 * CS.SEMANAS_MIN_VEREDICTO)),
        "ultima_semana": None if not ultima else {
            "fecha": ultima["fecha"],
            "universo": len(ultima.get("universo") or []),
            "configs": {c: {"largo": sorted(s for s, w in (ultima["pesos"].get(c) or {}).items() if w > 0),
                            "corto": sorted(s for s, w in (ultima["pesos"].get(c) or {}).items() if w < 0)}
                        for c in CS.CONFIGS}},
        "criterios": ["drawdown máximo ≤ 35%", "Sharpe neto > 0", "Sharpe > 0 con costos ×3 y funding ×0,5"],
        "veredicto": "Sin resultados todavía: el preregistro (Fase 12b) pide 26 semanas cerradas y de nuevo a las 52. "
                     "En 26 semanas el error del Sharpe es del orden de ±2: sirve para ver si pierde plata, no para confirmar un 1,2.",
    }


def calendario() -> List[Dict]:
    """Cuándo se mira cada cosa, derivado de las constantes de cada preregistro (no de fechas sueltas)."""
    import carry_sombra as CS
    import h72_sombra as H72
    import sombra_evaluar as SE
    import tendencia_sombra as TS

    return sorted([
        {"fecha": f"{SE.FECHA_MIN:%Y-%m-%d}", "bot": "sombra_volatiles",
         "que": f"Sombra de otras 10 monedas: evaluación ÚNICA de las reglas de salida (≥ {SE.EVENTOS_MIN} eventos llenados y {SE.DIAS_MIN} días distintos)"},
        {"fecha": f"{H72.FECHA_MIN:%Y-%m-%d}", "bot": "h72",
         "que": f"Fase 16, sombra H72 (stop por MAE, objetivo en el pool, salida a 72 h): evaluación ÚNICA con ≥ {H72.EVENTOS_MIN} eventos llenados, "
                f"≥ {H72.DIAS_MIN} días y ≥ {H72.LADO_MIN} por lado para un veredicto general. Corre desde el 17/11, con control emparejado; la reserva no se abre"},
        {"fecha": str(TS.PRIMERA_FECHA + timedelta(days=1 + TS.DIAS_MIN_VEREDICTO)), "bot": "tendencia",
         "que": f"Sombra de tendencia: primera evaluación a {TS.DIAS_MIN_VEREDICTO} días (y otra a los 365)"},
        {"fecha": str(CS.PRIMERA_FECHA + timedelta(days=7 * CS.SEMANAS_MIN_VEREDICTO)), "bot": "carry_cruzado",
         "que": f"Carry cruzado: primera evaluación a {CS.SEMANAS_MIN_VEREDICTO} semanas (y otra a las 52)"},
    ], key=lambda x: x["fecha"])


# --- Todo junto --------------------------------------------------------------------

def armar(con_red: bool = True) -> Dict:
    bots: List[Dict] = []
    bots.append(paper_ab(_leer_json(DATA_DIR / "paper_state.json", {})))

    datos = fb = fe = None
    log: List[Dict] = []
    try:
        import tendencia_sombra as TS
        log = TS.leer_log(SOMBRA_DIR / "tendencia_posiciones.jsonl")
        if con_red:
            datos = TS._datos_en_vivo()
            if log:
                fb, fe = TS.funding_desde("BTCUSDT", TS.PRIMERA_FECHA), TS.funding_desde("ETHUSDT", TS.PRIMERA_FECHA)
    except Exception as e:  # noqa: BLE001 — sin red se muestra lo registrado
        bots_error = f"tendencia: {e}"
        datos = fb = fe = None
        print(bots_error, file=sys.stderr)
    bots.append(tendencia(log, datos, fb, fe))

    try:
        import sombra_evaluar as SE
        filas = SE.cargar_filas([SOMBRA_DIR / "sombra_archivo.jsonl"])
        corrida = (_leer_json(SOMBRA_DIR / "bot_signals.json", {}) or {}).get("generado_at")
        bots.append(sombra_volatiles(filas, corrida, velas_fn=SE.velas_de if con_red else None))
    except Exception as e:  # noqa: BLE001
        print(f"sombra volátiles: {e}", file=sys.stderr)

    try:
        import carry_sombra as CS
        bots.append(carry_cruzado(CS.leer_log(SOMBRA_DIR / "carry_posiciones.jsonl")))
    except Exception as e:  # noqa: BLE001
        print(f"carry cruzado: {e}", file=sys.stderr)

    try:
        cal = calendario()
    except Exception as e:  # noqa: BLE001
        print(f"calendario: {e}", file=sys.stderr)
        cal = []

    return {"generado_at": _ahora(), "bots": bots, "calendario": cal,
            "aclaracion": "Ninguno de estos bots opera en el exchange. Miden estrategias con las mismas reglas "
                          "de R neto que el LIQ-Bot (comisiones y deslizamiento incluidos)."}


def main() -> int:
    doc = armar()
    ruta = DATA_DIR / "otros_bots.json"
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, ruta)
    os.chmod(ruta, 0o644)
    print(f"{doc['generado_at']} publicado {ruta} ({len(doc['bots'])} bots)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
