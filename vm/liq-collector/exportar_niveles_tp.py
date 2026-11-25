#!/usr/bin/env python3
"""
exportar_niveles_tp.py — convierte el mapa de liquidaciones por eventos en un CSV pequeño para leerlo desde un indicador de TakeProfit (Indie).

Qué hace: del mapa que escribe el ciclo (liq_eventos_mapa_<SIM>.json) toma el perfil vigente (`acumulados`: monto vivo por fila de precio) de una temporalidad, lo agrupa en niveles y deja los N niveles más
grandes de cada lado (largos por debajo del precio, cortos por encima). Una fila por foto del mapa, con la hora de la foto (`generado_at`): lo que se ve en una barra es lo
que el sistema mostraba en ese momento, sin mirar el futuro.

Por qué ancho (una fila por foto) y no una fila por nivel: Indie lee filas con marca de tiempo estrictamente creciente y hasta 64 campos por fila. N=15 por lado da 61 campos.

Formato del CSV (<SIMBOLO>.csv):
    time,precio,l1p,l1m,...,l15p,l15m,s1p,s1m,...,s15p,s15m
    l = largos (liquidaciones de largos, debajo del precio); s = cortos (arriba). p = precio del nivel; m = monto en MILLONES de USD.
    El nivel 1 es el más CERCANO al precio. Si hay menos de N niveles, las celdas sobrantes quedan vacías.

Segundo archivo, <SIMBOLO>_mapa.csv: el mismo perfil vigente pero DENSO, para dibujar un mapa de calor: la suma de monto (millones de USD) por banda de precio.
    time,precio,base,step,b1,...,b60   — la banda i cubre [base+(i-1)*step, base+i*step). `step` es un número redondo (~0,5 % del precio); `base` es múltiplo de `step`,
    así las bandas de fotos distintas coinciden y las celdas alinean. 63 campos (el límite de Indie es 64).

Reglas:
  * Sólo LECTURA del colector: no toca el modelo, el bot ni Telegram. No muestra puntaje ni predicción: sólo tamaño y precio de los pools.
  * Idempotente: no agrega una fila con hora igual o anterior a la última. Escritura atómica (tmp + replace).
  * No exporta un mapa viejo (más de MAX_EDAD_MIN min): el ciclo está frenado.
  * `--desde-archivo` reconstruye la historia con las fotos de ~/liq-archivo/mapa_ciclo (lo que el sistema mostró), de la más vieja a la más nueva.
  * No sube nada a ningún lado: dejar el CSV en disco es todo. La subida es un paso aparte.

    python exportar_niveles_tp.py                       # BTCUSDT y ETHUSDT, agrega la foto actual
    python exportar_niveles_tp.py --desde-archivo       # rehace el CSV desde las fotos archivadas
"""
from __future__ import annotations

import csv
import json
import lzma
import math
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA_DIR = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR", "~/liq-collector")))
ARCHIVO_DIR = Path(os.path.expanduser(os.environ.get("LIQ_ARCHIVO_DIR", "~/liq-archivo/mapa_ciclo")))
SALIDA_DIR = Path(os.path.expanduser(os.environ.get("TP_SALIDA_DIR", "~/liq-archivo/tp_export")))
SIMBOLOS = [s.strip().upper() for s in os.environ.get("TP_SIMBOLOS", "BTCUSDT,ETHUSDT").split(",") if s.strip()]
TEMPORALIDAD = os.environ.get("TP_TEMPORALIDAD", "1h")
N_NIVELES = int(os.environ.get("TP_N", "15"))
BIN_PCT = float(os.environ.get("TP_BIN_PCT", "0.25"))          # ancho de cada fila de precio, en % del precio
SEP_PCT = float(os.environ.get("TP_SEP_PCT", "0.6"))           # separación mínima entre dos niveles elegidos, en % del precio
RANGO_PCT = float(os.environ.get("TP_RANGO_PCT", "20"))        # sólo pools a menos de este % del precio
MAX_EDAD_MIN = float(os.environ.get("TP_MAX_EDAD_MIN", "25"))
RETENER_DIAS = float(os.environ.get("TP_RETENER_DIAS", "60"))
N_BANDAS = 60
BANDA_PCT = float(os.environ.get("TP_BANDA_PCT", "0.5"))       # ancho objetivo de cada banda del mapa de calor, en % del precio
NOMBRE = re.compile(r"^(\d{8}T\d{4}Z)\.json\.xz$")


