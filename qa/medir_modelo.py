#!/usr/bin/env python3
"""
Tiempo de CPU y memoria pico del modelo de pools sobre una captura congelada (sin red), una configuración por proceso.

    python3 qa/medir_modelo.py --datos datos.json.gz --modulo liq_pools_eventos.py [--hilos 4] [--calentar] [--symbols A,B]

`--calentar` corre antes un ciclo para llenar el caché y mide el SIGUIENTE (el caso normal). Sin red el tiempo es sólo el de cálculo:
sirve para comparar versiones y tamaños de tanda, no para predecir el ciclo real (que además baja datos).
"""
import argparse
import gzip
import json
import resource
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import modelo_identico as H  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--datos", required=True)
    ap.add_argument("--modulo", required=True)
    ap.add_argument("--hilos", type=int, default=None)
    ap.add_argument("--calentar", action="store_true")
    ap.add_argument("--symbols", default=None)
    a = ap.parse_args(argv)
    with gzip.open(a.datos, "rt", encoding="utf-8") as f:
        datos = json.load(f)
    rss_datos = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024      # lo que ocupa la captura misma en memoria
    simbolos = a.symbols.split(",") if a.symbols else datos["simbolos"]
    final = int(datos["capturado_ms"])
    env = {"LIQ_EVENTOS_HILOS": str(a.hilos)} if a.hilos else {}
    with tempfile.TemporaryDirectory() as tmp:
        reloj, merc = H._Reloj(), H.Mercado(datos, final)
        if a.calentar:
            reloj.ms = merc.ahora_ms = final - 300_000
            H.correr(H.cargar_modelo(Path(a.modulo), "m_cal", Path(tmp), reloj, merc, env), simbolos)
            base = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        else:
            base = 0
        reloj.ms = merc.ahora_ms = final
        merc.llamadas = 0
        mod = H.cargar_modelo(Path(a.modulo), "m_med", Path(tmp), reloj, merc, env)
        c0, t0 = time.process_time(), time.perf_counter()
        H.correr(mod, simbolos)
        pared, cpu = time.perf_counter() - t0, time.process_time() - c0
    pico = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    print(json.dumps({"modulo": Path(a.modulo).name, "hilos": a.hilos or 4, "calentado": a.calentar, "simbolos": len(simbolos),
                      "pared_s": round(pared, 1), "cpu_s": round(cpu, 1), "requests": merc.llamadas,
                      "pico_rss_mb": round(pico), "rss_de_la_captura_mb": round(rss_datos), "pico_del_modelo_mb": round(pico - rss_datos), "pico_rss_antes_de_medir_mb": round(base / 1024) if base else None}))


if __name__ == "__main__":
    main()
