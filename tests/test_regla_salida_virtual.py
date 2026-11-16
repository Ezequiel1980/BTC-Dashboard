"""
Los virtuales y el paper del bot se resuelven como LIVE (sin cierre por tiempo) desde el corte del 2026-11-17; lo anterior conserva la regla de 24 h.
Validado contra `bot_sim` (el simulador del bot LIVE).
"""
from datetime import datetime, timedelta, timezone

import pytest

import bot_sim
from execution import seguimiento as S

CORTE = datetime(2026, 11, 17, tzinfo=timezone.utc)


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _trade(colocado, modo="VIRTUAL", estado="pendiente", llenado=None):
    return {"modo": modo, "estado": estado, "symbol": "BTCUSDT", "setup": "A", "side": "short", "entry": 101.0, "stop": 102.0, "targets": [98.0],
            "abierto_at": _iso(colocado), "llenado_at": _iso(llenado) if llenado else None}


def _v15(t, hi, lo):
    return [int(t.timestamp() * 1000), str((hi + lo) / 2), str(hi), str(lo), str((hi + lo) / 2), "1"]


def _serie15(ini, n, cambios=None, base=(100.0, 99.0)):
    cambios = cambios or {}
    return [_v15(ini + timedelta(minutes=15 * i), *cambios.get(i, base)) for i in range(n)]


def test_la_regla_depende_de_cuando_se_coloco_la_orden():
    antes, despues = CORTE - timedelta(hours=1), CORTE + timedelta(hours=1)
    assert S.regla_de_salida(_trade(antes)) == "24h" and S.regla_de_salida(_trade(despues)) == "sin_tiempo"
    assert S.regla_de_salida(_trade(despues, modo="LIVE")) == "sin_tiempo" and S.regla_de_salida(_trade(antes, modo="LIVE")) == "sin_tiempo"
    assert S.regla_de_salida({**_trade(despues), "regla_salida": "24h"}) == "24h"        # lo ya registrado manda
    assert S.CORTE_SIN_TIEMPO == int(CORTE.timestamp())


def test_lo_colocado_antes_del_corte_sigue_cerrando_por_tiempo_a_las_24_horas(monkeypatch):
    colocado = CORTE - timedelta(days=3)
    velas = _serie15(colocado, 4 * 40, {2: (101.5, 99.0)})                   # se llena en la vela 2 y después queda quieto 40 h
    monkeypatch.setattr(S, "_velas", lambda *a, **k: velas)
    r = S._resolver_paper(_trade(colocado))
    assert r["estado"] == "cerrado" and r["motivo_cierre"].startswith("tiempo") and r["regla_salida"] == "24h"


def test_desde_el_corte_una_posicion_abierta_queda_pendiente_aunque_pasen_dias(monkeypatch):
    colocado = CORTE + timedelta(hours=2)
    velas = _serie15(colocado, 4 * 24 * 5, {2: (101.5, 99.0)})                # 5 días entre el stop y el objetivo
    monkeypatch.setattr(S, "_velas", lambda *a, **k: velas)
    r = S._resolver_paper(_trade(colocado))
    assert r["estado"] == "abierto" and "r_multiple" not in r                 # ni cerrado ni con R: pendiente, no cuenta


def test_desde_el_corte_cierra_en_el_stop_o_el_objetivo_aunque_sea_tres_dias_despues(monkeypatch):
    colocado = CORTE + timedelta(hours=2)
    velas = _serie15(colocado, 4 * 24 * 4, {2: (101.5, 99.0), 4 * 24 * 3: (100.0, 97.5)})      # el objetivo, a los 3 días
    monkeypatch.setattr(S, "_velas", lambda *a, **k: velas)
    r = S._resolver_paper(_trade(colocado))
    assert r["estado"] == "cerrado" and r["motivo_cierre"] == "objetivo" and r["regla_salida"] == "sin_tiempo"


