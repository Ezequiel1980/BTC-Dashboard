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


# ── El ciclo de posiciones con la muestra ampliada (cliente HTTP falso, sin red) ───────────────────────────────────────────────────────
print("\nrun_positions_cycle con muestra ampliada")
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

import app.positions as _pos  # noqa: E402
from app.db import Database  # noqa: E402


class _Resp:
    def __init__(self, codigo, cuerpo=None):
        self.status_code, self._c = codigo, cuerpo or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._c


def _estado(valor, px_liq):
    return {"marginSummary": {"accountValue": "5000000"}, "assetPositions": [
        {"position": {"coin": "BTC", "szi": "-10", "positionValue": str(valor), "entryPx": "70000", "unrealizedPnl": "0",
                      "leverage": {"value": 5}, "liquidationPx": str(px_liq), "cumFunding": {"allTime": "0"}}}]}


class _Cliente:
    def __init__(self, guion):
        self.guion, self.llamadas = guion, []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def post(self, url, json=None, timeout=None):
        wallet = json["user"]
        self.llamadas.append(wallet)
        cola = self.guion[wallet]
        return cola.pop(0) if len(cola) > 1 else cola[0]


def _correr(guion, dormir):
    d = Database(Path(tempfile.mkdtemp()) / "c.db")
    d.sync_tracked_wallets([{"address": "0xcur", "rank": 1, "pnl_alltime": 1.0, "account_value": 9e6, "month_turnover": 1.0, "trading_style": "normal"}], "2026-11-21 00:00:00")
    d.sync_muestra([{"address": "0xm1", "rank": 1, "account_value": 8e6, "month_turnover": 1.0, "trading_style": "normal"},
                    {"address": "0xm2", "rank": 2, "account_value": 7e6, "month_turnover": 1.0, "trading_style": "normal"}], "2026-11-21 00:00:00")
    cli = _Cliente(guion)
    viejo_cliente, viejo_sleep = _pos.httpx.Client, _pos.time.sleep
    _pos.httpx.Client = lambda *a, **k: cli
    _pos.time.sleep = lambda s: dormir.append(s)
    try:
        res = _pos.run_positions_cycle(d)
    finally:
        _pos.httpx.Client, _pos.time.sleep = viejo_cliente, viejo_sleep
    return d, cli, res


dormidas = []
ok200 = lambda v, liq: [_Resp(200, _estado(v, liq))]  # noqa: E731
d, cli, res = _correr({"0xcur": ok200(1e6, 90000), "0xm1": ok200(5e7, 100000), "0xm2": ok200(2e6, 80000)}, dormidas)
check("sondea la curada Y la muestra", cli.llamadas == ["0xcur", "0xm1", "0xm2"], str(cli.llamadas))
check("guarda el snapshot de las tres", {w["wallet"] for w in d.whale_positions(incluir_muestra=True)["wallets"]} == {"0xcur", "0xm1", "0xm2"})
check("la vista de siempre sólo ve a la curada", [w["wallet"] for w in d.whale_positions()["wallets"]] == ["0xcur"])
check("hay una pausa entre wallets (no ráfaga contra la API)", dormidas == [_pos.PAUSA_ENTRE_WALLETS_S] * 2, str(dormidas))
check("el resultado cuenta las tres", res["wallets_polled"] == 3 and res["with_positions"] == 3 and res["ok"])

dormidas = []
d, cli, res = _correr({"0xcur": ok200(1e6, 90000), "0xm1": [_Resp(429), _Resp(200, _estado(5e7, 100000))], "0xm2": ok200(2e6, 80000)}, dormidas)
check("ante un 429 espera y reintenta UNA vez, y la wallet entra", cli.llamadas.count("0xm1") == 2 and _pos.PAUSA_429_S in dormidas)
check("... sin perder las demás", {w["wallet"] for w in d.whale_positions(incluir_muestra=True)["wallets"]} == {"0xcur", "0xm1", "0xm2"} and res["ok"])

dormidas = []
d, cli, res = _correr({"0xcur": ok200(1e6, 90000), "0xm1": [_Resp(429)], "0xm2": ok200(2e6, 80000)}, dormidas)
check("un 429 persistente NO hace un lazo: un solo reintento", cli.llamadas.count("0xm1") == 2)
check("... y una wallet caída no frena al resto", {w["wallet"] for w in d.whale_positions(incluir_muestra=True)["wallets"]} == {"0xcur", "0xm2"} and not res["ok"] and "0xm1" in res["errors"])

