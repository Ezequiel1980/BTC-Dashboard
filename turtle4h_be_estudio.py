#!/usr/bin/env python3
"""turtle4h_be_estudio.py — Fase 19b: ¿mover el stop a breakeven mejora el Turtle 4h? Preregistro en docs/INVESTIGACION_ESTRATEGIAS.md. Se corre una vez."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

import turtle4h as T
import turtle4h_replay as R
import validacion

NIVELES = (2.0, 1.0, 3.0)         # el primero decide; los otros son descriptivos
MARGEN_R = 0.05
ANIOS = range(2018, 2026)


def correr(v, fnd, be):
    tr = T.simular(v[:, 0], v[:, 1], v[:, 2], v[:, 3], v[:, 4], 0, fnd, "X", be_en_r=be)["trades"]
    r = np.array([x["r_neto"] for x in tr])
    anual = {a: float(sum(x["r_neto"] for x in tr if datetime.fromtimestamp(x["t_entrada"], timezone.utc).year == a)) for a in ANIOS}
    return {"n": len(tr), "r_medio": float(r.mean()), "r_total": float(r.sum()), "aciertos": float(np.mean(r > 0)),
            "racha_perdedora": R.racha_perdedora(r), "anual": anual}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    validacion.registrar_intento("tendencia/turtle4h-be", "Fase 19b: breakeven a 2R (decide), 1R y 3R (descriptivos) sobre Turtle 4h, BTC y ETH spot 2017",
                                 n_configs=3, fuente="turtle4h_be_estudio.py")
    datos = {"BTC": (R.spot_4h("BTCUSDT"), R.funding("BTCUSDT")), "ETH": (R.spot_4h("ETHUSDT"), R.funding("ETHUSDT"))}
    res = {}
    for nom, (v, f) in datos.items():
        res[nom] = {"base": correr(v, f, None), **{f"BE_{int(b)}R": correr(v, f, b) for b in NIVELES}}
        print(f"\n== {nom}")
        for k, x in res[nom].items():
            print(f"   {k:7s} n={x['n']:3d}  R medio {x['r_medio']:+.3f}  R total {x['r_total']:+7.1f}  aciertos {x['aciertos'] * 100:4.1f}%  racha perdedora {x['racha_perdedora']}")
    cond = {}
    for nom in datos:
        b, e = res[nom]["base"], res[nom]["BE_2R"]
        cond[f"1_R_medio_+0,05_{nom}"] = bool(e["r_medio"] >= b["r_medio"] + MARGEN_R)
        cond[f"2_R_total_no_menor_{nom}"] = bool(e["r_total"] >= b["r_total"])
    anios_mejor = {a: sum(res[n]["BE_2R"]["anual"][a] for n in datos) > sum(res[n]["base"]["anual"][a] for n in datos) for a in ANIOS}
    cond["3_mejora_6_de_8_anios"] = sum(anios_mejor.values()) >= 6
    res["condiciones"] = cond
    res["anios_mejor"] = {str(a): bool(x) for a, x in anios_mejor.items()}
    res["veredicto"] = "SE CUMPLE" if all(cond.values()) else "no se cumple"
    print(f"\nAños en que BE 2R supera al base (BTC+ETH): {sum(anios_mejor.values())} de 8")
    print(f"{res['veredicto']}  {cond}")
    (Path(__file__).parent / "investigacion" / "turtle4h_be_resultado.json").write_text(json.dumps(res, indent=2, default=float))
    return 0


if __name__ == "__main__":
    sys.exit(main())
