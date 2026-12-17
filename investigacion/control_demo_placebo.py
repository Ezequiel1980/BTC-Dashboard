#!/usr/bin/env python3
"""
control_demo_placebo.py — ¿Lo que ganó el demo es el timing del pool o es el mercado?

Para cada trade LIVE cerrado del demo se simula, sobre velas de 5 m, la MISMA operación (mismo lado, misma distancia de stop y de objetivo) en dos momentos:
  * REAL    en el instante en que se llenó (`llenado_at`);
  * PLACEBO en K instantes desplazados ±(3 a 20) días, con el mismo símbolo.
Si el R medio REAL no supera al del PLACEBO, el timing del pool no aportó nada medible y la ganancia viene de la deriva del período.

Medición, no recomendación. Solo lectura: no toca el bot, el collector ni sus datos.

Qué controla y qué NO:
  * Controla la deriva del período (si el precio cae, cualquier corto gana).
  * NO controla un cambio de régimen: con el mercado en otra fase el placebo puede dar otra cosa.
  * Los desplazamientos de ±3 a 20 días caen dentro del mismo período, no son "fuera de muestra".
Supuestos (los mismos de rebote_pools.py): entrada al cierre de la vela del instante (no hay espera de límite), sin comisiones (R bruto), un trade se mide hasta resolver
en 72 h; si no resuelve se cierra al último cierre. En una vela donde caben stop y objetivo se cuenta el stop.

Contraste: media de (R real − media de sus placebos) por trade; IC95 por bootstrap con bloques = símbolo-día del llenado (10.000 remuestreos, semilla fija).

Uso:
  python control_demo_placebo.py <bot_trades.json> <dir_velas> [K]
    dir_velas contiene historia_velas_<SIM>_5m.json (formato de klines de Binance)
"""
from __future__ import annotations

import json
import os
import random
import sys
from datetime import datetime, timezone

import numpy as np

HORAS_MAX = 72
DESPLAZAMIENTO_DIAS = (3, 20)
SEMILLA = 11


def _ms(ts: str) -> int:
    return int(datetime.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp() * 1000)


def cargar_velas(dir_velas: str, simbolo: str) -> np.ndarray:
    """Columnas: t_ms, máximo, mínimo, cierre."""
    v = json.load(open(os.path.join(dir_velas, f"historia_velas_{simbolo}_5m.json")))
    return np.array([[x[0], float(x[2]), float(x[3]), float(x[4])] for x in v])


def simular(velas: np.ndarray, t_ms: int, lado: str, sp: float, tp: float, horas: int = HORAS_MAX):
    """R bruto de la operación abierta al cierre de la vela de t_ms; None si no hay datos suficientes."""
    i = int(np.searchsorted(velas[:, 0], t_ms))
    n = horas * 12
    if i < 0 or i + n >= len(velas):
        return None
    e = velas[i, 3]
    corto = lado == "short"
    stop = e * (1 + sp) if corto else e * (1 - sp)
    obj = e * (1 - tp) if corto else e * (1 + tp)
    for k in range(i + 1, i + 1 + n):
        _, h, l, _c = velas[k]
        if (h >= stop) if corto else (l <= stop):
            return -1.0
        if (l <= obj) if corto else (h >= obj):
            return tp / sp
    cierre = velas[i + n, 3]
    return ((e - cierre) if corto else (cierre - e)) / (e * sp)


def bootstrap_bloques(valores, bloques, n=10000, semilla=7):
    rng = np.random.default_rng(semilla)
    claves = sorted(set(bloques))
    por = {k: [v for v, b in zip(valores, bloques) if b == k] for k in claves}
    medias = np.empty(n)
    for i in range(n):
        elegidos = rng.choice(len(claves), size=len(claves), replace=True)
        medias[i] = np.mean([x for j in elegidos for x in por[claves[j]]])
    lo, hi = np.percentile(medias, [2.5, 97.5])
    return float(np.mean(valores)), float(lo), float(hi)


def comparar(trades: list[dict], velas: dict[str, np.ndarray], k: int = 100) -> dict:
    rng = random.Random(SEMILLA)
    reales, placebos, difs, bloques, registrados = [], [], [], [], []
    for t in trades:
        v = velas.get(t["symbol"])
        if v is None or not t.get("llenado_at") or not t.get("targets"):
            continue
        e = t["entry"]
        sp, tp = abs(t["stop"] - e) / e, abs(t["targets"][0] - e) / e
        t0 = _ms(t["llenado_at"])
        real = simular(v, t0, t["side"], sp, tp)
        if real is None:
            continue
        ps = []
        for _ in range(k):
            off = rng.choice([-1, 1]) * rng.uniform(*DESPLAZAMIENTO_DIAS) * 86_400_000
            p = simular(v, int(t0 + off), t["side"], sp, tp)
            if p is not None:
                ps.append(p)
        if not ps:
            continue
        reales.append(real)
        placebos.extend(ps)
        difs.append(real - float(np.mean(ps)))
        bloques.append(t["symbol"] + t["llenado_at"][:10])
        if t.get("r_multiple") is not None:
            registrados.append(t["r_multiple"])
    if not difs:
        return {"n": 0}
    m, lo, hi = bootstrap_bloques(difs, bloques)
    return {
        "n": len(reales),
        "r_real_simulado": float(np.mean(reales)),
        "r_placebo": float(np.mean(placebos)),
        "acierto_real": float(np.mean([r > 0 for r in reales])),
        "acierto_placebo": float(np.mean([p > 0 for p in placebos])),
        "dif_real_menos_placebo": m, "ic95": [lo, hi],
        "r_registrado_de_esos_trades": float(np.mean(registrados)) if registrados else None,
    }


if __name__ == "__main__":
    datos = json.load(open(sys.argv[1]))
    trades = datos["trades"] if isinstance(datos, dict) else datos
    sel = [t for t in trades if t.get("modo") == "LIVE" and t.get("estado") == "cerrado"]
    simbolos = sorted({t["symbol"] for t in sel})
    velas = {s: cargar_velas(sys.argv[2], s) for s in simbolos if os.path.exists(os.path.join(sys.argv[2], f"historia_velas_{s}_5m.json"))}
    r = comparar(sel, velas, int(sys.argv[3]) if len(sys.argv) > 3 else 100)
    if not r["n"]:
        print("sin trades con velas suficientes")
        sys.exit(0)
    print(f"trades simulados: {r['n']} (de {len(sel)} LIVE cerrados; el resto no tiene velas de 72 h posteriores)")
    print(f"R real simulado   {r['r_real_simulado']:+.3f} | acierto {100*r['acierto_real']:.0f} %")
    print(f"R placebo         {r['r_placebo']:+.3f} | acierto {100*r['acierto_placebo']:.0f} %")
    print(f"diferencia        {r['dif_real_menos_placebo']:+.3f}  IC95 [{r['ic95'][0]:+.3f}, {r['ic95'][1]:+.3f}]")
    if r["r_registrado_de_esos_trades"] is not None:
        print(f"R registrado por el bot en esos mismos trades: {r['r_registrado_de_esos_trades']:+.3f}")
    print("Lectura: si el IC95 de la diferencia incluye 0, el timing del pool no se distingue del mercado.")
