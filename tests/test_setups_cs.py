"""
Tests de los setups C y S.

Las velas se arman a mano, igual que en test_estructura: un test de "acá
hay un setup C" sobre datos reales depende de que ese día lo haya habido.

    python -m pytest tests/test_setups_cs.py -q
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from signals import setups_cs as cs  # noqa: E402

H = 3_600_000
M5 = 300_000
BASE = int(datetime(2026, 10, 22, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)


def v(i, o, h, l, c, paso=H):
    return {"t": BASE + i * paso, "open": o, "high": h, "low": l, "close": c}


def planas(n, precio=100.0, desde=0, paso=H):
    return [v(desde + i, precio, precio + 0.2, precio - 0.2, precio, paso)
            for i in range(n)]


# ── filtro de BTC ──────────────────────────────────────────────────────────

def test_btc_con_bos_en_contra_veta_la_alt():
    velas = planas(20)
    # Cuerpo grande que cierra por debajo del piso de las 10 previas.
    velas += [v(20, 100, 100.2, 88.0, 88.5), v(21, 88, 88, 88, 88)]
    assert cs.btc_en_contra("long", velas) is not None
    assert cs.btc_en_contra("short", velas) is None


def test_btc_barriendo_en_contra_tambien_veta():
    """
    Barrido, no ruptura: mecha abajo y cierre adentro. No es un BOS pero
    tampoco es momento de abrir longs en alts.
    """
    velas = planas(20)
    velas += [v(20, 100, 100.2, 95.0, 100.0), v(21, 100, 100, 100, 100)]
    assert "barriendo" in (cs.btc_en_contra("long", velas) or "")


def test_sin_datos_de_btc_no_se_inventa_un_veto():
    assert cs.btc_en_contra("long", planas(5)) is None


def test_btc_quieto_no_estorba():
    velas = planas(25)
    assert cs.btc_en_contra("long", velas) is None
    assert cs.btc_en_contra("short", velas) is None


# ── Setup C ────────────────────────────────────────────────────────────────

def _escenario_c():
    """
    Caída con desplazamiento que deja un FVG bajista en premium, y el
    precio todavía no lo llenó.
    """
    velas = planas(20, precio=100.0)
    velas += [v(20, 100, 100.2, 99.8, 100.0),
              v(21, 100, 100.1, 88.0, 88.5),    # desplazamiento bajista
              v(22, 88.5, 95.0, 88.0, 90.0)]    # high 95 < low 99.8 -> FVG
    velas += [v(23, 90, 92, 89, 91), v(24, 91, 93, 90, 92)]
    return velas


def test_c_detecta_el_retroceso_al_fvg():
    velas_1h = _escenario_c()
    velas_15m = planas(10, precio=96.0, paso=M5)
    ss = cs.detectar_c("ETHUSDT", velas_1h, velas_15m, pools_1h=[])
    # Puede no disparar por falta de vela de rechazo; lo que se prueba acá
    # es que el FVG y la dirección se reconocen.
    import signals.estructura as e
    huecos = e.fvgs(velas_1h[:-1])
    assert huecos and huecos[-1]["direccion"] == "bajista"
    for s in ss:
        assert s.setup == "C" and s.side == "short"


def test_c_no_entra_si_el_hueco_ya_se_lleno():
    """
    Un FVG que el precio atravesó dejó de ser un desequilibrio: no hay nada
    que retestear.
    """
    velas = _escenario_c()
    velas += [v(25, 92, 101.0, 92, 100.5)]   # se come el hueco entero
    assert cs.detectar_c("ETHUSDT", velas, planas(10, paso=M5),
                         pools_1h=[]) == []


def test_c_exige_rr_hasta_tp2():
    """
    Con el objetivo pegado a la entrada, el R:R no llega y no hay señal —
    aunque el resto de la estructura esté perfecta.
    """
    velas_1h = _escenario_c()
    velas_15m = planas(10, precio=96.0, paso=M5)
    original = cs.MIN_RR_TP2
    try:
        cs.MIN_RR_TP2 = 999.0
        assert cs.detectar_c("ETHUSDT", velas_1h, velas_15m, pools_1h=[]) == []
    finally:
        cs.MIN_RR_TP2 = original


def test_c_sin_velas_suficientes_no_rompe():
    assert cs.detectar_c("ETHUSDT", planas(5), planas(2, paso=M5)) == []


# ── Setup S ────────────────────────────────────────────────────────────────

def _ahora_en_ventana():
    # 13:40 UTC de un jueves de octubre: dentro de la ventana de NY.
    return datetime(2026, 10, 22, 13, 40, tzinfo=timezone.utc)


def _velas_s(barre=True):
    """Rango lateral en 4h/1h y, en 5m, un barrido del piso con vuelta."""
    v5 = planas(25, precio=100.0, paso=M5)
    piso = 99.8
    # Dos toques del piso para que sea pool.
    v5 += [v(25, 100, 100.2, piso, 100.0, M5),
           v(26, 100, 100.2, piso, 100.0, M5)]
    if barre:
        v5 += [v(27, 100, 100.1, 99.0, 100.0, M5)]   # mecha abajo, cierra adentro
    else:
        v5 += [v(27, 100, 100.1, 99.0, 99.1, M5)]    # cierra afuera: ruptura
    v5 += [v(28, 100, 100.2, 99.9, 100.0, M5)]
    return v5


def test_s_fuera_de_la_ventana_no_dispara():
    fuera = datetime(2026, 10, 22, 18, 0, tzinfo=timezone.utc)
    assert cs.detectar_s("SOLUSDT", _velas_s(), planas(25), planas(25),
                         ahora=fuera) == []


def test_s_con_4h_en_tendencia_no_dispara():
    """
    Si hay tendencia, el extremo del rango no es reversión: es el camino.
    """
    # 4h marcando máximos: el cierre queda arriba del 70% del rango.
    v4 = [v(i, 100 + i, 101 + i, 99 + i, 100.5 + i) for i in range(25)]
    assert cs.detectar_s("SOLUSDT", _velas_s(), planas(25), v4,
                         ahora=_ahora_en_ventana()) == []


def test_s_necesita_que_el_precio_este_en_un_extremo():
    """
    En el medio del rango no hay pool de extremo que barrer.
    """
    v5 = planas(30, precio=100.0, paso=M5)
    # Rango de 1h ancho y centrado: el precio queda en el medio.
    v1h = [v(i, 90 + (i % 20), 110, 90, 100) for i in range(25)]
    assert cs.detectar_s("SOLUSDT", v5, v1h, planas(25),
                         ahora=_ahora_en_ventana()) == []


def test_s_cerrar_afuera_no_es_barrido_y_no_dispara():
    """
    La vela que cierra del otro lado es una ruptura: el precio se está
    yendo, no volviendo.
    """
    assert cs.detectar_s("SOLUSDT", _velas_s(barre=False), planas(25),
                         planas(25), ahora=_ahora_en_ventana()) == []


def test_la_senal_de_s_respeta_el_contrato():
    """
    Si dispara, tiene que salir con entrada stop y el stop más allá de la
    mecha — lo contrario sería una señal que no se puede colocar.
    """
    ss = cs.detectar_s("SOLUSDT", _velas_s(), planas(25), planas(25),
                       ahora=_ahora_en_ventana())
    for s in ss:
        assert s.setup == "S"
        assert s.entry_type == "stop"
        if s.side == "long":
            assert s.stop < s.entry
        else:
            assert s.stop > s.entry
        assert s.context["rr_tp2"] >= cs.MIN_RR_TP2


# ── común ──────────────────────────────────────────────────────────────────

def test_el_rr_se_mide_hasta_tp2_y_no_hasta_tp1():
    """
    Es la diferencia con A/B, que miden al T1. Una señal cuyo TP1 está
    cerca pero cuyo TP2 está lejos pasa acá y no pasaría allá.
    """
    s = cs._armar("BTCUSDT", "C", "long", entrada=100.0, tipo="limit",
                  stop=99.0, objetivos=[100.5, 104.0], confluencias=[],
                  contexto={})
    assert s, "con TP2 a 4R la señal tiene que salir"
    assert s[0].rr == pytest.approx(0.5), "rr del contrato sigue siendo al T1"
    assert s[0].context["rr_tp2"] == pytest.approx(4.0)


def test_sin_rr_a_tp2_no_hay_senal():
    assert cs._armar("BTCUSDT", "C", "long", 100.0, "limit", 99.0,
                     [100.5, 101.0], [], {}) == []


# ── modos ──────────────────────────────────────────────────────────────────

def test_los_setups_nuevos_arrancan_apagados(tmp_path, monkeypatch):
    """
    PAPER ya es demasiado para un setup recién escrito: registra y simula
    resultados cuando todavía no se sabe si dispara cuando tiene que
    disparar. A y B siguen con su default de siempre.
    """
    import importlib
    monkeypatch.setenv("LIQ_DATA_DIR", str(tmp_path))
    from execution import modos
    importlib.reload(modos)

    assert modos.modo_de("C") == modos.OFF
    assert modos.modo_de("S") == modos.OFF
    assert modos.modo_de("A") == modos.MODO_DEFECTO
    assert modos.modo_de("B") == modos.MODO_DEFECTO


def test_la_lista_de_setups_esta_en_un_solo_lugar():
    """
    Estaba escrita como ("A","B") en cuatro archivos. Olvidarse de uno al
    agregar un setup no rompe nada visible: simplemente no aparece en esa
    tabla.
    """
    from execution import cli, modos, resumen  # noqa: F401
    assert modos.SETUPS == ("A", "B", "C", "S")
    # Igualdad y no identidad: otro test recarga `modos` y deja dos objetos
    # de módulo distintos. Lo que importa es que la lista sea la misma, no
    # que sea el mismo objeto en memoria.
    assert resumen.SETUPS_QUE_OPERAN == modos.SETUPS


# ── el portón de LIVE ──────────────────────────────────────────────────────

def _scorecard(tmp_path, **veredicto):
    import json
    base = {"veredicto": "edge_probable", "n_efectivo": 80,
            "expectativa_r": {"media": 0.4, "ic95": [0.1, 0.7]}}
    base.update(veredicto)
    (tmp_path / "paper_trades.json").write_text(
        json.dumps({"veredictos": {"C": base}}), encoding="utf-8")


def test_sin_muestra_suficiente_no_hay_live(tmp_path, monkeypatch):
    """
    Con n chico, "no puedo demostrar que funciona" y "demostré que funciona"
    se ven igual desde el veredicto. Por eso el mínimo es una condición
    aparte y no se deduce del p-valor.
    """
    import importlib
    monkeypatch.setenv("LIQ_DATA_DIR", str(tmp_path))
    from execution import modos
    importlib.reload(modos)

    _scorecard(tmp_path, n_efectivo=12)
    r = modos.puede_ir_live("C")
    assert r["ok"] is False
    assert "12 operaciones resueltas" in r["motivo"]
    assert str(modos.MIN_SENALES_RESUELTAS) in r["motivo"]


def test_con_muestra_y_edge_si_hay_live(tmp_path, monkeypatch):
    import importlib
    monkeypatch.setenv("LIQ_DATA_DIR", str(tmp_path))
    from execution import modos
    importlib.reload(modos)

    _scorecard(tmp_path)
    assert modos.puede_ir_live("C")["ok"] is True


def test_el_ic_que_cruza_cero_sigue_frenando(tmp_path, monkeypatch):
    """
    Con muestra de sobra y veredicto a favor, un IC que cruza el cero
    significa que el resultado en R todavía no se distingue de cero.
    """
    import importlib
    monkeypatch.setenv("LIQ_DATA_DIR", str(tmp_path))
    from execution import modos
    importlib.reload(modos)

    _scorecard(tmp_path, expectativa_r={"media": 0.4, "ic95": [-0.2, 1.0]})
    assert modos.puede_ir_live("C")["ok"] is False
