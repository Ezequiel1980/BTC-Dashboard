#!/usr/bin/env python3
"""
snapshot_pools.py — Guarda los pools tal como estaban AL MOMENTO de decidir.

POR QUÉ NO BASTA CON EL ARCHIVO DEL MODELO
------------------------------------------
`liq_pools_eventos_<SYM>.json` se reescribe cada cinco minutos con los pools de
los últimos 28 días, y el notional de cada pool es `norm × escala_actual /
escala_al_nacer`: baja con cada cierre de interés abierto POSTERIOR al
nacimiento. Evaluar un pool desde su nacimiento con ese notional usa
información del futuro.

El descubrimiento (carrera_test.py) lo mitigó normalizando el notional por la
mediana del día, que absorbe en primer orden esa escala común. Pero la prueba
que tiene que confirmar el hallazgo no puede depender de eso: tiene que usar
el notional que un bot VERÍA en el momento de decidir. Esa foto no se puede
reconstruir después, así que se guarda.

QUÉ GUARDA
----------
Por símbolo y por corrida, los pools vivos dentro de ±5% del precio:
[precio, lado, nivel, notional, nacido_en], más el precio y la hora del dato.
Un archivo comprimido por snapshot en snapshots_pools/<SYMBOL>/.

NO GUARDA el estado si el archivo de origen es viejo (más de 20 minutos): una
foto del mapa congelado no es lo que se habría visto, y es mejor un hueco
honesto que un dato que parece de ahora y no lo es.

    python3 snapshot_pools.py                 # BTCUSDT y ETHUSDT
    python3 snapshot_pools.py --symbols BTCUSDT
"""

from __future__ import annotations

import argparse
import gzip
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("snapshot_pools")

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
SALIDA = Path(os.environ.get("SNAPSHOTS_DIR", str(DATA_DIR / "snapshots_pools")))

BANDA_PCT = float(os.environ.get("SNAPSHOT_BANDA_PCT", "5.0"))
MAX_EDAD_S = float(os.environ.get("SNAPSHOT_MAX_EDAD_S", "1200"))

LADOS = {"long": 0, "short": 1}
NIVELES = {"x10": 10, "x25": 25, "x50": 50, "x100": 100}


def _ts(s: str) -> float:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=timezone.utc).timestamp()


def filtrar_banda(pools: List[Dict], precio: float,
                  banda_pct: float = BANDA_PCT) -> List[List]:
    """
    Los pools dentro de ±banda_pct del precio, en formato compacto.

    [precio, lado(0 long / 1 short), nivel, notional, nacido_en_ms]. Un pool
    sin precio o sin notional no se guarda: no podría usarse para decidir.
    """
    out = []
    lim = precio * banda_pct / 100
    for p in pools:
        px = p.get("precio")
        no = p.get("notional_usd")
        if not px or not no or abs(px - precio) > lim:
            continue
        out.append([round(px, 6), LADOS.get(p.get("lado"), -1),
                    NIVELES.get(p.get("nivel"), 0), round(no, 2),
                    p.get("nacido_en")])
    return out


def snapshot(symbol: str, ahora: Optional[float] = None) -> Dict:
    """Guarda el snapshot de un símbolo. Devuelve qué pasó, para el log."""
    ahora = ahora if ahora is not None else time.time()
    ruta = DATA_DIR / f"liq_pools_eventos_{symbol}.json"
    if not ruta.exists():
        return {"symbol": symbol, "ok": False, "motivo": "no existe el archivo del modelo"}

    d = json.loads(ruta.read_text(encoding="utf-8"))
    generado = _ts(d["generado_at"])
    edad = ahora - generado
    if edad > MAX_EDAD_S:
        return {"symbol": symbol, "ok": False,
                "motivo": f"el modelo tiene {edad:.0f}s de antigüedad (tope {MAX_EDAD_S:.0f}s)"}

    precio = d.get("precio")
    if not precio:
        return {"symbol": symbol, "ok": False, "motivo": "sin precio en el archivo"}

    pools = filtrar_banda(d.get("pools") or [], precio)
    # El nombre lleva la hora del DATO y no la de la corrida: dos corridas que
    # ven el mismo dato no duplican, y la hora refleja lo que se vio.
    marca = datetime.fromtimestamp(generado, tz=timezone.utc).strftime("%Y%m%dT%H%MZ")
    dest = SALIDA / symbol / f"{marca}.json.gz"
    if dest.exists():
        return {"symbol": symbol, "ok": True, "ya_existia": True, "archivo": dest.name}

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp")
    cuerpo = {"symbol": symbol, "dato_at": d["generado_at"], "precio": precio,
              "banda_pct": BANDA_PCT, "campos": ["precio", "lado", "nivel",
                                                  "notional", "nacido_en"],
              "pools": pools}
    with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as fh:
        json.dump(cuerpo, fh, separators=(",", ":"))
    os.replace(tmp, dest)
    return {"symbol": symbol, "ok": True, "n_pools": len(pools),
            "bytes": dest.stat().st_size, "archivo": dest.name}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="BTCUSDT,ETHUSDT")
    a = ap.parse_args()
    fallos = 0
    for s in (x.strip().upper() for x in a.symbols.split(",") if x.strip()):
        r = snapshot(s)
        if not r["ok"]:
            logger.warning(f"{s}: no se guardó: {r['motivo']}")
            fallos += 1
        elif r.get("ya_existia"):
            logger.info(f"{s}: ya estaba {r['archivo']}")
        else:
            logger.info(f"{s}: {r['n_pools']} pools · {r['bytes']/1024:.0f} KB · {r['archivo']}")
    return 1 if fallos else 0


if __name__ == "__main__":
    raise SystemExit(main())
