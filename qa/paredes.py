#!/usr/bin/env python3
"""
Verifica que las paredes del perfil por Eventos se pinten de verdad: cuenta
pixeles color COLOR_PARED (#fb923c) en el carril derecho del perfil.

No alcanza con que compile o que el JSON tenga "paredes": si el canvas no
pinta nada naranja, el usuario sigue viendo el mismo perfil violeta de
siempre y la funcion es letra muerta.
"""
from __future__ import annotations
import os
import sys

URL = os.environ.get("QA_URL", "http://127.0.0.1/")
# fb923c
OBJETIVO = (0xfb, 0x92, 0x3c)
TOL = 20


def main() -> int:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        navegador = pw.chromium.launch(args=["--no-sandbox"])
        pagina = navegador.new_page(viewport={"width": 1366, "height": 768})
        pagina.goto(URL, wait_until="networkidle", timeout=60000)
        pagina.wait_for_timeout(4000)
        try:
            pagina.get_by_role("button", name="Eventos", exact=True).first.click(timeout=3000)
            pagina.wait_for_timeout(1500)
        except Exception:
            pass

        # El carril del perfil es el 15% derecho del panel del chart.
        contenedor = pagina.locator("div:has(> canvas)").first
        caja = contenedor.bounding_box()
        if not caja:
            print("FALLA: no encontre el contenedor del chart")
            return 1

        shot = pagina.screenshot(clip={
            "x": caja["x"] + caja["width"] * 0.80, "y": caja["y"],
            "width": caja["width"] * 0.20, "height": caja["height"],
        })

        import struct
        import zlib
        if shot[:8] != b"\x89PNG\r\n\x1a\n":
            print("FALLA: no es PNG")
            return 1
        pos = 8
        ancho = alto = bits = color = 0
        idat = bytearray()
        while pos < len(shot):
            largo = struct.unpack(">I", shot[pos:pos + 4])[0]
            tipo = shot[pos + 4:pos + 8]
            cuerpo = shot[pos + 8:pos + 8 + largo]
            if tipo == b"IHDR":
                ancho, alto, bits, color = struct.unpack(">IIBB", cuerpo[:10])
            elif tipo == b"IDAT":
                idat += cuerpo
            elif tipo == b"IEND":
                break
            pos += 12 + largo
        canales = {2: 3, 6: 4}.get(color, 3)
        crudo = zlib.decompress(bytes(idat))
        paso = ancho * canales
        previa = bytearray(paso)
        off = 0
        naranja = 0
        total = 0
        for _y in range(alto):
            filtro = crudo[off]; off += 1
            linea = bytearray(crudo[off:off + paso]); off += paso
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
                    pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                    linea[i] = (linea[i] + pr) & 0xFF
            previa = linea
            for x in range(0, paso, canales):
                r, g, b = linea[x], linea[x + 1], linea[x + 2]
                total += 1
                if (abs(r - OBJETIVO[0]) <= TOL and abs(g - OBJETIVO[1]) <= TOL
                        and abs(b - OBJETIVO[2]) <= TOL):
                    naranja += 1
        pct = 100 * naranja / total if total else 0
        print(f"  naranja (paredes): {naranja} px de {total} ({pct:.2f}%)")
        navegador.close()

    if naranja == 0:
        print("\nFALLA: ni un pixel naranja en el carril del perfil")
        return 1
    print(f"\nOK: las paredes pintan ({naranja} px)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
