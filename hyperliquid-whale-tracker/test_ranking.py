"""
Pruebas de ranking.py con un mundo sintético donde se sabe la respuesta:
  - HABIL entra con "visión del futuro" (justo antes de las subas): tiene que ganar el ranking y ser significativa;
  - TENDENCIA siempre está largo en un mercado que sube: acierta "casi siempre" pero NO tiene habilidad,
    el ranking tiene que restarle la tendencia;
  - AZAR entra al azar.
    python3 test_ranking.py
"""

import sqlite3
import sys
import tempfile
from pathlib import Path

import numpy as np

from app import ranking as R

fails = []


def check(name, cond, detail=""):
    print(("  ok    " if cond else "  FALLA ") + name + ("" if cond else "  " + detail))
    if not cond:
        fails.append(name)


rng = np.random.default_rng(7)
DIAS, POR_DIA = 40, 96
n = DIAS * POR_DIA
# Mercado que sube ~1%/día con ruido de 1%/día por tramo diario
ret = rng.normal(0.01 / POR_DIA, 0.01 / np.sqrt(POR_DIA), n)
px = 100 * np.exp(np.cumsum(ret))
BASE = 1_700_000_000_000 // R.BUCKET_MS            # un tramo de arranque cualquiera
precios = [("AAA", BASE + i, float(px[i])) for i in range(n)]
H = 24 * R.BUCKETS_POR_HORA


def entradas_de(wallet, elegir):
    """elegir(dia) -> índices de tramo donde entra largo ese día."""
    out = []
    for d in range(DIAS - 1):                       # el último día no tiene 24h posteriores
        for i in elegir(d):
            if i + H < n:
                out.append((wallet, "AAA", "Open Long", BASE + int(i), 1000.0 * float(px[i]) / float(px[i]) * 1.0, 1000.0 / float(px[i])))
    return out


def habil(d):
    tramos = np.arange(d * POR_DIA, (d + 1) * POR_DIA)
    fut = np.array([px[i + H] / px[i] if i + H < n else 0 for i in tramos])
    return tramos[np.argsort(fut)[-4:]]


def azar_largo(d):
    return rng.choice(np.arange(d * POR_DIA, (d + 1) * POR_DIA), 4, replace=False)


entradas = entradas_de("HABIL", habil)
for k in range(10):
    entradas += entradas_de(f"TEND{k}", azar_largo)
datos = {"precios": precios, "entradas": entradas, "cierres": [], "resultado": []}
res = R.calcular(datos)
por = {f["wallet"]: f for f in res["wallets"]}

print("ranking sintético")
check("las 11 ballenas entran al ranking", len(res["wallets"]) == 11, str(len(res["wallets"])))
check("la que entra con visión del futuro queda primera", res["wallets"][0]["wallet"] == "HABIL", res["wallets"][0]["wallet"])
check("y es estadísticamente significativa", por["HABIL"]["significativa"] is True)
tend = [por[f"TEND{k}"] for k in range(10)]
check("estar largo en un mercado que sube NO da ventaja (se resta la tendencia)",
      abs(np.mean([t["ventaja_24h_bps"] for t in tend])) < 60, str([t["ventaja_24h_bps"] for t in tend]))
raw = float(np.mean(px[H:] / px[:-H] - 1)) * R.BPS
check("aunque sin restar la tendencia parecerían buenas (control del control)", raw > 80, f"{raw:.0f} bps")
check("ninguna de las de azar sale significativa tras corregir por cantidad", not any(t["significativa"] for t in tend))
p = res["persistencia"]
check("la prueba de persistencia está disponible", p["disponible"], str(p))
check("el top de la 1ª mitad conserva ventaja en la 2ª (acá hay habilidad real)",
      p["disponible"] and p["top_h2_bps"] > p["todas_h2_bps"], str(p))

print("\nlímites")
corto = {"precios": precios, "entradas": entradas_de("POCO", lambda d: azar_largo(d) if d < 3 else []),
         "cierres": [], "resultado": []}
r2 = R.calcular(corto)
check("con menos de MIN_DIAS días no entra al ranking, queda en observación", r2["wallets"] == [] and r2["en_observacion"][0]["wallet"] == "POCO")
# El corte fuera de muestra: lo anterior a `inicio` no ordena nada
corte_ms = (BASE + 20 * POR_DIA) * R.BUCKET_MS
fm = dict(datos, inicio={"HABIL": corte_ms})
r3 = R.calcular(fm)
hab = next(f for f in r3["wallets"] + r3["en_observacion"] if f["wallet"] == "HABIL")
check("sólo cuentan las entradas posteriores al inicio del seguimiento", hab["dias_24h"] <= 20 and hab["hist_dias"] > hab["dias_24h"], str((hab["dias_24h"], hab["hist_dias"])))
fm2 = dict(datos, inicio={"HABIL": (BASE + (DIAS + 5) * POR_DIA) * R.BUCKET_MS})
r4 = R.calcular(fm2)
check("una wallet seguida desde AHORA no tiene ranking aunque su historial sea espléndido",
      all(f["wallet"] != "HABIL" for f in r4["wallets"]) and any(f["wallet"] == "HABIL" and f["hist_24h_bps"] > 50 for f in r4["en_observacion"]))
check("sin entradas no rompe", R.calcular({"precios": [], "entradas": [], "cierres": [], "resultado": []})["wallets"] == [])
check("precio 0 del feed se ignora", R.series_de_precios([("X", 1, 0.0), ("X", 2, 5.0)])["X"][1].tolist() == [5.0])
serie = R.series_de_precios([("X", 10, 1.0), ("X", 20, 2.0)])["X"]
check("sin dato posterior (objetivo más allá de la serie) -> NaN",
      np.isnan(R.precios_despues(serie, np.array([100]), tolerancia=2)[0]))
check("el último precio en o antes del objetivo", R.precios_despues(serie, np.array([15]), tolerancia=6)[0] == 1.0)

print("\ncargar (SQL)")
tmp = Path(tempfile.mkdtemp()) / "t.db"
c = sqlite3.connect(tmp)
c.execute("CREATE TABLE rhwt_fills (wallet TEXT, coin TEXT, side TEXT, sz REAL, px REAL, dir TEXT, closed_pnl REAL, fee REAL, fill_time INTEGER)")
t0 = 1_700_000_000_000
filas = [("0xa", "BTC", "B", 1.0, 100.0, "Open Long", 0.0, 0.1, t0), ("0xa", "BTC", "A", 1.0, 110.0, "Close Long", 10.0, 0.1, t0 + 3_600_000),
         ("0xa", "@107", "B", 5.0, 3.0, "Buy", 0.0, 0.0, t0), ("0xb", "BTC", "A", 1.0, 0.0, "Open Short", 0.0, 0.0, t0)]
c.executemany("INSERT INTO rhwt_fills VALUES (?,?,?,?,?,?,?,?,?)", filas)
d = R.cargar(c, ["0xa"])
check("agrega entradas de la wallet pedida", len(d["entradas"]) == 1 and d["entradas"][0][2] == "Open Long")
check("no cuenta spot (Buy/Sell, @107) como perp", all(p[0] == "BTC" for p in d["precios"]))
check("PnL neto = closed_pnl - fees", abs((d["resultado"][0][1] - d["resultado"][0][2]) - 9.8) < 1e-9, str(d["resultado"]))

print()
if fails:
    print("%d PRUEBA(S) FALLARON: %s" % (len(fails), fails))
    sys.exit(1)
print("todas las pruebas pasaron")
