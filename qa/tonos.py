#!/usr/bin/env python3
"""
Que fraccion del mapa esta en cada familia de color, clasificando por TONO.

Existe para poder comparar nuestro mapa con los de otros productos. Los
tests de paleta de `web/` miden percentiles sobre los datos, que es lo
correcto para saber si la calibracion hace lo que dice; pero cuando
Ezequiel pone Whalesmaker, Trading Different y el nuestro uno al lado del
otro, lo unico que se puede medir de los tres es la captura.

Por eso clasifica por tono y no contra la paleta exacta: de los otros dos
no sabemos sus colores, y preguntarle a una captura "cuanto hay del rojo
227,23,27" solo se puede contestar sobre la nuestra.

Medido sobre la captura del 22/10, mismo BTC, mismo 15m, mismo minuto:

                     rojo   calientes   sin pintar
    Whalesmaker      1,6%      2,6%       69,8%
    TradingDifferent 2,5%      9,1%       55,3%
    NUESTRO (antes) 26,7%     35,7%       35,5%

Uso:
    python3 qa/tonos.py captura.png              toda la imagen
    python3 qa/tonos.py captura.png --x0 40 --x1 1390 --y0 220 --y1 916
"""

from __future__ import annotations

import argparse
import colorsys
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from png import leer_png  # noqa: E402

ORDEN = ["rojo", "naranja", "amarillo", "verde", "teal", "azul",
         "violeta", "gris", "vacio"]


def familia(r: int, g: int, b: int) -> str:
    """
    La familia de color de un pixel.

    Los cortes de tono son los mismos con los que se midio la captura de
    los tres mapas: cambiarlos aca sin rehacer esa medicion deja dos
    numeros que parecen comparables y no lo son.
    """
    if max(r, g, b) < 55:
        return "vacio"
    h, s, _v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    if s < 0.22:
        return "gris"
    hd = h * 360
    if hd < 16 or hd >= 345:
        return "rojo"
    if hd < 45:
        return "naranja"
    if hd < 70:
        return "amarillo"
    if hd < 165:
        return "verde"
    if hd < 200:
        return "teal"
    if hd < 265:
        return "azul"
    return "violeta"


def medir(ruta, x0=None, x1=None, y0=None, y1=None) -> dict:
    W, H, canales, pix = leer_png(ruta)
    x0 = 0 if x0 is None else max(0, x0)
    y0 = 0 if y0 is None else max(0, y0)
    x1 = W if x1 is None else min(W, x1)
    y1 = H if y1 is None else min(H, y1)

    cuenta = {k: 0 for k in ORDEN}
    total = 0
    paso = W * canales
    for y in range(y0, y1):
        base = y * paso
        for x in range(x0, x1):
            i = base + x * canales
            cuenta[familia(pix[i], pix[i + 1], pix[i + 2])] += 1
            total += 1
    return {"total": total, "cuenta": cuenta,
            "pct": {k: round(100 * v / total, 2) for k, v in cuenta.items()}
            if total else {}}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("imagen")
    for n in ("x0", "x1", "y0", "y1"):
        ap.add_argument(f"--{n}", type=int, default=None)
    a = ap.parse_args()

    r = medir(a.imagen, a.x0, a.x1, a.y0, a.y1)
    if not r["total"]:
        print("region vacia")
        return 1
    pct = r["pct"]
    print(f"{Path(a.imagen).name}  ({r['total']} px)")
    print("  " + "  ".join(f"{k}:{pct[k]:.1f}%" for k in ORDEN))
    cal = pct["rojo"] + pct["naranja"] + pct["amarillo"]
    print(f"  -> rojo {pct['rojo']:.1f}%  ·  calientes {cal:.1f}%"
          f"  ·  sin pintar {pct['vacio']:.1f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
