"""Una virtual viva por (símbolo, setup, lado); las duplicadas históricas se marcan y el scorecard las ignora."""
import importlib
import json

import pytest

from tests.test_bot import datos_aislados  # noqa: F401


@pytest.fixture
def mods(datos_aislados):  # noqa: F811
    from execution import bloqueo, ordenes, variantes
    for m in (bloqueo, ordenes, variantes):
        importlib.reload(m)
    return ordenes, variantes, datos_aislados


def _señal(entry, symbol="BTCUSDT", side="long"):
    return {"symbol": symbol, "setup": "A", "side": side, "entry": entry, "stop": entry - 200,
            "context": {"variantes": {"V1": False, "V2": True, "V3": True, "V4": True}}}


def _trades(dir_):
    return json.loads((dir_ / "bot_trades.json").read_text(encoding="utf-8"))["trades"]


def test_misma_idea_con_entrada_distinta_no_se_repite(mods):
    ordenes, _, d = mods
    assert ordenes.registrar_virtual(_señal(61500.0))["ok"]
    r = ordenes.registrar_virtual(_señal(61537.4))
    assert not r["ok"] and r["duplicada"]
    assert len(_trades(d)) == 1


def test_otro_simbolo_o_lado_si_entra(mods):
    ordenes, _, d = mods
    assert ordenes.registrar_virtual(_señal(61500.0))["ok"]
    assert ordenes.registrar_virtual(_señal(1700.0, symbol="ETHUSDT"))["ok"]
    assert ordenes.registrar_virtual(_señal(61600.0, side="short"))["ok"]
    assert len(_trades(d)) == 3


def test_resuelta_la_anterior_puede_entrar_otra(mods):
    ordenes, _, d = mods
    ordenes.registrar_virtual(_señal(61500.0))
    f = d / "bot_trades.json"
    x = json.loads(f.read_text(encoding="utf-8"))
    x["trades"][0]["estado"] = "cerrado"
    f.write_text(json.dumps(x), encoding="utf-8")
    assert ordenes.registrar_virtual(_señal(61300.0))["ok"]


def test_curvas_y_cortes_del_panel_solo_cuentan_trades_reales(mods):
    _, _, d = mods
    from execution import reporte
    importlib.reload(reporte)

    def t(n, modo, r, **extra):
        x = {"modo": modo, "symbol": "BTCUSDT", "setup": "A", "side": "long", "order_link_id": f"id{n}",
             "estado": "cerrado", "abierto_at": "2026-11-27T08:00:00Z", "cerrado_at": f"2026-11-27T1{n}:00:00Z",
             "r_multiple": r, "pnl_usd": r * 100, "variantes": {"V3": True}}
        x.update(extra)
        return x
    trades = [t(1, "LIVE", 1.0), t(2, "LIVE", -0.5),
              t(3, "VIRTUAL", -5.0, virtual=True),
              t(4, "VIRTUAL", -3.0, virtual=True, duplicada_de="id3")]
    (d / "bot_trades.json").write_text(json.dumps({"trades": trades}), encoding="utf-8")
    s = reporte.series()
    assert [p["r"] for p in s["curva"]] == [1.0, 0.5]          # las virtuales no mueven la curva
    assert sum(s["histograma"].values()) == 2
    assert s["por_setup"]["A"]["n"] == 2 and s["por_variante"]["V3"]["n"] == 2


def test_marcado_historico_y_scorecard(mods):
    _, variantes, d = mods
    import marcar_virtuales_duplicadas as m
    importlib.reload(m)

    def v(n, ab, ce, est="cerrado"):
        return {"modo": "VIRTUAL", "virtual": True, "symbol": "BTCUSDT", "setup": "A", "side": "long",
                "order_link_id": f"id{n}", "abierto_at": ab, "cerrado_at": ce, "estado": est,
                "r_multiple": -1.2, "variantes": {"V3": True}}
    trades = [v(1, "2026-11-27T08:00:00Z", "2026-11-27T13:15:00Z"),
              v(2, "2026-11-27T09:00:00Z", "2026-11-27T13:15:00Z"),
              v(3, "2026-11-27T12:00:00Z", "2026-11-27T13:15:00Z"),
              v(4, "2026-11-27T13:16:00Z", "2026-11-27T14:30:00Z"),
              v(5, "2026-11-27T13:31:00Z", "2026-11-27T14:30:00Z")]
    dup = m.calcular(trades)
    assert sorted(dup) == [1, 2, 4]            # quedan id1 (episodio 1) e id4 (episodio 2)
    assert dup[1] == dup[2] == "id1" and dup[4] == "id4"
    for i, o in dup.items():
        trades[i]["duplicada_de"] = o
    (d / "bot_trades.json").write_text(json.dumps({"trades": trades}), encoding="utf-8")
    assert variantes.tabla()["variantes"]["V3"]["n"] == 2
