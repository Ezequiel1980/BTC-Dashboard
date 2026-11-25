#!/usr/bin/env python3
"""
subir_blob_tp.py — sube los CSV de niveles (exportar_niveles_tp.py) a un Vercel Blob PÚBLICO para que los lea TakeProfit.

Qué publica: SÓLO los CSV de <TP_SALIDA_DIR> (precio y monto de los niveles de liquidación de BTC y ETH). Nada más: ni claves, ni posiciones, ni datos del bot.

Seguridad:
  * El token de escritura se lee de la variable BLOB_READ_WRITE_TOKEN o del archivo ~/liq-bot/.blob_env (permisos 600). Nunca se imprime ni se escribe en un log.
  * TakeProfit no puede enviar credenciales, así que la URL es pública. Para que no sea adivinable la ruta lleva un segmento aleatorio (24 hex) que se genera una vez
    y queda en <TP_SALIDA_DIR>/.ruta. Quien tenga la URL puede leer el archivo; para cambiarla basta borrar .ruta (y rotar el token si hace falta).
  * Sube sólo si el contenido cambió desde la última subida (hash guardado en .subido.json): ahorra operaciones, que en el plan gratuito son 2.000 al mes.

Salida: imprime las URLs públicas (no son secretas para quien las usa, pero tampoco las pegues en lugares públicos).

    python subir_blob_tp.py                 # sube lo que cambió
    python subir_blob_tp.py --forzar        # sube todo aunque no haya cambiado
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

SALIDA_DIR = Path(os.path.expanduser(os.environ.get("TP_SALIDA_DIR", "~/liq-archivo/tp_export")))
ARCHIVO_TOKEN = Path(os.path.expanduser(os.environ.get("BLOB_ENV_FILE", "~/liq-bot/.blob_env")))
API = os.environ.get("BLOB_API_URL", "https://vercel.com/api/blob")
API_VERSION = os.environ.get("BLOB_API_VERSION", "12")
CACHE_SEG = int(os.environ.get("BLOB_CACHE_SEG", "300"))        # el mínimo que acepta Vercel es 60
TIMEOUT = 60


def leer_token() -> str:
    t = os.environ.get("BLOB_READ_WRITE_TOKEN", "").strip()
    if t:
        return t
    if ARCHIVO_TOKEN.exists():
        for linea in ARCHIVO_TOKEN.read_text(encoding="utf-8").splitlines():
            if linea.startswith("BLOB_READ_WRITE_TOKEN="):
                return linea.split("=", 1)[1].strip().strip('"').strip("'")
    raise RuntimeError("no hay BLOB_READ_WRITE_TOKEN (variable de entorno ni archivo)")


def segmento_secreto() -> str:
    ruta = SALIDA_DIR / ".ruta"
    if ruta.exists():
        s = ruta.read_text(encoding="utf-8").strip()
        if len(s) >= 24:
            return s
    s = secrets.token_hex(12)
    SALIDA_DIR.mkdir(parents=True, exist_ok=True)
    fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(s + "\n")
    return s


def subir(pathname: str, datos: bytes, token: str) -> str:
    """PUT al Blob; devuelve la URL pública. Lanza si falla (sin incluir el token en el mensaje)."""
    url = f"{API}/?{urllib.parse.urlencode({'pathname': pathname})}"
    req = urllib.request.Request(url, data=datos, method="PUT", headers={
        "authorization": f"Bearer {token}",
        "x-api-version": API_VERSION,
        "x-content-type": "text/csv",
        "x-add-random-suffix": "0",
        "x-allow-overwrite": "1",
        "x-cache-control-max-age": str(CACHE_SEG),
        "x-vercel-blob-access": "public",
    })
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            cuerpo = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detalle = e.read().decode("utf-8", "replace")[:300].replace(token, "***")
        raise RuntimeError(f"HTTP {e.code} al subir {pathname}: {detalle}") from None
    return cuerpo["url"]


def main(argv: list[str]) -> int:
    forzar = "--forzar" in argv
    token = leer_token()
    segmento = segmento_secreto()
    estado_ruta = SALIDA_DIR / ".subido.json"
    try:
        estado = json.loads(estado_ruta.read_text(encoding="utf-8")) if estado_ruta.exists() else {}
    except Exception:                                              # noqa: BLE001
        estado = {}
    fallos, resumen = 0, {}
    for csv in sorted(SALIDA_DIR.glob("*.csv")):
        datos = csv.read_bytes()
        huella = hashlib.sha256(datos).hexdigest()
        if not forzar and estado.get(csv.name, {}).get("sha256") == huella:
            resumen[csv.name] = "sin cambios"
            continue
        try:
            url = subir(f"niveles/{segmento}/{csv.name}", datos, token)
        except Exception as e:                                     # noqa: BLE001
            resumen[csv.name], fallos = f"FALLO ({e})", fallos + 1
            continue
        estado[csv.name] = {"sha256": huella, "url": url, "subido": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        resumen[csv.name] = f"ok {len(datos)} B"
    tmp = estado_ruta.with_name(estado_ruta.name + ".tmp")
    tmp.write_text(json.dumps(estado, indent=1), encoding="utf-8")
    os.replace(tmp, estado_ruta)
    print(f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} subir_blob_tp: {resumen}", flush=True)
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
