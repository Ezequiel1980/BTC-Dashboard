#!/usr/bin/env python3
"""
replay_intradia.py — el mapa de liquidaciones intradía (5m/15m/1h/4h) "como se habría calculado en el instante t", sin mirar lo posterior.

POR QUÉ HACE FALTA ESTO (y por qué no alcanza con cortar el JSON)
El mapa por eventos pinta cada pool con su valor FINAL y descarta los pools ya cerrados: cortar el JSON actual en una columna mostraría el futuro.
Lo honesto es volver a CORRER el modelo y el render con los datos de entrada recortados en t. Es lo que hace este script, con la misma mecánica que
`qa/modelo_identico.py` (el modelo real cargado con reloj congelado y un "Binance falso"), pero con una diferencia que importa:

  * el mercado falso de acá sirve SÓLO velas ya CERRADAS en t (`apertura + paso <= t`). El del arnés sirve también la vela en curso con sus valores
    finales: para comparar versiones del modelo da igual, para un replay sería filtrar el futuro (esa vela todavía no existía completa).

QUÉ ES Y QUÉ NO ES
  * Es lo que el modelo calcula con los datos ASENTADOS hasta t. No es la captura de pantalla de lo que mostraba el mapa en vivo a esa hora:
    en vivo la última vela venía parcial y las últimas horas de interés abierto sin revisar (el histórico sólo guarda el valor final).
  * Los últimos ~28 días de OI salen de la API (la retención de Binance); lo anterior, del archivo de Binance Vision (94,5% de las muestras idénticas, el
    resto difiere <3% por revisiones). Cada cuadro dice de dónde salió.
  * Es ayuda visual: no mide ninguna estrategia.

USO (en la máquina de desarrollo, NO en la VM: cada instante pica ~1,9 GB y el ciclo de producción usa `flock -n`: un job largo allá lo haría saltear ciclos del mapa vivo y del bot;
además compite por RAM con el modelo, que llega a 1,4 GB. La VM tiene hoy ~8 GB y 4 CPU, medido el 2026-11-22)
    python qa/replay_intradia.py generar --symbol BTCUSDT --desde 2026-11-15T00:00 --hasta 2026-11-21T00:00 --paso 4h --salida replay_frames
    python qa/replay_intradia.py subir   --symbol BTCUSDT --salida replay_frames        # scp a ~/liq-archivo/replay/ de la VM
"""
from __future__ import annotations