def test_las_velas_se_piden_por_paginas_hasta_alcanzar_el_presente(monkeypatch):
    llamadas = []
    paginas = [[[i * 900_000, "1", "2", "0.5", "1", "1"] for i in range(200)], [[200 * 900_000 + i * 900_000, "1", "2", "0.5", "1", "1"] for i in range(50)]]

    class R:
        def __init__(self, d):
            self.d = d

        def raise_for_status(self):
            pass

        def json(self):
            return self.d

    def bget(url, params, timeout):
        llamadas.append(params["startTime"])
        return R(paginas[len(llamadas) - 1])
    monkeypatch.setattr(S, "_bget", bget)
    v = S._velas("BTCUSDT", datetime.fromtimestamp(0, timezone.utc), paginas=40)
    assert len(v) == 250 and llamadas == [0, 199 * 900_000 + 1]
    llamadas.clear()
    paginas[:] = [paginas[0], paginas[1]]
    assert len(S._velas("BTCUSDT", datetime.fromtimestamp(0, timezone.utc))) == 200 and len(llamadas) == 1       # regla de 24 h: una sola página


def test_la_tabla_de_variantes_separa_la_regla_de_24_horas(tmp_path, monkeypatch):
    import json
    from execution import variantes
    monkeypatch.setattr(variantes, "TRADES", tmp_path / "bot_trades.json")
    base = {"estado": "cerrado", "setup": "A", "variantes": {"V1": True}, "cerrado_at": "2026-11-10T00:00:00Z"}
    trades = [{**base, "modo": "VIRTUAL", "abierto_at": "2026-11-10T00:00:00Z", "r_multiple": -1.2},
              {**base, "modo": "VIRTUAL", "abierto_at": "2026-11-18T00:00:00Z", "r_multiple": 3.0},
              {**base, "modo": "LIVE", "abierto_at": "2026-11-10T00:00:00Z", "r_multiple": -1.1}]
    (tmp_path / "bot_trades.json").write_text(json.dumps({"trades": trades}))
    t = variantes.tabla()
    v1 = t["variantes"]["V1"]
    assert v1["n"] == 3 and v1["por_regla"]["24h"]["n"] == 1 and v1["por_regla"]["sin_tiempo"]["n"] == 2
    assert t["corte_regla_de_salida"] == "2026-11-17"


# --- Validación contra bot_sim: el resolutor alineado y el simulador del bot dan lo mismo en estos recorridos -------------------

def _a_1m(velas15):
    out = []
    for v in velas15:
        t = v[0] // 1000
        for k in range(15):
            out.append([t + 60 * k, float(v[1]), float(v[2]), float(v[3]), float(v[4])])
    return out


@pytest.mark.parametrize("cambios,esperado", [
    ({2: (101.5, 99.0), 6: (102.5, 99.0)}, ("cerrado", "stop")),
    ({2: (101.5, 99.0), 6: (100.0, 97.9)}, ("cerrado", "objetivo")),
    ({2: (101.5, 99.0)}, ("abierto", None)),
    ({}, ("cancelado", None)),
])
def test_el_resolutor_alineado_coincide_con_bot_sim(monkeypatch, cambios, esperado):
    colocado = CORTE + timedelta(hours=1)
    velas15 = _serie15(colocado, 4 * 24 * 2, cambios)
    monkeypatch.setattr(S, "_velas", lambda *a, **k: velas15)
    res = S._resolver_paper(_trade(colocado))
    sim = bot_sim.simular({"symbol": "BTCUSDT", "side": "short", "ts": int(colocado.timestamp()), "entry": 101.0, "stop": 102.0, "target": 98.0},
                          _a_1m(velas15), ahora=int(colocado.timestamp()) + 4 * 86400)
    if esperado[0] == "cerrado":
        assert res["estado"] == "cerrado" and sim["estado"] == "cerrada"
        assert (res["motivo_cierre"] == esperado[1]) and sim["salida"] == esperado[1]
        assert res["r_multiple"] == pytest.approx(sim["r_neto"], abs=1e-3)
    elif esperado[0] == "abierto":
        assert res["estado"] == "abierto" and sim["estado"] == "abierta"
    else:
        assert res["estado"] == "cancelado" and sim["estado"] == "no_llenada"
