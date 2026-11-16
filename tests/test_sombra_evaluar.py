"""
Fase 9: la evaluación de la sombra no puede decidir con costos mal puestos ni
correr antes de tiempo. Datos sintéticos con la respuesta conocida.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import gestion_salidas_test as G  # noqa: E402
import sombra_evaluar as S  # noqa: E402


def v(t, hi, lo):
    return [t, (hi + lo) / 2, hi, lo, (hi + lo) / 2]


def plano(n, desde=300, precio=99.5):
    return [v(desde + 300 * i, precio + 0.05, precio - 0.05) for i in range(n)]


SHORT = {"symbol": "SOLUSDT", "side": "short", "ts": 0,
         "entry": 100.0, "stop": 100.5, "target": 98.5, "atr_pct": 0.005}


def camino(*extra):
    return plano(2) + [v(900, 100.0, 99.6)] + [v(1200 + 300 * i, h, l) for i, (h, l) in enumerate(extra)]


COSTO_R = 7.5 / 1e4 / 0.005


# --- Costos por señal ------------------------------------------------------

def test_spread_encarece_cada_salida():
    r = G.simular(SHORT, camino((99.9, 98.4)), "B0", extra_salida_pb=10.0)
    assert abs(r["r"] - (3.0 - COSTO_R - 10.0 / 1e4 / 0.005)) < 1e-9


def test_deslizamiento_solo_en_salidas_por_stop():
    gana = G.simular(SHORT, camino((99.9, 98.4)), "B0", extra_stop_pb=20.0)
    pierde = G.simular(SHORT, camino((100.6, 99.4)), "B0", extra_stop_pb=20.0)
    assert abs(gana["r"] - (3.0 - COSTO_R)) < 1e-9                    # el objetivo no se desliza
    assert abs(pierde["r"] - (-1.0 - COSTO_R - 20.0 / 1e4 / 0.005)) < 1e-9


def test_el_break_even_tambien_paga_deslizamiento():
    cam = camino((99.9, 99.2), (100.1, 99.8))                         # dispara BE y vuelve
    r = G.simular(SHORT, cam, "M15", extra_stop_pb=20.0)
    assert r["motivo"] == "entrada"
    assert abs(r["r"] - (0.0 - COSTO_R - 20.0 / 1e4 / 0.005)) < 1e-9


def test_el_deslizamiento_del_parcial_solo_pesa_sobre_lo_que_sale_por_stop():
    cam = camino((99.9, 98.9), (100.1, 99.8))                         # parcial a 2R y luego BE
    r = G.simular(SHORT, cam, "P20", extra_stop_pb=20.0)
    assert abs(r["r"] - (1.0 - COSTO_R - 0.5 * 20.0 / 1e4 / 0.005)) < 1e-9


def test_costo_al_doble():
    base = G.simular(SHORT, camino((99.9, 98.4)), "B0")["r"]
    doble = G.simular(SHORT, camino((99.9, 98.4)), "B0", mult_costo=2.0)["r"]
    assert abs((3.0 - base) * 2 - (3.0 - doble)) < 1e-9


# --- Stop en múltiplos de ATR ---------------------------------------------

def test_stop_atr_sobrevive_donde_el_de_la_senal_no():
    # ATR 0,5%: WA16 pone el stop a 0,8%. El precio sube 0,7% y después cae al objetivo.
    cam = camino((100.7, 99.8), (99.9, 98.4))
    assert G.simular(SHORT, cam, "B0")["motivo"] == "stop"
    w = G.simular(SHORT, cam, "WA16")
    assert w["motivo"] == "objetivo" and w["r"] > 0


def test_stop_atr_en_activo_volatil_es_mas_ancho_que_un_porcentaje_fijo():
    # ATR 1,5%: WA16 = 2,4% de stop. W75 (0,75%) lo sacaría con un 1% de ruido.
    volatil = dict(SHORT, atr_pct=0.015, target=95.0)
    cam = camino((101.0, 99.8), (99.9, 94.9))
    assert G.simular(volatil, cam, "W75")["motivo"] == "stop"
    assert G.simular(volatil, cam, "WA16")["motivo"] == "objetivo"


def test_stop_atr_sin_atr_no_opera():
    sin = {k: v_ for k, v_ in SHORT.items() if k != "atr_pct"}
    assert not G.simular(sin, camino((99.9, 98.4)), "WA16")["llenado"]


def test_la_fase8_sigue_igual():
    # Sin los parámetros nuevos, el resultado es el de siempre.
    r = G.simular(SHORT, camino((99.9, 98.4)), "B0")
    assert abs(r["r"] - (3.0 - COSTO_R)) < 1e-9


# --- Extracción ------------------------------------------------------------

def fila(ts, sym="SOLUSDT", nivel=95.0, rechazos=None, atr=0.8, spread=0.02):
    return {"symbol": sym, "setup": "A", "side": "short", "entry": 100.0, "entry_type": "limit",
            "stop": 100.8, "targets": [97.0], "rr": 3.7, "ts": ts, "rechazos": rechazos or [],
            "context": {"nivel_objetivo": nivel, "variantes": {"V1": True},
                        "volatilidad": {"atr_pct": atr}, "liquidez": {"spread_pct": spread}}}


def test_extrae_atr_y_spread_en_unidades_correctas():
    ex = S.extraer([fila("2026-11-14T00:00:00Z", atr=0.8, spread=0.02)], ["SOLUSDT"])
    s = ex["senales"][0]
    assert abs(s["atr_pct"] - 0.008) < 1e-12        # 0,8% -> fracción
    assert abs(s["spread_bp"] - 2.0) < 1e-9         # 0,02% -> 2 pb


def test_ignora_lo_anterior_al_inicio():
    assert S.extraer([fila("2026-11-12T23:59:00Z")], ["SOLUSDT"])["senales"] == []


def test_excluye_y_cuenta_los_rechazos_por_liquidez():
    filas = [fila("2026-11-14T00:00:00Z", rechazos=["liquidez: sólo 2 muestras de libro"]),
             fila("2026-11-14T00:15:00Z", nivel=90.0, rechazos=["tamaño: sin capital"])]
    ex = S.extraer(filas, ["SOLUSDT"])
    assert ex["excluidas_liquidez"] == 1
    assert len(ex["senales"]) == 1                   # el rechazo por tamaño NO excluye


def test_filas_repetidas_entre_archivos_cuentan_una_vez(tmp_path):
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    f = fila("2026-11-14T00:00:00Z")
    a.write_text(json.dumps(f) + "\n")
    b.write_text(json.dumps(f) + "\n")
    assert len(S.cargar_filas([a, b])) == 1


# --- Condiciones -----------------------------------------------------------

def test_quinta_condicion_exige_positivo_con_costo_doble():
    dias = [f"2026-12-{1 + i // 2:02d}" for i in range(40)]
    res = {r: [-0.2] * 40 for r in G.REGLAS_F9}
    res["WA16"] = [0.4] * 40
    res_doble = {r: [-0.3] * 40 for r in G.REGLAS_F9}
    res_doble["WA16"] = [-0.1] * 40                  # con el costo al doble deja de ganar
    ev = S.evaluar_f9(res, res_doble, dias)
    assert ev["WA16"]["condiciones"]["1_mejora>=+0.15R"] is True
    assert ev["WA16"]["condiciones"]["5_r_medio>0_con_costo_x2"] is False
    assert ev["WA16"]["pasa"] is False
    res_doble["WA16"] = [0.2] * 40
    assert S.evaluar_f9(res, res_doble, dias)["WA16"]["pasa"] is True


# --- El preregistro se hace cumplir ---------------------------------------

def test_se_niega_a_evaluar_antes_de_tiempo(tmp_path, capsys):
    real = tmp_path / "real.jsonl"
    real.write_text(json.dumps(fila("2026-11-14T00:00:00Z", sym="BTCUSDT")) + "\n")
    rc = S.main(["x", "--evaluar", "--real", str(real),
                 "--archivo-real", str(tmp_path / "no_*.gz"), "--sombra", str(tmp_path / "n.jsonl")])
    assert rc == 1
    assert "NO SE EVALÚA" in capsys.readouterr().out


def test_el_modo_parcial_no_imprime_resultados(tmp_path, capsys):
    real = tmp_path / "real.jsonl"
    real.write_text(json.dumps(fila("2026-11-14T00:00:00Z", sym="BTCUSDT")) + "\n")
    rc = S.main(["x", "--real", str(real), "--archivo-real", str(tmp_path / "no_*.gz"),
                 "--sombra", str(tmp_path / "n.jsonl")])
    salida = capsys.readouterr().out
    assert rc == 0 and "PARCIAL" in salida
    assert "R medio" not in salida


# --- Enmienda 1 (2026-11-16): eventos, llenado y tope por moneda ---------------------------------------

H = 3600


def _vela(t, hi, lo):
    return [t, (hi + lo) / 2, hi, lo, (hi + lo) / 2]


def _velas(ini, horas, hi, lo, toca_en=None, nivel=None):
    """Velas de 5 min; en la hora `toca_en` el máximo llega a `nivel`."""
    out = []
    for k in range(horas * 12):
        t = ini + k * 300
        h = nivel if (toca_en is not None and t >= ini + toca_en * H and t < ini + toca_en * H + 300) else hi
        out.append(_vela(t, h, lo))
    return out


def _sg(sym, ts, entry=100.0, side="short"):
    return {"symbol": sym, "side": side, "ts": ts, "entry": entry, "stop": entry * 1.01, "target": entry * 0.97}


def test_si_la_entrada_se_llena_el_evento_ocupa_76_horas_y_las_reemisiones_no_cuentan():
    t0 = 1_700_000_000 // 300 * 300
    velas = {"AAA": _velas(t0, 100, hi=99.0, lo=95.0, toca_en=1, nivel=100.5)}
    sg = [_sg("AAA", t0 + k * 900) for k in range(0, 40)]            # una señal cada 15 min durante 10 h
    ev = S.eventos(sg, velas, ahora=t0 + 100 * H)
    assert len(ev) == 1 and ev[0]["llenado"] is True and ev[0]["reemisiones"] == 39
    assert ev[0]["fin"] == t0 + 76 * H


def test_si_no_se_llena_en_4_horas_el_evento_termina_al_vencer_y_la_moneda_queda_libre():
    t0 = 1_700_000_000 // 300 * 300
    velas = {"AAA": _velas(t0, 100, hi=99.0, lo=95.0)}               # nunca toca 100
    sg = [_sg("AAA", t0), _sg("AAA", t0 + 2 * H), _sg("AAA", t0 + 4 * H), _sg("AAA", t0 + 5 * H)]
    ev = S.eventos(sg, velas, ahora=t0 + 100 * H)
    assert [e["llenado"] for e in ev] == [False, False]              # la de las 4 h abre OTRO evento (el primero venció)
    assert [e["t0"] for e in ev] == [t0, t0 + 4 * H] and ev[0]["reemisiones"] == 1 and ev[1]["reemisiones"] == 1
    assert ev[0]["fin"] == t0 + 4 * H


def test_despues_de_las_76_horas_una_senal_nueva_abre_otro_evento():
    t0 = 1_700_000_000 // 300 * 300
    velas = {"AAA": _velas(t0, 200, hi=99.0, lo=95.0, toca_en=1, nivel=100.5)}
    sg = [_sg("AAA", t0), _sg("AAA", t0 + 75 * H), _sg("AAA", t0 + 76 * H)]
    ev = S.eventos(sg, velas, ahora=t0 + 190 * H)
    assert len(ev) == 2 and ev[0]["reemisiones"] == 1 and ev[1]["t0"] == t0 + 76 * H


def test_moneda_y_lado_son_eventos_independientes():
    t0 = 1_700_000_000 // 300 * 300
    velas = {"AAA": _velas(t0, 100, 101.0, 99.0), "BBB": _velas(t0, 100, 101.0, 99.0)}
    sg = [_sg("AAA", t0), _sg("BBB", t0 + 600), _sg("AAA", t0 + 900, side="long", entry=100.0)]
    assert len(S.eventos(sg, velas, ahora=t0 + 100 * H)) == 3


def test_antes_de_las_4_horas_y_sin_toque_el_llenado_es_desconocido_no_falso():
    t0 = 1_700_000_000 // 300 * 300
    velas = {"AAA": _velas(t0, 2, hi=99.0, lo=95.0)}
    ev = S.eventos([_sg("AAA", t0)], velas, ahora=t0 + 2 * H)
    assert ev[0]["llenado"] is None
    assert S.resumen_eventos(ev)["total"]["en_curso"] == 1


def test_sin_velas_el_llenado_es_desconocido():
    assert S.eventos([_sg("AAA", 1_700_000_000)], {}, ahora=1_800_000_000)[0]["llenado"] is None


def test_el_tope_por_moneda_conserva_los_mas_tempranos_y_reporta_los_excluidos():
    evs = [{"symbol": "XAUT", "t0": i, "llenado": True, "reemisiones": 0} for i in range(20)] + \
          [{"symbol": "SOL", "t0": 100 + i, "llenado": True, "reemisiones": 0} for i in range(3)]
    r = S.aplicar_tope(evs, tope=15)
    assert sum(e["symbol"] == "XAUT" for e in r["deciden"]) == 15 and len(r["excluidos"]) == 5
    assert max(e["t0"] for e in r["deciden"] if e["symbol"] == "XAUT") == 14           # los 15 más tempranos
    assert S.TOPE_POR_MONEDA == 15 and S.EVENTOS_MIN == 100 and S.DIAS_MIN == 45


def test_resumen_de_eventos_tasa_de_llenado_sin_ningun_resultado():
    evs = [{"symbol": "A", "llenado": True, "reemisiones": 2}, {"symbol": "A", "llenado": False, "reemisiones": 0},
           {"symbol": "B", "llenado": None, "reemisiones": 1}]
    r = S.resumen_eventos(evs)
    assert r["total"]["tasa_llenado"] == 0.5 and r["por_simbolo"]["B"]["tasa_llenado"] is None
    assert not any(k in str(r) for k in ("r_medio", "acierto", "pnl"))