# ── Muestra de sólo BTC: se guarda sólo BTC, el estilo sale del libro entero y los chequeos rotan ───────────────────────────────────────
print("\nrun_positions_cycle con muestra de sólo BTC")
import dataclasses  # noqa: E402


def _libro(*pos):
    return {"marginSummary": {"accountValue": "9000000"}, "assetPositions": [
        {"position": {"coin": c, "szi": str(szi), "positionValue": str(v), "entryPx": "100", "unrealizedPnl": "0",
                      "leverage": {"value": 5}, "liquidationPx": "50", "cumFunding": {"allTime": "0"}}} for c, szi, v in pos]}


def _wb(addr, rank):
    return {"address": addr, "rank": rank, "account_value": 9e6 - rank, "month_turnover": 1.0, "trading_style": "normal", "solo_btc": True}


db_b = Database(Path(tempfile.mkdtemp()) / "b.db")
db_b.sync_tracked_wallets([], "2026-12-03 00:00:00")
db_b.sync_muestra([_wb("0xb1", 1), _wb("0xe1", 2), _wb("0xb2", 3)], "2026-12-03 00:00:00")
guion_b = {"0xb1": [_Resp(200, _libro(("BTC", -5, 5e7), ("ETH", -3, 3e7)))],
           "0xe1": [_Resp(200, _libro(("ETH", -3, 3e7)))],
           "0xb2": [_Resp(200, _libro(("BTC", 2, 1e6)))]}
viejo_settings = _pos.settings
_pos.settings = dataclasses.replace(viejo_settings, muestra_btc_n=10, btc_revisar_por_ciclo=1)


def _ciclo_b():
    cli = _Cliente(guion_b)
    vc, vs = _pos.httpx.Client, _pos.time.sleep
    _pos.httpx.Client = lambda *a, **k: cli
    _pos.time.sleep = lambda s: None
    try:
        res = _pos.run_positions_cycle(db_b)
    finally:
        _pos.httpx.Client, _pos.time.sleep = vc, vs
    return cli, res


try:
    cli1, res1 = _ciclo_b()
    check("el primer ciclo revisa sólo UNA de las nunca vistas (el tope por ciclo)", cli1.llamadas == ["0xb1"], str(cli1.llamadas))
    w = {x["wallet"]: x for x in db_b.whale_positions(incluir_muestra=True)["wallets"]}
    check("de 0xb1 se guarda SÓLO la posición de BTC (nada de ETH)", [p["coin"] for p in w["0xb1"]["positions"]] == ["BTC"], str(w))
    check("... con los totales de lo guardado", w["0xb1"]["short_usd"] == 5e7 and w["0xb1"]["n_positions"] == 1)
    cli2, _ = _ciclo_b()
    check("las que tienen BTC se miran siempre, más una nueva por turno", cli2.llamadas == ["0xb1", "0xe1"], str(cli2.llamadas))
    check("la que sólo tiene ETH no se guarda: no aparece en el mapa", "0xe1" not in {x["wallet"] for x in db_b.whale_positions(incluir_muestra=True)["wallets"]})
    cli3, _ = _ciclo_b()
    check("el turno sigue con la que nunca se vio (la revisada sin BTC espera)", cli3.llamadas == ["0xb1", "0xb2"], str(cli3.llamadas))
    check("ya con todas vistas, el mapa tiene las dos con BTC", {x["wallet"] for x in db_b.whale_positions(incluir_muestra=True)["wallets"]} == {"0xb1", "0xb2"})
    cli4, _ = _ciclo_b()
    check("después, la sin BTC vuelve a revisarse (la de fecha más vieja)", cli4.llamadas == ["0xb1", "0xb2", "0xe1"], str(cli4.llamadas))
    # sin la muestra de BTC (muestra_btc_n=0) esas wallets ni se tocan
    _pos.settings = dataclasses.replace(viejo_settings, muestra_btc_n=0)
    cli5, _ = _ciclo_b()
    check("con la muestra de BTC apagada no se sondea a nadie de ella", cli5.llamadas == [], str(cli5.llamadas))
finally:
    _pos.settings = viejo_settings

print()
if fails:
    print("%d PRUEBA(S) FALLARON: %s" % (len(fails), fails))
    sys.exit(1)
print("todas las pruebas pasaron")
