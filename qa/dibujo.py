#!/usr/bin/env python3
"""
Prueba las herramientas de dibujo (regla, posición, tendencia, rayo
horizontal, canal, Gann, rectángulo) con clicks reales en un Chromium real.

POR QUÉ LOCALSTORAGE Y NO SÓLO PÍXELES
---------------------------------------
Un dibujo que se ve pero quedó con el tipo o la cantidad de puntos
equivocada es un bug tan real como uno invisible — contar píxeles no lo
distingue. Cada herramienta se verifica contra lo que quedó guardado en
`liqmap.dibujos.<symbol>` después de la secuencia de clicks que le
corresponde (ver HERRAMIENTAS en herramientas.js): el tipo, la cantidad de
puntos, y que la herramienta se desactivó sola después del último click.

Encima, UNA verificación de píxeles (el rectángulo) confirma que el canvas
de verdad dibuja algo y no sólo que el estado de React quedó bien — los dos
pueden romperse por separado.

Uso:
    ./venv/bin/python3 qa/dibujo.py
    QA_URL=http://127.0.0.1/ ./venv/bin/python3 qa/dibujo.py
"""

from __future__ import annotations

import json
import os
import sys

URL = os.environ.get("QA_URL", "http://127.0.0.1/")
ANCHO, ALTO = 1366, 768
SYMBOL = "BTCUSDT"

# Secuencia: id del botón del toolbar, cantidad de clicks dentro del chart,
# tipo esperado en el dibujo guardado.
CASOS = [
    ("Regla", 2, "regla"),
    ("Pos. Long", 3, "posicion"),
    ("Tendencia", 2, "linea"),
    ("Rayo H.", 1, "rayoH"),
    ("Canal", 3, "canal"),
    ("Gann", 2, "gann"),
    ("Rectángulo", 2, "rectangulo"),
]


def main() -> int:
    from playwright.sync_api import sync_playwright

    fallas = []

    with sync_playwright() as pw:
        navegador = pw.chromium.launch(args=["--no-sandbox"])
        pagina = navegador.new_page(viewport={"width": ANCHO, "height": ALTO})
        errores = []
        pagina.on("pageerror", lambda e: errores.append(str(e)))

        pagina.goto(URL, wait_until="networkidle", timeout=60000)
        pagina.wait_for_timeout(4000)

        canvas = pagina.locator(".relative > div[style], .relative div").first
        # El contenedor del chart: el div con la ref, identificado por ser
        # el que tiene un <canvas> adentro y está bajo la barra de botones.
        contenedor = pagina.locator("div:has(> canvas)").first
        caja = contenedor.bounding_box()
        if not caja:
            print("FALLA: no encontré el contenedor del chart")
            return 1
        cx = caja["x"] + caja["width"] * 0.35
        cy = caja["y"] + caja["height"] * 0.4

        # Limpiar lo que haya quedado de corridas anteriores.
        pagina.evaluate(f"localStorage.removeItem('liqmap.dibujos.{SYMBOL}')")

        for etiqueta, clicks, tipo_esperado in CASOS:
            try:
                pagina.get_by_role("button", name=etiqueta, exact=True).first.click(timeout=5000)
            except Exception as e:  # noqa: BLE001
                fallas.append(f"{etiqueta}: no encontré el botón ({e})")
                continue

            for i in range(clicks):
                pagina.mouse.click(cx + i * 40, cy + i * 25)
                pagina.wait_for_timeout(150)

            pagina.wait_for_timeout(200)
            crudo = pagina.evaluate(
                f"localStorage.getItem('liqmap.dibujos.{SYMBOL}')")
            lista = json.loads(crudo) if crudo else []
            ultimo = lista[-1] if lista else None

            if not ultimo:
                fallas.append(f"{etiqueta}: no quedó nada guardado")
                continue
            if ultimo["type"] != tipo_esperado:
                fallas.append(
                    f"{etiqueta}: tipo '{ultimo['type']}', esperaba "
                    f"'{tipo_esperado}'")
                continue
            if len(ultimo["points"]) != clicks:
                fallas.append(
                    f"{etiqueta}: {len(ultimo['points'])} puntos, "
                    f"esperaba {clicks}")
                continue
            print(f"  OK {etiqueta}: {tipo_esperado}, {clicks} puntos")

        # La herramienta tiene que haberse desactivado sola tras el último
        # click (vuelve a "Cursor"). Si no, el próximo click del usuario
        # seguiría dibujando en vez de seleccionar.
        cursor_activo = pagina.get_by_role(
            "button", name="Cursor", exact=True).first
        clase = cursor_activo.get_attribute("class") or ""
        if "bg-[#2f3a52]" not in clase:
            fallas.append("Cursor no quedó activo después del último dibujo")
        else:
            print("  OK: vuelve a modo Cursor sola")

        # Selección + borrado del último dibujo (el rectángulo).
        pagina.mouse.click(cx + 20, cy + 12)  # dentro del rectángulo
        pagina.wait_for_timeout(200)
        pagina.keyboard.press("Delete")
        pagina.wait_for_timeout(200)
        crudo = pagina.evaluate(f"localStorage.getItem('liqmap.dibujos.{SYMBOL}')")
        lista = json.loads(crudo) if crudo else []
        if any(d["type"] == "rectangulo" for d in lista):
            fallas.append("Supr no borró el rectángulo seleccionado")
        else:
            print("  OK: Supr borra el seleccionado")

        # Verificación de píxeles: un rectángulo nuevo en una zona vacía
        # tiene que pintar algo donde antes no había nada.
        antes = pagina.screenshot(clip={"x": cx - 5, "y": cy + 60,
                                        "width": 120, "height": 80})
        pagina.get_by_role("button", name="Rectángulo", exact=True).first.click()
        pagina.mouse.click(cx, cy + 70)
        pagina.wait_for_timeout(100)
        pagina.mouse.click(cx + 100, cy + 130)
        pagina.wait_for_timeout(300)
        despues = pagina.screenshot(clip={"x": cx - 5, "y": cy + 60,
                                          "width": 120, "height": 80})
        if antes == despues:
            fallas.append("el rectángulo no cambió ningún píxel en su zona")
        else:
            print("  OK: el rectángulo pinta píxeles nuevos")

        if errores:
            fallas.append(f"errores de consola: {errores[:3]}")

        navegador.close()

    print()
    if fallas:
        for f in fallas:
            print(f"FALLA: {f}")
        return 1
    print(f"OK: {len(CASOS)} herramientas + selección/borrado + píxeles")
    return 0


if __name__ == "__main__":
    sys.exit(main())
