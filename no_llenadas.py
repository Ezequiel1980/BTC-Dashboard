#!/usr/bin/env python3
"""
no_llenadas.py — Fase 16, parte A: señales que NO se llenaron, con su resultado hipotético. Sólo agrega; NO cambia el paper ni el bot.

Por qué: una orden límite se llena cuando el precio viene en contra y no se llena cuando la señal funciona de una. El paper simulado y la tasa
de aciertos no ven ese sesgo. Acá se registra, para cada señal que el bot dejó vencer sin llenarse, qué habría pasado entrando A MERCADO en la apertura
de la vela siguiente a la señal con el mismo stop y objetivo (en niveles), con la regla actual (B0), 72 h y los costos de la Fase 9. Y para el Setup B del
paper (que no es una orden límite sino una confirmación), se anotan las confirmaciones pendientes que vencen sin confirmar.

    python3 no_llenadas.py registrar     # cron: agrega lo nuevo a investigacion/no_llenadas.jsonl
    python3 no_llenadas.py tasas         # tasa de llenado por setup

Fuentes (sólo lectura): bot_trades.json (el bot real y sus virtuales) y paper_state.json (paper A/B), en LIQ_DATA_DIR.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import gestion_salidas_test as G

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
DIR_INV = Path(__file__).resolve().parent / "investigacion"
REGISTRO = DIR_INV / "no_llenadas.jsonl"
SNAP_PENDIENTES = DIR_INV / "no_llenadas_pendientes_b.json"


def _ts(s: Optional[str]) -> Optional[int]:
    if not s:
        return None
    try:
        return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())
    except ValueError:
        return None


def hipotetico_a_mercado(senal: Dict, velas: Sequence[Sequence[float]], ahora: int) -> Dict:
    """
    ¿Qué habría pasado entrando a mercado en la apertura de la primera vela desde `ts`, con el mismo stop y objetivo? Resultado en R neto con la
    regla actual del bot (B0), 72 h, costos de la Fase 9 (la entrada a mercado paga taker en vez de maker: se suman 3,5 pb).
    """
    cerradas = [v for v in velas if v[0] + G.PASO_S <= ahora]
    desde = next((i for i, v in enumerate(cerradas) if v[0] >= senal["ts"]), None)
    if desde is None:
        return {"estado": "sin_velas"}
    v0 = cerradas[desde]
    lado = 1 if senal["side"] == "long" else -1
    e = v0[1]
    if not ((senal["target"] - e) * lado > 0 and (e - senal["stop"]) * lado > 0):
        return {"estado": "invalida", "motivo": "al abrir la vela el precio ya estaba más allá del stop o del objetivo", "entrada_mercado": e}
    if len(cerradas) - desde < G.HORIZONTE_H * 3600 // G.PASO_S:
        return {"estado": "en_curso", "entrada_mercado": e}
    sg = {"symbol": senal["symbol"], "side": senal["side"], "ts": v0[0], "entry": e, "stop": senal["stop"], "target": senal["target"]}
    # rr_min=0: acá se mide qué pasó, no si la regla del bot habría tomado la entrada a mercado (con el precio donde estaba, el R:R puede ser menor a 3).
    res = G.simular(sg, cerradas[desde:], "B0", extra_salida_pb=0.0, extra_stop_pb=0.0, rr_min=0.0)
    rr_mercado = round(abs(senal["target"] - e) / abs(e - senal["stop"]), 2)
    if not res["llenado"]:
        return {"estado": "no_opera", "motivo": res["motivo"], "entrada_mercado": e, "rr_a_mercado": rr_mercado}
    d = res["riesgo_pct"]
    return {"estado": "resuelta", "entrada_mercado": e, "rr_a_mercado": rr_mercado, "tomable_por_la_regla_del_bot": rr_mercado >= G.RR_MIN,
            "r_hipotetico": round(res["r"] - (3.5 / 1e4) / d, 3), "salida": res["motivo"]}


def no_llenadas_del_bot(trades: Sequence[Dict]) -> List[Dict]:
    """Las órdenes del bot (reales y virtuales) que vencieron o se cancelaron sin llenarse."""
    out = []
    for t in trades:
        if t.get("estado") != "cancelado" or not t.get("targets") or t.get("entry") is None:
            continue
        ts = _ts(t.get("abierto_at"))
        if ts is None:
            continue
        out.append({"fuente": "bot", "modo": t.get("modo"), "setup": t.get("setup"), "symbol": t["symbol"], "side": t["side"], "ts": ts,
                    "entry": float(t["entry"]), "stop": float(t["stop"]), "target": float(t["targets"][0]),
                    "motivo_cierre": t.get("motivo_cierre")})
    return out


def pendientes_b_vencidos(estado_paper: Dict, snapshot_previo: List[Dict], ahora: int) -> Dict:
    """
    Compara las confirmaciones pendientes del Setup B del paper con la foto anterior: las que desaparecieron sin que el paper abriera un B son
    confirmaciones que VENCIERON. (El paper las descarta y sólo lo deja en el log.) Devuelve {"vencidas": [...], "foto": [...]}.
    """
    actuales = estado_paper.get("pending_b") or []
    clave = lambda p: (p.get("side"), p.get("liq_price"), p.get("detected_at"))
    claves_act = {clave(p) for p in actuales}
    abiertas_b = [estado_paper.get("open", {}).get("B")] + [t for t in estado_paper.get("closed_trades", []) if t.get("setup") == "B"]
    entradas_b = {(t.get("context") or {}).get("liq_price") for t in abiertas_b if t}
    vencidas = []
    for p in snapshot_previo:
        if clave(p) in claves_act:
            continue
        if p.get("liq_price") in entradas_b:
            continue                                    # confirmó: abrió un B con ese nivel
        vencidas.append({"fuente": "paper", "setup": "B", "symbol": p.get("symbol", "BTCUSDT"), "side": p.get("side"),
                         "detectado": p.get("detected_at"), "liq_price": p.get("liq_price"), "ts": _ts(p.get("detected_at")) or ahora,
                         "estado": "no_confirmada", "resultado_hipotetico": None,
                         "motivo": "el Setup B entra al confirmar; sin confirmación no hay entrada, stop ni objetivo: no hay resultado calculable"})
    return {"vencidas": vencidas, "foto": [{k: p.get(k) for k in ("side", "liq_price", "detected_at", "confirm_by")} for p in actuales]}


def tasas(trades: Sequence[Dict], estado_paper: Dict, vencidas_b: int) -> Dict:
    """Tasa de llenado por setup. Sólo conteos."""
    por: Dict[str, Dict[str, int]] = {}
    for t in trades:
        if t.get("modo") not in ("LIVE", "VIRTUAL", "PAPER"):
            continue
        s = por.setdefault(f"{t.get('setup')} (bot, {t.get('modo')})", {"llenadas": 0, "no_llenadas": 0})
        if t.get("estado") in ("cerrado", "abierto", "abierto_paper"):
            s["llenadas"] += 1
        elif t.get("estado") == "cancelado":
            s["no_llenadas"] += 1
    paper_b = [t for t in estado_paper.get("closed_trades", []) if t.get("setup") == "B"] + [estado_paper.get("open", {}).get("B")]
    confirmadas = sum(1 for t in paper_b if t)
    por["B (paper, confirmación)"] = {"llenadas": confirmadas, "no_llenadas": vencidas_b}
    por["A (paper)"] = {"llenadas": sum(1 for t in estado_paper.get("closed_trades", []) if t.get("setup") == "A") + (1 if estado_paper.get("open", {}).get("A") else 0),
                        "no_llenadas": 0}
    for v in por.values():
        n = v["llenadas"] + v["no_llenadas"]
        v["tasa_llenado"] = round(v["llenadas"] / n, 3) if n else None
    # Estos dos no tienen una tasa honesta: el paper A entra a mercado en la señal (no hay orden que llenar) y las confirmaciones vencidas
    # del paper B sólo se registran desde que existe este módulo (antes el paper las descartaba sin dejar rastro).
    por["A (paper)"].update({"tasa_llenado": None, "nota": "el paper A entra a mercado en la señal: no hay orden límite que llenar"})
    if not vencidas_b:
        por["B (paper, confirmación)"].update({"tasa_llenado": None, "nota": "sin historial de confirmaciones vencidas: se registran desde el 2026-11-16"})
    return por


def _leer(ruta: Path, defecto):
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defecto


def _filas_registradas() -> List[Dict]:
    out = []
    if REGISTRO.exists():
        for ln in REGISTRO.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(ln))
            except ValueError:
                pass
    return out


def registrar(ahora: Optional[int] = None, velas_fn=None) -> Dict:
    """Agrega a no_llenadas.jsonl lo nuevo (idempotente). Las del bot se resuelven recién cuando pasaron 72 h desde la señal."""
    ahora = ahora or int(datetime.now(timezone.utc).timestamp())
    DIR_INV.mkdir(parents=True, exist_ok=True)
    trades = (_leer(DATA_DIR / "bot_trades.json", {}).get("trades")) or []
    paper = _leer(DATA_DIR / "paper_state.json", {})
    previas = {(f.get("fuente"), f.get("symbol"), f.get("ts"), f.get("side"), f.get("setup")) for f in _filas_registradas()}
    nuevas: List[Dict] = []

    candidatas = no_llenadas_del_bot(trades)
    por_sym: Dict[str, List[Dict]] = {}
    for c in candidatas:
        if ("bot", c["symbol"], c["ts"], c["side"], c["setup"]) not in previas:
            por_sym.setdefault(c["symbol"], []).append(c)
    if por_sym:
        import sombra_evaluar as S
        velas = (velas_fn or S.velas_de)(por_sym, ahora)
        for sym, lista in por_sym.items():
            for c in lista:
                h = hipotetico_a_mercado(c, velas.get(sym, []), ahora)
                if h["estado"] in ("en_curso", "sin_velas"):
                    continue                                       # todavía no se puede resolver: se reintenta en la próxima corrida
                nuevas.append({**c, "resultado_hipotetico": h, "registrado": datetime.fromtimestamp(ahora, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})

    b = pendientes_b_vencidos(paper, _leer(SNAP_PENDIENTES, []), ahora)
    for v in b["vencidas"]:
        if ("paper", v["symbol"], v["ts"], v["side"], "B") not in previas:
            nuevas.append({**v, "registrado": datetime.fromtimestamp(ahora, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    SNAP_PENDIENTES.write_text(json.dumps(b["foto"]), encoding="utf-8")

    if nuevas:
        with open(REGISTRO, "a", encoding="utf-8", newline="\n") as f:
            for n in nuevas:
                f.write(json.dumps(n, ensure_ascii=False) + "\n")
    return {"agregadas": len(nuevas)}


def main(argv: List[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "tasas"
    if cmd == "registrar":
        print(json.dumps(registrar()))
        return 0
    trades = (_leer(DATA_DIR / "bot_trades.json", {}).get("trades")) or []
    paper = _leer(DATA_DIR / "paper_state.json", {})
    vb = sum(1 for f in _filas_registradas() if f.get("fuente") == "paper" and f.get("setup") == "B")
    print(json.dumps(tasas(trades, paper, vb), indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
