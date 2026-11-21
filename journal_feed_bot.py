#!/usr/bin/env python3
"""
journal_feed_bot.py — un resumen de SÓLO LECTURA de bot_trades.json para el Trading Journal.

El Journal (contenedor) muestra los trades del LIQ-Bot como referencia para revisarlos. No se le da acceso a la
carpeta del bot —ahí viven las credenciales y el estado—: este script, que corre por cron en el host, copia a un
archivo aparte SÓLO los campos de los trades cerrados que el Journal necesita, y el contenedor monta ese archivo
de sólo lectura (trading-journal/docker-compose.yml).

NO TOCA AL BOT: sólo lee bot_trades.json (que el bot reescribe de forma atómica, con tmp + replace, así que se lee
sin candado) y escribe su propio archivo. Si bot_trades.json no se puede leer, NO pisa el feed anterior: el Journal
sigue viendo la última versión buena, y el feed vencido se avisa en su pantalla de Cuentas.

Se excluye a propósito: order_id, trazabilidad y variantes (pesados y sin uso en el Journal).

    python3 journal_feed_bot.py                          (usa LIQ_DATA_DIR y ~/trading-journal/feed)
    python3 journal_feed_bot.py --origen X --salida Y
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

FORMATO = 1

# Lo que el Journal usa de cada trade (ver trading-journal/app/bot_import.py). Nada más sale del bot.
CAMPOS = (
    "order_link_id", "estado", "modo", "symbol", "side", "setup", "entry", "stop", "targets",
    "qty", "qty_cerrada", "salida", "pnl_usd", "r_multiple", "riesgo_usd", "rr_planeado",
    "motivo_cierre", "abierto_at", "llenado_at", "cerrado_at", "margen_usd", "notional_usd",
    "config_version", "variante_activa", "entorno",
)


def construir(origen: dict, ahora: Optional[datetime] = None) -> dict:
    """El feed a partir del contenido de bot_trades.json. Sólo trades cerrados, sólo los campos de CAMPOS."""
    ahora = ahora or datetime.now(timezone.utc)
    trades = [{k: t.get(k) for k in CAMPOS} for t in (origen.get("trades") or [])
              if isinstance(t, dict) and t.get("estado") == "cerrado"]
    return {
        "formato": FORMATO,
        "generado_at": ahora.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "bot_actualizado_at": origen.get("actualizado_at"),
        "trades": trades,
    }


def escribir_atomico(ruta: Path, feed: dict) -> None:
    """Temporal + replace: el contenedor nunca lee un archivo a medias."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(feed, f, ensure_ascii=False, separators=(",", ":"))
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o644)                      # el usuario del contenedor no es el del host
    os.replace(tmp, ruta)


def main(argv: list[str]) -> int:
    datos = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--origen", default=str(datos / "bot_trades.json"))
    ap.add_argument("--salida", default=os.path.expanduser("~/trading-journal/feed/bot_trades_feed.json"))
    args = ap.parse_args(argv)

    try:
        origen = json.loads(Path(args.origen).read_text(encoding="utf-8"))
        if not isinstance(origen, dict):
            raise ValueError("no es un objeto JSON")
    except (OSError, ValueError) as e:
        print(f"journal_feed_bot: no se pudo leer {args.origen}: {e}. No se toca el feed anterior.", file=sys.stderr)
        return 1

    feed = construir(origen)
    escribir_atomico(Path(args.salida), feed)
    print(f"journal_feed_bot: {len(feed['trades'])} trades cerrados -> {args.salida}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
