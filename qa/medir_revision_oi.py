#!/usr/bin/env python3
"""
¿Cuánto REVISA Binance las muestras recientes de openInterestHist y topLongShortPositionRatio?

Compara una captura anterior (`modelo_identico.py capturar`) con una descarga nueva de los mismos símbolos: para cada muestra que
está en las dos, ¿cambió el valor? y ¿qué edad tenía esa muestra cuando se hizo la primera captura? La edad MÁXIMA de una muestra
que cambió es lo que tiene que cubrir `REVISION_SERIE_H` del caché del modelo.

    python3 qa/medir_revision_oi.py --datos datos.json.gz --symbols BTCUSDT,XAUTUSDT [--json salida.json]
"""
import argparse
import gzip
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
RUTAS = {"openInterestHist": "sumOpenInterest", "topLongShortPositionRatio": "longShortRatio"}


def bajar(M, nombre, symbol, dias=28):
    out, cursor = {}, int(time.time() * 1000)
    piso = cursor - dias * 86400_000
    for _ in range(40):
        lote = M._get(f"/futures/data/{nombre}", {"symbol": symbol, "period": "5m", "endTime": cursor, "limit": 500})
        if not lote:
            break
        mas_viejo = min(int(f["timestamp"]) for f in lote)
        for f in lote:
            out[int(f["timestamp"])] = f
        if mas_viejo >= cursor or mas_viejo < piso:
            break
        cursor = mas_viejo - 1
        time.sleep(0.2)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--datos", required=True)
    ap.add_argument("--symbols", default="BTCUSDT,XAUTUSDT")
    ap.add_argument("--json", default=None)
    a = ap.parse_args(argv)
    import liq_pools_eventos as M
    with gzip.open(a.datos, "rt", encoding="utf-8") as f:
        datos = json.load(f)
    t_primera = int(datos["capturado_ms"])
    t_segunda = int(time.time() * 1000)
    print(f"primera captura {datetime.fromtimestamp(t_primera / 1000, timezone.utc):%H:%M:%S}, segunda {datetime.fromtimestamp(t_segunda / 1000, timezone.utc):%H:%M:%S} UTC "
          f"({(t_segunda - t_primera) / 60000:.0f} min después)")
    res = {"minutos_entre_capturas": round((t_segunda - t_primera) / 60000, 1), "series": {}}
    for s in a.symbols.split(","):
        for nombre, campo in RUTAS.items():
            antes = {int(f["timestamp"]): f for f in datos["series"][f"{nombre}|{s}"]}
            ahora = bajar(M, nombre, s)
            comunes = sorted(set(antes) & set(ahora))
            cambiadas = [t for t in comunes if float(antes[t][campo]) != float(ahora[t][campo])]
            edades_h = [(t_primera - t) / 3.6e6 for t in cambiadas]
            dif_rel = [abs(float(antes[t][campo]) - float(ahora[t][campo])) / max(abs(float(antes[t][campo])), 1e-12) for t in cambiadas]
            r = {"comunes": len(comunes), "cambiadas": len(cambiadas),
                 "edad_max_h_de_la_cambiada": round(max(edades_h), 2) if edades_h else None,
                 "edad_min_h_de_la_cambiada": round(min(edades_h), 2) if edades_h else None,
                 "dif_relativa_max": max(dif_rel) if dif_rel else 0.0}
            res["series"][f"{nombre}|{s}"] = r
            print(f"{s:9} {nombre:26} comunes {r['comunes']:5}  cambiadas {r['cambiadas']:4}  edad de la más vieja que cambió: "
                  f"{r['edad_max_h_de_la_cambiada']} h  dif. relativa máx {r['dif_relativa_max']:.2e}")
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
