"""
Pruebas de leaderboard.py — la parte pura (select_top_wallets,
classify_trading_style), sin red.
    python3 test_leaderboard.py
"""

import sys

from app.leaderboard import classify_trading_style, select_muestra, select_top_wallets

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

print("select_by_quotas")
from app.leaderboard import parse_cuotas, select_by_quotas


def row2(addr, alltime, av, mvlm, mpnl, wpnl, mroi):
    return {"ethAddress": addr, "accountValue": str(av), "windowPerformances": [
        ["week", {"pnl": str(wpnl), "roi": "0", "vlm": "0"}],
        ["month", {"pnl": str(mpnl), "roi": str(mroi), "vlm": str(mvlm)}],
        ["allTime", {"pnl": str(alltime), "roi": "0.1", "vlm": "0"}]]}


filas = [
    row2("0xA1", 900, 2e6, 2e6, 10, 1, 0.1),        # histórico #1
    row2("0xA2", 800, 2e6, 2e6, 5, 0, 0.05),        # histórico #2, sin semana buena
    row2("0xM1", 100, 2e6, 2e6, 500, 20, 0.2),      # mejor PnL del mes
    row2("0xW1", 50, 2e6, 2e6, 30, 300, 0.01),      # mejor PnL de la semana
    row2("0xR1", 10, 2e6, 2e6, 40, 5, 0.9),         # mejor ROI del mes
    row2("0xBOT", 700, 1e6, 1e6 * 168, 900, 900, 5),    # bot HFT: entra sólo por el histórico
    row2("0xNEG", -50, 2e6, 2e6, 999, 999, 9),      # PnL histórico negativo: nunca por lo reciente
]
cu = {"alltime": 3, "month_pnl": 1, "week_pnl": 1, "month_roi": 1}
sel = select_by_quotas(filas, cu, 1_000_000, 50.0)
dirs = [w["address"] for w in sel]
check("parse_cuotas", parse_cuotas("alltime:15, week_pnl:3") == {"alltime": 15, "week_pnl": 3})
try:
    parse_cuotas("inventado:3")
    check("un criterio desconocido es un error", False)
except ValueError:
    check("un criterio desconocido es un error", True)
check("el núcleo histórico va primero", dirs[:2] == ["0xa1", "0xa2"], str(dirs))
check("entra el mejor PnL del mes", "0xm1" in dirs, str(dirs))
check("entra el mejor PnL de la semana", "0xw1" in dirs, str(dirs))
check("entra el mejor ROI del mes", "0xr1" in dirs, str(dirs))
check("un market maker no entra por ningún criterio, ni el histórico", "0xbot" not in dirs, str(dirs))
check("PnL histórico negativo no entra por lo reciente", "0xneg" not in dirs)
check("sin repetidas", len(dirs) == len(set(dirs)))
check("rank secuencial", [w["rank"] for w in sel] == list(range(1, len(sel) + 1)))
sel2 = select_by_quotas(filas, {"alltime": 1, "month_pnl": 1}, 1_000_000, 50.0)
check("si una wallet ya entró por otro criterio, la cuota sigue con la siguiente", len(sel2) == 2, str(sel2))


# ── select_muestra: la muestra ampliada se elige por TAMAÑO, no por desempeño ───────────────────────────────────────────────────────────
print("\nselect_muestra")
filas = [
    row("0xGRANDE", 5, 90_000_000, month_vlm=10_000_000),         # la más grande
    row("0xMEDIA", 999, 20_000_000, month_vlm=1_000_000),          # mejor PnL histórico pero menor cuenta
    row("0xCURADA", 500, 80_000_000, month_vlm=5_000_000),         # ya está en excluir
    row("0xBOT", 10, 70_000_000, month_vlm=70_000_000 * 60),       # turnover 60x: market maker
    row("0xINACTIVA", 100, 60_000_000, month_vlm=0),               # no operó perps este mes
    row("0xCHICA", 100, 500_000, month_vlm=100_000),               # bajo el piso de cuenta
    row("0xOTRA", 1, 30_000_000, month_vlm=2_000_000),
]
m = select_muestra(filas, 10, {"0xcurada"}, 1_000_000, 50.0)
check("ordena por tamaño de cuenta (no por PnL)", [c["address"] for c in m] == ["0xgrande", "0xotra", "0xmedia"], str([c["address"] for c in m]))
check("excluye a las curadas, los bots, las que no operaron y las bajo el piso", not ({"0xcurada", "0xbot", "0xinactiva", "0xchica"} & {c["address"] for c in m}))
check("rank 1..n según el orden", [c["rank"] for c in m] == [1, 2, 3])
check("n limita", [c["address"] for c in select_muestra(filas, 1, set(), 1_000_000, 50.0)] == ["0xgrande"])
check("n=0 o negativo no devuelve nada", select_muestra(filas, 0, set(), 1_000_000, 50.0) == [] and select_muestra(filas, -3, set(), 1_000_000, 50.0) == [])
check("sin filas no rompe", select_muestra([], 5, set(), 1_000_000, 50.0) == [])
check("las direcciones salen en minúsculas (como el resto del tracker)", all(c["address"] == c["address"].lower() for c in m))

print()
if fails:
    print("%d PRUEBA(S) FALLARON: %s" % (len(fails), fails))
    sys.exit(1)
print("todas las pruebas pasaron")
