"""
Las cuentas que el journal va a sincronizar, de las dos fuentes.

Las credenciales pueden venir de variables de entorno o de la base, y el
resto del servicio no tiene por qué saber de cuál. Esta función es el único
lugar que las junta, y por eso es también donde vive la regla de precedencia.

EL ENTORNO MANDA
----------------
Si una cuenta de la base tiene la misma etiqueta que una de entorno, gana la
de entorno y la otra se descarta. Dos razones:

  - La etiqueta es la clave de `journal_accounts`. Dos cuentas con la misma
    etiqueta serían UNA en la base, con las operaciones de las dos
    mezcladas. Eso no se puede permitir y hay que resolverlo acá.

  - El entorno es lo que alguien puso a mano con acceso a la VM. Si hay un
    conflicto, la decisión más reciente tomada con más contexto es esa.

El descarte se reporta, no se hace en silencio: `conflictos()` devuelve las
etiquetas pisadas para que la pantalla de Cuentas las muestre. Una cuenta
que el usuario cargó y no aparece, sin explicación, es el peor resultado
posible de este archivo.
"""

from __future__ import annotations

import logging

from .config import CuentaBitunix, settings
from .db import Database
from .secretos import clave_maestra, descifrar

logger = logging.getLogger(__name__)


def cuentas_de_la_base(db: Database) -> tuple[list[CuentaBitunix], list[str]]:
    """Las credenciales cargadas desde la UI, descifradas."""
    clave = clave_maestra(settings.db_path)
    out: list[CuentaBitunix] = []
    rotas: list[str] = []

    for fila in db.credenciales():
        api_key = descifrar(fila["api_key_enc"], clave)
        secret = descifrar(fila["secret_enc"], clave)
        if not api_key or not secret:
            # Pasa si cambió la clave maestra: el blob sigue ahí y ya no se
            # puede leer. Se reporta en vez de saltearse, porque desde
            # afuera se ve igual que "la cuenta desapareció".
            rotas.append(fila["label"])
            logger.warning(
                "no se pudo descifrar la credencial de %s: "
                "¿cambió JOURNAL_SECRET_KEY o se perdió journal.key?",
                fila["label"])
            continue
        out.append(CuentaBitunix(
            api_key=api_key, secret_key=secret, label=fila["label"],
            origen="ui", cred_id=fila["id"], mask=fila["api_key_mask"]))

    return out, rotas


def todas(db: Database) -> tuple[list[CuentaBitunix], list[str], list[str]]:
    """
    (cuentas, etiquetas en conflicto, etiquetas que no se pudieron descifrar)
    """
    del_entorno = list(settings.bitunix_cuentas)
    de_la_base, rotas = cuentas_de_la_base(db)

    usadas = {c.label for c in del_entorno}
    conflictos: list[str] = []
    for c in de_la_base:
        if c.label in usadas:
            conflictos.append(c.label)
            continue
        usadas.add(c.label)
        del_entorno.append(c)

    return del_entorno, conflictos, rotas
