#!/usr/bin/env python3
"""
replay_iman.py — Paso 3 del plan del imán: lo que la bitácora de producción habría anotado en cada instante t, recalculado "as-of".

Corre el modelo y el render REALES con el reloj congelado en t y sólo datos asentados hasta t (la maquinaria de qa/replay_intradia.py:
velas cerradas, muestras de OI con sello <= t), y guarda una fila por instante con lo que `_anotar_iman` registró en ese directorio
temporal: el score de 1h (= A60 de producción), las variantes `ext` (a5, b5, bnear, ...) y además A20 (iman de `acumulados`, ±20%).
Así no hay notional final ni muertes cuantizadas: el modelo corrido en t da `norm × escala_t` (ver iman_sesgo_snapshots.py).

Cambios respecto del replay de pantalla, todos de RENDIMIENTO y sin efecto en el imán:
  * el render sólo arma el timeframe 1h (el imán de producción sale de ahí) y no calcula la escala de color (`escala_absoluta`);
  * el mercado falso busca por bisección en vez de recorrer la lista (mismo resultado: lo verifica tests/test_replay_iman.py).

La pre-registración del estudio y la regla de decisión están en investigacion/iman_replay_analisis.py (commiteada antes de los datos).

DESCARGAS: esta máquina y la VM salen por la MISMA IP pública a Binance (el peso se suma al del bot y del ciclo del mapa). La captura
pasa por el cliente del modelo (frena al 70% del peso, no reintenta 418/429) y además va a ~1 pedido cada 1,5 s y se detiene en los
minutos múltiplos de 5 y el siguiente, que es cuando corren los crons de la VM.

    python qa/replay_iman.py capturar --symbol BTCUSDT --desde 2025-11-01T00:00 --hasta 2026-10-29T00:00 --datos D
    python qa/replay_iman.py generar  --symbol BTCUSDT --desde 2025-11-01T00:00 --hasta 2026-10-25T16:00 --paso 8h --datos D --salida S --shard 0 --de 4
    python qa/replay_iman.py velas    --symbol BTCUSDT --datos D            # velas5m_SIM.npz para el análisis
    python qa/replay_iman.py puertas  --datos D --salida S --snapshots SNAP --bitacora BIT   # puerta P2 (fidelidad)
"""
from __future__ import annotations

