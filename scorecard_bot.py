#!/usr/bin/env python3
"""
scorecard_bot.py — el scorecard v3: mide lo que hace el bot LIVE (simulador único `bot_sim.py`), con el EVENTO como unidad.
Preregistro: docs/INVESTIGACION_ESTRATEGIAS.md ("Scorecard v3", 2026-11-16), commiteado ANTES de recalcular.

    python3 scorecard_bot.py            # escribe ~/liq-collector/scorecard_bot.json (cron cada 30 min)

El gating (`execution/modos.puede_ir_live`) lee ese archivo para los setups A y B. **Sólo cuentan los eventos posteriores a `CORTE`** (el instante del commit del
preregistro); los anteriores se muestran aparte como "referencia, no decide". El paper A/B (`signal_tracker.py`) es otra estrategia: se copia al archivo, rotulado, sólo para verlo al lado.
"""

from __future__ import annotations

import glob
import json
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

import bot_sim as B
import gestion_salidas_test as G
import signal_scorecard as SC
import sombra_evaluar as S

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
SALIDA = DATA_DIR / "scorecard_bot.json"
CACHE = DATA_DIR / "cache_scorecard"

# El instante del commit del preregistro (5cb2838, 2026-11-16 14:50:20 UTC). Sólo los eventos con t0 POSTERIOR cuentan para el gating.
CORTE = 1794840620
SIMBOLOS = ("BTCUSDT", "ETHUSDT")                       # lo que opera el bot
SETUP = "A"                                            # el B está apagado: no genera señales
DESDE_REFERENCIA = int(datetime(2026, 10, 17, tzinfo=timezone.utc).timestamp())

ROTULO_PAPER = ("Otra estrategia (histórico): el paper A entra a mercado, con stop de 1 ATR de 4h y cierre por tiempo a las 48 h. "
                "No es el Setup A del bot y no decide nada.")


# --- Señales y eventos -------------------------------------------------------------------------------------------

def senales(filas: Sequence[Dict]) -> List[Dict]:
    """Extracción de la Fase 8 + filtro de liquidez de la Fase 9, sobre BTC y ETH."""
    desde = [f for f in filas if f.get("symbol") in SIMBOLOS and G._ts(f["ts"]) >= DESDE_REFERENCIA
             and not any(str(r).startswith("liquidez") for r in f.get("rechazos") or [])]
    return G.extraer_senales(desde, list(SIMBOLOS))


def eventos(sgs: Sequence[Dict], velas_por_simbolo: Dict[str, list], ahora: int) -> List[Dict]:
    """
    La unidad es el evento (Enmienda 1 de la Fase 9). La primera señal abre el evento y sólo ella se simula con `bot_sim`; las siguientes, mientras está abierto, son
    re-emisiones. Sin llenado en 4 h termina y la moneda/lado queda libre. Con llenado **ocupa hasta que la simulación lo cierra** (el bot LIVE no tiene cierre por tiempo y no
    apila); si sigue abierta, queda PENDIENTE (no cuenta) y bloquea nuevas señales del mismo lado.
    """
    por: Dict[tuple, List[Dict]] = defaultdict(list)
    for sg in sgs:
        por[(sg["symbol"], sg["side"])].append(sg)
    out: List[Dict] = []
    for (sym, lado), lista in sorted(por.items()):
        actual: Optional[Dict] = None
        for sg in sorted(lista, key=lambda x: x["ts"]):
            if actual is not None and sg["ts"] < actual["fin"]:
                actual["reemisiones"] += 1
                continue
            sim = B.simular(sg, velas_por_simbolo.get(sym, []), ahora)
            est = sim["estado"]
            if est == "cerrada":
                fin = sim["t_exit"] + B.PASO_S
            elif est == "abierta":
                fin = float("inf")
            else:
                fin = sg["ts"] + B.VALIDEZ_H * 3600
            actual = {**sg, "t0": sg["ts"], "estado": est, "fin": fin, "reemisiones": 0, "sim": sim}
            out.append(actual)
    return sorted(out, key=lambda e: e["t0"])


def _evento_para_scorecard(e: Dict) -> Dict:
    r = e["sim"]["r_neto"]
    dist_stop = abs(e["entry"] - e["stop"])
    k = abs(e["target"] - e["entry"]) / dist_stop if dist_stop else None
    c = e["sim"]["costo_comisiones_r"] + (0.03 if e["sim"]["salida"] == "stop" else 0.0)
    return {"acierto": r > 0, "direccion": e["side"], "fecha": datetime.fromtimestamp(e["t0"], timezone.utc).strftime("%Y-%m-%d"),
            "r": r, "k": k, "c": c}


