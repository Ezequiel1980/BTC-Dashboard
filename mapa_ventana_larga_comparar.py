#!/usr/bin/env python3
"""
mapa_ventana_larga_comparar.py — MEDICIÓN offline: ¿qué cambia en el mapa si el modelo usa el interés abierto archivado además de los 28 días que da Binance?

NO toca producción. Corre `liq_pools_eventos.construir` dos veces sobre el MISMO momento, en carpetas temporales:
  BASE   28 días, todo de la API (lo que corre hoy en la VM).
  LARGA  hasta el principio del archivo (~44 días): los últimos 28 de la API y, para lo anterior, `oi_historico_<SYM>.jsonl`.
El modelo no se edita: se reemplazan `oi_hist` y `ls_ratio` dentro de este proceso y se sube `DIAS_MAXIMOS`.

    python3 mapa_ventana_larga_comparar.py ARCHIVO_DIR [SIMBOLO ...]

ARCHIVO_DIR es la carpeta con los `oi_historico_*.jsonl` copiados de la VM. Escribe el resultado en `investigacion/mapa_ventana_larga.json`.

Qué compara (los pools vivos AHORA, que son lo que ve el bot):
  - pools que sólo aparecen en LARGA (nacidos antes de la ventana de 28 días y todavía sin tocar): cuántos, cuánto notional, a qué distancia del precio;
  - pools que están en las dos: cuánto cambia su notional (el modelo reescala por la escala de OI de la ventana);
  - notional por encima y por debajo del precio a ±5% y ±10%, y el desbalance resultante, en cada versión.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

BASE_TMP = Path(tempfile.mkdtemp(prefix="mapa_larga_"))
os.environ["LIQ_DATA_DIR"] = str(BASE_TMP / "base")
(BASE_TMP / "base").mkdir()
(BASE_TMP / "larga").mkdir()

import liq_pools_eventos as L  # noqa: E402

DIAS_API = 28


def leer_archivo(carpeta: Path, symbol: str):
    out = {}
    p = carpeta / f"oi_historico_{symbol}.jsonl"
    for linea in p.read_text().splitlines():
        if linea.strip():
            r = json.loads(linea)
            out[int(r["t"])] = r
    return out


def con_archivo(orig, campo: str, archivo: dict):
    """Misma firma que oi_hist/ls_ratio: lo que da la API, más lo ANTERIOR que sólo está en el archivo."""
    def f(symbol, desde, usar_cache=False):
        ahora = datetime.now(timezone.utc)
        api = orig(symbol, max(desde, ahora - timedelta(days=DIAS_API)), usar_cache=usar_cache)
        out = dict(api)
        corte = min(api) if api else None
        desde_ms = int(desde.timestamp() * 1000)
        for t, r in archivo.items():
            if campo in r and t >= desde_ms and t not in out and (corte is None or t < corte):
                out[t] = float(r[campo])
        return out
    return f


def clave(p):
    return (p["nacido_en"], p["lado"], p["nivel"], round(p["precio"], 2))


def resumen_lado(pools, precio, pct):
    arriba = sum(p["notional_usd"] for p in pools if precio < p["precio"] <= precio * (1 + pct / 100))
    abajo = sum(p["notional_usd"] for p in pools if precio * (1 - pct / 100) <= p["precio"] < precio)
    return {"arriba": arriba, "abajo": abajo, "desbalance": (arriba - abajo) / (arriba + abajo) if arriba + abajo else 0.0}


def comparar(symbol: str, carpeta: Path) -> dict:
    archivo = leer_archivo(carpeta, symbol)
    primera = min(archivo)
    dias_larga = int((datetime.now(timezone.utc).timestamp() * 1000 - primera) / 86400000)
    print(f"{symbol}: archivo desde {datetime.fromtimestamp(primera / 1000, timezone.utc):%Y-%m-%d %H:%M}, {dias_larga} días", flush=True)

    L.DATA_DIR = BASE_TMP / "base"
    base = L.construir(symbol, DIAS_API)
    print(f"{symbol}: BASE lista ({len(base['pools'])} pools, ventana desde {base['desde']})", flush=True)

    orig_oi, orig_ls = L.oi_hist, L.ls_ratio
    L.oi_hist, L.ls_ratio = con_archivo(orig_oi, "oi", archivo), con_archivo(orig_ls, "ls", archivo)
    L.DIAS_MAXIMOS = dias_larga
    L.DATA_DIR = BASE_TMP / "larga"
    try:
        larga = L.construir(symbol, dias_larga)
    finally:
        L.oi_hist, L.ls_ratio, L.DIAS_MAXIMOS = orig_oi, orig_ls, DIAS_API
    print(f"{symbol}: LARGA lista ({len(larga['pools'])} pools, ventana desde {larga['desde']})", flush=True)

    precio = base["precio"]
    # el mismo momento: se descartan los pools nacidos en la última hora (la LARGA corrió unos minutos después)
    corte_nac = int(datetime.fromisoformat(base["generado_at"].replace("Z", "+00:00")).timestamp() * 1000) - 3600_000
    pb = {clave(p): p for p in base["pools"] if p["nacido_en"] < corte_nac}
    pl = {clave(p): p for p in larga["pools"] if p["nacido_en"] < corte_nac}
    ini_base = int(datetime.fromisoformat(base["desde"].replace("Z", "+00:00")).timestamp() * 1000)

    solo_larga = [pl[k] for k in pl if k not in pb]
    solo_base = [pb[k] for k in pb if k not in pl]
    comunes = [k for k in pb if k in pl]
    ratios = [pl[k]["notional_usd"] / pb[k]["notional_usd"] for k in comunes if pb[k]["notional_usd"] > 0]
    nuevos_antes_ventana = [p for p in solo_larga if p["nacido_en"] < ini_base]

    def stats(lst):
        if not lst:
            return {"n": 0}
        return {"n": len(lst), "notional_usd": sum(p["notional_usd"] for p in lst),
                "distancia_mediana_pct": median(abs(p["precio"] / precio - 1) * 100 for p in lst),
                "por_nivel": {n: sum(1 for p in lst if p["nivel"] == n) for n in ("x10", "x25", "x50", "x100")}}

    out = {
        "symbol": symbol, "precio": precio, "dias_base": DIAS_API, "dias_larga": dias_larga,
        "pools_base": len(pb), "pools_larga": len(pl), "comunes": len(comunes),
        "solo_larga": stats(solo_larga), "solo_larga_nacidos_antes_de_la_ventana_base": stats(nuevos_antes_ventana),
        "solo_base": stats(solo_base),
        "notional_comunes_ratio_larga_sobre_base": {
            "mediana": median(ratios) if ratios else None, "p10": sorted(ratios)[len(ratios) // 10] if ratios else None,
            "p90": sorted(ratios)[len(ratios) * 9 // 10] if ratios else None},
        "ventanas": {f"pm{x}": {"base": resumen_lado(list(pb.values()), precio, x), "larga": resumen_lado(list(pl.values()), precio, x)} for x in (5, 10)},
        "metricas_base": {k: base["metricas"].get(k) for k in ("nacidos", "muertos", "vivos_ahora", "vivos_agrupados")},
        "metricas_larga": {k: larga["metricas"].get(k) for k in ("nacidos", "muertos", "vivos_ahora", "vivos_agrupados")},
    }
    return out


def main() -> int:
    carpeta = Path(sys.argv[1])
    simbolos = sys.argv[2:] or ["BTCUSDT", "ETHUSDT"]
    res = [comparar(s, carpeta) for s in simbolos]
    destino = Path(__file__).parent / "investigacion" / "mapa_ventana_larga.json"
    destino.write_text(json.dumps(res, indent=2, default=float))
    print(json.dumps(res, indent=2, default=float))
    print(f"\nGuardado en {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
