"""
Cifrado de las credenciales que se cargan desde la UI.

POR QUÉ EXISTE ESTO
-------------------
Las credenciales del journal vivían sólo en variables de entorno, y el
comentario de `config.py` decía "nunca en la base ni en el código". Agregar
un formulario para cargar cuentas rompe esa regla por definición: el secret
tiene que quedar del lado del servidor entre un request y el siguiente, y el
único lugar del servicio que sobrevive a un reinicio es la base.

Entonces la regla cambia a una más débil pero verificable: el secret no
queda LEGIBLE en la base. Se guarda cifrado y la clave maestra vive afuera.

QUÉ PROTEGE Y QUÉ NO
--------------------
Protege contra que el archivo de la base se escape solo: un backup, una
copia del volumen, alguien que mira `journal.db` con un visor de SQLite.
Eso es lo que más probablemente pase.

NO protege contra que alguien tenga la VM entera. Con acceso al host se lee
la clave maestra igual que se lee cualquier otra cosa, y las credenciales
de entorno tampoco se salvarían. Decirlo importa: el cifrado acá sube el
costo de un robo de archivo, no convierte al servicio en un vault.

LA CLAVE MAESTRA
----------------
De `JOURNAL_SECRET_KEY` si está definida. Si no, se genera una vez y se
guarda al lado de la base con permisos 600.

Generarla sola y no exigirla es deliberado: una función que no anda hasta
que alguien lea la documentación y defina una variable, en la práctica no
anda. El costo es que la clave queda en el mismo volumen que la base, así
que quien se lleve el volumen ENTERO se lleva las dos — por eso la
recomendación, que la UI muestra, es definir `JOURNAL_SECRET_KEY` y dejar
la clave fuera del volumen.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from pathlib import Path

# Marca de versión del formato. Si alguna vez cambia el esquema de cifrado,
# esto permite reconocer lo viejo en vez de devolver basura.
PREFIJO = "v1:"


def _ruta_clave(db_path: str) -> Path:
    return Path(db_path).parent / "journal.key"


def clave_maestra(db_path: str) -> bytes:
    """La clave maestra, del entorno o del archivo al lado de la base."""
    desde_entorno = os.environ.get("JOURNAL_SECRET_KEY")
    if desde_entorno:
        return hashlib.sha256(desde_entorno.encode("utf-8")).digest()

    ruta = _ruta_clave(db_path)
    if ruta.exists():
        return hashlib.sha256(ruta.read_bytes()).digest()

    ruta.parent.mkdir(parents=True, exist_ok=True)
    cruda = secrets.token_bytes(32)
    # Se escribe con los permisos puestos DESDE EL PRINCIPIO y no con un
    # chmod después: entre el open() y el chmod hay una ventana en la que el
    # archivo es legible por todos, y es justo el archivo que no tiene que
    # serlo.
    fd = os.open(str(ruta), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, cruda)
    finally:
        os.close(fd)
    return hashlib.sha256(cruda).digest()


def clave_en_el_entorno() -> bool:
    """Si la clave maestra viene del entorno y no del volumen."""
    return bool(os.environ.get("JOURNAL_SECRET_KEY"))


def _keystream(clave: bytes, nonce: bytes, n: int) -> bytes:
    """
    Flujo de bytes a partir de (clave, nonce), por HMAC en modo contador.

    Es HMAC-SHA256 como PRF, que es construcción estándar y viene en la
    librería estándar. Se usa en vez de traer `cryptography` por una sola
    función: agregar una dependencia binaria al contenedor para cifrar dos
    strings tiene su propio costo, y acá no hace falta nada más que esto.
    """
    out = bytearray()
    contador = 0
    while len(out) < n:
        out += hmac.new(clave, nonce + contador.to_bytes(4, "big"),
                        hashlib.sha256).digest()
        contador += 1
    return bytes(out[:n])


def cifrar(texto: str, clave: bytes) -> str:
    """
    Devuelve "v1:<nonce>:<cifrado>:<tag>", todo en base64 urlsafe.

    Lleva tag de autenticación —HMAC sobre el nonce y el texto cifrado— y
    no sólo cifrado. Sin el tag, un byte cambiado en la base daría un
    secret distinto y silencioso: el sync fallaría con un 401 de la API y
    el error apuntaría a Bitunix en vez de a la base.
    """
    datos = texto.encode("utf-8")
    nonce = secrets.token_bytes(16)
    cifrado = bytes(a ^ b for a, b in
                    zip(datos, _keystream(clave, nonce, len(datos))))
    tag = hmac.new(clave, nonce + cifrado, hashlib.sha256).digest()[:16]
    b64 = lambda x: base64.urlsafe_b64encode(x).decode("ascii")  # noqa: E731
    return f"{PREFIJO}{b64(nonce)}:{b64(cifrado)}:{b64(tag)}"


def descifrar(blob: str, clave: bytes) -> str | None:
    """El texto, o None si el blob no es válido o la clave no es la que fue."""
    if not blob or not blob.startswith(PREFIJO):
        return None
    try:
        nonce_b64, cifrado_b64, tag_b64 = blob[len(PREFIJO):].split(":")
        nonce = base64.urlsafe_b64decode(nonce_b64)
        cifrado = base64.urlsafe_b64decode(cifrado_b64)
        tag = base64.urlsafe_b64decode(tag_b64)
    except (ValueError, TypeError):
        return None

    esperado = hmac.new(clave, nonce + cifrado, hashlib.sha256).digest()[:16]
    # compare_digest y no ==: la comparación corta en el primer byte
    # distinto y el tiempo filtra cuántos acertó.
    if not hmac.compare_digest(tag, esperado):
        return None

    datos = bytes(a ^ b for a, b in
                  zip(cifrado, _keystream(clave, nonce, len(cifrado))))
    try:
        return datos.decode("utf-8")
    except UnicodeDecodeError:
        return None


def enmascarar(api_key: str) -> str:
    """Lo único de una credencial que puede salir del servidor."""
    if len(api_key) <= 8:
        return "…"
    return f"{api_key[:4]}…{api_key[-4:]}"
