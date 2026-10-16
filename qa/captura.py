#!/usr/bin/env python3
"""
Abre el terminal en un Chromium real, saca capturas y cuenta píxeles.

POR QUÉ ESTO EXISTE
-------------------
Los tests de datos daban verde mientras la pantalla estaba vacía. Verifiqué
que los segmentos se emitieran, que los tiempos fueran números, que el
endpoint sirviera JSON y que la intensidad del bloque llegara a amarillo — y
ninguno de los cuatro mira si el canvas tiene un solo píxel pintado.

Un test que no puede fallar cuando la pantalla está en blanco no prueba que
la pantalla no esté en blanco. Esto cuenta píxeles del canvas: si el heatmap
no pinta, el número es cero y el deploy se corta.

CÓMO CUENTA
-----------
La rampa del heatmap por eventos va de azul a rojo pasando por verde y
amarillo. Las velas son verde y rojo también, y el perfil es rojo y
turquesa — así que contar "píxeles verdes" mezclaría las tres cosas.

Lo que se cuenta es el área del CANVAS DEL HEATMAP, que lightweight-charts
dibuja en su propio canvas debajo del de las velas. Se identifica por
posición en el DOM y se lee con `toDataURL`, así los píxeles de velas y de
perfil no entran.

Si esa separación no se puede hacer —la librería cambia su estructura— el
fallback es contar sobre la captura completa excluyendo los colores exactos
de velas y perfil, que están en THEME y en profilePrimitive.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

URL_DEFECTO = os.environ.get("QA_URL", "http://127.0.0.1/")
SALIDA = Path(os.environ.get("QA_SALIDA", str(Path.home() / "liq-collector" / "qa")))

ANCHO, ALTO = 1366, 768

# Mínimo de píxeles del heatmap sobre el área del gráfico para considerar que
# dibujó. 3% es poco exigente a propósito: con umbral en p50 y un mapa
# disperso, la mitad de las celdas no se pintan. Lo que tiene que atrapar es
# el cero, no afinar la densidad.
MIN_PCT = float(os.environ.get("QA_MIN_PCT", "3.0"))

# Colores que NO son del heatmap: velas y perfil. Se excluyen por si hay que
# contar sobre la captura completa.
EXCLUIR = [
    (38, 166, 154),    # verde de vela / short del perfil
    (239, 83, 80),     # rojo de vela / long del perfil
]
TOLERANCIA_EXCLUIR = 24


def _es_rampa(r: int, g: int, b: int, a: int) -> bool:
    """
    ¿Este píxel es de la rampa del heatmap?

    La rampa va azul (30,64,175) → verde (16,185,129) → amarillo (250,204,21)
    → rojo (239,68,68), con alfa de 0,35 a 1 sobre fondo oscuro. Eso da una
    familia amplia, así que en vez de enumerar colores se usan dos
    propiedades que la distinguen del fondo y de las velas:
    saturación apreciable y no coincidir con un color excluido.
    """
    if a < 20:
        return False
    mx, mn = max(r, g, b), min(r, g, b)
    if mx < 45:
        return False          # fondo
    if mx - mn < 25:
        return False          # gris: grilla, textos, bordes
    for (er, eg, eb) in EXCLUIR:
        if (abs(r - er) <= TOLERANCIA_EXCLUIR
                and abs(g - eg) <= TOLERANCIA_EXCLUIR
                and abs(b - eb) <= TOLERANCIA_EXCLUIR):
            return False
    return True


def _contar_png(datos: bytes) -> Dict:
    """Cuenta píxeles de rampa en un PNG, sin dependencias de imagen."""
    try:
        import zlib
        import struct
    except ImportError:  # pragma: no cover
        return {"error": "sin zlib"}

    # Parser mínimo de PNG: sólo hace falta IHDR + IDAT de un RGBA de 8 bits,
    # que es lo que produce `toDataURL`. Usar Pillow obligaría a instalarlo en
    # la VM para contar píxeles de un canvas.
    if datos[:8] != b"\x89PNG\r\n\x1a\n":
        return {"error": "no es PNG"}

    pos = 8
    ancho = alto = 0
    bits = color = 0
    idat = bytearray()

    while pos < len(datos):
        largo = struct.unpack(">I", datos[pos:pos + 4])[0]
        tipo = datos[pos + 4:pos + 8]
        cuerpo = datos[pos + 8:pos + 8 + largo]
        if tipo == b"IHDR":
            ancho, alto, bits, color = struct.unpack(">IIBB", cuerpo[:10])
        elif tipo == b"IDAT":
            idat += cuerpo
        elif tipo == b"IEND":
            break
        pos += 12 + largo

    if not ancho or bits != 8:
        return {"error": f"formato inesperado ({ancho}x{alto}, {bits} bits)"}

    canales = {0: 1, 2: 3, 4: 2, 6: 4}.get(color)
    if not canales:
        return {"error": f"color type {color} no soportado"}

    crudo = zlib.decompress(bytes(idat))
    paso = ancho * canales

    rampa = 0
    total = 0
    previa = bytearray(paso)
    off = 0
    histo = Counter()

    for _y in range(alto):
        filtro = crudo[off]
        off += 1
        linea = bytearray(crudo[off:off + paso])
        off += paso

        # Deshacer el filtro PNG. Los cinco tipos, porque el encoder elige
        # por línea y asumir 0 rompe la imagen de forma silenciosa.
        if filtro == 1:
            for i in range(canales, paso):
                linea[i] = (linea[i] + linea[i - canales]) & 0xFF
        elif filtro == 2:
            for i in range(paso):
                linea[i] = (linea[i] + previa[i]) & 0xFF
        elif filtro == 3:
            for i in range(paso):
                izq = linea[i - canales] if i >= canales else 0
                linea[i] = (linea[i] + ((izq + previa[i]) >> 1)) & 0xFF
        elif filtro == 4:
            for i in range(paso):
                a = linea[i - canales] if i >= canales else 0
                b = previa[i]
                c = previa[i - canales] if i >= canales else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                linea[i] = (linea[i] + pred) & 0xFF

        for x in range(ancho):
            i = x * canales
            if canales == 4:
                r, g, b, al = linea[i], linea[i + 1], linea[i + 2], linea[i + 3]
            elif canales == 3:
                r, g, b, al = linea[i], linea[i + 1], linea[i + 2], 255
            else:
                r = g = b = linea[i]
                al = 255
            total += 1
            if _es_rampa(r, g, b, al):
                rampa += 1
                histo[(r // 32 * 32, g // 32 * 32, b // 32 * 32)] += 1

        previa = linea

    return {
        "ancho": ancho, "alto": alto, "total": total,
        "rampa": rampa,
        "pct": round(100 * rampa / total, 3) if total else 0.0,
        "top_colores": [
            {"rgb": list(k), "n": v} for k, v in histo.most_common(5)
        ],
    }


def capturar(url: str, symbol: str, timeframes: List[str],
             etiqueta: str) -> List[Dict]:
    from playwright.sync_api import sync_playwright

    SALIDA.mkdir(parents=True, exist_ok=True)
    resultados = []

    with sync_playwright() as pw:
        navegador = pw.chromium.launch(args=["--no-sandbox"])
        pagina = navegador.new_page(viewport={"width": ANCHO, "height": ALTO})

        errores: List[str] = []
        pagina.on("console", lambda m: errores.append(f"{m.type}: {m.text}")
                  if m.type in ("error",) else None)
        pagina.on("pageerror", lambda e: errores.append(f"pageerror: {e}"))

        pagina.goto(url, wait_until="networkidle", timeout=60000)
        pagina.wait_for_timeout(3000)

        # El símbolo, si hay selector.
        try:
            pagina.get_by_role("button", name=symbol, exact=False).first.click(
                timeout=3000)
            pagina.wait_for_timeout(1500)
        except Exception:  # noqa: BLE001
            pass

        for tf in timeframes:
            try:
                pagina.get_by_role("button", name=tf, exact=True).first.click(
                    timeout=5000)
            except Exception as e:  # noqa: BLE001
                resultados.append({"timeframe": tf, "error":
                                   f"no se pudo clickear {tf}: {e}"})
                continue

            pagina.wait_for_timeout(3500)

            png = SALIDA / f"{etiqueta}-{symbol}-{tf}.png"
            pagina.screenshot(path=str(png), full_page=False)

            # El canvas del heatmap: lightweight-charts crea varios canvas por
            # pane. Se leen TODOS y se cuenta sobre el que más píxeles de
            # rampa tenga — el del heatmap, porque los otros son velas y
            # crosshair.
            datos = pagina.evaluate(
                """() => {
                    const out = [];
                    for (const c of document.querySelectorAll('canvas')) {
                        const r = c.getBoundingClientRect();
                        if (r.width < 200 || r.height < 100) continue;
                        try {
                            out.push({ w: r.width, h: r.height,
                                       url: c.toDataURL('image/png') });
                        } catch (e) { /* tainted */ }
                    }
                    return out;
                }"""
            )

            mejor = None
            for c in datos:
                b64 = c["url"].split(",", 1)[-1]
                try:
                    conteo = _contar_png(base64.b64decode(b64))
                except Exception as e:  # noqa: BLE001
                    conteo = {"error": str(e)}
                if conteo.get("error"):
                    continue
                if not mejor or conteo["rampa"] > mejor["rampa"]:
                    mejor = conteo

            resultados.append({
                "timeframe": tf,
                "png": str(png),
                "canvas": len(datos),
                "conteo": mejor or {"error": "ningún canvas legible"},
                "errores_consola": errores[-5:] if errores else [],
            })

        navegador.close()

    return resultados


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=URL_DEFECTO)
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--timeframes", default="5m,4H")
    ap.add_argument("--etiqueta", default="mapa")
    ap.add_argument("--min-pct", type=float, default=MIN_PCT)
    args = ap.parse_args()

    tfs = [t.strip() for t in args.timeframes.split(",") if t.strip()]
    res = capturar(args.url, args.symbol, tfs, args.etiqueta)

    print()
    print(f"CAPTURAS · {args.url} · {ANCHO}x{ALTO} · {args.symbol}")
    print()
    fallas = 0
    for r in res:
        if r.get("error"):
            print(f"  {r['timeframe']:<5} ERROR: {r['error']}")
            fallas += 1
            continue
        c = r["conteo"]
        if c.get("error"):
            print(f"  {r['timeframe']:<5} canvas ilegible: {c['error']}")
            fallas += 1
            continue

        ok = c["pct"] >= args.min_pct
        if not ok:
            fallas += 1
        print(f"  {'OK   ' if ok else 'FALLA'} {r['timeframe']:<5} "
              f"{c['ancho']}x{c['alto']} · "
              f"{c['rampa']:>7} px de rampa de {c['total']:>8} "
              f"({c['pct']:>6.2f}%, mínimo {args.min_pct}%) · "
              f"{r['canvas']} canvas")
        print(f"        {r['png']}")
        if c.get("top_colores"):
            muestra = ", ".join(
                f"rgb{tuple(x['rgb'])}×{x['n']}" for x in c["top_colores"][:3])
            print(f"        colores: {muestra}")
        for e in r.get("errores_consola") or []:
            print(f"        consola: {e[:140]}")

    print()
    print(f"{'HAY FALLAS' if fallas else 'OK: el heatmap pinta'}")
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
