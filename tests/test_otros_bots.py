"""
otros_bots.py: el resumen de los bots simulados para el panel. Datos sintéticos, sin red.
"""

import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import otros_bots as O  # noqa: E402
import sombra_evaluar as SE  # noqa: E402
import tendencia_sombra as TS  # noqa: E402

AHORA = datetime(2026, 11, 12, 15, 0, tzinfo=timezone.utc)


def _t(setup, r, w=1.0, salida="2026-11-12T10:00:00Z", **extra):
    return dict({"setup": setup, "direction": "short", "entry_price": 100.0, "exit_price": 99.0,
                 "exit_reason": "target" if r > 0 else "stop", "r_multiple": r, "size_weight": w,
                 "entry_at": "2026-11-12T08:00:00Z", "exit_at": salida, "r_definicion": "neto"}, **extra)


# --- Paper A/B -----------------------------------------------------------------------

def test_resumen_del_paper_con_pesos():
    estado = {"closed_trades": [_t("A", 3.0), _t("A", -1.2), _t("B", -1.2, w=0.5), _t("B", 2.0, w=0.5)]}
    p = O.paper_ab(estado, AHORA)
    assert p["resumen"]["n"] == 4 and p["resumen"]["ganadores"] == 2
    # 3,0 - 1,2 + 0,5 x (-1,2) + 0,5 x 2,0 = 2,2
    assert p["resumen"]["r_total"] == pytest.approx(2.2, abs=0.01)
    assert p["por_setup"]["B"]["r_total"] == pytest.approx(0.4, abs=0.01)             # B pondera por la mitad
    assert p["por_setup"]["A"]["n"] == 2


def test_la_curva_acumula_en_orden_de_cierre():
    estado = {"closed_trades": [_t("A", 1.0, salida="2026-11-10T00:00:00Z"), _t("A", -2.0, salida="2026-11-09T00:00:00Z")]}
    curva = O.paper_ab(estado, AHORA)["curva_r"]
    assert [c["r"] for c in curva] == [-2.0, -1.0]


def test_ultimos_7_dias_y_operaciones_mas_recientes_primero():
    estado = {"closed_trades": [_t("A", 1.0, salida="2026-11-01T00:00:00Z"), _t("A", -1.0, salida="2026-11-12T01:00:00Z")]}
    p = O.paper_ab(estado, AHORA)
    assert p["ultimos_7_dias"]["n"] == 1 and p["ultimos_7_dias"]["r_total"] == -1.0
    assert p["operaciones"][0]["cerrado_at"] == "2026-11-12T01:00:00Z"


def test_abiertas_y_candidatas():
    estado = {"closed_trades": [], "open": {"B": {"setup": "B", "direction": "long", "entry_price": 100.0,
                                                  "stop": 99.0, "t1": 103.0, "t1_hit": True,
                                                  "entry_at": "2026-11-12T12:00:00Z"}},
              "pending_b": [{}, {}]}
    p = O.paper_ab(estado, AHORA)
    assert p["abiertas"][0]["t1_tomado"] is True and p["candidatas_b_esperando"] == 2
    assert p["resumen"] == {"n": 0}


def test_avisa_cuantos_trades_siguen_sin_convertir_a_r_neto():
    estado = {"closed_trades": [_t("A", 1.0), dict(_t("A", 1.0), r_definicion=None)]}
    assert O.paper_ab(estado, AHORA)["sin_convertir_a_neto"] == 1


def test_sin_estado_no_revienta():
    p = O.paper_ab({}, AHORA)
    assert p["resumen"] == {"n": 0} and p["operaciones"] == [] and p["curva_r"] == []


def test_metricas_de_r():
    m = O._metricas_r([3.0, -1.0, -1.0, -1.0])
    assert m["acierto_pct"] == 25.0 and m["r_total"] == 0.0 and m["profit_factor"] == 1.0
    assert m["drawdown_r"] == 3.0


# --- Tendencia ----------------------------------------------------------------------------

def _datos(n=230, deriva=0.004):
    rng = np.random.default_rng(1)
    d0 = TS._dia(date(2026, 3, 1))
    return {"dias": np.arange(d0, d0 + n),
            "btc": 100.0 * np.cumprod(1.0 + deriva + 0.01 * rng.standard_normal(n)),
            "eth": 50.0 * np.cumprod(1.0 + deriva + 0.012 * rng.standard_normal(n))}


