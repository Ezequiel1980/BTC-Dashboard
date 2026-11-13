#!/usr/bin/env python3
"""
otros_bots.py — el estado de los bots que NO operan en el exchange, para el panel del LIQ-Bot.

Publica `otros_bots.json` (nginx: /api/otros-bots.json). Cubre tres sistemas que corren en
paralelo, todos con R NETO (signals/costos_r.py), para que se lean con la misma vara que el bot:

  paper_ab         el seguidor original de los setups A y B (paper_state.json). Simula entradas y
                   salidas con velas; no manda órdenes.
  tendencia        las 3 mejores configuraciones de tendencia de la Fase 11, hacia adelante y sin
                   dinero (tendencia_sombra.py).
  sombra_volatiles las señales del motor sobre 10 monedas más volátiles (Fase 9).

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
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
SOMBRA_DIR = Path(os.path.expanduser(os.environ.get("SOMBRA_DIR", "~/liq-sombra")))
ULTIMAS_OPERACIONES = 25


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
            "setup": t.get("setup"), "lado": t.get("direction"),
            "entrada": t.get("entry_price"), "salida": t.get("exit_price"),
            "motivo": t.get("exit_reason"), "r": t.get("r_multiple"), "r_bruto": t.get("r_bruto"),
            "peso": t.get("size_weight", 1.0), "rr_planeado": t.get("rr_planeado"),
            "abierto_at": t.get("entry_at"), "cerrado_at": t.get("exit_at"),
        })

    abiertas = []
    for clave, t in (estado.get("open") or {}).items():
        abiertas.append({"setup": t.get("setup") or clave, "lado": t.get("direction"),
                         "entrada": t.get("entry_price"), "stop": t.get("stop"),
                         "objetivo": t.get("target") or t.get("t2") or t.get("t1"),
                         "t1_tomado": bool(t.get("t1_hit")), "abierto_at": t.get("entry_at")})

    return {
        "id": "paper_ab", "nombre": "Paper A/B (seguidor original)", "estado": "activo",
        "dinero": "simulado",
        "descripcion": "Simula los setups A (imán de liquidez) y B (reversión tras barrido) con velas de 15 min. "
                       "No manda órdenes: mide qué habría pasado.",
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
    if velas_fn is not None and validas:
        try:
            import sombra_seguimiento as SS
            ahora_s = ahora or int(datetime.now(timezone.utc).timestamp())
            por_sym: Dict[str, List[Dict]] = {}
            for sg in validas:
                por_sym.setdefault(sg["symbol"], []).append(sg)
            operaciones = SS.seguir_todas(validas, velas_fn(por_sym, ahora_s), ahora_s, SE._costos)[:ULTIMAS_OPERACIONES]
        except Exception as e:  # noqa: BLE001 — sin velas (red caída) se muestran las señales igual
            operaciones_error = f"no se pudieron bajar las velas: {e}"
            print(f"sombra volátiles · seguimiento: {e}", file=sys.stderr)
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
        "id": "sombra_volatiles", "nombre": "Sombra de monedas volátiles", "estado": "recolectando",
        "dinero": "ninguno",
        "descripcion": "El mismo motor de señales del LIQ-Bot corre sobre AAVE, ARB, BNB, HYPE, NEAR, RUNE, SOL, "
                       "XAUT, XRP y ZEC, sin credenciales ni órdenes. Sirve para juntar una muestra más grande "
                       "de señales y probar reglas de salida con costos ajustados a la volatilidad.",
        "senales_validas_para_evaluar": len(validas),
        "por_simbolo": dict(por_simbolo.most_common()),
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
                     f"Fase 9): al menos {SE.SENALES_MIN} señales, {SE.DIAS_MIN} días distintos y no antes del "
                     f"{SE.FECHA_MIN:%d/%m/%Y}.",
        "requisitos": {"senales": SE.SENALES_MIN, "dias": SE.DIAS_MIN, "fecha": f"{SE.FECHA_MIN:%Y-%m-%d}"},
        "cuentan_desde": "2026-11-13",
    }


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

    return {"generado_at": _ahora(), "bots": bots,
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
