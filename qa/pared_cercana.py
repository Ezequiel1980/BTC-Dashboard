"""
La "Pared más fuerte" tiene que señalar la pared de mayor peso de gravedad
(notional ponderado por cercanía), no la que casualmente queda un centésimo
más cerca. Y el mapa tiene que usar el ancho completo.

El timeframe se fija a mano: cada uno tiene sus propias paredes y sin fijarlo
el test compara contra el equivocado.
"""
import json, re, sys
from playwright.sync_api import sync_playwright

TF = "5m"
d = json.load(open("/home/ubuntu/liq-collector/liq_eventos_mapa_BTCUSDT.json"))
tf = d["timeframes"][TF]
precio = tf["price"]
cands = []
for lado in ("arriba", "abajo"):
    for w in (tf.get("paredes", {}).get(lado) or []):
        borde = w["desde"] if lado == "arriba" else w["hasta"]
        dist = abs(borde - precio) / precio
        cands.append((borde, w["notional"], dist,
                      w["notional"] / (1 + dist / 0.02) ** 2))
if not cands:
    print("sin paredes ahora mismo, no se puede verificar"); sys.exit(0)

esperado = max(cands, key=lambda c: c[3])
mas_cercana = min(cands, key=lambda c: c[2])
print(f"timeframe {TF}, precio {precio:,.2f}")
for b, n, dd, p in cands:
    print(f"   borde {b:>10.2f}  {n/1e6:>7.1f}M  dist {dd*100:>5.2f}%  peso {p/1e6:>7.2f}")
print(f"esperado por peso: ${esperado[0]:,.2f}")
if esperado[0] != mas_cercana[0]:
    print("   (y NO es la más cercana: justo el caso que el fix arregla)")

with sync_playwright() as pw:
    nav = pw.chromium.launch()
    pg = nav.new_page(viewport={"width": 1900, "height": 1000})
    pg.goto("http://127.0.0.1/", wait_until="networkidle", timeout=60000)
    pg.wait_for_timeout(6000)
    pg.get_by_role("button", name=TF, exact=True).first.click()
    pg.wait_for_timeout(5000)

    cuerpo = pg.inner_text("body")
    m = re.search(r"PARED (?:CERCANA|M[ÁA]S FUERTE)\s*\$?([\d.,]+)", cuerpo, re.I)
    if not m:
        print("FALLA: no aparece 'Pared más fuerte'"); sys.exit(1)
    visto = float(m.group(1).replace(",", ""))
    print(f"en pantalla: ${visto:,.2f}")
    if abs(visto - esperado[0]) > 1.0:
        print(f"FALLA: esperaba {esperado[0]:,.2f}"); sys.exit(1)

    cv = pg.locator("canvas").first.bounding_box()
    print(f"ancho del canvas: {cv['width']:.0f}px de 1900 de viewport")
    if cv["width"] < 1300:
        print("FALLA: el mapa sigue angosto"); sys.exit(1)

    if "LIQUIDEZ POR LADO" not in cuerpo.upper():
        print("FALLA: desapareció el panel de liquidez por lado"); sys.exit(1)

    print("OK: pared de mayor peso, mapa a ancho completo, panel presente")
    nav.close()
