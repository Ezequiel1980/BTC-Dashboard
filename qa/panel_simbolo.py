#!/usr/bin/env python3
"""
Verifica que "Liquidez por lado" (shorts arriba, longs abajo, presion) se
muestre para un simbolo que NO es BTC, con la unidad correcta -no "BTC"
pegado en el numero de otro activo- y que en BTC siga andando como antes.
"""
from __future__ import annotations
import os
import sys

URL = os.environ.get("QA_URL", "http://127.0.0.1/")


def main() -> int:
    from playwright.sync_api import sync_playwright

    fallas = []
    with sync_playwright() as pw:
        navegador = pw.chromium.launch(args=["--no-sandbox"])
        pagina = navegador.new_page(viewport={"width": 1366, "height": 900})
        pagina.goto(URL, wait_until="networkidle", timeout=60000)
        pagina.wait_for_timeout(4000)

        # `inner_text()` devuelve el texto YA TRANSFORMADO por CSS
        # (text-transform: uppercase en las etiquetas), por eso todo se
        # compara en mayusculas.

        # BTC primero: el panel clasico tiene que seguir ahi.
        cuerpo = pagina.locator("body").inner_text().upper()
        if "SHORTS ARRIBA" not in cuerpo or "PRESIÓN" not in cuerpo:
            fallas.append("BTC: no aparece el panel de Liquidez por lado")
        else:
            print("  OK BTC: panel presente")

        # Cambiar a ZEC: el selector es un <select> nativo, no botones.
        pagina.locator("select").first.select_option("ZECUSDT", timeout=5000)
        pagina.wait_for_timeout(2500)

        cuerpo = pagina.locator("body").inner_text().upper()
        if "SHORTS ARRIBA" not in cuerpo:
            fallas.append("ZEC: no aparece 'Shorts arriba' (el panel sigue oculto para no-BTC)")
        elif "BTC" in cuerpo.split("SHORTS ARRIBA")[1][:200]:
            fallas.append("ZEC: el numero de al lado de 'Shorts arriba' todavia dice BTC")
        else:
            print("  OK ZEC: panel presente con la unidad de ZEC")

        navegador.close()

    print()
    if fallas:
        for f in fallas:
            print(f"FALLA: {f}")
        return 1
    print("OK: panel por simbolo funciona en BTC y en ZEC")
    return 0


if __name__ == "__main__":
    sys.exit(main())
