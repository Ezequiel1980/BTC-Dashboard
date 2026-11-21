"""
Migra la clave maestra de las credenciales: del archivo `journal.key` (en el mismo volumen que la base) a la variable
de entorno `JOURNAL_SECRET_KEY` (en el .env del host, fuera del volumen).

POR QUÉ
-------
Con la clave en el mismo volumen que la base, quien se lleve el volumen entero se lleva las dos y las credenciales de
Bitunix quedan legibles. Con la clave en el entorno hace falta además el .env del host (ver secretos.py).

CÓMO (y por qué no puede dejar las credenciales ilegibles)
----------------------------------------------------------
  * Descifra cada credencial con la clave VIEJA (el archivo) y la vuelve a cifrar con la NUEVA (el entorno).
  * Todo-o-nada, en UNA transacción: si alguna credencial no se puede leer ni con la vieja ni con la nueva, aborta
    sin escribir nada. Una credencial que ya está bajo la nueva clave se saltea (se puede correr dos veces).
  * Antes de confirmar vuelve a leer lo escrito y lo compara con el texto original: si algo no coincide, deshace.
  * NO borra `journal.key`: queda como respaldo. Los backups de la base hechos ANTES de migrar sólo se pueden leer
    con ella, así que hay que conservarla.
  * Nunca imprime ni loguea claves ni secretos: sólo etiquetas y la máscara pública de cada api key.

    python -m app.migrar_clave --simular      muestra qué haría, sin escribir
    python -m app.migrar_clave                migra
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from typing import Optional

from .config import settings
from .db import Database
from .secretos import _ruta_clave, cifrar, descifrar


class MigracionError(Exception):
    """La migración no se hizo (y no se escribió nada)."""


def clave_del_archivo(db_path: str) -> Optional[bytes]:
    """La clave vieja. NO crea el archivo si falta: una migración que inventa una clave nueva destruiría los datos."""
    ruta = _ruta_clave(db_path)
    if not ruta.exists():
        return None
    return hashlib.sha256(ruta.read_bytes()).digest()


def clave_del_entorno() -> Optional[bytes]:
    valor = os.environ.get("JOURNAL_SECRET_KEY")
    return hashlib.sha256(valor.encode("utf-8")).digest() if valor else None


def migrar(db: Database, clave_vieja: Optional[bytes], clave_nueva: bytes, simular: bool = False) -> dict:
    """
    Re-cifra las credenciales de la base de `clave_vieja` a `clave_nueva`. Devuelve un resumen (sin secretos).
    Lanza MigracionError, sin haber escrito nada, si alguna credencial no se puede leer o la verificación falla.
    """
    if clave_vieja is not None and clave_vieja == clave_nueva:
        raise MigracionError("la clave vieja y la nueva son la misma: no hay nada que migrar")

    plan = []   # (fila, api_key, secret, accion)
    for fila in db.credenciales():
        ak, sk = fila["api_key_enc"], fila["secret_enc"]
        if clave_vieja is not None:
            api_key, secret = descifrar(ak, clave_vieja), descifrar(sk, clave_vieja)
            if api_key and secret:
                plan.append((fila, api_key, secret, "migrar"))
                continue
        api_key, secret = descifrar(ak, clave_nueva), descifrar(sk, clave_nueva)
        if api_key and secret:
            plan.append((fila, api_key, secret, "ya_migrada"))
            continue
        raise MigracionError(
            f"la credencial {fila['id']} ({fila['label']}) no se puede descifrar ni con la clave vieja ni con la nueva: "
            "no se escribió nada")

    resumen = {
        "total": len(plan),
        "a_migrar": [f["label"] for f, _, _, a in plan if a == "migrar"],
        "ya_migradas": [f["label"] for f, _, _, a in plan if a == "ya_migrada"],
        "simulado": simular,
    }
    if simular or not resumen["a_migrar"]:
        return resumen

    with db.connect() as conn:
        for fila, api_key, secret, accion in plan:
            if accion != "migrar":
                continue
            conn.execute(
                "UPDATE journal_credenciales SET api_key_enc = ?, secret_enc = ? WHERE id = ?",
                (cifrar(api_key, clave_nueva), cifrar(secret, clave_nueva), fila["id"]))
        # Verificación DENTRO de la transacción: se relee lo escrito y tiene que dar exactamente el texto original.
        for fila, api_key, secret, accion in plan:
            nueva = conn.execute(
                "SELECT api_key_enc, secret_enc FROM journal_credenciales WHERE id = ?", (fila["id"],)).fetchone()
            if descifrar(nueva["api_key_enc"], clave_nueva) != api_key or descifrar(nueva["secret_enc"], clave_nueva) != secret:
                raise MigracionError(
                    f"la verificación falló en la credencial {fila['id']} ({fila['label']}): se deshace todo")
    return resumen


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--simular", action="store_true", help="mostrar qué se haría, sin escribir")
    args = ap.parse_args(argv)

    nueva = clave_del_entorno()
    if nueva is None:
        print("ERROR: JOURNAL_SECRET_KEY no está definida en el entorno: no hay clave nueva a la que migrar.", file=sys.stderr)
        return 2
    vieja = clave_del_archivo(settings.db_path)
    db = Database(settings.db_path)
    try:
        r = migrar(db, vieja, nueva, simular=args.simular)
    except MigracionError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    modo = "SIMULACIÓN (no se escribió nada)" if r["simulado"] else "HECHO"
    print(f"{modo}: {r['total']} credencial(es) | a migrar: {r['a_migrar'] or '-'} | ya migradas: {r['ya_migradas'] or '-'}")
    if vieja is None and r["a_migrar"]:
        print("AVISO: no hay journal.key y alguna credencial no estaba bajo la clave nueva", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