def encabezado(n: int = N_NIVELES) -> list[str]:
    cols = ["time", "precio"]
    for lado in ("l", "s"):
        for k in range(1, n + 1):
            cols += [f"{lado}{k}p", f"{lado}{k}m"]
    return cols


def encabezado_mapa(n: int = N_BANDAS) -> list[str]:
    return ["time", "precio", "base", "step"] + [f"b{i}" for i in range(1, n + 1)]


def paso_redondo(crudo: float) -> float:
    """El número redondo (1, 2, 2.5, 5 × 10^k) más cercano a `crudo`."""
    mag = 10.0 ** math.floor(math.log10(crudo))
    return min((f * mag for f in (1.0, 2.0, 2.5, 5.0, 10.0)), key=lambda c: abs(c - crudo))


def fila_mapa(mapa: dict, tf: str = TEMPORALIDAD, n: int = N_BANDAS, banda_pct: float = BANDA_PCT) -> list[str]:
    """Una fila del mapa de calor: monto vivo (millones de USD) por banda de precio, centrado en el precio de la foto."""
    precio = float(mapa["precio"])
    step = paso_redondo(precio * banda_pct / 100.0)
    base = math.floor((precio - n * step / 2.0) / step) * step
    bandas = [0.0] * n
    for lado in ("long", "short"):
        for r in mapa["timeframes"][tf]["acumulados"].get(lado, []):
            i = math.floor((float(r["precio"]) - base) / step)
            if 0 <= i < n:
                bandas[i] += float(r["notional"])
    return [mapa["generado_at"], f"{precio:g}", f"{base:g}", f"{step:g}"] + [f"{b / 1e6:.2f}" for b in bandas]


