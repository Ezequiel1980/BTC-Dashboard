#!/usr/bin/env python3
"""
fase20_descriptivo.py — Lo descriptivo que el preregistro de la Fase 20 prometió publicar (NO decide nada):
  1. las operaciones REALES del bot (LIVE cerradas) reproducidas con B0 y con V4, y comparadas con lo que pasó de verdad;
  2. el resultado por semana, y cuánto aporta el mejor día a la diferencia V4 - B0.
Lee `gestion_salidas_v4_resultado.json` (ya generado) y `investigacion/cache/decisiones/bot_trades.json`. No vuelve a simular las 213 señales.
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
import gestion_salidas_test as G  # noqa: E402
import gestion_salidas_v4 as V  # noqa: E402


def ts(s: str) -> int:
    return int(datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp())


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    regla = sys.argv[1] if len(sys.argv) > 1 else "V4"                      # V4 (15m) o V4_5m
    sufijo = "" if regla == "V4" else "_5m"
    res = json.loads((RAIZ / "investigacion" / f"gestion_salidas_v4{sufijo}_resultado.json").read_text(encoding="utf-8"))
    detalle = res["PRINCIPAL (BTC+ETH)"]["detalle"]
    out = {}

    # --- 1. operaciones reales ---
    d = json.loads((RAIZ / "investigacion" / "cache" / "decisiones" / "bot_trades.json").read_text(encoding="utf-8"))
    trades = [t for t in (d["trades"] if isinstance(d, dict) else d)
              if t.get("modo") == "LIVE" and t.get("estado") == "cerrado" and t.get("llenado_at") and t.get("r_multiple") is not None]
    cache = RAIZ / "investigacion" / "cache"
    ahora = int(datetime.now(timezone.utc).timestamp())
    filas = []
    for t in sorted(trades, key=lambda x: x["abierto_at"]):
        sg = {"symbol": t["symbol"], "side": t["side"], "ts": ts(t["abierto_at"]), "entry": float(t["entry"]), "stop": float(t["stop"]),
              "target": float((t.get("targets") or [0])[0])}
        velas = G.bajar_velas(t["symbol"], sg["ts"] - 600, min(ahora, sg["ts"] + (G.HORIZONTE_H + 6) * 3600), cache)
        b0, v4 = V.simular(sg, velas, "B0"), V.simular(sg, velas, regla)
        filas.append({"symbol": t["symbol"], "side": t["side"], "abierto_at": t["abierto_at"], "real_R": float(t["r_multiple"]),
                      "B0_llenado": b0["llenado"], "B0_R": b0["r"], "B0_motivo": b0["motivo"],
                      "V4_R": v4["r"], "V4_motivo": v4["motivo"], "V4_armado": v4.get("armado", False)})
    llenadas = [f for f in filas if f["B0_llenado"]]
    n, nl = len(filas), len(llenadas)
    media = lambda xs: sum(xs) / len(xs) if xs else 0.0  # noqa: E731
    out["reales"] = {
        "n_cerradas": n, "reproducidas_llenadas": nl,
        "R_real_medio": media([f["real_R"] for f in filas]),
        "R_B0_reproducido_medio_(solo_llenadas)": media([f["B0_R"] for f in llenadas]),
        "R_real_medio_(mismas_llenadas)": media([f["real_R"] for f in llenadas]),
        "R_V4_medio_(mismas_llenadas)": media([f["V4_R"] for f in llenadas]),
        "armaron_break_even": sum(1 for f in llenadas if f["V4_armado"]),
        "coinciden_signo_real_y_B0": sum(1 for f in llenadas if (f["real_R"] > 0) == (f["B0_R"] > 0)),
        "detalle": filas,
    }

    # --- 2. por semana y peso del mejor día ---
    por_semana, por_dia = defaultdict(lambda: [0.0, 0.0, 0]), defaultdict(float)
    for f in detalle:
        dt = datetime.strptime(f["dia"], "%Y-%m-%d")
        sem = dt.strftime("%G-W%V")
        por_semana[sem][0] += f["B0"]["r"]
        por_semana[sem][1] += f["V4"]["r"]
        por_semana[sem][2] += 1
        por_dia[f["dia"]] += f["V4"]["r"] - f["B0"]["r"]
    total = sum(por_dia.values())
    ordenados = sorted(por_dia.items(), key=lambda kv: kv[1], reverse=True)
    out["semanas"] = {k: {"n": v[2], "R_B0_medio": v[0] / v[2], "R_V4_medio": v[1] / v[2], "dif": (v[1] - v[0]) / v[2]} for k, v in sorted(por_semana.items())}
    out["dias"] = {"dif_total_R": total, "mejor_dia": ordenados[0], "peor_dia": ordenados[-1],
                   "dif_total_sin_el_mejor_dia": total - ordenados[0][1], "dias_con_dif_positiva": sum(1 for _, x in ordenados if x > 1e-9),
                   "dias_con_dif_negativa": sum(1 for _, x in ordenados if x < -1e-9), "dias_sin_cambio": sum(1 for _, x in ordenados if abs(x) <= 1e-9)}

    r = out["reales"]
    print(f"OPERACIONES REALES: {r['n_cerradas']} cerradas, {r['reproducidas_llenadas']} se llenan en el reproductor")
    print(f"  R medio real {r['R_real_medio']:+.3f} | en las mismas llenadas: real {r['R_real_medio_(mismas_llenadas)']:+.3f}, "
          f"B0 reproducido {r['R_B0_reproducido_medio_(solo_llenadas)']:+.3f}, V4 {r['R_V4_medio_(mismas_llenadas)']:+.3f}")
    print(f"  armaron break-even: {r['armaron_break_even']} | coinciden en signo real vs B0: {r['coinciden_signo_real_y_B0']} de {r['reproducidas_llenadas']}")
    print("POR SEMANA (BTC+ETH, R medio por señal):")
    for k, v in out["semanas"].items():
        print(f"  {k}: n={v['n']:3d}  B0 {v['R_B0_medio']:+.3f}  V4 {v['R_V4_medio']:+.3f}  dif {v['dif']:+.3f}")
    dd = out["dias"]
    print(f"DÍAS: diferencia total {dd['dif_total_R']:+.2f}R; mejor día {dd['mejor_dia'][0]} {dd['mejor_dia'][1]:+.2f}R, peor {dd['peor_dia'][0]} {dd['peor_dia'][1]:+.2f}R; "
          f"sin el mejor día: {dd['dif_total_sin_el_mejor_dia']:+.2f}R; días +/-/0: {dd['dias_con_dif_positiva']}/{dd['dias_con_dif_negativa']}/{dd['dias_sin_cambio']}")
    (RAIZ / "investigacion" / f"fase20_descriptivo{sufijo}_resultado.json").write_text(json.dumps(out, indent=2, default=float, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
