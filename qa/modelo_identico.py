#!/usr/bin/env python3
"""
¿El modelo de pools nuevo da EXACTAMENTE lo mismo que el actual?

La regla: la salida del mapa tiene que ser idéntica, byte a byte (salvo los campos de fecha de generación), ANTES de reemplazar
nada. Y comparando sobre los MISMOS datos de entrada: si cada versión bajara por su cuenta, diferirían por el momento de la descarga
y no por el código. Por eso:

  * `capturar` baja UNA vez de Binance las series crudas (klines 5m y 1m, openInterestHist, topLongShortPositionRatio) y las guarda;
  * `comparar` corre las dos versiones contra un "Binance falso" que sirve esa copia (con los mismos parámetros, paginación y
    límites que la API), con el reloj congelado. Ninguna toca la red.

Escenarios (todos se comparan contra la salida de la versión ACTUAL bajando todo de cero):
  A  versión nueva, caché vacío
  B  nueva: un ciclo 5 min antes (con las últimas velas EN CURSO y las muestras recientes sin revisar) y luego el ciclo final
  C  nueva: cuatro ciclos consecutivos de 5 min
  D  control NEGATIVO: la nueva con la ventana de revisión del OI en ~0 tiene que DIFERIR (si no, la prueba no detecta nada)

    python3 qa/modelo_identico.py capturar --salida datos.json.gz [--symbols BTCUSDT,ETHUSDT] [--dias 28]
    python3 qa/modelo_identico.py comparar --datos datos.json.gz --ref liq_pools_eventos_ref.py --nuevo liq_pools_eventos.py
"""

from __future__ import annotations

import argparse
import gzip
import importlib.util
import json
import os
import re
import sys
import tempfile
import threading
import time as _time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

REPO = Path(__file__).resolve().parent.parent
PASO = {"1m": 60_000, "5m": 300_000}
RUTAS_SERIE = {"openInterestHist": "sumOpenInterest", "topLongShortPositionRatio": "longShortRatio"}
CAMPOS_FECHA = re.compile(rb'"generado_at"\s*:\s*"[^"]*"')


# ── El Binance falso ──────────────────────────────────────────────────────────────────────────

class Mercado:
    """Sirve una copia congelada de los datos con la misma semántica que la API. `ahora_ms` manda: no devuelve nada posterior."""

    def __init__(self, datos: Dict, final_ms: int):
        self.k: Dict[Tuple[str, str], List[List]] = {tuple(k.split("|")): v for k, v in datos["klines"].items()}
        self.s: Dict[Tuple[str, str], List[Dict]] = {tuple(k.split("|")): v for k, v in datos["series"].items()}
        self.final_ms = final_ms
        self.ahora_ms = final_ms
        self.llamadas = 0
        self._lock = threading.Lock()

    # En cualquier foto ANTERIOR a la final, lo reciente todavía no está "asentado": la vela en curso trae valores parciales y las
    # muestras de las últimas horas, valores sin revisar. En la foto final se sirve la copia tal cual.
    def _vela(self, fila, paso):
        if self.ahora_ms >= self.final_ms or int(fila[0]) + paso <= self.ahora_ms:
            return fila
        f = list(fila)
        for i in (2, 4, 5, 7):
            f[i] = f"{float(f[i]) * 0.5:.8f}"
        return f

    def _muestra(self, fila, campo):
        if self.ahora_ms >= self.final_ms or int(fila["timestamp"]) <= self.ahora_ms - 3 * 3600_000:
            return fila
        f = dict(fila)
        f[campo] = f"{float(f[campo]) * 1.01:.8f}"
        return f

    def get(self, ruta: str, params: Dict, intentos: int = 3):
        with self._lock:
            self.llamadas += 1
        symbol = params["symbol"]
        if ruta == "/fapi/v1/klines":
            paso = PASO[params["interval"]]
            filas = self.k.get((symbol, params["interval"]), [])
            ini = int(params.get("startTime", 0))
            out = [self._vela(f, paso) for f in filas if ini <= int(f[0]) <= self.ahora_ms][: int(params["limit"])]
            return out
        nombre = ruta.rsplit("/", 1)[-1]
        filas = self.s.get((nombre, symbol), [])
        fin = min(int(params.get("endTime", self.ahora_ms)), self.ahora_ms)
        campo = RUTAS_SERIE[nombre]
        sel = [f for f in filas if int(f["timestamp"]) <= fin]
        return [self._muestra(f, campo) for f in sel[-int(params["limit"]):]]


