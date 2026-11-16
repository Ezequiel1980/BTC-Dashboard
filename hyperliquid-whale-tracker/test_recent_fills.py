"""
recent_fills sin filtro (Tarea 17): da lo mismo que ordenar toda la tabla, sin recorrerla.
    python3 test_recent_fills.py
"""

import random
import sys
import tempfile
import time
from pathlib import Path

from app.db import Database

fails = []


def check(name, cond, detail=""):
    print(("  ok    " if cond else "  FALLA ") + name + ("" if cond else "  " + detail))
    if not cond:
        fails.append(name)


db = Database(Path(tempfile.mkdtemp()) / "hlwt.db")
wallets = [f"0x{i:040x}" for i in range(1, 6)]
rng = random.Random(3)
with db.connect() as conn:
    conn.execute("PRAGMA foreign_keys=OFF")
    for w in wallets:
        conn.execute("INSERT OR IGNORE INTO rhwt_tracked_wallets (address, rank, pnl_alltime, account_value) VALUES (?,?,?,?)",
                     (w, 1, 1.0, 1e6))
    # 30.000 fills que llegan en tandas, con wallets que se pollean con retraso (sus fills son más viejos que los ya insertados)
    t0 = 1_700_000_000_000
    n = 0
    for tanda in range(300):
        base = t0 + tanda * 120_000
        for w in wallets:
            atraso = rng.choice([0, 0, 0, 60_000, 110_000])             # un poll tarde: fills de hasta ~2 min atrás
            for _ in range(20):
                n += 1
                conn.execute(
                    "INSERT INTO rhwt_fills (wallet, coin, side, sz, px, dir, closed_pnl, start_position, fee, fill_time, tx_hash, "
                    "is_large, is_bias_flip, notional_usd, received_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (w, "BTC", "B", 1.0, 1.0, "Open Long", 0.0, 0.0, 0.0, base - atraso + rng.randint(0, 119_000), f"0x{n:064x}",
                     1 if rng.random() < 0.01 else 0, 0, 1000.0, "2026-11-15 00:00:00"))
    conn.commit()


def viejo(limit):
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM rhwt_fills WHERE 1=1 ORDER BY fill_time DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


print("recent_fills sin filtro == orden global por fill_time")
for limit in (1, 5, 50, 100, 500):
    nuevo = db.recent_fills(limit)
    ref = viejo(limit)
    # los empates de fill_time pueden salir en otro orden: se compara por (fill_time, tx_hash) como conjunto ordenado por tiempo
    check(f"limit={limit}: mismos fills", sorted(f["tx_hash"] for f in nuevo) == sorted(f["tx_hash"] for f in ref),
          f"{len(nuevo)} vs {len(ref)}")
    check(f"limit={limit}: orden descendente por fill_time", [f["fill_time"] for f in nuevo] == sorted((f["fill_time"] for f in nuevo), reverse=True))

print("los filtros siguen igual")
check("por wallet", db.recent_fills(20, wallet=wallets[0]) != [] and all(f["wallet"] == wallets[0] for f in db.recent_fills(20, wallet=wallets[0])))
check("sólo marcados", all(f["is_large"] or f["is_bias_flip"] for f in db.recent_fills(20, only_flagged=True)))

print("no ordena la tabla entera")
with db.connect() as conn:
    plan = " | ".join(r[3] for r in conn.execute(
        "EXPLAIN QUERY PLAN SELECT * FROM (SELECT * FROM rhwt_fills ORDER BY id DESC LIMIT 2000) ORDER BY fill_time DESC LIMIT 5"))
# el ÚNICO ordenamiento (B-TREE temporal) es el de afuera, sobre la ventana; la tabla se recorre por id sin ordenar
check("la tabla se recorre por id y sólo se ordena la ventana",
      "SCAN rhwt_fills" in plan and plan.count("TEMP B-TREE") == 1 and plan.index("TEMP B-TREE") > plan.index("SCAN (subquery"), plan)
t = time.perf_counter()
for _ in range(50):
    db.recent_fills(5)
rapido = (time.perf_counter() - t) / 50
t = time.perf_counter()
for _ in range(5):
    viejo(5)
lento = (time.perf_counter() - t) / 5
check(f"más rápida que la consulta anterior ({rapido * 1000:.1f} ms vs {lento * 1000:.1f} ms con 30.000 filas)", rapido < lento)

print(f"\n{len(fails)} fallas" if fails else "\ntodo ok")
sys.exit(1 if fails else 0)
