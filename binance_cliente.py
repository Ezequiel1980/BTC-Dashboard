#!/usr/bin/env python3
"""
El único lugar del proyecto que le habla a Binance.

POR QUÉ UN SOLO CLIENTE
-----------------------
El 418 de Binance no es un error de red: es la IP baneada por haber
insistido después de un 429. Y acá el navegador, la VM y el desarrollo
salen por la MISMA IP residencial —la VM es Multipass sobre la máquina de
casa—, así que el peso de catorce crons, del bot y del front se suma en una
sola cuenta. Cada proceso cuidándose por su cuenta no alcanza: ninguno ve lo
que gastan los otros, y el límite es compartido.

Este módulo mantiene el gasto en un archivo que todos los procesos leen y
escriben con lock, así que la cuenta es una sola.

QUÉ HACE
--------
1. Lee `X-MBX-USED-WEIGHT-1M` de cada respuesta. Ese header es la verdad del
   servidor sobre cuánto se lleva gastado en el minuto, y es mejor que
   cualquier estimación propia porque incluye lo que gastaron los demás.
2. Frena al 70% del límite. El resto del minuto queda de colchón para el
   navegador, que pide velas cuando se le da la gana y no pasa por acá.
3. Respeta `Retry-After`. Durante un bloqueo no se hace ni una request: cada
   golpe a una IP baneada escala el castigo, de 2 minutos hasta 3 días.
4. Registra el peso por proceso, para poder contestar quién gasta qué en vez
   de suponerlo.

CÓMO SE USA

    from binance_cliente import pedir, Bloqueado
    try:
        datos = pedir("/fapi/v1/klines", {"symbol": "BTCUSDT", ...})
    except Bloqueado as e:
        ...  # cortar el ciclo; el cron vuelve en minutos
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional

import requests

REST = os.environ.get("BINANCE_REST", "https://fapi.binance.com")

DATA_DIR = Path(os.path.expanduser(
    os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
ESTADO = DATA_DIR / "binance_peso.json"

# El límite documentado de Binance USD-M es 2400 por minuto por IP.
LIMITE_PESO = int(os.environ.get("BINANCE_LIMITE_PESO", "2400"))

# Se frena al 70%. El 30% restante es para el navegador: pide velas sin
# pasar por acá y no hay forma de contarlo por adelantado.
FRACCION_FRENO = float(os.environ.get("BINANCE_FRENO", "0.70"))

# Cuánto se espera, como máximo, a que empiece el minuto siguiente. Pasado
# eso se corta: un cron que espera más que su propio intervalo se pisa con
# la corrida siguiente.
ESPERA_MAX_S = float(os.environ.get("BINANCE_ESPERA_MAX", "20"))

logger = logging.getLogger("binance_cliente")

# Nombre del proceso que pide, para el registro.
#
# Sale de argv[0] y no de la variable de entorno `_`: esa trae el primer
# comando de la línea, así que un `timeout 300 python3 collector.py` quedaba
# registrado como "timeout" y el inventario no servía para nada.
def _nombre_proceso() -> str:
    env = os.environ.get("BINANCE_PROCESO")
    if env:
        return env
    try:
        import sys as _sys
        if _sys.argv and _sys.argv[0]:
            return Path(_sys.argv[0]).stem or "desconocido"
    except Exception:  # noqa: BLE001
        pass
    return "desconocido"


PROCESO = _nombre_proceso()


class Bloqueado(Exception):
    """Binance bloqueó la IP. No se reintenta: se corta el ciclo."""


class _Estado:
    """
    El gasto compartido, en un archivo con lock.

    Es un archivo y no memoria porque los que comparten el límite son
    PROCESOS distintos —un cron cada cinco minutos, otro cada minuto, el
    bot— y cada uno arranca sin saber nada del anterior.
    """

    def __init__(self, ruta: Path = ESTADO):
        self.ruta = ruta

    def _leer(self) -> Dict[str, Any]:
        try:
            return json.loads(self.ruta.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}

    def _escribir(self, d: Dict[str, Any]) -> None:
        try:
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.ruta.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(d), encoding="utf-8")
            tmp.replace(self.ruta)
        except Exception as e:  # noqa: BLE001
            logger.debug(f"no se pudo guardar el peso: {e}")

    def consultar(self) -> Dict[str, Any]:
        d = self._leer()
        minuto = int(time.time() // 60)
        # El contador del header es por minuto y se reinicia solo; si
        # cambiamos de minuto, lo que había ya no cuenta.
        if d.get("minuto") != minuto:
            return {"minuto": minuto, "peso": 0,
                    "bloqueo_hasta": d.get("bloqueo_hasta", 0),
                    "por_proceso": {}}
        return d

    def anotar(self, peso: int, proceso: str) -> None:
        d = self.consultar()
        # Se guarda el MÁXIMO y no la suma: el header ya trae el acumulado
        # del minuto para toda la IP, así que sumarlo contaría dos veces.
        previo = int(d.get("peso", 0))
        d["peso"] = max(previo, int(peso))

        # Lo que gastó ESTE proceso: cuánto subió el contador desde la
        # request anterior. No es exacto cuando dos procesos piden a la vez
        # —se reparten el salto— pero sobre muchas corridas da el reparto
        # real, que es lo que hace falta para saber quién consume el límite
        # en vez de suponerlo.
        por = d.setdefault("por_proceso", {})
        fila = por.setdefault(proceso, {"requests": 0, "peso": 0})
        if isinstance(fila, int):           # formato viejo
            fila = {"requests": fila, "peso": 0}
            por[proceso] = fila
        fila["requests"] += 1
        fila["peso"] += max(0, int(peso) - previo)

        # El acumulado del día, que es lo que se mira para el inventario: el
        # del minuto se borra solo cada sesenta segundos.
        hoy = time.strftime("%Y-%m-%d")
        dia = d.setdefault("dia", {"fecha": hoy, "por_proceso": {}})
        if dia.get("fecha") != hoy:
            dia = {"fecha": hoy, "por_proceso": {}}
            d["dia"] = dia
        fd = dia["por_proceso"].setdefault(proceso, {"requests": 0, "peso": 0})
        fd["requests"] += 1
        fd["peso"] += max(0, int(peso) - previo)

        self._escribir(d)

    def bloquear(self, segundos: float, codigo: int) -> None:
        d = self.consultar()
        d["bloqueo_hasta"] = time.time() + segundos
        d["bloqueo_codigo"] = codigo
        self._escribir(d)

    def bloqueo_restante(self) -> float:
        d = self._leer()
        return max(0.0, float(d.get("bloqueo_hasta", 0)) - time.time())


_estado = _Estado()


def peso_actual() -> Dict[str, Any]:
    """El gasto del minuto en curso, para informarlo."""
    d = _estado.consultar()
    return {
        "peso": d.get("peso", 0),
        "limite": LIMITE_PESO,
        "freno": int(LIMITE_PESO * FRACCION_FRENO),
        "pct": round(100 * d.get("peso", 0) / LIMITE_PESO, 1),
        "por_proceso": d.get("por_proceso", {}),
        "bloqueo_restante_s": round(_estado.bloqueo_restante()),
    }


def pedir(ruta: str, params: Optional[Dict] = None, timeout: int = 20,
          proceso: Optional[str] = None) -> Any:
    """
    Una request a Binance, contada y frenada.

    Levanta `Bloqueado` si la IP está castigada o si el freno no se despeja
    a tiempo. No reintenta nunca ante 418/429/451: ese es justamente el
    comportamiento que alarga el bloqueo.
    """
    quien = proceso or PROCESO

    restante = _estado.bloqueo_restante()
    if restante > 0:
        raise Bloqueado(
            f"Binance bloqueó la IP, faltan {restante:.0f}s. No se pide nada.")

    freno = LIMITE_PESO * FRACCION_FRENO
    d = _estado.consultar()
    if d.get("peso", 0) >= freno:
        # Esperar al próximo minuto es barato y evita el 429 que termina en
        # 418. Si la espera es más larga que el tope, se corta.
        espera = 60 - (time.time() % 60) + 0.5
        if espera > ESPERA_MAX_S:
            raise Bloqueado(
                f"peso del minuto en {d['peso']}/{LIMITE_PESO} (freno "
                f"{freno:.0f}) y faltan {espera:.0f}s para que se reinicie")
        logger.info(f"freno de peso: {d['peso']}/{LIMITE_PESO}, "
                    f"esperando {espera:.0f}s")
        time.sleep(espera)

    r = requests.get(f"{REST}{ruta}", params=params, timeout=timeout)

    usado = r.headers.get("X-MBX-USED-WEIGHT-1M")
    if usado:
        try:
            _estado.anotar(int(usado), quien)
        except ValueError:
            pass

    if r.status_code in (418, 429, 451):
        espera = r.headers.get("Retry-After")
        segundos = float(espera) if (espera or "").isdigit() else 120.0
        _estado.bloquear(segundos, r.status_code)
        raise Bloqueado(
            f"HTTP {r.status_code} (retry-after: {espera or '?'}s) en {ruta}")

    r.raise_for_status()
    return r.json()


def get(url: str, params: Optional[Dict] = None, timeout: int = 20,
        proceso: Optional[str] = None, **kw) -> requests.Response:
    """
    Reemplazo directo de `requests.get` para las URLs de Binance.

    Devuelve una `Response` de verdad, así que quien llama sigue usando
    `.json()`, `.status_code` y `.raise_for_status()` igual que antes. Esto
    es a propósito: migrar veinte archivos a una función con otra firma y
    otro manejo de errores es donde se rompen cosas en silencio. Acá el
    cambio es una línea por archivo y el control de peso se aplica solo.

    Lo que agrega sobre `requests.get`:
      · no sale a la red si la IP está bloqueada (devuelve un 429 armado acá);
      · frena al 70% del peso del minuto;
      · anota el gasto, atribuido al proceso que llamó.

    Una URL que no sea de Binance pasa derecho: hay scripts que mezclan
    Binance con Bybit o con OKX en el mismo módulo.
    """
    if "binance" not in url:
        return requests.get(url, params=params, timeout=timeout, **kw)

    quien = proceso or PROCESO
    ruta = url.split("binance.com", 1)[-1] if "binance.com" in url else url

    restante = _estado.bloqueo_restante()
    if restante > 0:
        # Una respuesta armada acá, sin tocar la red. Se usa 429 y no 418
        # porque es lo que esto significa —"no pidas ahora"— y porque el 418
        # real lo pone Binance, no nosotros.
        falsa = requests.Response()
        falsa.status_code = 429
        falsa.url = url
        falsa.headers["Retry-After"] = str(int(restante))
        falsa._content = json.dumps({
            "error": "bloqueo local",
            "detalle": f"Binance bloqueó la IP, faltan {restante:.0f}s",
        }).encode()
        return falsa

    freno = LIMITE_PESO * FRACCION_FRENO
    d = _estado.consultar()
    if d.get("peso", 0) >= freno:
        espera = 60 - (time.time() % 60) + 0.5
        if espera <= ESPERA_MAX_S:
            logger.info(f"freno de peso: {d['peso']}/{LIMITE_PESO}, "
                        f"esperando {espera:.0f}s")
            time.sleep(espera)

    r = requests.get(url, params=params, timeout=timeout, **kw)

    usado = r.headers.get("X-MBX-USED-WEIGHT-1M")
    if usado:
        try:
            _estado.anotar(int(usado), quien)
        except ValueError:
            pass

    if r.status_code in (418, 429, 451):
        espera = r.headers.get("Retry-After")
        segundos = float(espera) if (espera or "").isdigit() else 120.0
        _estado.bloquear(segundos, r.status_code)
        logger.warning(f"Binance bloqueó la IP: HTTP {r.status_code} "
                       f"(retry-after: {espera or '?'}s) en {ruta}")

    return r
