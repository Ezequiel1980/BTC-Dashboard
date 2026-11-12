"""recalcular_r.py: convierte los simulados a R neto, no toca los reales y no se aplica dos veces."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import recalcular_r as RR  # noqa: E402


def _trade(modo, r, motivo="stop", entry=100.0, stop=99.0, **extra):
    return dict({"modo": modo, "estado": "cerrado", "r_multiple": r, "motivo_cierre": motivo,
                 "entry": entry, "stop": stop}, **extra)


def _archivo(tmp_path, trades):
    p = tmp_path / "bot_trades.json"
    p.write_text(json.dumps(trades))
    return p


def test_convierte_los_simulados_y_no_toca_los_reales(tmp_path):
    p = _archivo(tmp_path, [_trade("VIRTUAL", -1.0), _trade("LIVE", -1.2), _trade("PAPER", 3.0, "objetivo")])
    n, antes, despues = RR.procesar(p, None, RR._convertir_bot, aplicar=True)
    t = json.loads(p.read_text())
    assert n == 2
    assert t[0]["r_bruto"] == -1.0 and t[0]["r_multiple"] == pytest.approx(-1.0 - 0.075 - 0.03, abs=1e-3)
    assert t[1]["r_multiple"] == -1.2 and "r_definicion" not in t[1]               # el real, intacto
    assert t[2]["r_multiple"] == pytest.approx(3.0 - 0.075, abs=1e-3)               # objetivo: sin deslizamiento
    assert despues < antes


def test_el_simulacro_no_escribe_nada(tmp_path):
    p = _archivo(tmp_path, [_trade("VIRTUAL", -1.0)])
    original = p.read_text()
    n, _, _ = RR.procesar(p, None, RR._convertir_bot, aplicar=False)
    assert n == 1 and p.read_text() == original
    assert not list(tmp_path.glob("*.bak-r-*"))


def test_aplicar_hace_backup_y_no_se_puede_aplicar_dos_veces(tmp_path):
    p = _archivo(tmp_path, [_trade("VIRTUAL", -1.0)])
    RR.procesar(p, None, RR._convertir_bot, aplicar=True)
    una_vez = json.loads(p.read_text())[0]["r_multiple"]
    assert len(list(tmp_path.glob("*.bak-r-*"))) == 1
    n, _, _ = RR.procesar(p, None, RR._convertir_bot, aplicar=True)
    assert n == 0 and json.loads(p.read_text())[0]["r_multiple"] == una_vez


def test_un_break_even_sin_stop_original_no_se_inventa(tmp_path):
    p = _archivo(tmp_path, [_trade("VIRTUAL", 1.0, "break-even después de TP1", entry=100.0, stop=100.0)])
    RR.procesar(p, None, RR._convertir_bot, aplicar=True)
    t = json.loads(p.read_text())[0]
    assert t["r_multiple"] == 1.0 and t["r_definicion"] == "bruto_sin_stop_original"


def test_usa_el_stop_inicial_si_el_stop_ya_se_movio(tmp_path):
    p = _archivo(tmp_path, [_trade("VIRTUAL", 1.0, "break-even después de TP1", entry=100.0, stop=100.0,
                                   stop_inicial=99.0)])
    RR.procesar(p, None, RR._convertir_bot, aplicar=True)
    t = json.loads(p.read_text())[0]
    assert t["r_multiple"] == pytest.approx(1.0 - 0.075, abs=1e-3)               # BE: sin deslizamiento


def test_acepta_el_formato_con_clave_trades(tmp_path):
    p = tmp_path / "bot_trades.json"
    p.write_text(json.dumps({"trades": [_trade("VIRTUAL", -1.0)]}))
    n, _, _ = RR.procesar(p, "trades", RR._convertir_bot, aplicar=True)
    assert n == 1 and json.loads(p.read_text())["trades"][0]["r_definicion"] == "neto"


def test_convierte_el_paper_ab(tmp_path):
    p = tmp_path / "paper_state.json"
    p.write_text(json.dumps({"closed_trades": [
        {"setup": "A", "entry_price": 100.0, "stop": 99.0, "exit_reason": "stop", "r_multiple": -1.0},
        {"setup": "B", "entry_price": 100.0, "stop": 99.0, "exit_reason": "stop", "t1_hit": True, "r_multiple": 0.5},
    ]}))
    n, _, _ = RR.procesar(p, "closed_trades", RR._convertir_paper, aplicar=True)
    t = json.loads(p.read_text())["closed_trades"]
    assert n == 2
    assert t[0]["r_multiple"] == pytest.approx(-1.0 - 0.075 - 0.03, abs=1e-3)
    assert t[1]["r_multiple"] == pytest.approx(0.5 - 0.075 - 0.015, abs=1e-3)      # sólo la mitad desliza


def test_los_abiertos_y_los_sin_r_no_se_tocan(tmp_path):
    abierto = dict(_trade("VIRTUAL", None), estado="abierto")
    sin_r = _trade("VIRTUAL", None)
    p = _archivo(tmp_path, [abierto, sin_r])
    n, _, _ = RR.procesar(p, None, RR._convertir_bot, aplicar=True)
    assert n == 0
