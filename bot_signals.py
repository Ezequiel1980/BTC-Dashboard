#!/usr/bin/env python3
"""
bot_signals.py — Punto de entrada del motor de señales.

Corre al cierre de cada vela de 15m desde el cron. Todo el trabajo vive en
`signals/`; esto sólo arma el logging y llama.

Uso:
    python3 bot_signals.py
    python3 bot_signals.py --saltear-horario        # para probar fuera de ventana
    python3 bot_signals.py --symbols BTCUSDT,ETHUSDT
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
DATA_DIR.mkdir(parents=True, exist_ok=True)

_handlers = [logging.FileHandler(DATA_DIR / "bot_signals.log", encoding="utf-8")]
if sys.stderr.isatty():
    _handlers.append(logging.StreamHandler())
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=_handlers,
)

from signals import motor  # noqa: E402  (después del logging, a propósito)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--saltear-horario", action="store_true",
                    help="ignora la ventana sin entradas nuevas (sólo para probar)")
    ap.add_argument("--symbols", type=str, default=None,
                    help="lista separada por comas; por defecto, el universo del mapa")
    args = ap.parse_args()

    symbols = [s.strip().upper() for s in args.symbols.split(",")] if args.symbols else None
    resultado = motor.correr(saltear_horario=args.saltear_horario, symbols=symbols)
    return 0 if resultado else 1


if __name__ == "__main__":
    sys.exit(main())
