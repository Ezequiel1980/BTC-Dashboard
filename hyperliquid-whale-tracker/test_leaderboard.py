"""
Pruebas de leaderboard.py — la parte pura (select_top_wallets,
classify_trading_style), sin red.
    python3 test_leaderboard.py
"""

import sys

from app.leaderboard import classify_trading_style, select_top_wallets

fails = []


def check(name, cond, detail=""):
    print(("  ok    " if cond else "  FALLA ") + name + ("" if cond else "  " + detail))
    if not cond:
        fails.append(name)


def row(address, pnl_alltime, account_value, month_vlm=0):
    return {
        "ethAddress": address,
        "accountValue": str(account_value),
        "windowPerformances": [
            ["day", {"pnl": "0", "roi": "0", "vlm": "0"}],
            ["week", {"pnl": "0", "roi": "0", "vlm": "0"}],
            ["month", {"pnl": "0", "roi": "0", "vlm": str(month_vlm)}],
            ["allTime", {"pnl": str(pnl_alltime), "roi": "0.1", "vlm": "0"}],
        ],
    }


print("classify_trading_style")
check("turnover por debajo del umbral -> 'normal'", classify_trading_style(30.0, threshold=50.0) == "normal")
check("turnover por encima del umbral -> 'high_frequency'", classify_trading_style(168.0, threshold=50.0) == "high_frequency")
check("turnover exactamente en el umbral -> 'high_frequency' (inclusive)", classify_trading_style(50.0, threshold=50.0) == "high_frequency")
check("sin turnover (0) -> 'normal'", classify_trading_style(0.0, threshold=50.0) == "normal")

rows = [
    row("0xAAA", 100, 2_000_000, month_vlm=1_000_000),
    row("0xBBB", 500, 5_000_000, month_vlm=5_000_000 * 168),  # turnover 168x -> HFT (caso real: Wintermute)
    row("0xCCC", 50, 500_000, month_vlm=1_000_000),   # por debajo del piso de account_value -> afuera
    row("0xDDD", 9999, 100_000, month_vlm=1_000_000), # PnL enorme pero cuenta chica -> afuera por el piso
    row("0xEEE", 300, 3_000_000, month_vlm=3_000_000 * 32),   # turnover 32x -> normal (caso real: Fasanara)
]

top = select_top_wallets(rows, top_n=2, min_account_value_usd=1_000_000, algo_turnover_threshold=50.0)

print("\nselect_top_wallets")
check("respeta el top_n", len(top) == 2)
check("ordena por PnL allTime descendente", [w["address"] for w in top] == ["0xbbb", "0xeee"])
check("direcciones normalizadas a minúscula", top[0]["address"] == "0xbbb")
check("asigna rank secuencial desde 1", top[0]["rank"] == 1 and top[1]["rank"] == 2)
check(
    "una cuenta chica con PnL altísimo queda afuera por el piso de account_value",
    "0xddd" not in [w["address"] for w in top],
)
check("wallet con turnover 168x queda clasificada como high_frequency", top[0]["trading_style"] == "high_frequency")
check("wallet con turnover 32x queda clasificada como normal", top[1]["trading_style"] == "normal")

top_all = select_top_wallets(rows, top_n=10, min_account_value_usd=0, algo_turnover_threshold=50.0)
check("sin piso de account_value, entran todas hasta el top_n", len(top_all) == len(rows))

top_none = select_top_wallets([], top_n=10, min_account_value_usd=0, algo_turnover_threshold=50.0)
check("lista vacía no rompe, devuelve vacío", top_none == [])

# Fila sin accountValue parseable no debe romper el resto del cálculo.
rows_con_dato_roto = rows + [{"ethAddress": "0xFFF", "accountValue": "no-es-un-numero", "windowPerformances": []}]
top_robusto = select_top_wallets(rows_con_dato_roto, top_n=10, min_account_value_usd=0, algo_turnover_threshold=50.0)
check("una fila con accountValue no numérico se descarta sin romper el resto", len(top_robusto) == len(rows))

# ── Filtro de actividad reciente ─────────────────────────────────────────────
# El hallazgo que lo motivó: rankeando sólo por PnL histórico, 21 de 30
# wallets elegidas no tenían NINGUNA posición abierta (leyendas retiradas,
# capital en spot/staking). Ver leaderboard.py.
print("\nfiltro de volumen del último mes")

inactiva = row("0xZZZ", 99999, 50_000_000, month_vlm=0)  # PnL altísimo pero no operó este mes
con_inactiva = rows + [inactiva]

sin_filtro = select_top_wallets(
    con_inactiva, top_n=10, min_account_value_usd=1_000_000,
    algo_turnover_threshold=50.0, min_month_volume_usd=-1,  # -1 deja pasar incluso volumen 0
)
check(
    "sin filtro de actividad, la wallet inactiva encabeza el ranking por su PnL",
    sin_filtro[0]["address"] == "0xzzz",
)

con_filtro = select_top_wallets(
    con_inactiva, top_n=10, min_account_value_usd=1_000_000,
    algo_turnover_threshold=50.0, min_month_volume_usd=0.0,
)
check(
    "con el filtro (default), la wallet sin volumen este mes queda afuera",
    "0xzzz" not in [w["address"] for w in con_filtro],
)
check(
    "y las que sí operaron siguen entrando",
    {"0xbbb", "0xeee", "0xaaa"} == {w["address"] for w in con_filtro},
    str([w["address"] for w in con_filtro]),
)

print()
if fails:
    print("%d PRUEBA(S) FALLARON: %s" % (len(fails), fails))
    sys.exit(1)
print("todas las pruebas pasaron")
