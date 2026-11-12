#!/usr/bin/env python3
"""
bot_control.py — el único punto del sistema que ESCRIBE algo desde el panel: reanudar el bot.

El panel es de solo lectura (nginx sirve archivos). Para que un botón pueda levantar el freno de mano hace
falta un proceso que ejecute la acción, y ese proceso no puede quedar abierto: levantar el kill switch
equivale a decirle al bot "seguí operando". Por eso:

  * escucha sólo en 127.0.0.1; nginx lo expone en /api/bot-control/ ;
  * exige un TOKEN (archivo `~/liq-bot/panel_token`, permisos 600) en el encabezado X-Panel-Token, comparado
    en tiempo constante. Sin archivo de token no arranca: falla cerrado;
  * 5 intentos fallidos desde una IP bloquean esa IP 10 minutos;
  * una sola acción posible (POST /reanudar), cuerpo de hasta 1 KB, y `confirmo: true` obligatorio;
  * no hace la acción él mismo: llama a `correr_bot.sh reanudar-seguro`, que carga las credenciales sólo en ese
    proceso hijo y verifica el estado real de la cuenta antes de levantar el freno (execution/control.py);
  * deja registro de cada intento.

    python3 bot_control.py --crear-token    crea el token si no existe (no lo imprime)
    python3 bot_control.py                  el servidor
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import secrets
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

logger = logging.getLogger("bot_control")

PUERTO = int(os.environ.get("BOT_CONTROL_PORT", "8092"))
TOKEN_PATH = Path(os.path.expanduser(os.environ.get("BOT_CONTROL_TOKEN", "~/liq-bot/panel_token")))
CORREDOR = os.environ.get("BOT_CORREDOR", os.path.expanduser("~/liq-collector/correr_bot.sh"))
TOKEN_MIN_LARGO = 16
INTENTOS_MAX = 5
VENTANA_BLOQUEO_S = 600
MAX_CUERPO = 1024


class Limitador:
    """Intentos fallidos por IP: a los INTENTOS_MAX, esa IP queda bloqueada VENTANA_BLOQUEO_S."""

    def __init__(self, maximo: int = INTENTOS_MAX, ventana: int = VENTANA_BLOQUEO_S,
                 reloj: Callable[[], float] = time.time):
        self.maximo, self.ventana, self.reloj = maximo, ventana, reloj
        self._fallos: Dict[str, List[float]] = {}
        self._lock = threading.Lock()

    def _recientes(self, ip: str) -> List[float]:
        ahora = self.reloj()
        self._fallos[ip] = [t for t in self._fallos.get(ip, []) if ahora - t < self.ventana]
        return self._fallos[ip]

    def bloqueada(self, ip: str) -> bool:
        with self._lock:
            return len(self._recientes(ip)) >= self.maximo

    def fallo(self, ip: str) -> None:
        with self._lock:
            self._recientes(ip).append(self.reloj())

    def acierto(self, ip: str) -> None:
        with self._lock:
            self._fallos.pop(ip, None)


def leer_token(ruta: Path = TOKEN_PATH) -> Optional[str]:
    try:
        t = ruta.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return t if len(t) >= TOKEN_MIN_LARGO else None


def crear_token(ruta: Path = TOKEN_PATH) -> bool:
    """Crea el token si no existe. Devuelve True si lo creó. Nunca lo imprime."""
    if leer_token(ruta):
        return False
    ruta.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(secrets.token_urlsafe(24) + "\n")
    os.chmod(ruta, 0o600)
    return True


def ejecutar_reanudar(quien: str) -> Tuple[int, Dict]:
    """Llama al corredor del bot. Devuelve (código HTTP, respuesta)."""
    try:
        r = subprocess.run([CORREDOR, "reanudar-seguro", quien], capture_output=True, text=True, timeout=90)
    except subprocess.TimeoutExpired:
        return 504, {"ok": False, "codigo": "timeout", "mensaje": "El bot tardó demasiado en responder. Revisá el estado."}
    except Exception as e:  # noqa: BLE001
        return 500, {"ok": False, "codigo": "error", "mensaje": f"No se pudo ejecutar la reanudación: {e}"}
    try:
        cuerpo = json.loads(r.stdout)
    except ValueError:
        logger.error("respuesta ilegible del corredor: %r %r", r.stdout[-300:], r.stderr[-300:])
        return 500, {"ok": False, "codigo": "error", "mensaje": "Respuesta inesperada del bot. Revisá los logs."}
    if cuerpo.get("ok"):
        return 200, cuerpo
    return 409, cuerpo


def crear_servidor(host: str, puerto: int, token: str,
                   ejecutar: Callable[[str], Tuple[int, Dict]] = ejecutar_reanudar,
                   limitador: Optional[Limitador] = None) -> ThreadingHTTPServer:
    limitador = limitador or Limitador()

    class Manejador(BaseHTTPRequestHandler):
        server_version = "bot-control"
        sys_version = ""

        def log_message(self, formato, *args):  # noqa: A003 — a journald, sin el IP crudo del socket
            logger.info("%s %s", self.address_string(), formato % args)

        def _responder(self, codigo: int, cuerpo: Dict) -> None:
            datos = json.dumps(cuerpo, ensure_ascii=False).encode("utf-8")
            self.send_response(codigo)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(datos)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(datos)

        def _ip(self) -> str:
            return (self.headers.get("X-Real-IP") or self.client_address[0]).strip()

        def do_GET(self):  # noqa: N802
            if self.path == "/salud":
                return self._responder(200, {"ok": True})
            return self._responder(404, {"ok": False, "mensaje": "no existe"})

        def do_POST(self):  # noqa: N802
            # Se consume el cuerpo ANTES de responder, aun si se va a rechazar: contestar sin leerlo corta
            # la conexión del cliente a mitad de la subida y se ve como un error de red en vez de un 4xx.
            largo = int(self.headers.get("Content-Length") or 0)
            crudo = self.rfile.read(largo) if 0 < largo <= MAX_CUERPO else b""
            if largo > MAX_CUERPO:
                self.rfile.read(min(largo, 65536))

            if self.path != "/reanudar":
                return self._responder(404, {"ok": False, "mensaje": "no existe"})
            ip = self._ip()

            origen, host = self.headers.get("Origin"), self.headers.get("Host")
            if origen and host and origen.split("://", 1)[-1] != host:
                return self._responder(403, {"ok": False, "mensaje": "origen no permitido"})

            if limitador.bloqueada(ip):
                logger.warning("IP bloqueada por intentos fallidos: %s", ip)
                return self._responder(429, {"ok": False, "codigo": "bloqueado",
                                             "mensaje": "Demasiados intentos fallidos. Probá en 10 minutos."})

            if largo <= 0 or largo > MAX_CUERPO:
                return self._responder(400, {"ok": False, "mensaje": "cuerpo inválido"})
            try:
                cuerpo = json.loads(crudo)
            except ValueError:
                return self._responder(400, {"ok": False, "mensaje": "cuerpo inválido"})

            enviado = self.headers.get("X-Panel-Token") or ""
            if not hmac.compare_digest(enviado.encode("utf-8"), token.encode("utf-8")):
                limitador.fallo(ip)
                logger.warning("token incorrecto desde %s", ip)
                time.sleep(0.5)                      # frena la fuerza bruta aun antes del bloqueo
                return self._responder(401, {"ok": False, "codigo": "token",
                                             "mensaje": "El token es incorrecto."})
            limitador.acierto(ip)

            if cuerpo.get("confirmo") is not True:
                return self._responder(400, {"ok": False, "codigo": "sin_confirmar",
                                             "mensaje": "Falta la confirmación explícita."})

            codigo, respuesta = ejecutar(f"panel:{ip}")
            logger.warning("reanudar desde %s -> %s %s", ip, codigo, respuesta.get("codigo"))
            return self._responder(codigo, respuesta)

    return ThreadingHTTPServer((host, puerto), Manejador)


def main(argv: List[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if "--crear-token" in argv:
        creado = crear_token()
        print(f"token {'creado' if creado else 'ya existía'} en {TOKEN_PATH} (permisos 600)")
        return 0
    token = leer_token()
    if not token:
        print(f"no hay un token válido en {TOKEN_PATH}: el servidor NO arranca (falla cerrado). "
              "Crear con: python3 bot_control.py --crear-token", file=sys.stderr)
        return 2
    srv = crear_servidor("127.0.0.1", PUERTO, token)
    logger.info("bot-control escuchando en 127.0.0.1:%d", PUERTO)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
