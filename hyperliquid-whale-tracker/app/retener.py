"""
Retención de fills a mano (la misma que corre sola una vez por día cuando HLWT_FILLS_RETENCION_DIAS > 0).

    python -m app.retener --simular            cuenta qué haría (días y fills), sin escribir NADA
    python -m app.retener                      la corre de verdad
    python -m app.retener --dias 21            con otra ventana de fills crudos (por defecto HLWT_FILLS_RETENCION_DIAS, o 14 si está en 0)

Se corre dentro del contenedor:  docker exec hyperliquid-whale-tracker python -m app.retener --simular

Cada día se archiva y se verifica ANTES de agregarse y borrarse (ver retencion.py); si algo falla, ese día queda como estaba y la corrida se detiene.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time

from .config import settings
from .db import Database
from .retencion import retener


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--simular", action="store_true", help="sólo cuenta; no escribe, no archiva, no borra")
    ap.add_argument("--dias", type=int, default=None, help="días de fills crudos que quedan en la base")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    dias = args.dias or settings.fills_retention_days or 14
    db = Database(settings.db_path)
    t = time.time()
    r = retener(db, dias, settings.archive_dir, simular=args.simular)
    print(f"{'SIMULACIÓN' if args.simular else 'RETENCIÓN'} ({dias} días de fills crudos): {r['dias']} día(s), {r['filas']} fills"
          + (f", {r['tardios']} tardíos" if r["tardios"] else "") + f" · corte {r['corte']} · {time.time() - t:.0f}s")
    for e in r.get("errores") or []:
        print("  ERROR:", e, file=sys.stderr)
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