def _parsear(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def niveles_de(mapa: dict, tf: str = TEMPORALIDAD, n: int = N_NIVELES, bin_pct: float = BIN_PCT, sep_pct: float = SEP_PCT,
               rango_pct: float = RANGO_PCT) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """(largos, cortos): hasta n niveles (precio, monto USD) por lado, los más grandes, ordenados del más cercano al precio al más lejano."""
    precio = float(mapa["precio"])
    perfil = mapa["timeframes"][tf]["acumulados"]                  # el perfil vigente del mapa: monto vivo por fila de precio, un lado cada lista
    ancho = precio * bin_pct / 100.0
    acum: dict[tuple[str, int], list[float]] = {}                  # (lado, fila) -> [monto total, suma monto*precio]
    for lado in ("long", "short"):
        for r in perfil.get(lado, []):
            p, m = float(r["precio"]), float(r["notional"])
            if m <= 0 or abs(p / precio - 1.0) * 100.0 > rango_pct:
                continue
            a = acum.setdefault((lado, math.floor(p / ancho)), [0.0, 0.0])
            a[0] += m
            a[1] += m * p

    def elegir(lado: str) -> list[tuple[float, float]]:
        filas = sorted(((m, sp / m) for (l, _), (m, sp) in acum.items() if l == lado and m > 0), reverse=True)   # de mayor a menor monto
        elegidos: list[tuple[float, float]] = []
        for m, p in filas:
            if len(elegidos) >= n:
                break
            if all(abs(p - q) / precio * 100.0 >= sep_pct for q, _ in elegidos):                                # no dos niveles pegados
                elegidos.append((p, m))
        elegidos.sort(key=lambda r: -r[0] if lado == "long" else r[0])                                          # el más cercano primero
        return elegidos

    return elegir("long"), elegir("short")


def fila_de(mapa: dict, n: int = N_NIVELES, **kw) -> list[str]:
    largos, cortos = niveles_de(mapa, n=n, **kw)
    fila = [mapa["generado_at"], f"{float(mapa['precio']):g}"]
    for lista in (largos, cortos):
        for k in range(n):
            if k < len(lista):
                p, m = lista[k]
                fila += [f"{p:.2f}", f"{m / 1e6:.3f}"]
            else:
                fila += ["", ""]
    return fila


# tipo -> (constructor de fila, encabezado, sufijo del archivo)
TIPOS = {"niveles": (fila_de, encabezado, ""), "mapa": (fila_mapa, encabezado_mapa, "_mapa")}


def _ultima_hora(ruta: Path) -> str:
    """El `time` de la última fila del CSV, o '' si no existe o está vacío."""
    if not ruta.exists():
        return ""
    ultima = ""
    with ruta.open(encoding="utf-8", newline="") as f:
        for r in csv.reader(f):
            if r and r[0] != "time":
                ultima = r[0]
    return ultima


def _escribir_atomico(ruta: Path, filas: list[list[str]], columnas: list[str]) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(columnas)
        w.writerows(filas)
    os.replace(tmp, ruta)


def _leer_filas(ruta: Path) -> list[list[str]]:
    if not ruta.exists():
        return []
    with ruta.open(encoding="utf-8", newline="") as f:
        return [r for r in csv.reader(f) if r and r[0] != "time"]


def agregar_actual(simbolo: str, ahora: datetime | None = None, tipo: str = "niveles") -> str:
    """'ok', 'ya' (esa hora ya estaba), 'viejo', 'sin_archivo' o 'ilegible'."""
    constructor, columnas, sufijo = TIPOS[tipo]
    ahora = ahora or datetime.now(timezone.utc)
    origen = DATA_DIR / f"liq_eventos_mapa_{simbolo}.json"
    if not origen.exists():
        return "sin_archivo"
    try:
        mapa = json.loads(origen.read_text(encoding="utf-8"))
        gen = _parsear(mapa["generado_at"])
        fila = constructor(mapa)
    except Exception:                                              # noqa: BLE001
        return "ilegible"
    if (ahora - gen).total_seconds() > MAX_EDAD_MIN * 60:
        return "viejo"
    ruta = SALIDA_DIR / f"{simbolo}{sufijo}.csv"
    if _ultima_hora(ruta) >= mapa["generado_at"]:                   # mismo formato ISO en UTC: comparar texto es comparar tiempo
        return "ya"
    filas = _leer_filas(ruta)
    filas.append(fila)
    corte = (gen - timedelta(days=RETENER_DIAS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    filas = [f for f in filas if f[0] >= corte]
    _escribir_atomico(ruta, filas, columnas())
    return "ok"


def reconstruir_desde_archivo(simbolo: str, tipo: str = "niveles") -> int:
    """Rehace el CSV con las fotos archivadas (las que el sistema mostró), de la más vieja a la más nueva. Devuelve cuántas filas escribió."""
    constructor, columnas, sufijo = TIPOS[tipo]
    carpeta = ARCHIVO_DIR / simbolo
    fotos = sorted(f for f in carpeta.glob("*.json.xz") if NOMBRE.match(f.name))
    filas: list[list[str]] = []
    ultima = ""
    for f in fotos:
        try:
            mapa = json.loads(lzma.decompress(f.read_bytes()))
            fila = constructor(mapa)
        except Exception:                                          # noqa: BLE001  — una foto rota no frena la historia
            continue
        if fila[0] <= ultima:
            continue
        filas.append(fila)
        ultima = fila[0]
    if filas:
        _escribir_atomico(SALIDA_DIR / f"{simbolo}{sufijo}.csv", filas, columnas())
    return len(filas)


def main(argv: list[str]) -> int:
    historia = "--desde-archivo" in argv
    simbolos = [a.upper() for a in argv if not a.startswith("--")] or SIMBOLOS
    fallos = 0
    resumen: dict[str, object] = {}
    for s in simbolos:
        for tipo, (_, _, sufijo) in TIPOS.items():
            clave = s + sufijo
            try:
                resumen[clave] = reconstruir_desde_archivo(s, tipo) if historia else agregar_actual(s, tipo=tipo)
            except Exception as e:                                 # noqa: BLE001
                resumen[clave], fallos = f"FALLO ({e})", fallos + 1
    print(f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} exportar_niveles_tp: {resumen}", flush=True)
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