def test_tendencia_sin_registro_dice_que_espera_y_muestra_la_posicion_de_hoy():
    t = O.tendencia([], _datos())
    assert t["estado"] == "esperando_primer_dato" and t["dinero"] == "ninguno"
    assert len(t["configs"]) == 3 and all(c["dias"] == 0 for c in t["configs"])
    assert all(c["posicion_hoy"] is not None for c in t["configs"])               # el panel ya muestra qué haría hoy
    assert "180 días" in t["veredicto"]


def test_tendencia_sin_red_ni_registro_no_revienta():
    t = O.tendencia([], None)
    assert t["estado"] == "esperando_primer_dato" and t["configs"][0]["posicion_hoy"] is None


def test_las_operaciones_son_los_cambios_de_posicion():
    log = [
        {"fecha": "2026-11-13", "config": "T2_N20_LF_vt", "pos_btc": 0.0, "pos_eth": 0.0, "cierre_btc": 70000, "cierre_eth": 2000},
        {"fecha": "2026-11-14", "config": "T2_N20_LF_vt", "pos_btc": 0.8, "pos_eth": 0.0, "cierre_btc": 71000, "cierre_eth": 2010},
        {"fecha": "2026-11-15", "config": "T2_N20_LF_vt", "pos_btc": 0.8, "pos_eth": 0.0, "cierre_btc": 72000, "cierre_eth": 2020},
        {"fecha": "2026-11-16", "config": "T2_N20_LF_vt", "pos_btc": 0.0, "pos_eth": 0.0, "cierre_btc": 70000, "cierre_eth": 2000},
    ]
    ops = O._operaciones_de_tendencia(log)
    assert [(o["fecha"], o["activo"], o["de"], o["a"]) for o in ops] == [
        ("2026-11-16", "BTC", 0.8, 0.0), ("2026-11-14", "BTC", 0.0, 0.8)]


def test_tendencia_registrando_calcula_retorno_y_referencia():
    datos = _datos()
    ruta = Path("/tmp")  # no se usa: el log se arma a mano
    d0 = int(datos["dias"][-10])
    log = []
    for i in range(8):
        f = TS._fecha(d0 + i).isoformat()
        for cid in TS.CONFIGS:
            log.append({"fecha": f, "config": cid, "pos_btc": 1.0, "pos_eth": 1.0,
                        "cierre_btc": float(datos["btc"][-10 + i]), "cierre_eth": float(datos["eth"][-10 + i])})
    t = O.tendencia(log, datos, {}, {})
    c = t["configs"][0]
    assert t["estado"] == "registrando" and c["dias"] >= 6
    assert c["retorno_pct"] is not None and c["referencia_bh_pct"] is not None and len(c["curva"]) == c["dias"]
    assert c["drawdown_pct"] >= 0


# --- Sombra de monedas volátiles: conteos, nunca resultados ------------------------------------

def _fila(ts, sym="SOLUSDT", nivel=95.0, entry=100.0, rechazos=None):
    return {"symbol": sym, "setup": "A", "side": "short", "entry": entry, "entry_type": "limit", "stop": 100.8,
            "targets": [97.0], "rr": 3.7, "ts": ts, "rechazos": rechazos or [],
            "context": {"nivel_objetivo": nivel, "variantes": {"V1": True},
                        "volatilidad": {"atr_pct": 0.8}, "liquidez": {"spread_pct": 0.02}}}


def test_la_sombra_cuenta_solo_desde_el_13_y_separa_lo_anterior():
    filas = [_fila("2026-11-12T10:00:00Z"), _fila("2026-11-14T10:00:00Z", nivel=90.0),
             _fila("2026-11-14T11:00:00Z", sym="ZECUSDT", nivel=80.0)]
    s = O.sombra_volatiles(filas, "2026-11-14T11:03:00Z")
    assert s["senales_validas_para_evaluar"] == 2 and s["filas_antes_de_empezar"] == 1
    assert s["por_simbolo"] == {"SOLUSDT": 1, "ZECUSDT": 1}
    assert s["ultima_corrida"] == "2026-11-14T11:03:00Z"


