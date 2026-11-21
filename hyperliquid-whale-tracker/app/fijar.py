"""
Fijar wallets del tracker (que no roten).

    python -m app.fijar --activas                 fija TODAS las activas hoy
    python -m app.fijar 0xabc... 0xdef...         fija esas (agrega las que no estén; reactiva las desactivadas)
    python -m app.fijar --activas 0xabc...        ambas cosas

Se corre dentro del contenedor:  docker exec hyperliquid-whale-tracker python -m app.fijar --activas 0x...

Una wallet fija conserva su `added_at` y su cursor de fills: al reactivar una que estuvo desactivada, el próximo sondeo
recupera los fills del hueco y su ventana fuera de muestra sigue igual.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone

from .config import settings
from .db import Database
from .leaderboard import TS_FORMAT, parse_fijas


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--activas", action="store_true", help="fijar todas las wallets activas ahora")
    ap.add_argument("direcciones", nargs="*", help="direcciones 0x... a fijar")
    args = ap.parse_args(argv)
    if not args.activas and not args.direcciones:
        ap.error("indicá --activas y/o alguna dirección")

    db = Database(settings.db_path)
    ahora = datetime.now(timezone.utc).strftime(TS_FORMAT)
    fijadas = db.pin_all_active() if args.activas else []
    dirs = parse_fijas(",".join(args.direcciones))
    if len(dirs) != len([d for d in args.direcciones if d.strip()]):
        print("alguna dirección no es válida o está repetida; revisá el aviso de arriba", file=sys.stderr)
    r = db.set_pinned(dirs, ahora) if dirs else {"nuevas": 0, "reactivadas": 0}
    with db.connect() as c:
        total = c.execute("SELECT COUNT(*) FROM rhwt_tracked_wallets WHERE pinned=1").fetchone()[0]
    print(f"fijadas ahora (activas): {len(fijadas)} | por dirección: {len(dirs)} "
          f"(nuevas {r['nuevas']}, reactivadas {r['reactivadas']}) | total fijas: {total}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