import argparse
import bisect
import gc
import gzip
import json
import pickle
import random
import sys
import tempfile
import time as _time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
for extra in (REPO, REPO / "vm" / "liq-collector"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

import modelo_identico as H        # noqa: E402
import replay_intradia as RI       # noqa: E402

PAUSA_S = 1.5
MINUTOS_CRON = (0, 1)              # minuto % 5 en el que no se pide nada


# ───────────────────────────── el mercado falso, por bisección ─────────────────────────────

class MercadoRapido(RI.MercadoAsOf):
    """Mismo contrato que MercadoAsOf (velas cerradas, muestras con sello <= ahora), con búsqueda binaria."""

    def __init__(self, datos: Dict):
        super().__init__(datos)
        for filas in self.k.values():
            assert all(int(filas[i][0]) < int(filas[i + 1][0]) for i in range(len(filas) - 1)), "velas desordenadas"
        for filas in self.s.values():
            assert all(int(filas[i]["timestamp"]) < int(filas[i + 1]["timestamp"]) for i in range(len(filas) - 1)), "series desordenadas"
        self._ak = {k: [int(f[0]) for f in v] for k, v in self.k.items()}
        self._as = {k: [int(f["timestamp"]) for f in v] for k, v in self.s.items()}

    def get(self, ruta: str, params: Dict, intentos: int = 3):
        self.llamadas += 1
        symbol = params["symbol"]
        if ruta == "/fapi/v1/klines":
            clave = (symbol, params["interval"])
            paso = RI.PASO_MS[params["interval"]]
            aperturas = self._ak.get(clave, [])
            lo = bisect.bisect_left(aperturas, int(params.get("startTime", 0)))
            hi = bisect.bisect_right(aperturas, self.ahora_ms - paso)
            return self.k.get(clave, [])[lo:hi][: int(params["limit"])]
        nombre = ruta.rsplit("/", 1)[-1]
        clave = (nombre, symbol)
        fin = min(int(params.get("endTime", self.ahora_ms)), self.ahora_ms)
        hi = bisect.bisect_right(self._as.get(clave, []), fin)
        filas = self.s.get(clave, [])[:hi]
        return filas[-int(params["limit"]):]


# ───────────────────────────── una fila del imán en t ─────────────────────────────

def fila(datos: Dict, symbol: str, t_ms: int, dias_modelo: int = 28, mercado: Optional[RI.MercadoAsOf] = None) -> Optional[Dict]:
    mercado = mercado or MercadoRapido(datos)
    try:
        with tempfile.TemporaryDirectory(prefix="replay_iman_") as tmp:
            data_dir = Path(tmp)
            modelo, render = RI._reloj_y_modulos(data_dir, mercado, t_ms, dias_modelo)
            render.VENTANAS_H = {"1h": render.VENTANAS_H["1h"]}            # sólo 1h: de ahí sale el imán de producción
            render.escala_absoluta = lambda *a, **k: {}                      # sólo afecta el color del mapa, no el imán
            H.correr(modelo, [symbol])
            mapa = render.correr(symbol)
            if not mapa or "1h" not in mapa.get("timeframes", {}):
                return None
            lineas = (data_dir / "iman_bitacora.jsonl").read_text(encoding="utf-8").splitlines()
            reg = json.loads(lineas[-1])
            m1 = mapa["timeframes"]["1h"]
            precio = mapa["precio"]
            a20 = render.iman(m1.get("acumulados") or {}, precio)
        return {"t": int(t_ms), "symbol": symbol, "precio": precio, "a60": reg["1h"]["score"], "a20": a20["score"],
                "iman_v": reg.get("iman_v"), "ext": reg.get("ext"), "rango_1h": reg.get("iman_rango_pct", {}).get("1h")}
    finally:
        # Cada instante carga el modelo y el render como módulos nuevos: sin esto se acumulan cientos en un proceso largo.
        for nombre in (f"replay_modelo_{t_ms}", f"replay_render_{t_ms}"):
            sys.modules.pop(nombre, None)
        gc.collect()


# ───────────────────────────── captura con ritmo ─────────────────────────────

def _con_ritmo(get_real):
    def get(ruta, params, intentos=3):
        while datetime.now(timezone.utc).minute % 5 in MINUTOS_CRON:
            _time.sleep(5)
        _time.sleep(PAUSA_S)
        return get_real(ruta, params, intentos)
    return get


def capturar(symbol: str, desde_ms: int, hasta_ms: int, destino: Path, dias_modelo: int = 28) -> Path:
    ruta = destino / f"datos_{symbol}_{desde_ms}_{hasta_ms}.pkl"
    if ruta.exists():
        print(f"ya estaba: {ruta.name}")
        return ruta
    import os
    destino.mkdir(parents=True, exist_ok=True)
    os.environ["LIQ_DATA_DIR"] = str(destino)          # el estado del cliente de Binance queda acá, no en la carpeta del usuario
    import liq_pools_eventos as M
    M._get = _con_ritmo(M._get)
    datos = RI.capturar(symbol, desde_ms, hasta_ms, dias_modelo)
    destino.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(".tmp")
    with open(tmp, "wb") as fh:
        pickle.dump(datos, fh, protocol=pickle.HIGHEST_PROTOCOL)
    tmp.replace(ruta)
    print(f"guardado {ruta.name}")
    return ruta


def cargar_datos(destino: Path, symbol: str) -> Dict:
    rutas = sorted(destino.glob(f"datos_{symbol}_*.pkl"), key=lambda p: p.stat().st_size, reverse=True)
    if not rutas:
        raise SystemExit(f"no hay datos capturados de {symbol} en {destino}")
    with open(rutas[0], "rb") as fh:
        return pickle.load(fh)


def cargar_datos_que_cubren(destino: Path, symbol: str, t_min: int, t_max: int) -> Dict:
    for ruta in destino.glob(f"datos_{symbol}_*.pkl"):
        _, _, d, h = ruta.stem.split("_")
        if int(d) <= t_min and int(h) >= t_max:
            with open(ruta, "rb") as fh:
                return pickle.load(fh)
    raise SystemExit(f"ninguna captura de {symbol} cubre {t_min}..{t_max}")


# ───────────────────────────── generar ─────────────────────────────

def generar(symbol: str, ts: Sequence[int], datos: Dict, salida: Path, shard: int, de: int) -> Dict:
    salida.mkdir(parents=True, exist_ok=True)
    archivo = salida / f"{symbol}.shard{shard}de{de}.jsonl"
    hechos = set()
    if archivo.exists():
        for l in archivo.read_text(encoding="utf-8").splitlines():
            if l.strip():
                hechos.add(int(json.loads(l)["t"]))
    mios = [t for i, t in enumerate(ts) if i % de == shard and int(t) not in hechos]
    mercado = MercadoRapido(datos)
    ok = fallos = 0
    with open(archivo, "a", encoding="utf-8") as fh:
        for t in mios:
            t0 = _time.time()
            try:
                f = fila(datos, symbol, int(t), mercado=mercado)
            except Exception as e:  # noqa: BLE001
                print(f"  {symbol} {t}: FALLÓ {type(e).__name__}: {str(e)[:120]}", flush=True)
                fallos += 1
                continue
            if f is None:
                fallos += 1
                continue
            f["seg"] = round(_time.time() - t0, 1)
            fh.write(json.dumps(f, ensure_ascii=False) + "\n")
            fh.flush()
            ok += 1
            if ok % 10 == 0:
                print(f"  {symbol} shard {shard}/{de}: {ok + len(hechos)} hechos · último {f['seg']} s", flush=True)
    return {"hechos": ok, "ya_estaban": len(hechos), "fallos": fallos}


# ───────────────────────────── velas para el análisis ─────────────────────────────

def exportar_velas(symbol: str, datos: Dict, destino: Path) -> Path:
    import numpy as np
    filas = datos["klines"][f"{symbol}|5m"]
    ruta = destino / f"velas5m_{symbol}.npz"
    np.savez_compressed(ruta, t=np.array([int(f[0]) for f in filas], dtype=np.int64), high=np.array([float(f[2]) for f in filas]),
                        low=np.array([float(f[3]) for f in filas]), close=np.array([float(f[4]) for f in filas]))
    return ruta


# ───────────────────────────── puerta P2: fidelidad ─────────────────────────────

GATE_DESDE = "2026-11-17T00:00"
GATE_HASTA = "2026-11-21T23:59"
GATE_N = 30
GATE_SEMILLA = 20261123


def _corr(a, b):
    import numpy as np
    a, b = np.array(a, float), np.array(b, float)
    m = np.isfinite(a) & np.isfinite(b)
    return (float(np.corrcoef(a[m], b[m])[0, 1]) if m.sum() > 5 else None), (float(np.mean(a[m] - b[m])) if m.sum() else None), int(m.sum())


def puertas(datos_dir: Path, salida: Path, snapshots: Path, bitacora: Path) -> Dict:
    """P2: A5/B5 del replay vs los snapshots de pools (verdad as-of) y A20 del replay vs la bitácora v1, en 2026-11-17..21."""
    import liq_pools_eventos_render as R
    d0, d1 = RI._parse_t(GATE_DESDE), RI._parse_t(GATE_HASTA)
    rnd = random.Random(GATE_SEMILLA)
    res: Dict = {"periodo": [GATE_DESDE, GATE_HASTA], "umbral": {"correlacion_min": 0.9, "sesgo_abs_max": 0.05}, "fuentes": {}}
    filas_gate = salida / "puertas_filas.jsonl"
    cache = {}
    if filas_gate.exists():
        for l in filas_gate.read_text(encoding="utf-8").splitlines():
            r = json.loads(l)
            cache[(r["symbol"], int(r["t"]))] = r

    def replay_en(sim, t, datos):
        if (sim, t) not in cache:
            f = fila(datos, sim, t)
            if f is None:
                return None
            cache[(sim, t)] = f
            with open(filas_gate, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(f, ensure_ascii=False) + "\n")
        return cache[(sim, t)]

    for sim in ("BTCUSDT", "ETHUSDT"):
        # el nombre de la captura lleva el PRIMER INSTANTE reconstruible (la captura ya incluye los 28 días previos que pide el modelo)
        datos = cargar_datos_que_cubren(datos_dir, sim, d0, d1)
        # snapshots: [precio, lado(0/1), nivel, notional, nacido_en] dentro de ±5%, con el notional vigente
        snaps = []
        for f in sorted((snapshots / sim).glob("*.json.gz")):
            s = json.load(gzip.open(f))
            t = int(datetime.strptime(s["dato_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000)
            if d0 <= t <= d1:
                snaps.append((t, s))
        elegidos = sorted(rnd.sample(snaps, min(GATE_N, len(snaps))), key=lambda x: x[0])
        a5r, a5s, b5r, b5s = [], [], [], []
        for t, s in elegidos:
            f = replay_en(sim, t, datos)
            if not f or not f.get("ext"):
                continue
            tup = [(float(p[0]), "short" if int(p[1]) == 1 else "long", "x", float(p[3]), int(p[4]), None) for p in s["pools"]]
            v = R.variantes_iman(tup, float(s["precio"]))
            for dst, val in ((a5r, f["ext"]["a5"]), (a5s, v["a5"]), (b5r, f["ext"]["b5"]), (b5s, v["b5"])):
                dst.append(val if val is not None else float("nan"))
        for nombre, (x, y) in (("A5_vs_snapshot", (a5r, a5s)), ("B5_vs_snapshot", (b5r, b5s))):
            c, sesgo, n = _corr(x, y)
            res["fuentes"][f"{sim}_{nombre}"] = {"n": n, "correlacion": c, "sesgo_replay_menos_vivo": sesgo}
        # bitácora v1: la lectura del 1h (= A20 de la época) en la hora exacta en que se anotó
        filas_b = []
        for l in open(bitacora, encoding="utf-8"):
            try:
                r = json.loads(l)
            except ValueError:
                continue
            if r.get("symbol") != sim or r.get("iman_v") or "1h" not in r:
                continue
            t = int(datetime.strptime(r["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000)
            if d0 <= t <= d1:
                filas_b.append((t, r["1h"]["score"]))
        elegidas = sorted(rnd.sample(filas_b, min(GATE_N, len(filas_b))))
        x, y = [], []
        for t, sc in elegidas:
            f = replay_en(sim, t, datos)
            if f:
                x.append(f["a20"]); y.append(sc)
        c, sesgo, n = _corr(x, y)
        res["fuentes"][f"{sim}_A20_vs_bitacora"] = {"n": n, "correlacion": c, "sesgo_replay_menos_vivo": sesgo}
    pasa = {k: (v["correlacion"] is not None and v["correlacion"] >= 0.9 and abs(v["sesgo_replay_menos_vivo"]) <= 0.05)
            for k, v in res["fuentes"].items()}
    res["pasa"] = pasa
    res["todas_pasan"] = all(pasa.values()) and bool(pasa)
    (salida / "puertas.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    return res


# ───────────────────────────── CLI ─────────────────────────────

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("capturar"); c.add_argument("--symbol", required=True); c.add_argument("--desde", required=True); c.add_argument("--hasta", required=True); c.add_argument("--datos", required=True, type=Path)
    g = sub.add_parser("generar"); g.add_argument("--symbol", required=True); g.add_argument("--desde", required=True); g.add_argument("--hasta", required=True)
    g.add_argument("--paso", type=RI._parse_paso, default=480); g.add_argument("--datos", required=True, type=Path); g.add_argument("--salida", required=True, type=Path)
    g.add_argument("--shard", type=int, default=0); g.add_argument("--de", type=int, default=1)
    v = sub.add_parser("velas"); v.add_argument("--symbol", required=True); v.add_argument("--datos", required=True, type=Path)
    p = sub.add_parser("puertas"); p.add_argument("--datos", required=True, type=Path); p.add_argument("--salida", required=True, type=Path)
    p.add_argument("--snapshots", required=True, type=Path); p.add_argument("--bitacora", required=True, type=Path)
    a = ap.parse_args(argv)
    if a.cmd == "capturar":
        capturar(a.symbol.upper(), RI._parse_t(a.desde), RI._parse_t(a.hasta), a.datos)
    elif a.cmd == "generar":
        datos = cargar_datos(a.datos, a.symbol.upper())
        ts = RI.instantes(RI._parse_t(a.desde), RI._parse_t(a.hasta), a.paso)
        print(a.symbol, len(ts), "instantes;", generar(a.symbol.upper(), ts, datos, a.salida, a.shard, a.de))
    elif a.cmd == "velas":
        print(exportar_velas(a.symbol.upper(), cargar_datos(a.datos, a.symbol.upper()), a.datos))
    elif a.cmd == "puertas":
        a.salida.mkdir(parents=True, exist_ok=True)
        print(json.dumps(puertas(a.datos, a.salida, a.snapshots, a.bitacora), indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
