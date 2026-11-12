"""
Las tarjetas x10/x25/x50/x100 y la "Pared más fuerte" tienen que estar del
lado correcto del precio EN VIVO: un long por debajo, un short por encima.

El caso que motivó esto (ZEC, 2026-11-02): render a ~1.160, precio 1.137, y
la tarjeta de x50 mostraba 1.151,80 a "−1,3%", un long ya barrido por encima
del precio.

Se compara contra el precio de Binance leído en el mismo momento. La
tolerancia cubre lo que el precio puede moverse durante la lectura.
"""
import json, re, sys, urllib.request
from playwright.sync_api import sync_playwright

SIMBOLOS = sys.argv[1:] or ["BTCUSDT", "ETHUSDT", "ZECUSDT"]
TOL = 0.004   # 0,4%: lo que se puede mover el precio entre leer la página y Binance

def precio_binance(sym):
    u = f"https://fapi.binance.com/fapi/v1/ticker/price?symbol={sym}"
    return float(json.load(urllib.request.urlopen(u, timeout=10))["price"])

num = lambda s: float(s.replace(",", ""))
fallas = 0

with sync_playwright() as pw:
    nav = pw.chromium.launch()
    pg = nav.new_page(viewport={"width": 1900, "height": 1000})
    pg.goto("http://127.0.0.1/", wait_until="networkidle", timeout=60000)
    pg.wait_for_timeout(5000)
    for sym in SIMBOLOS:
        pg.locator("select").first.select_option(sym, timeout=10000)
        pg.wait_for_timeout(9000)
        cuerpo = pg.inner_text("body")
        px = precio_binance(sym)
        print(f"{sym}: Binance {px:,.4f}")
        tarjetas = re.findall(
            r"(x10|x25|x50|x100)\s+[\d.,]+\s+\w+\s+Nivel más cercano\s+\$([\d.,]+)\s+Distancia\s+([−+-])([\d.]+)%",
            cuerpo)
        if len(tarjetas) < 4:
            print(f"   FALLA: encontré {len(tarjetas)} tarjetas de 4"); fallas += 1
        for tier, nivel, signo, dist in tarjetas:
            nivel, dist = num(nivel), float(dist)
            es_long = signo in "−-"
            mal_lado = (es_long and nivel > px * (1 + TOL)) or (not es_long and nivel < px * (1 - TOL))
            real = abs(nivel - px) / px * 100
            mal_dist = abs(real - dist) > TOL * 100 + 0.05
            marca = "FALLA" if (mal_lado or mal_dist) else "ok"
            print(f"   {marca:5} {tier:>4} {'long ' if es_long else 'short'} {nivel:>12,.4f}  "
                  f"dice {signo}{dist}%  real {real:.2f}%")
            fallas += marca == "FALLA"
        m = re.search(r"PARED (?:CERCANA|M[ÁA]S FUERTE)\s*\$?([\d.,]+)\s*\S+\s*·\s*([\d.]+)%", cuerpo, re.I)
        if m:
            p, d = num(m.group(1)), float(m.group(2))
            real = abs(p - px) / px * 100
            ok = abs(real - d) <= TOL * 100 + 0.05
            print(f"   {'ok' if ok else 'FALLA':5} pared {p:,.4f} dice {d}% real {real:.2f}%")
            fallas += not ok
    nav.close()

print("OK: todo del lado correcto del precio vivo" if not fallas else f"{fallas} FALLAS")
sys.exit(1 if fallas else 0)
