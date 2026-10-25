#!/usr/bin/env python3
"""
Verifica que el control de Alcance (Auto/Amplio/Maximo) del modelo por
Eventos realmente cambia el rango vertical mostrado, y no solo el boton.

Se lee el texto "+-N%" de la barra (VENTANA_TEXTO ... +-textoRango ...),
que es DOM y no canvas, en vez de tratar de leer los numeros del eje de
precio (esos si son canvas, lightweight-charts los dibuja el).
"""
from __future__ import annotations
import os
import re
import sys

URL = os.environ.get("QA_URL", "http://127.0.0.1/")


def main() -> int:
    from playwright.sync_api import sync_playwright

    fallas = []
    with sync_playwright() as pw:
        navegador = pw.chromium.launch(args=["--no-sandbox"])
        pagina = navegador.new_page(viewport={"width": 1366, "height": 768})
        pagina.goto(URL, wait_until="networkidle", timeout=60000)
        pagina.wait_for_timeout(4000)

        # Eventos es el modelo por defecto; si no lo fuera, clickearlo.
        try:
            pagina.get_by_role("button", name="Eventos", exact=True).first.click(timeout=3000)
            pagina.wait_for_timeout(1000)
        except Exception:
            pass

        texto = pagina.locator(r"text=/±\d/").first.inner_text(timeout=5000)
        m = re.search(r"±([\d,]+)%", texto)
        auto_pct = float(m.group(1).replace(",", ".")) if m else None
        print(f"  Auto: {texto!r} -> {auto_pct}%")

        pagina.get_by_role("button", name="Amplio", exact=True).first.click(timeout=5000)
        pagina.wait_for_timeout(500)
        texto = pagina.locator(r"text=/±\d/").first.inner_text(timeout=5000)
        m = re.search(r"±([\d,]+)%", texto)
        amplio_pct = float(m.group(1).replace(",", ".")) if m else None
        print(f"  Amplio: {texto!r} -> {amplio_pct}%")

        pagina.get_by_role("button", name="Máximo", exact=True).first.click(timeout=5000)
        pagina.wait_for_timeout(500)
        texto = pagina.locator(r"text=/±\d/").first.inner_text(timeout=5000)
        m = re.search(r"±([\d,]+)%", texto)
        maximo_pct = float(m.group(1).replace(",", ".")) if m else None
        print(f"  Maximo: {texto!r} -> {maximo_pct}%")

        if not (auto_pct and amplio_pct and maximo_pct):
            fallas.append("no se pudo leer el texto de rango en algun estado")
        elif not (auto_pct < amplio_pct < maximo_pct):
            fallas.append(f"no son crecientes: auto={auto_pct} amplio={amplio_pct} maximo={maximo_pct}")
        elif amplio_pct != 10.0 or maximo_pct != 20.0:
            fallas.append(f"valores inesperados: amplio={amplio_pct} (esperaba 10) maximo={maximo_pct} (esperaba 20)")
        else:
            print("  OK: Auto < Amplio (10%) < Maximo (20%)")

        navegador.close()

    print()
    if fallas:
        for f in fallas:
            print(f"FALLA: {f}")
        return 1
    print("OK: el control de Alcance cambia el rango de verdad")
    return 0


if __name__ == "__main__":
    sys.exit(main())