def resumen(evs: Sequence[Dict]) -> Dict:
    """Conteos y el veredicto por expectativa en R neto > 0 (scorecard v2) sobre los eventos CERRADOS. Los pendientes no cuentan."""
    cerrados = [e for e in evs if e["estado"] == "cerrada"]
    llenados = [e for e in evs if e["estado"] in ("cerrada", "abierta")]
    pendientes = [e for e in evs if e["estado"] in ("abierta", "pendiente_entrada", "sin_velas")]
    out = {"eventos": len(evs), "llenados": len(llenados), "no_llenados": sum(1 for e in evs if e["estado"] == "no_llenada"),
           "pendientes": len(pendientes), "cerrados": len(cerrados), "reemisiones": sum(e["reemisiones"] for e in evs)}
    v = SC.evaluar_expectativa([_evento_para_scorecard(e) for e in cerrados], nombre=f"Setup {SETUP} (eventos, simulador del bot)", por_regimen=False)
    out.update({k: v.get(k) for k in ("n", "n_efectivo", "aciertos", "acierto", "expectativa_r", "p_valor", "veredicto", "motivo",
                                       "acierto_equilibrio", "k_medio", "costo_medio_r", "criterio")})
    out["n"] = v.get("n", 0)
    return out


def calcular(filas: Sequence[Dict], velas_por_simbolo: Dict[str, list], ahora: int, paper: Optional[Dict] = None) -> Dict:
    evs = eventos(senales(filas), velas_por_simbolo, ahora)
    decide = [e for e in evs if e["t0"] > CORTE]
    referencia = [e for e in evs if e["t0"] <= CORTE]
    sd = resumen(decide)
    doc = {
        "generado_at": datetime.fromtimestamp(ahora, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "preregistro": "docs/INVESTIGACION_ESTRATEGIAS.md · Scorecard v3 (2026-11-16)",
        "simulador": "bot_sim.py: límite 4 h, llena sólo si atraviesa, stop primero, sin cierre por tiempo, R neto del bot; velas de 1 min de Bybit",
        "corte_gating": datetime.fromtimestamp(CORTE, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "decide": sd,
        "referencia": {**resumen(referencia), "nota": "Referencia, no decide: son los eventos anteriores al preregistro."},
        # El formato que lee el gating (`modos.puede_ir_live`) y el traspaso al panel: por setup. El B está apagado: sin señales, sin evidencia.
        "veredictos": {SETUP: sd, "B": {"n": 0, "n_efectivo": 0, "veredicto": "sin_evidencia", "motivo": "el Setup B está apagado: no genera señales"}},
        "viejo_paper": {"rotulo": ROTULO_PAPER, **{k: paper.get(k) for k in ("A", "B")}} if paper else {"rotulo": ROTULO_PAPER},
    }
    return doc


# --- Velas de 1 minuto con caché ---------------------------------------------------------------------------------

def velas_1m(symbol: str, desde: int, ahora: int, bajar: Optional[Callable] = None) -> List[List[float]]:
    """Velas de 1 min de Bybit con caché en disco: la primera vez baja todo, después sólo lo nuevo."""
    if bajar is None:
        from validar_simulador_bot import velas_bybit as bajar
    CACHE.mkdir(parents=True, exist_ok=True)
    ruta = CACHE / f"velas1m_{symbol}.json"
    velas: List[List[float]] = []
    try:
        velas = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        velas = []
    if velas and velas[0][0] <= desde + 120:
        ini = velas[-1][0] - 180                    # las últimas velas se vuelven a pedir (la última estaba en curso)
    else:
        velas, ini = [], desde
    nuevas = bajar(symbol, ini, ahora)
    por_t = {int(v[0]): v for v in velas}
    for v in nuevas:
        por_t[int(v[0])] = v
    velas = [por_t[t] for t in sorted(por_t)]
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(velas), encoding="utf-8")
    os.replace(tmp, ruta)
    return velas


def _leer(ruta: Path, defecto):
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defecto


def main() -> int:
    ahora = int(time.time())
    real = Path(os.path.expanduser("~/liq-collector/bot_decisiones.jsonl"))
    arch = [Path(p) for p in sorted(glob.glob(os.path.expanduser("~/liq-archivo/bot_decisiones_*.jsonl.gz")))]
    filas = S.cargar_filas([real] + arch)
    sgs = senales(filas)
    velas: Dict[str, list] = {}
    for sym in SIMBOLOS:
        ts = [s["ts"] for s in sgs if s["symbol"] == sym]
        if ts:
            velas[sym] = velas_1m(sym, min(ts) - 600, ahora)
    paper = (_leer(DATA_DIR / "paper_trades.json", {}).get("veredictos") or {})
    doc = calcular(filas, velas, ahora, paper)
    tmp = SALIDA.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    os.replace(tmp, SALIDA)
    d, r = doc["decide"], doc["referencia"]
    print(f"decide (desde {doc['corte_gating']}): {d['eventos']} eventos, {d['llenados']} llenados, {d['pendientes']} pendientes, n efectivo {d.get('n_efectivo')}, {d.get('veredicto')}")
    print(f"referencia: {r['eventos']} eventos, {r['cerrados']} cerrados, n efectivo {r.get('n_efectivo')}, {r.get('veredicto')} (no decide)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
