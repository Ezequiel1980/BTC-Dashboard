"""
Al cambiar de símbolo, el encabezado tiene que mostrar el precio del símbolo
NUEVO, no el del anterior. Y la distancia a la pared tiene que ser creíble.

El bug: useLiveMarket recreaba el socket pero no soltaba el precio viejo, y
el volcado sólo escribe cuando el precio CAMBIA, así que el encabezado se
quedaba con el del símbolo anterior. Se veía BNB a 101,47 (precio de SOL) y
la distancia a la pared daba 637%.
"""
import json, re, sys
from playwright.sync_api import sync_playwright

SYMS = ["BTCUSDT", "SOLUSDT", "BNBUSDT", "ZECUSDT", "ETHUSDT"]

def ref(sym):
    d = json.load(open(f"/home/ubuntu/liq-collector/liq_eventos_mapa_{sym}.json"))
    return d["precio"]

fallas = 0
with sync_playwright() as pw:
    nav = pw.chromium.launch()
    pg = nav.new_page(viewport={"width": 1900, "height": 1000})
    pg.goto("http://127.0.0.1/", wait_until="networkidle", timeout=60000)
    pg.wait_for_timeout(6000)

    for sym in SYMS:
        pg.locator("select").first.select_option(sym, timeout=10000)
        pg.wait_for_timeout(7000)
        cuerpo = pg.inner_text("body")
        esperado = ref(sym)

        m = re.search(r"\$\s*([\d,]+\.\d+)\s*\n?\s*(?:●\s*)?en vivo", cuerpo)
        if not m:
            m = re.search(rf"{sym}\s*·\s*Mapa de liquidaciones.*?\$([\d,]+\.\d+)",
                          cuerpo, re.S)
        visto = float(m.group(1).replace(",", "")) if m else None

        md = re.search(r"PARED M[ÁA]S FUERTE\s*\$?([\d.,]+)\s*\n?\s*\S+\s*·\s*([\d.]+)%",
                       cuerpo, re.I)
        dist = float(md.group(2)) if md else None

        # El precio en vivo se mueve respecto del mapa; 3% de margen alcanza
        # para distinguir "otro símbolo" de "se movió un poco".
        ok_precio = visto is not None and abs(visto - esperado) / esperado < 0.03
        ok_dist = dist is None or dist < 25.0
        print(f"{sym:9} encabezado={visto}  mapa={esperado}  dist_pared={dist}%  "
              f"{'OK' if ok_precio and ok_dist else 'FALLA'}")
        if not (ok_precio and ok_dist):
            fallas += 1
    nav.close()
sys.exit(1 if fallas else 0)