def test_la_sombra_no_publica_ningun_promedio_ni_rendimiento_agregado():
    s = O.sombra_volatiles([_fila("2026-11-14T10:00:00Z")])
    assert s["sin_promedios"] is True and s["operaciones"] is None      # sin velas no hay seguimiento
    texto = json.dumps(s).lower()
    for prohibido in ("r_total", "r_medio", "acierto", "retorno", "drawdown", "profit", "pnl", "r_multiple"):
        assert prohibido not in texto, prohibido
    assert "15/01/2027" in s["veredicto"] and s["requisitos"]["eventos"] == 100 and s["requisitos"]["tope_por_moneda"] == 15


def _velas_fn(por_sym, ahora):
    t = int(datetime(2026, 11, 14, 9, 0, tzinfo=timezone.utc).timestamp())
    precios = [99.0, 100.0, 99.6, 99.0, 98.0, 96.5, 96.0]
    return {sym: [[t + i * 300, p, p + 0.05, p - 0.05, p] for i, p in enumerate(precios)] for sym in por_sym}


def test_el_seguimiento_muestra_cada_operacion_y_ningun_agregado():
    ahora = int(datetime(2026, 11, 14, 10, 30, tzinfo=timezone.utc).timestamp())
    s = O.sombra_volatiles([_fila("2026-11-14T09:00:00Z")], velas_fn=_velas_fn, ahora=ahora)
    ops = s["operaciones"]
    assert len(ops) == 1 and ops[0]["symbol"] == "SOLUSDT" and ops[0]["estado"] in ("en_curso", "cerrada", "esperando_entrada")
    assert "trayectoria" in ops[0] or ops[0]["estado"] == "esperando_entrada"
    raiz = json.dumps({k: v for k, v in s.items() if k != "operaciones"}).lower()
    for prohibido in ("r_total", "r_medio", "acierto", "retorno", "drawdown", "profit", "pnl", "r_multiple"):
        assert prohibido not in raiz, prohibido


def test_si_fallan_las_velas_se_muestran_las_senales_igual():
    def mal(*_):
        raise OSError("sin red")
    s = O.sombra_volatiles([_fila("2026-11-14T10:00:00Z")], velas_fn=mal)
    assert s["operaciones"] is None and "sin red" in s["operaciones_error"] and s["senales_validas_para_evaluar"] == 1


def test_las_ultimas_senales_no_se_repiten_y_marcan_si_cuentan():
    filas = [_fila("2026-11-12T10:00:00Z", entry=100.0), _fila("2026-11-14T10:00:00Z", entry=100.0),
             _fila("2026-11-14T12:00:00Z", entry=105.0, rechazos=["R:R 1.5 < 3.0", "liquidez: ...", "otro"])]
    u = O.sombra_volatiles(filas)["ultimas_senales"]
    assert len(u) == 2                                      # la de entrada 100 aparece una vez
    assert u[0]["entrada"] == 105.0 and u[0]["cuenta"] is True and len(u[0]["rechazos"]) == 2
    assert [x for x in u if x["entrada"] == 100.0][0]["ts"] == "2026-11-14T10:00:00Z"


def test_sin_filas_no_revienta():
    s = O.sombra_volatiles([])
    assert s["senales_validas_para_evaluar"] == 0 and s["ultimas_senales"] == []


# --- Todo junto --------------------------------------------------------------------------------

def test_armar_publica_los_tres_bots_aunque_falte_lo_demas(tmp_path, monkeypatch):
    monkeypatch.setattr(O, "DATA_DIR", tmp_path)
    monkeypatch.setattr(O, "SOMBRA_DIR", tmp_path / "sombra")
    (tmp_path / "paper_state.json").write_text(json.dumps({"closed_trades": [_t("A", 1.0)]}))
    doc = O.armar(con_red=False)
    assert [b["id"] for b in doc["bots"]] == ["paper_ab", "tendencia", "sombra_volatiles", "carry_cruzado"]
    assert [c["bot"] for c in doc["calendario"]] == ["sombra_volatiles", "h72", "tendencia", "carry_cruzado"]
    assert "R neto" in doc["aclaracion"]
    assert all(b.get("dinero") in ("simulado", "ninguno") for b in doc["bots"])


def test_main_escribe_el_archivo_publico(tmp_path, monkeypatch):
    monkeypatch.setattr(O, "DATA_DIR", tmp_path)
    monkeypatch.setattr(O, "SOMBRA_DIR", tmp_path / "sombra")
    monkeypatch.setattr(O, "armar", lambda con_red=True: {"generado_at": "x", "bots": []})
    assert O.main() == 0
    assert json.loads((tmp_path / "otros_bots.json").read_text())["bots"] == []