import argparse
import gzip
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time as _time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))          # modelo_identico (mismo directorio)
for extra in (REPO, REPO / "vm" / "liq-collector"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

import modelo_identico as H                                       # noqa: E402  el arnés de identidad del modelo

PASO_MS = {"1m": 60_000, "5m": 300_000}
PASO_TF_MIN = {"5m": 5, "15m": 15, "1h": 60, "4h": 240}
RUTAS_SERIE = {"openInterestHist": "sumOpenInterest", "topLongShortPositionRatio": "longShortRatio"}
CAMPOS_FECHA = re.compile(rb'"generado_at"\s*:\s*"[^"]*"')
DIAS_API_OI = 27                          # Binance retiene ~29 días de openInterestHist/topLongShortPositionRatio: el margen evita el borde
TF_POR_DEFECTO = ("1h", "4h")
VERSION_CUADRO = "replay-intradia-1"


# ───────────────────────────── el mercado falso: sólo lo que ya había pasado ─────────────────────────────

class MercadoAsOf:
    """
    Lo que Binance habría devuelto en `ahora_ms`: velas CERRADAS (apertura + paso <= ahora) y muestras con timestamp <= ahora, sin perturbaciones.
    Misma interfaz que `H.Mercado.get`, que es la que el modelo llama como `_get`.
    """

    def __init__(self, datos: Dict):
        self.k: Dict[Tuple[str, str], List[List]] = {tuple(k.split("|")): v for k, v in datos["klines"].items()}
        self.s: Dict[Tuple[str, str], List[Dict]] = {tuple(k.split("|")): v for k, v in datos["series"].items()}
        self.ahora_ms = 0
        self.llamadas = 0

    def get(self, ruta: str, params: Dict, intentos: int = 3):
        self.llamadas += 1
        symbol = params["symbol"]
        if ruta == "/fapi/v1/klines":
            paso = PASO_MS[params["interval"]]
            ini = int(params.get("startTime", 0))
            filas = self.k.get((symbol, params["interval"]), [])
            return [f for f in filas if ini <= int(f[0]) and int(f[0]) + paso <= self.ahora_ms][: int(params["limit"])]
        nombre = ruta.rsplit("/", 1)[-1]
        filas = self.s.get((nombre, symbol), [])
        fin = min(int(params.get("endTime", self.ahora_ms)), self.ahora_ms)
        return [f for f in filas if int(f["timestamp"]) <= fin][-int(params["limit"]):]


# ───────────────────────────── reconstruir un instante ─────────────────────────────

def _reloj_y_modulos(data_dir: Path, mercado: MercadoAsOf, t_ms: int, dias_modelo: int):
    reloj = H._Reloj()
    reloj.ms = mercado.ahora_ms = t_ms
    env = {"LIQ_EVENTOS_DIAS_MAX": str(dias_modelo)}
    modelo = H.cargar_modelo(REPO / "liq_pools_eventos.py", f"replay_modelo_{t_ms}", data_dir, reloj, mercado, env)
    # El render también lee reloj (datetime.now / time.time) y DATA_DIR: se carga con el mismo reloj congelado.
    render = H.cargar_modelo(REPO / "liq_pools_eventos_render.py", f"replay_render_{t_ms}", data_dir, reloj, mercado, env)
    return modelo, render


def reconstruir(datos: Dict, symbol: str, t_ms: int, dias_modelo: int = 28, tfs: Sequence[str] = TF_POR_DEFECTO) -> Optional[Dict]:
    """
    Corre el modelo y el render REALES con los datos recortados en `t_ms` y devuelve el cuadro: los timeframes pedidos tal como los produce el render.
    Cada llamada usa un directorio temporal vacío (sin caché previo): equivale al escenario A del arnés de identidad.
    """
    mercado = MercadoAsOf(datos)
    with tempfile.TemporaryDirectory(prefix="replay_") as tmp:
        data_dir = Path(tmp)
        modelo, render = _reloj_y_modulos(data_dir, mercado, t_ms, dias_modelo)
        H.correr(modelo, [symbol])
        mapa = render.correr(symbol)
    if not mapa:
        return None
    return {
        "version": VERSION_CUADRO, "symbol": symbol, "t": t_ms,
        "t_iso": datetime.fromtimestamp(t_ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "precio": mapa.get("precio"),
        "timeframes": {tf: mapa["timeframes"][tf] for tf in tfs if tf in mapa["timeframes"]},
    }


def bytes_estables(cuadro: Dict) -> bytes:
    """El cuadro serializado de forma determinista y sin la fecha de generación: para compararlos."""
    return CAMPOS_FECHA.sub(b'"generado_at":"<fecha>"', json.dumps(cuadro, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


# ───────────────────────────── los datos de entrada (red) ─────────────────────────────

def _fecha(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).date().isoformat()


def filas_desde_vision(filas_dia: List[Dict]) -> Tuple[List[Dict], List[Dict]]:
    """Filas de un día de Binance Vision -> (OI, ratio) con el formato y la estampa de la API (create_time + 5 min; ver mapa_largo_prototipo)."""
    oi, ls = [], []
    for r in filas_dia or []:
        try:
            t = int(datetime.strptime(r["create_time"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp() * 1000) + 300_000
        except (KeyError, ValueError):
            continue
        for destino, campo_v, campo_api in ((oi, "sum_open_interest", "sumOpenInterest"), (ls, "sum_toptrader_long_short_ratio", "longShortRatio")):
            try:
                v = float(r[campo_v])
            except (KeyError, TypeError, ValueError):
                continue
            if v > 0:                       # Vision trae algunas muestras en 0 (error del dato): el modelo las leería como "se cerró todo"
                destino.append({"timestamp": t, campo_api: f"{v:.8f}"})
    return oi, ls


def capturar(symbol: str, desde_ms: int, hasta_ms: int, dias_modelo: int = 28, log=print) -> Dict:
    """
    Baja los datos crudos que hacen falta para reconstruir CUALQUIER instante en [desde_ms, hasta_ms]: desde `dias_modelo` días antes del primero
    hasta el último. Velas por REST; OI y ratio por la API en los últimos DIAS_API_OI días y por Binance Vision antes de eso.
    """
    import liq_pools_eventos as M            # el modelo real: reutiliza su cliente (cortacircuitos de peso, reintentos) y su paginación
    import mapa_largo_prototipo as P         # sólo se usa su descarga con caché de Binance Vision (no se modifica)

    inicio = desde_ms - dias_modelo * 86_400_000
    crudo: Dict = {"klines": {}, "series": {}, "fuente_oi": {}}
    for iv in ("5m", "1m"):
        filas, completo = M._klines_tramo(symbol, iv, inicio, hasta_ms + PASO_MS[iv])
        if not completo or not filas:
            raise RuntimeError(f"{symbol} {iv}: la descarga de velas quedó incompleta")
        crudo["klines"][f"{symbol}|{iv}"] = filas
        log(f"  velas {iv}: {len(filas)}")

    corte_api = int((datetime.now(timezone.utc) - timedelta(days=DIAS_API_OI)).timestamp() * 1000)
    oi, ls = [], []
    d = datetime.fromtimestamp(inicio / 1000, timezone.utc).date()
    fin_vision = min(hasta_ms, corte_api)
    while d <= datetime.fromtimestamp(fin_vision / 1000, timezone.utc).date():
        o, l = filas_desde_vision(P._bajar_dia(symbol, d.isoformat()))
        oi += o
        ls += l
        d += timedelta(days=1)
    crudo["fuente_oi"] = {"vision_hasta": _fecha(fin_vision), "api_desde": _fecha(max(inicio, corte_api)) if hasta_ms > corte_api else None}
    if hasta_ms > corte_api:
        for ruta, destino in (("openInterestHist", oi), ("topLongShortPositionRatio", ls)):
            piso, cursor, vistos = max(inicio, corte_api), hasta_ms + 300_000, {int(f["timestamp"]) for f in destino}
            for _ in range(60):
                lote = M._get(f"/futures/data/{ruta}", {"symbol": symbol, "period": "5m", "endTime": cursor, "limit": 500})
                if not lote:
                    break
                for f in lote:
                    if int(f["timestamp"]) not in vistos and int(f["timestamp"]) >= piso:
                        destino.append(f)
                        vistos.add(int(f["timestamp"]))
                mas_viejo = min(int(f["timestamp"]) for f in lote)
                if mas_viejo <= piso or mas_viejo >= cursor:
                    break
                cursor = mas_viejo - 1
                _time.sleep(0.2)
    for nombre, lista in (("openInterestHist", oi), ("topLongShortPositionRatio", ls)):
        unicas = {int(f["timestamp"]): f for f in lista}
        crudo["series"][f"{nombre}|{symbol}"] = [unicas[t] for t in sorted(unicas)]
        log(f"  {nombre}: {len(unicas)} muestras")
    crudo["capturado_ms"] = int(datetime.now(timezone.utc).timestamp() * 1000)
    return crudo


# ───────────────────────────── generar cuadros y servirlos ─────────────────────────────

def instantes(desde_ms: int, hasta_ms: int, paso_min: int) -> List[int]:
    """Instantes alineados a `paso_min` (en UTC) dentro de [desde, hasta]."""
    paso = paso_min * 60_000
    primero = -(-desde_ms // paso) * paso
    return list(range(primero, hasta_ms + 1, paso))


def nombre_cuadro(t_ms: int) -> str:
    return datetime.fromtimestamp(t_ms / 1000, timezone.utc).strftime("%Y%m%dT%H%MZ") + ".json.gz"


def _escribir_atomico(ruta: Path, datos: bytes) -> None:
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_bytes(datos)
    os.replace(tmp, ruta)


def _guardar_cuadro(carpeta: Path, cuadro: Dict) -> Path:
    carpeta.mkdir(parents=True, exist_ok=True)
    crudo = json.dumps(cuadro, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    comprimido = gzip.compress(crudo, 6, mtime=0)
    if gzip.decompress(comprimido) != crudo:
        raise RuntimeError("la copia comprimida no coincide con el original")
    ruta = carpeta / nombre_cuadro(cuadro["t"])
    _escribir_atomico(ruta, comprimido)
    return ruta


def actualizar_indice(carpeta: Path, symbol: str) -> Dict:
    """El índice se arma releyendo los cuadros que HAY en la carpeta (no acumulando en memoria): nunca anuncia uno que no existe."""
    cuadros = sorted(carpeta.glob("*.json.gz"))
    items = []
    for c in cuadros:
        m = re.match(r"(\d{8}T\d{4}Z)\.json\.gz$", c.name)
        if m:
            t = int(datetime.strptime(m.group(1), "%Y%m%dT%H%MZ").replace(tzinfo=timezone.utc).timestamp() * 1000)
            items.append({"t": t, "archivo": c.name})
    indice = {"version": VERSION_CUADRO, "symbol": symbol, "n": len(items), "cuadros": items,
              "aviso": "Estado que el modelo calcula con los datos asentados hasta cada instante; no es lo que mostraba el mapa en vivo esa hora."}
    _escribir_atomico(carpeta / "indice.json", json.dumps(indice, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    return indice


def generar(symbol: str, datos: Dict, ts: Sequence[int], salida: Path, dias_modelo: int = 28, tfs: Sequence[str] = TF_POR_DEFECTO, log=print) -> Dict:
    """Reconstruye cada instante que todavía no tenga cuadro (reanudable) y deja el índice al día."""
    carpeta = salida / symbol
    hechos = salteados = fallos = 0
    for t in ts:
        if (carpeta / nombre_cuadro(t)).exists():
            salteados += 1
            continue
        t0 = _time.time()
        try:
            cuadro = reconstruir(datos, symbol, t, dias_modelo, tfs)
        except Exception as e:                      # noqa: BLE001  un instante que falla no tira abajo el resto
            log(f"  {nombre_cuadro(t)}: FALLÓ ({type(e).__name__}: {str(e)[:100]})")
            fallos += 1
            continue
        if not cuadro:
            log(f"  {nombre_cuadro(t)}: sin mapa (datos insuficientes)")
            fallos += 1
            continue
        cuadro["fuente_oi"] = datos.get("fuente_oi")
        _guardar_cuadro(carpeta, cuadro)
        hechos += 1
        log(f"  {nombre_cuadro(t)}: ok en {_time.time() - t0:.0f}s")
    actualizar_indice(carpeta, symbol)
    return {"hechos": hechos, "salteados": salteados, "fallos": fallos}


# ───────────────────────────── CLI ─────────────────────────────

def _parse_t(s: str) -> int:
    d = datetime.fromisoformat(s)
    return int((d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp() * 1000)


def _parse_paso(s: str) -> int:
    m = re.fullmatch(r"(\d+)(m|h)", s)
    if not m:
        raise argparse.ArgumentTypeError("paso: 15m, 1h, 4h, ...")
    return int(m.group(1)) * (60 if m.group(2) == "h" else 1)


def subir(symbol: str, salida: Path, host: str = "openclaw-vm2") -> int:
    """scp de los cuadros nuevos y del índice a ~/liq-archivo/replay/<SIM>/ (sólo lo que falta en la VM)."""
    carpeta = salida / symbol
    destino = f"liq-archivo/replay/{symbol}"
    r = subprocess.run(["ssh", host, f"mkdir -p {destino} && ls {destino}"], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        print(r.stderr.strip())
        return 2
    ya = set(r.stdout.split())
    nuevos = [c for c in sorted(carpeta.glob("*.json.gz")) if c.name not in ya]
    for c in nuevos:
        subprocess.run(["scp", "-q", str(c), f"{host}:{destino}/{c.name}"], check=True, timeout=120)
    if carpeta.joinpath("indice.json").exists():
        subprocess.run(["scp", "-q", str(carpeta / "indice.json"), f"{host}:{destino}/indice.json"], check=True, timeout=60)
    print(f"subidos {len(nuevos)} cuadros nuevos a {host}:~/{destino}/ ({len(ya)} ya estaban)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generar")
    g.add_argument("--symbol", required=True)
    g.add_argument("--desde", required=True, help="ISO, UTC: 2026-11-15T00:00")
    g.add_argument("--hasta", required=True)
    g.add_argument("--paso", type=_parse_paso, default=240, help="cada cuánto un cuadro: 1h, 4h, 15m...")
    g.add_argument("--tf", default=",".join(TF_POR_DEFECTO))
    g.add_argument("--dias-modelo", type=int, default=28)
    g.add_argument("--salida", default="replay_frames")
    s = sub.add_parser("subir")
    s.add_argument("--symbol", required=True)
    s.add_argument("--salida", default="replay_frames")
    s.add_argument("--host", default="openclaw-vm2")
    a = ap.parse_args(argv)

    if a.cmd == "subir":
        return subir(a.symbol.upper(), Path(a.salida), a.host)
    symbol = a.symbol.upper()
    desde, hasta = _parse_t(a.desde), _parse_t(a.hasta)
    ts = instantes(desde, hasta, a.paso)
    print(f"{symbol}: {len(ts)} instantes entre {a.desde} y {a.hasta} cada {a.paso} min")
    print("descargando datos de entrada...")
    datos = capturar(symbol, ts[0], ts[-1], a.dias_modelo)
    res = generar(symbol, datos, ts, Path(a.salida), a.dias_modelo, tuple(x.strip() for x in a.tf.split(",")))
    print(res)
    return 0 if not res["fallos"] else 1


if __name__ == "__main__":
    sys.exit(main())
