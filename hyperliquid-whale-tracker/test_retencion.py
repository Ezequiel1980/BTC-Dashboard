"""
Pruebas de retencion.py: el ranking tiene que salir IGUAL con los fills viejos archivados y agregados, y NADA se pierde ni se cuenta dos veces.
    python3 test_retencion.py
"""
import gzip
import json
import math
import random
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from app import ranking, retencion
from app.db import Database

fails = []


def check(name, cond, detail=""):
    print(("  ok    " if cond else "  FALLA ") + name + ("" if cond else "  " + str(detail)[:300]))
    if not cond:
        fails.append(name)


DIA = 86_400_000
T0 = 1_790_000_000_000 // DIA * DIA              # medianoche UTC
DIAS = 16
AHORA = T0 + DIAS * DIA + 5 * 3600_000            # 16 días y 5 h después del primer fill
WALLETS = ["0xw1", "0xw2", "0xw3", "0xw4", "0xw5", "0xw6"]
ACTIVAS = ["0xw1", "0xw2", "0xw3"]               # las que ranking.cargar recibe; las otras sólo aportan precios (y podrían volver)
CALC_AHORA = datetime(2026, 11, 22, tzinfo=timezone.utc)


def nueva_db(dias=DIAS, semilla=11):
    d = Database(Path(tempfile.mkdtemp()) / "t.db")
    d.sync_tracked_wallets([{"address": w, "rank": i + 1, "pnl_alltime": 1.0, "account_value": 9e6, "month_turnover": 1.0, "trading_style": "normal"}
                            for i, w in enumerate(WALLETS)], "2026-01-01 00:00:00")
    rnd = random.Random(semilla)
    px = {"BTC": 60_000.0, "ETH": 3_000.0, "SOL": 150.0}
    filas, n = [], 0
    for paso in range(dias * 96):                                     # un precio por tramo de 15 min
        t_b = T0 + paso * 900_000
        for c in px:
            px[c] *= 1 + rnd.gauss(0, 0.002)
        for w in WALLETS:
            for _ in range(rnd.choice([0, 0, 1, 2, 3])):
                coin = rnd.choice(["BTC", "ETH", "SOL", "BTC", "@107", "PURR/USDC"])            # spot y pares: NO entran a las sumas de perpetuos
                dir_ = rnd.choice(["Open Long", "Open Short", "Close Long", "Close Short", "Open Long", "Open Short", "Buy", "Sell", "Liquidated Cross Long", "Long > Short"])
                if coin in ("@107", "PURR/USDC"):
                    dir_ = rnd.choice(["Buy", "Sell", "Open Long"])
                p = px.get(coin, 1.0) * (1 + rnd.gauss(0, 0.0005))
                sz = rnd.choice([0.0, 0.5, 1.0, 2.5, 10.0, 0.001])                                # sz = 0 existe en los datos reales
                pnl = None if rnd.random() < 0.3 else round(rnd.gauss(0, 50), 4)
                fee = None if rnd.random() < 0.2 else round(abs(rnd.gauss(0, 2)), 4)
                ft = t_b + rnd.randint(0, 899_999)
                n += 1
                filas.append((w, coin, "B", sz, p, dir_, pnl, 0.0, fee, ft, f"0x{n:08x}", 0, 0, p * sz, "2026-11-01 00:00:00"))
    with d.connect() as conn:
        conn.executemany("INSERT INTO rhwt_fills (wallet, coin, side, sz, px, dir, closed_pnl, start_position, fee, fill_time, tx_hash, is_large, is_bias_flip, notional_usd, received_at) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", filas)
    return d


def cerca(a, b, tol=1e-9):
    """Igualdad profunda: mismos tipos y estructura, floats con tolerancia mínima (la suma de dos parciales puede diferir en el último decimal)."""
    if isinstance(a, float) or isinstance(b, float):
        return (a is None) == (b is None) and (a is None or math.isclose(a, b, rel_tol=tol, abs_tol=tol))
    if isinstance(a, dict):
        return isinstance(b, dict) and a.keys() == b.keys() and all(cerca(a[k], b[k], tol) for k in a)
    if isinstance(a, (list, tuple)):
        return isinstance(b, (list, tuple)) and len(a) == len(b) and all(cerca(x, y, tol) for x, y in zip(a, b))
    return a == b


def datos_y_ranking(d):
    with d.connect() as conn:
        datos = ranking.cargar(conn, ACTIVAS)
    return datos, ranking.calcular(datos, ahora=CALC_AHORA)


