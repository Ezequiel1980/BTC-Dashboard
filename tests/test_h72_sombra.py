"""Fase 16, sombra H72: sigue el preregistro (stop K ATR, objetivo en el pool, 72 h, control emparejado con semilla fija, mínimo por lado) y sólo agrega."""
import json
from datetime import datetime, timezone

import pytest

import h72_sombra as H

T0 = int(datetime(2026, 11, 17, 3, 0, tzinfo=timezone.utc).timestamp())
HORA = 3600


def _velas(ini, horas, trazos=None, base=(100.1, 99.9)):
    trazos = trazos or {}
    out = []
    for k in range(horas * 12):
        hi, lo = trazos.get(k // 12, base)
        out.append([ini + k * 300, (hi + lo) / 2, hi, lo, (hi + lo) / 2])
    return out


def _fila(ts, entry=100.0, nivel=95.0, atr=0.4, sym="BTCUSDT", side="short"):
    return {"symbol": sym, "ts": datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "setup": "A", "side": side,
            "entry": entry, "stop": entry * 1.002, "targets": [nivel], "rr": 4.0, "entry_type": "limit", "rechazos": [],
            "context": {"variantes": {"V1": True}, "nivel_objetivo": nivel, "volatilidad": {"atr_pct": atr}, "liquidez": {"spread_pct": 0.01}}}


@pytest.fixture
def sombra(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "DIR_SOMBRA", tmp_path)
    monkeypatch.setattr(H, "ARCHIVO", tmp_path / "h72_sombra.jsonl")
    return tmp_path


def test_los_parametros_del_preregistro():
    assert (H.SEMILLA, H.N_CONTROLES, H.K_ATR, H.EVENTOS_MIN, H.DIAS_MIN, H.LADO_MIN, H.TOPE_POR_MONEDA) == (20261116, 200, 3.2, 150, 60, 40, 22)
    assert len(H.SIMBOLOS) == 12 and H.HORIZONTE_VELAS == 864 and H.FECHA_MIN.strftime("%Y-%m-%d") == "2027-02-01"


def test_el_stop_es_k_atr_con_piso_de_0_375_por_ciento():
    p = H.parametros(100.0, 0.004, "short")
    assert p["stop_pct"] == pytest.approx(0.0128) and p["stop"] == pytest.approx(101.28)
    assert H.parametros(100.0, 0.0005, "long")["stop_pct"] == pytest.approx(0.00375)             # piso
    assert H.parametros(100.0, 0.004, "long")["stop"] == pytest.approx(98.72)


def test_recorrer_stop_primero_objetivo_o_tiempo():
    v = _velas(T0, 80, {1: (101.5, 99.0), 5: (101.0, 94.0)})
    assert H.recorrer("short", 101.28, 95.0, v, 0)[1:] == ("stop", 12)             # el stop se toca en la hora 1, antes que el objetivo
    assert H.recorrer("short", 110.0, 95.0, v, 0)[1] == "objetivo"
    assert H.recorrer("short", 110.0, 50.0, _velas(T0, 80), 0)[1:] == ("tiempo", 863)
    mix = _velas(T0, 80, {0: (102.0, 94.0)})
    assert H.recorrer("short", 101.28, 95.0, mix, 0)[1] == "stop"                    # en una misma vela, stop primero


def test_el_costo_al_doble_no_duplica_el_funding_que_se_cobra():
    assert H.costo_pb("objetivo", 1.0, 0.004, 0.0, 1.0) == pytest.approx(2 + 5.5 + 1.0)
    assert H.costo_pb("stop", 1.0, 0.004, 0.0, 1.0) == pytest.approx(2 + 5.5 + 1.0 + 0.1 * 0.004 * 1e4)
    assert H.costo_pb("objetivo", 1.0, 0.004, -3.0, 2.0) == pytest.approx(2 * 8.5 - 3.0)        # cobra 3 pb: no se duplica
    assert H.costo_pb("objetivo", 1.0, 0.004, 3.0, 2.0) == pytest.approx(2 * (8.5 + 3.0))        # paga 3 pb: sí


def test_resultado_en_r_neto_con_funding_real():
    v = _velas(T0, 80, {5: (101.0, 94.0)})
    tasas = [[T0 + 2 * HORA, 0.0001]]                       # un funding de 1 pb dentro de la tenencia: el corto cobra
    r = H.resultado("short", 100.0, 101.28, 95.0, v, 0, 0.004, 1.0, tasas)
    d = 1.28 / 100
    assert r["salida"] == "objetivo" and r["r_bruto"] == pytest.approx(5.0 / 1.28)
    assert r["funding_pb"] == pytest.approx(-1.0)
    assert r["r_neto"] == pytest.approx(5.0 / 1.28 - (2 + 5.5 + 1.0 - 1.0) / 1e4 / d)
    assert r["r_neto_costo_x2"] < r["r_neto"]


def test_los_controles_son_deterministas_de_la_misma_semana_y_con_72h_completas():
    ini = H.semana_de(T0)
    velas = _velas(ini, 24 * 14)
    ev = {"id": "BTCUSDT|short|%d" % T0, "side": "short", "t0": T0, "stop_pct": 0.0128, "target_pct": 0.05, "atr_pct": 0.004, "spread_bp": 1.0}
    a, b = H.controles(ev, velas, []), H.controles(ev, velas, [])
    assert a == b and a["n"] == 200 and a["semana"] == ini
    assert H.semana_de(ini + 7 * 86400 - 1) == ini and H.semana_de(ini + 7 * 86400) == ini + 7 * 86400
    assert H.controles(ev, _velas(ini, 24), []) is None                       # sin 72 h completas no hay entradas válidas


def test_las_senales_antes_de_la_fecha_de_inicio_no_cuentan():
    antes = _fila(H.INICIO - 3600)
    despues = _fila(H.INICIO + 3600)
    assert [s["ts"] for s in H.senales([antes, despues])] == [H.INICIO + 3600]
    assert H.senales([_fila(H.INICIO + 3600, sym="LTCUSDT")]) == []            # fuera de los 12


def test_registrar_abre_llena_y_resuelve_y_es_idempotente(sombra):
    ts = H.INICIO + 3 * HORA
    velas = _velas(ts - 3600, 24 * 10, {2: (100.2, 99.0), 6: (99.0, 94.0)})      # toca 100 en la hora 1 y baja a 94: llega al pool (95)
    fn = lambda por, ahora: {"BTCUSDT": velas}
    ahora = ts + 100 * HORA
    r1 = H.registrar(ahora, [_fila(ts), _fila(ts + 900)], fn, lambda *a: [])
    assert r1["agregadas"] == 3                                               # evento + llenado + resolución
    antes = (sombra / "h72_sombra.jsonl").read_bytes()
    assert H.registrar(ahora, [_fila(ts), _fila(ts + 900)], fn, lambda *a: []) == {"agregadas": 0}
    assert (sombra / "h72_sombra.jsonl").read_bytes() == antes                  # sólo agrega: no reescribe nada
    filas = [json.loads(x) for x in antes.decode().splitlines()]
    assert [f["tipo"] for f in filas] == ["evento", "llenado", "resolucion"]
    ev, res = filas[0], filas[2]
    assert ev["k_atr"] == 3.2 and ev["stop_pct"] == pytest.approx(0.0128) and res["llego_al_pool"] is True and res["control"]["n"] == 200
    assert H.conteos() == {"eventos": 1, "llenados": 1, "no_llenados": 0, "en_curso": 0, "resueltos": 1, "por_lado_llenados": {"long": 0, "short": 1}}


def test_una_entrada_que_no_se_llena_cierra_el_evento_y_no_se_resuelve(sombra):
    ts = H.INICIO + 3 * HORA
    velas = _velas(ts - 3600, 24 * 10, base=(99.0, 97.0))                       # nunca toca 100
    H.registrar(ts + 100 * HORA, [_fila(ts)], lambda por, ahora: {"BTCUSDT": velas}, lambda *a: [])
    assert [json.loads(x)["tipo"] for x in (sombra / "h72_sombra.jsonl").read_text().splitlines()] == ["evento", "llenado"]
    assert H.conteos()["no_llenados"] == 1 and H.conteos()["resueltos"] == 0


def _res(i, lado="short", sym=None, r=1.0, ctrl=0.0, dia=None):
    t0 = int(datetime(2026, 11, 17, tzinfo=timezone.utc).timestamp()) + (dia if dia is not None else i) * 86400
    return {"id": f"{i}", "symbol": sym or f"S{i % 12}", "side": lado, "t0": t0, "r_neto": r, "r_neto_costo_x2": r - 0.1,
            "control": {"r_neto_medio": ctrl}, "target_pct": 0.05, "stop_pct": 0.0128, "costo_pb": 8.0, "stop_dist": 0.0128, "llego_al_pool": r > 0}


def _volcar(sombra, evs):
    filas = []
    for e in evs:
        filas.append({"tipo": "evento", **{k: e[k] for k in ("id", "symbol", "side", "t0", "target_pct", "stop_pct")}})
        filas.append({"tipo": "resolucion", **{k: e[k] for k in ("id", "r_neto", "r_neto_costo_x2", "control", "costo_pb", "stop_dist", "llego_al_pool")}})
    (sombra / "h72_sombra.jsonl").write_text("\n".join(json.dumps(f) for f in filas) + "\n")


def test_el_tope_por_moneda_es_22_y_conserva_los_mas_tempranos():
    evs = [_res(i, sym="A") for i in range(30)] + [_res(100 + i, sym="B") for i in range(3)]
    r = H.aplicar_tope(evs)
    assert sum(e["symbol"] == "A" for e in r) == 22 and max(e["t0"] for e in r if e["symbol"] == "A") == evs[21]["t0"]


def test_se_niega_a_evaluar_antes_de_tiempo_y_marca_la_corrida_forzada(sombra):
    _volcar(sombra, [_res(i) for i in range(20)])
    r = H.evaluar(datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert r["evaluado"] is False and "150" in r["motivo"]
    assert H.evaluar(datetime(2026, 12, 1, tzinfo=timezone.utc), forzar=True)["violacion_del_preregistro"] is True


def test_con_pocos_largos_el_veredicto_se_limita_a_cortos_y_lo_dice(sombra):
    evs = [_res(i, "short", sym=f"S{i % 12}") for i in range(160)] + [_res(200 + i, "long", sym=f"L{i}") for i in range(5)]
    _volcar(sombra, evs)
    r = H.evaluar(datetime(2027, 3, 1, tzinfo=timezone.utc))
    assert r["evaluado"] and "LIMITADO a cortos" in r["alcance"] and r["por_lado"]["long"] == 5
    assert r["resultado"]["n"] == r["por_lado"]["short"] and r["resultado"]["pasa"] is True       # R=1, control 0, siempre positivo


def test_con_los_dos_lados_suficientes_el_veredicto_es_general(sombra):
    evs = [_res(i, "short", sym=f"S{i % 12}") for i in range(100)] + [_res(200 + i, "long", sym=f"S{i % 12}") for i in range(60)]
    _volcar(sombra, evs)
    r = H.evaluar(datetime(2027, 3, 1, tzinfo=timezone.utc))
    assert r["alcance"].startswith("general") and r["resultado"]["n"] == r["n_tras_tope"]


def test_si_no_supera_al_control_no_pasa_aunque_gane_plata(sombra):
    _volcar(sombra, [_res(i, sym=f"S{i % 12}", r=1.0, ctrl=1.2) for i in range(160)])
    r = H.evaluar(datetime(2027, 3, 1, tzinfo=timezone.utc))["resultado"]
    assert r["condiciones"]["1_R>=0,15_y_p<0,01"] and not r["condiciones"]["2_supera_al_control_p<0,01"] and r["pasa"] is False


def test_p_de_inversion_de_signos_es_determinista():
    assert H.p_inversion([1.0] * 30) == H.p_inversion([1.0] * 30) and H.p_inversion([1.0] * 30) < 0.01
    assert H.p_inversion([1.0, -1.0] * 15) > 0.3


def test_futilidad_es_una_sola_mirada_a_los_60_eventos(sombra):
    _volcar(sombra, [_res(i, sym=f"S{i % 12}") for i in range(30)])
    assert H.futilidad()["mirada"] is False
    _volcar(sombra, [_res(i, sym=f"S{i % 12}", r=-1.0 if i % 3 else 2.5) for i in range(90)])
    f = H.futilidad()
    assert f["mirada"] and f["n"] == 90 and set(f) >= {"limite_superior_ic95_r_medio", "equilibrio", "futil"}
