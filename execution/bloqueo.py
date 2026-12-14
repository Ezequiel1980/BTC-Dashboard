"""
Un candado entre procesos para lo que lee y reescribe `bot_trades.json`.

Hay dos procesos que lo hacen: el ciclo del bot (cada 15 min) y la tarea independiente que vence las entradas
(`cli vencidas`, cada 5 min). Cada uno lee el archivo entero, cambia un trade y lo guarda: si corren a la vez,
el último en guardar pisa lo del otro (una orden colocada que desaparece del registro, o una cancelada que
vuelve a figurar viva). El candado hace que corran de a uno.

Es un candado del sistema operativo (flock): si el proceso muere, el sistema lo suelta solo, no queda ningún
archivo "trabado" que alguien tenga que borrar.
"""

from __future__ import annotations

import contextlib
import logging
import os
import time
from pathlib import Path

logger = logging.getLogger(__name__)

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))


class SinCandado(Exception):
    """No se consiguió el candado a tiempo."""


def _intentar(f) -> bool:
    try:
        try:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except ImportError:                      # Windows (sólo desarrollo y tests)
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        return True
    except OSError:
        return False


def _soltar(f) -> None:
    try:
        try:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_UN)
        except ImportError:
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass


@contextlib.contextmanager
def exclusivo(nombre: str = "bot_trades.lock", esperar_seg: float = 120.0):
    """
    Candado exclusivo. Espera hasta `esperar_seg`; si no lo consigue lanza `SinCandado` y el que llamó decide
    (el ciclo se saltea, la tarea de vencidas lo reintenta a los 5 minutos). Nunca bloquea para siempre.
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    f = open(DATA_DIR / nombre, "a+")
    try:
        limite = time.monotonic() + esperar_seg
        while not _intentar(f):
            if time.monotonic() >= limite:
                raise SinCandado(f"{nombre} ocupado por más de {esperar_seg:.0f} s")
            time.sleep(0.5)
        try:
            yield
        finally:
            _soltar(f)
    finally:
        f.close()


class TradesIlegibles(Exception):
    """bot_trades.json existe pero no se puede leer: NO equivale a "no hay trades"."""


def leer_trades_estricto(ruta: Path) -> dict:
    """
    Lee bot_trades.json. Si no existe, es la primera corrida: {"trades": []}.
    Si existe y no se puede leer (JSON roto, vacío, forma inesperada) levanta
    TradesIlegibles: tratarlo como vacío haría que el bot crea que no tiene
    operaciones vivas (abre duplicadas) y que el siguiente guardado pise todo
    el historial con una sola fila. Antes de levantar, deja una copia del
    archivo roto para poder recuperarlo.
    """
    import json
    import shutil

    if not ruta.exists():
        return {"trades": []}
    try:
        d = json.loads(ruta.read_text(encoding="utf-8"))
        if not isinstance(d, dict) or not isinstance(d.get("trades"), list):
            raise ValueError("no tiene la forma {'trades': [...]}")
        return d
    except Exception as e:  # noqa: BLE001
        copia = ruta.with_name(ruta.name + ".ilegible")
        try:
            if not copia.exists():
                shutil.copy2(ruta, copia)
        except Exception:  # noqa: BLE001
            pass
        logger.error(f"{ruta.name} ilegible ({e}); copia en {copia.name}")
        raise TradesIlegibles(f"{ruta.name} ilegible: {e}") from e

