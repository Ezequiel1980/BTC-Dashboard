"""
Pruebas de positions.py — la parte pura (clasificación de libro y agregación
del consenso), sin DB ni red.
    python3 test_positions.py

El caso que más importa: que un libro de CARRY (todo de un lado, cobrando
funding) nunca se sume al consenso direccional. Mezclarlos haría que el panel
diga "las ballenas están cortas en BTC" cuando en realidad están cobrando una
tasa y cubiertas con spot — la lectura equivocada más cara posible acá.
"""

import sys

from app.positions import aggregate_consensus, classify_book, summarize_positions

fails = []


def check(name, cond, detail=""):
    print(("  ok    " if cond else "  FALLA ") + name + ("" if cond else "  " + detail))
    if not cond:
        fails.append(name)


def pos(coin, szi, value, upnl=0.0, funding=0.0):
    return {
        "coin": coin, "szi": szi, "position_value_usd": value,
        "unrealized_pnl": upnl, "cum_funding": funding,
        "entry_px": None, "leverage": None, "liquidation_px": None,
    }


# ── classify_book ────────────────────────────────────────────────────────────
print("classify_book")

check("sin posiciones -> flat", classify_book(0, 0, 0, 0.90, 5) == "flat")
check(
    "todo corto con muchas posiciones -> carry (el caso real de Fasanara: 33 cortos, 0 largos)",
    classify_book(0.0, 149_400_000, 33, 0.90, 5) == "carry",
)
check(
    "todo corto pero POCAS posiciones -> directional (3 cortos puede ser una postura real)",
    classify_book(0.0, 9_400_000, 3, 0.90, 5) == "directional",
)
check(
    "libro mixto con muchas posiciones -> directional",
    classify_book(5_400_000, 8_200_000, 18, 0.90, 5) == "directional",
)
check(
    "justo en el umbral de concentración -> carry (inclusive)",
    classify_book(10, 90, 10, 0.90, 5) == "carry",
)
check(
    "apenas por debajo del umbral -> directional",
    classify_book(11, 89, 10, 0.90, 5) == "directional",
)
check("todo LARGO y concentrado también es carry (el criterio no es sólo para cortos)",
      classify_book(100_000_000, 0.0, 20, 0.90, 5) == "carry")

# ── summarize_positions ──────────────────────────────────────────────────────
print("\nsummarize_positions")

s = summarize_positions([
    pos("BTC", -10, 1_000_000, upnl=-5_000, funding=-300_000),
    pos("ETH", 5, 400_000, upnl=2_000, funding=50_000),
])
check("separa largo de corto por el signo de szi", s["long_usd"] == 400_000 and s["short_usd"] == 1_000_000)
check("cuenta las posiciones", s["n_positions"] == 2)
check("suma el PnL no realizado", s["unrealized_pnl"] == -3_000)
check(
    "invierte el signo del funding: la API da negativo cuando la wallet COBRÓ",
    s["funding_collected"] == 250_000,
    f"({s['funding_collected']})",
)

check("libro vacío no rompe", summarize_positions([])["n_positions"] == 0)

# ── aggregate_consensus: el principio central ────────────────────────────────
print("\naggregate_consensus")

books = [
    # Carry: todo corto, muchas posiciones. NO debe contarse como dirección.
    {"wallet": "0xcarry", "book_style": "carry", "positions": [
        pos("BTC", -100, 200_000_000), pos("ETH", -100, 300_000_000),
    ]},
    # Direccional chico: un corto real en BTC.
    {"wallet": "0xdir1", "book_style": "directional", "positions": [
        pos("BTC", -10, 3_000_000),
    ]},
    # Direccional: largo en BTC.
    {"wallet": "0xdir2", "book_style": "directional", "positions": [
        pos("BTC", 10, 1_000_000), pos("SOL", 5, 500_000),
    ]},
]

rows = {r["coin"]: r for r in aggregate_consensus(books)}

btc = rows["BTC"]
check(
    "el notional de carry NO entra en el total direccional",
    btc["dir_total_usd"] == 4_000_000,
    f"(dir_total={btc['dir_total_usd']:,.0f}, deberían ser 4M y no 204M)",
)
check("el carry se reporta aparte, no se pierde", btc["carry_short_usd"] == 200_000_000)
check("cuenta wallets largas y cortas por separado", btc["dir_n_long"] == 1 and btc["dir_n_short"] == 1)
check("% corto se calcula SOLO sobre lo direccional", abs(btc["dir_pct_short"] - 0.75) < 1e-9)
check("neto direccional con signo (negativo = más corto)", btc["dir_net_usd"] == -2_000_000)

eth = rows["ETH"]
check(
    "un activo con SÓLO carry queda con dir_pct_short=None, no 0.5",
    eth["dir_pct_short"] is None and eth["dir_total_usd"] == 0,
)
check("y su carry sí queda registrado", eth["carry_short_usd"] == 300_000_000)

check(
    "top_wallet_share expone la concentración (0xdir1 aporta 3M de 4M en BTC)",
    abs(btc["top_wallet_share"] - 0.75) < 1e-9,
    f"({btc['top_wallet_share']})",
)

sol = rows["SOL"]
check("un activo con una sola wallet tiene top_wallet_share=1.0", abs(sol["top_wallet_share"] - 1.0) < 1e-9)

check("sin libros no rompe", aggregate_consensus([]) == [])

print()
if fails:
    print("%d PRUEBA(S) FALLARON: %s" % (len(fails), fails))
    sys.exit(1)
print("todas las pruebas pasaron")