def filas_crudas(d):
    with d.connect() as conn:
        return tuple(conn.execute("SELECT COUNT(*), MIN(fill_time), MAX(fill_time) FROM rhwt_fills").fetchone())      # tupla: un sqlite3.Row no se compara igual


# ── 1) EQUIVALENCIA: el ranking sale igual con los viejos archivados ────────────────────────────────────────────────────────────────────
print("equivalencia del ranking")
d = nueva_db()
datos0, rk0 = datos_y_ranking(d)
check("(la base de prueba es significativa) el ranking tiene wallets, entradas y precios", len(rk0["wallets"]) + len(rk0["en_observacion"]) >= 2 and len(datos0["entradas"]) > 100 and len(datos0["precios"]) > 100,
      f"{len(rk0['wallets'])}/{len(rk0['en_observacion'])}/{len(datos0['entradas'])}/{len(datos0['precios'])}")
n0, mn0, mx0 = filas_crudas(d)
carpeta = tempfile.mkdtemp()
sim = retencion.retener(d, 3, carpeta, ahora_ms=AHORA, simular=True)
check("simular no cambia NADA", filas_crudas(d) == (n0, mn0, mx0) and retencion.corte_actual(d) == 0 and not list(Path(carpeta).rglob("*.gz")) and sim["filas"] > 0, str(sim))
r = retencion.retener(d, 3, carpeta, ahora_ms=AHORA)
corte = ((AHORA - 3 * DIA) // DIA) * DIA
check("procesó todos los días anteriores al corte y el corte es una medianoche UTC", r["ok"] and r["dias"] == (corte - T0) // DIA and r["corte"] == corte and corte % DIA == 0, str(r))
n1, mn1, mx1 = filas_crudas(d)
check("sólo quedan fills crudos desde el corte", mn1 >= corte and n1 > 0 and n1 < n0, f"{n1} de {n0}")
check("lo archivado + lo que queda = lo que había (no se perdió ni sobró nada)", r["filas"] + n1 == n0, f"{r['filas']} + {n1} != {n0}")

datos1, rk1 = datos_y_ranking(d)
check("precios IDÉNTICOS (misma lista, mismos floats)", datos1["precios"] == sorted(datos0["precios"], key=lambda x: (x[0], x[1])) or sorted(map(tuple, datos1["precios"])) == sorted(map(tuple, datos0["precios"])))
check("entradas IDÉNTICAS", sorted(map(tuple, datos1["entradas"])) == sorted(map(tuple, datos0["entradas"])))
check("cierres IDÉNTICOS (incluidos los PnL nulos)", sorted(map(tuple, datos1["cierres"]), key=repr) == sorted(map(tuple, datos0["cierres"]), key=repr))
check("totales por wallet iguales (a tolerancia de suma de dos parciales)", cerca(sorted(map(tuple, datos1["resultado"])), sorted(map(tuple, datos0["resultado"]))), f"{datos1['resultado']} vs {datos0['resultado']}")
check("el RANKING COMPLETO sale igual", cerca(rk0, rk1), "difieren")
check("sólo se guardaron las wallets que se piden en entradas (las inactivas no se cuelan al resultado)", {x[0] for x in datos1["entradas"]} <= set(ACTIVAS))

# ── 2) el archivo: completo, verificable y con TODAS las columnas ───────────────────────────────────────────────────────────────────────
print("\nel archivo")
arch = sorted((Path(carpeta) / "fills").glob("*.jsonl.gz"))
lineas = []
for a in arch:
    with gzip.open(a, "rt", encoding="utf-8") as f:
        lineas += [json.loads(l) for l in f]
primer_dia = time.strftime("%Y-%m-%d", time.gmtime(T0 / 1000))
check("hay un archivo por día con fills, empezando por el primer día", len(arch) == r["dias"] and arch[0].name == primer_dia + ".jsonl.gz", [a.name for a in arch][:3])
check("el archivo tiene exactamente las filas borradas", len(lineas) == r["filas"] == n0 - n1)
check("... con todas las columnas de la tabla", set(lineas[0]) == {"id", "wallet", "coin", "side", "sz", "px", "dir", "closed_pnl", "start_position", "fee", "fill_time", "tx_hash", "is_large", "is_bias_flip", "notional_usd", "received_at"})
check("... sin repetidos", len({(x["tx_hash"], x["wallet"], x["coin"]) for x in lineas}) == len(lineas))
check("... y los fills guardados son anteriores al corte", max(x["fill_time"] for x in lineas) < corte)
check("sin temporales a medias", not list(Path(carpeta).rglob("*.tmp")))

# ── 3) idempotente e incremental ─────────────────────────────────────────────────────────────────────────────────────────────────────
print("\nidempotente e incremental")
r2 = retencion.retener(d, 3, carpeta, ahora_ms=AHORA)
check("una segunda corrida no hace nada", r2["ok"] and r2["dias"] == 0 and r2["filas"] == 0 and filas_crudas(d) == (n1, mn1, mx1), str(r2))
r3 = retencion.retener(d, 3, carpeta, ahora_ms=AHORA + 2 * DIA)                 # pasan dos días más
check("dos días más después: procesa sólo esos dos", r3["ok"] and r3["dias"] == 2 and r3["corte"] == corte + 2 * DIA, str(r3))
_, rk3 = datos_y_ranking(d)
check("el ranking sigue igual al de la base completa", cerca(rk0, rk3))

# ── 4) un fill VIEJO que reaparece no se cuenta dos veces ────────────────────────────────────────────────────────────────────────────
print("\nfills viejos que reaparecen")
PERPS = lambda x: x["dir"] in ("Open Long", "Open Short") and x["sz"] > 0 and x["coin"] in ("BTC", "ETH", "SOL")
viejo = next(x for x in lineas if x["wallet"] in ACTIVAS and PERPS(x))              # uno que SÍ pesa en el ranking (entrada, perpetuo, wallet activa, sz > 0)
dia_viejo = time.strftime("%Y-%m-%d", time.gmtime(viejo["fill_time"] / 1000))
filas_del_dia = sum(1 for x in lineas if time.strftime("%Y-%m-%d", time.gmtime(x["fill_time"] / 1000)) == dia_viejo)
with d.connect() as conn:
    cols = [c for c in viejo if c != "id"]
    conn.execute(f"INSERT INTO rhwt_fills ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [viejo[c] for c in cols])
_, rk4 = datos_y_ranking(d)
datos4, _ = datos_y_ranking(d)
check("(el fill reinsertado SÍ pesa: está entre las entradas agregadas de esa wallet)", any(e[0] == viejo["wallet"] and e[1] == viejo["coin"] for e in datos4["entradas"]))
check("con el fill viejo de nuevo en la tabla, el ranking NO cambia (no se suma dos veces)", cerca(rk0, rk4))
check("... ni las entradas crudas: cargar() las deja IGUALES que antes de reinsertarlo", sorted(map(tuple, datos4["entradas"])) == sorted(map(tuple, datos1["entradas"])))
r4 = retencion.retener(d, 3, carpeta, ahora_ms=AHORA + 2 * DIA)
check("se detecta, se archiva-fusiona y se borra", r4["tardios"] == 1 and filas_crudas(d)[1] >= corte, str(r4))
with gzip.open(Path(carpeta) / "fills" / f"{dia_viejo}.jsonl.gz", "rt", encoding="utf-8") as f:
    del_dia = [json.loads(l) for l in f]
check("el archivo de su día NO queda con el fill repetido", sum(1 for x in del_dia if x["tx_hash"] == viejo["tx_hash"]) == 1)
check("... y CONSERVA todas las filas que ya tenía (se fusiona, no se pisa)", len(del_dia) == filas_del_dia, f"{len(del_dia)} vs {filas_del_dia}")
_, rk5 = datos_y_ranking(d)
check("y el ranking sigue igual", cerca(rk0, rk5))

# ── 5) atomicidad: un día que falla no se borra y el corte es contiguo ───────────────────────────────────────────────────────────────────
print("\nfallas")
d2 = nueva_db()
carp2 = tempfile.mkdtemp()
original_agregar = retencion._agregar_dia
llamadas = []


def agregar_que_falla(conn, desde, hasta):
    llamadas.append(desde)
    if len(llamadas) == 2:
        raise RuntimeError("falla simulada")
    return original_agregar(conn, desde, hasta)


retencion._agregar_dia = agregar_que_falla
rf = retencion.retener(d2, 3, carp2, ahora_ms=AHORA)
retencion._agregar_dia = original_agregar
check("falla en el 2.º día: se detiene y lo dice", not rf["ok"] and rf["dias"] == 1 and "falla simulada" in rf["errores"][0], str(rf))
check("el corte quedó en el día 1 (contiguo) y el día fallido conserva TODOS sus fills", retencion.corte_actual(d2) == T0 + DIA and filas_crudas(d2)[1] < T0 + 2 * DIA + 1)
_, rkf = datos_y_ranking(d2)
check("aun así el ranking es el mismo (el día fallido sigue crudo, el 1.º ya agregado)", cerca(rk0, rkf))
with d2.connect() as conn:
    check("el día fallido NO dejó agregados a medias (la transacción se deshizo)", conn.execute("SELECT COUNT(*) FROM rhwt_agg_precios WHERE b >= ?", ((T0 + DIA) // 900_000,)).fetchone()[0] == 0)
rf2 = retencion.retener(d2, 3, carp2, ahora_ms=AHORA)
check("la corrida siguiente retoma y completa", rf2["ok"] and retencion.corte_actual(d2) == corte, str(rf2))
_, rkf2 = datos_y_ranking(d2)
check("y el ranking final es el mismo", cerca(rk0, rkf2))

d3 = nueva_db()
original_guardar = retencion._guardar_dia
retencion._guardar_dia = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no se pudo archivar"))
n3 = filas_crudas(d3)[0]
rg = retencion.retener(d3, 3, tempfile.mkdtemp(), ahora_ms=AHORA)
retencion._guardar_dia = original_guardar
check("sin archivo verificado NO se borra ni se agrega NADA", not rg["ok"] and filas_crudas(d3)[0] == n3 and retencion.corte_actual(d3) == 0, str(rg))

d8 = nueva_db()
n8 = filas_crudas(d8)[0]
real_open = gzip.open


class _Truncado:                                                                  # un archivo temporal que al releerlo tiene una fila menos
    def __init__(self, f):
        self.filas = list(f)[:-1]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        return iter(self.filas)


retencion.gzip.open = lambda path, mode="rb", *a, **k: _Truncado(real_open(path, mode, *a, **k)) if str(path).endswith(".tmp") and "r" in mode else real_open(path, mode, *a, **k)
rt = retencion.retener(d8, 3, tempfile.mkdtemp(), ahora_ms=AHORA)
retencion.gzip.open = real_open
check("un archivo que no se relee completo se rechaza y NO se borra nada", not rt["ok"] and "incompleto" in rt["errores"][0] and filas_crudas(d8)[0] == n8 and retencion.corte_actual(d8) == 0, str(rt))

d4 = nueva_db()
with d4.connect() as conn:
    conn.execute("INSERT INTO rhwt_agg_precios (coin, b, sum_pxsz, sum_sz) SELECT coin, fill_time / 900000, 1.0, 1.0 FROM rhwt_fills WHERE fill_time < ? AND sz > 0 AND dir NOT IN ('Buy','Sell') AND coin NOT LIKE '@%' AND coin NOT LIKE '%/%' LIMIT 1", (T0 + DIA,))
n4 = filas_crudas(d4)[0]
rs = retencion.retener(d4, 3, tempfile.mkdtemp(), ahora_ms=AHORA)
check("si ya había un agregado de ese tramo (día procesado dos veces) el INSERT ESTRICTO aborta y no se borra nada", not rs["ok"] and filas_crudas(d4)[0] == n4 and retencion.corte_actual(d4) == 0, str(rs))

# ── 6) apagada / base vieja ───────────────────────────────────────────────────────────────────────────────────────────────────────────
print("\napagada y base sin las tablas nuevas")
d5 = nueva_db()
check("dias_crudos = 0 o sin carpeta: no hace nada", not retencion.retener(d5, 0, tempfile.mkdtemp(), ahora_ms=AHORA)["ok"] and not retencion.retener(d5, 3, "", ahora_ms=AHORA)["ok"] and retencion.corte_actual(d5) == 0)
d6 = nueva_db()
datos6a, rk6a = datos_y_ranking(d6)
with d6.connect() as conn:
    for t in ("rhwt_agg_meta", "rhwt_agg_precios", "rhwt_agg_entradas", "rhwt_agg_cierres", "rhwt_agg_resultado"):
        conn.execute(f"DROP TABLE {t}")
_, rk6b = datos_y_ranking(d6)
check("una base SIN las tablas agregadas (anterior a esta versión) calcula el ranking como siempre", cerca(rk6a, rk6b))
d7 = Database(Path(tempfile.mkdtemp()) / "vacia.db")
check("base sin fills: no rompe", retencion.retener(d7, 3, tempfile.mkdtemp(), ahora_ms=AHORA)["ok"])

print()
if fails:
    print("%d PRUEBA(S) FALLARON: %s" % (len(fails), fails))
    sys.exit(1)
print("todas las pruebas pasaron")