# --- Carry cruzado y calendario ------------------------------------------------------------------

def test_carry_sin_registros_dice_cuando_empieza():
    c = O.carry_cruzado([], hoy=date(2026, 11, 13))
    assert c["semanas_registradas"] == 0 and c["ultima_semana"] is None
    assert "2026-11-15" in c["estado"] and c["veredicto_desde"] == "2027-05-16"


def test_carry_con_una_semana_lista_largos_y_cortos_sin_resultados():
    log = [{"fecha": "2026-11-15", "universo": ["A"] * 20, "cierres": {},
            "pesos": {"C7": {"BNBUSDT": 0.125, "XRPUSDT": -0.125}, "C30": {"BTCUSDT": -0.125, "WLDUSDT": 0.125}}}]
    c = O.carry_cruzado(log, hoy=date(2026, 11, 20))
    assert c["estado"] == "registrando" and c["semanas_cerradas"] == 0
    assert c["ultima_semana"]["configs"]["C7"] == {"largo": ["BNBUSDT"], "corto": ["XRPUSDT"]}
    assert c["ultima_semana"]["universo"] == 20
    assert O.carry_cruzado(log, hoy=date(2026, 11, 23))["semanas_cerradas"] == 1
    texto = json.dumps(c).lower()
    for prohibido in ("r_medio", "acierto", "retorno", "pnl", "r_multiple"):
        assert prohibido not in texto, prohibido


def test_calendario_deriva_de_los_preregistros():
    cal = {c["bot"]: c["fecha"] for c in O.calendario()}
    assert cal == {"sombra_volatiles": "2027-01-15", "h72": "2027-02-01", "tendencia": "2027-05-12", "carry_cruzado": "2027-05-16"}


def test_el_paper_ab_marca_el_activo_aunque_los_trades_viejos_no_lo_guardaran():
    estado = {"closed_trades": [_t("A", 1.0), dict(_t("B", -1.0), symbol="ETHUSDT")],
              "open": {"B": {"setup": "B", "direction": "long", "entry_price": 100.0, "stop": 99.0, "target": 103.0}}}
    p = O.paper_ab(estado)
    assert {o["symbol"] for o in p["operaciones"]} == {"BTCUSDT", "ETHUSDT"}
    assert p["abiertas"][0]["symbol"] == "BTCUSDT"


def test_la_sombra_se_llama_por_lo_que_es_y_muestra_eventos_ademas_de_senales():
    """Enmienda 1: la lista de monedas la eligió Ezequiel a mano (no son 'las más volátiles') y la unidad es el evento."""
    filas = [_fila("2026-11-14T10:00:00Z", nivel=90.0), _fila("2026-11-14T10:15:00Z", nivel=90.01),
             _fila("2026-11-14T10:30:00Z", nivel=90.02), _fila("2026-11-14T10:00:00Z", sym="ZECUSDT", nivel=80.0)]
    s = O.sombra_volatiles(filas)
    assert "volátiles" not in s["nombre"].lower() and "más volátiles" not in s["descripcion"].replace("\\\"", "\"").replace("\"más volátiles\"", "")
    assert "elegida a mano el 24/10" in s["descripcion"] and "no replica el tope de 2 posiciones" in s["descripcion"]
    assert s["senales_validas_para_evaluar"] == 4
    assert s["eventos"]["eventos"] == 2 and s["eventos"]["reemisiones"] == 2          # 3 señales de SOL = 1 evento + 2 re-emisiones
    assert s["eventos"]["en_curso"] == 2 and s["eventos"]["tasa_llenado"] is None      # sin velas no se sabe qué se llenó
    assert set(s["eventos_por_simbolo"]) == {"SOLUSDT", "ZECUSDT"} and s["eventos_que_deciden"] == 0
    texto = json.dumps(s).lower()
    for prohibido in ("r_medio", "acierto", "retorno", "pnl", "r_multiple"):
        assert prohibido not in texto, prohibido


def test_el_calendario_incluye_la_fase_16_con_sus_numeros_del_preregistro():
    cal = O.calendario()
    h = [c for c in cal if c["bot"] == "h72"]
    assert len(h) == 1 and h[0]["fecha"] == "2027-02-01" and "150 eventos llenados" in h[0]["que"] and "40 por lado" in h[0]["que"]
    assert [c["fecha"] for c in cal] == sorted(c["fecha"] for c in cal)
