#!/usr/bin/env python3
"""
Genera web/fixtures/wyckoff_*.json: velas reales y los eventos que calcula la
versión de Python. `web/test-wyckoff.mjs` exige que el port a JavaScript dé los
mismos. Corre donde está el caché de velas (la VM).
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402
import wyckoff_smc as W  # noqa: E402

CASOS = [("BTCUSDT", "1h", 1200), ("ETHUSDT", "4h", 700)]
CACHE = Path(__file__).resolve().parent / "cache"
SALIDA = Path(__file__).resolve().parents[1] / "web" / "fixtures"
SALIDA.mkdir(exist_ok=True)

for sym, tf, n in CASOS:
    v = json.loads((CACHE / f"{sym}_{tf}.json").read_text())[-n:]
    a = np.array(v, dtype=float)
    h, l, c = a[:, 2], a[:, 3], a[:, 4]
    est = W.eventos_estructura(h, l, c)
    wy = W.eventos_wyckoff(h, l, c)
    doc = {
        "symbol": sym, "tf": tf,
        "velas": [[x[0], x[1], x[2], x[3], x[4]] for x in v],
        "estructura": [[e["i"], e["tipo"]] for e in est],
        "wyckoff": [[e["i"], e["tipo"]] for e in wy],
    }
    (SALIDA / f"wyckoff_{sym}_{tf}.json").write_text(json.dumps(doc))
    print(sym, tf, "velas", len(v), "estructura", len(est), "wyckoff", len(wy))