# ── Carga de una versión del modelo con reloj congelado y sin red ─────────────────────────────────

class _Reloj:
    def __init__(self):
        self.ms = 0


def cargar_modelo(ruta: Path, nombre: str, data_dir: Path, reloj: _Reloj, mercado: Mercado, env: Optional[Dict[str, str]] = None):
    """El modelo como módulo aislado: DATA_DIR propio, `datetime`/`time` congelados y `_get` contra el mercado falso."""
    for k in [k for k in os.environ if k.startswith("LIQ_EVENTOS_")]:
        del os.environ[k]
    os.environ["LIQ_DATA_DIR"] = str(data_dir)
    os.environ.update(env or {})
    for m in ("modelo_cache", "binance_cliente", "simbolos_mapa"):
        sys.modules.pop(m, None)                       # que cada carga lea su propio entorno
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    spec = importlib.util.spec_from_file_location(nombre, str(ruta))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[nombre] = mod
    spec.loader.exec_module(mod)

    class DT(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromtimestamp(reloj.ms / 1000, tz)

    class T:
        time = staticmethod(lambda: reloj.ms / 1000)
        sleep = staticmethod(lambda s: None)
        perf_counter = staticmethod(_time.perf_counter)

    mod.datetime = DT
    mod.time = T
    mod._get = mercado.get
    mod.DATA_DIR = data_dir
    return mod


def correr(mod, simbolos: List[str], argv_extra: Optional[List[str]] = None) -> None:
    viejo = sys.argv
    sys.argv = ["liq_pools_eventos.py", "--symbols", ",".join(simbolos)] + (argv_extra or [])
    try:
        mod.main()
    finally:
        sys.argv = viejo


def salida(data_dir: Path) -> Dict[str, bytes]:
    """Los archivos que escribe el modelo, sin los campos de fecha de generación."""
    out = {}
    for f in sorted(Path(data_dir).glob("liq_pools_eventos_*.json")):
        out[f.name] = CAMPOS_FECHA.sub(b'"generado_at":"<fecha>"', f.read_bytes())
    return out


def diferencias(a: Dict[str, bytes], b: Dict[str, bytes]) -> List[str]:
    dif = []
    for nombre in sorted(set(a) | set(b)):
        if nombre not in a or nombre not in b:
            dif.append(f"{nombre}: sólo en {'ref' if nombre in a else 'nueva'}")
        elif a[nombre] != b[nombre]:
            i = next((i for i, (x, y) in enumerate(zip(a[nombre], b[nombre])) if x != y), min(len(a[nombre]), len(b[nombre])))
            dif.append(f"{nombre}: difiere desde el byte {i} ({len(a[nombre])} vs {len(b[nombre])} bytes)")
    return dif


# ── Escenarios ────────────────────────────────────────────────────────────────────────────────────

def ejecutar(datos: Dict, ref: Path, nuevo: Path, simbolos: List[str], dias: Optional[int] = None, log=print) -> Dict:
    final_ms = int(datos["capturado_ms"])
    env_dias = {"LIQ_EVENTOS_DIAS_MAX": str(dias)} if dias else {}
    res: Dict = {"escenarios": {}}

    def una(nombre, ruta, ciclos_ms, env=None):
        """Corre `ruta` en cada instante de `ciclos_ms` (el último es el que se compara) sobre un mismo directorio de datos."""
        with tempfile.TemporaryDirectory() as tmp:
            reloj, merc = _Reloj(), Mercado(datos, final_ms)
            llamadas = []
            for ms in ciclos_ms:
                reloj.ms = merc.ahora_ms = ms
                merc.llamadas = 0
                mod = cargar_modelo(ruta, f"{nombre}_{ms}", Path(tmp), reloj, merc, {**env_dias, **(env or {})})
                correr(mod, simbolos)
                llamadas.append(merc.llamadas)
            return salida(Path(tmp)), llamadas

    t0 = _time.time()
    ref_out, ref_llam = una("ref", ref, [final_ms])
    log(f"referencia (versión actual, desde cero): {len(ref_out)} archivos, {ref_llam[-1]} requests, {_time.time() - t0:.0f}s")
    res["referencia"] = {"archivos": len(ref_out), "requests": ref_llam[-1]}

    escenarios = {
        "A: nueva, caché vacío": ([final_ms], None, True),
        "B: nueva, un ciclo previo (5 min antes)": ([final_ms - 300_000, final_ms], None, True),
        "C: nueva, cuatro ciclos consecutivos": ([final_ms - 900_000, final_ms - 600_000, final_ms - 300_000, final_ms], None, True),
        "D (control negativo): ventana de revisión del OI ~0": ([final_ms - 300_000, final_ms],
                                                               {"LIQ_EVENTOS_REV_SERIE_H": "0.0001"}, False),
    }
    for nombre, (ciclos, env, debe_igualar) in escenarios.items():
        out, llam = una("nueva", nuevo, ciclos, env)
        dif = diferencias(ref_out, out)
        ok = (not dif) if debe_igualar else bool(dif)
        res["escenarios"][nombre] = {"ok": ok, "diferencias": dif[:5], "requests_por_ciclo": llam}
        log(f"{'OK  ' if ok else 'FALLA'} {nombre}: "
            + ("idéntica byte a byte" if debe_igualar and ok else "")
            + (f" detectó la diferencia esperada ({len(dif)} archivos)" if (not debe_igualar and ok) else "")
            + (f" DIFERENCIAS: {dif[:3]}" if not ok else "")
            + f" · requests por ciclo {llam}")
    res["ok"] = all(e["ok"] for e in res["escenarios"].values())
    return res


# ── Captura ───────────────────────────────────────────────────────────────────────────────────────

def capturar(simbolos: List[str], dias: int, destino: Path) -> None:
    """Baja UNA vez los datos crudos con el cliente real y los guarda. Se corre en la VM (la que tiene acceso a Binance)."""
    sys.path.insert(0, str(REPO))
    import liq_pools_eventos as M
    crudo: Dict = {"klines": {}, "series": {}}
    ahora = datetime.now(timezone.utc)
    desde = datetime.fromtimestamp(ahora.timestamp() - dias * 86400, timezone.utc)
    for s in simbolos:
        for iv in ("5m", "1m"):
            filas = M._klines_tramo(s, iv, int(desde.timestamp() * 1000), int(ahora.timestamp() * 1000))[0]
            crudo["klines"][f"{s}|{iv}"] = filas
        for nombre in RUTAS_SERIE:
            out, cursor, filas = {}, int(ahora.timestamp() * 1000), []
            for _ in range(40):
                lote = M._get(f"/futures/data/{nombre}", {"symbol": s, "period": "5m", "endTime": cursor, "limit": 500})
                if not lote:
                    break
                nuevos = [f for f in lote if int(f["timestamp"]) not in out]
                for f in lote:
                    out[int(f["timestamp"])] = f
                mas_viejo = min(int(f["timestamp"]) for f in lote)
                if not nuevos or mas_viejo >= cursor or mas_viejo < int(desde.timestamp() * 1000):
                    break
                cursor = mas_viejo - 1
                _time.sleep(0.2)
            crudo["series"][f"{nombre}|{s}"] = [out[t] for t in sorted(out)]
        print(f"capturado {s}: " + ", ".join(f"{k.split('|')[1]}={len(v)}" for k, v in crudo["klines"].items() if k.startswith(s))
              + " · " + ", ".join(f"{k.split('|')[0][:6]}={len(v)}" for k, v in crudo["series"].items() if k.endswith(s)))
    crudo["capturado_ms"] = int(ahora.timestamp() * 1000)
    crudo["simbolos"], crudo["dias"] = simbolos, dias
    with gzip.open(destino, "wt", encoding="utf-8") as f:
        json.dump(crudo, f, separators=(",", ":"))
    print(f"guardado {destino} ({destino.stat().st_size / 1e6:.1f} MB)")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("capturar")
    c.add_argument("--salida", required=True)
    c.add_argument("--symbols", default="BTCUSDT,ETHUSDT")
    c.add_argument("--dias", type=int, default=28)
    k = sub.add_parser("comparar")
    k.add_argument("--datos", required=True)
    k.add_argument("--ref", required=True)
    k.add_argument("--nuevo", required=True)
    k.add_argument("--symbols", default=None)
    k.add_argument("--dias", type=int, default=None)
    k.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    if a.cmd == "capturar":
        capturar([s.strip().upper() for s in a.symbols.split(",") if s.strip()], a.dias, Path(a.salida))
        return 0
    with gzip.open(a.datos, "rt", encoding="utf-8") as f:
        datos = json.load(f)
    simbolos = [s.strip().upper() for s in a.symbols.split(",")] if a.symbols else datos["simbolos"]
    res = ejecutar(datos, Path(a.ref), Path(a.nuevo), simbolos, a.dias)
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    print("RESULTADO:", "IDÉNTICO, se puede desplegar" if res["ok"] else "NO DESPLEGAR: hay diferencias")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
