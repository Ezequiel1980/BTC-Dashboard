"""Ritmo anual aritmético del bot (tarjeta «P&L de operaciones reales»)."""
from datetime import datetime, timezone

from execution import reporte

AHORA = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


def _t(abierto, r=1.0, estado="cerrado"):
    return {"abierto_at": abierto, "estado": estado, "r_multiple": r}


def test_anualiza_linealmente_con_la_ventana_medida():
    # 32 días, +1661 sobre 49585 -> 3,35 % -> x365/32
    trades = [_t("2026-11-11T12:00:00Z")] * 81
    r = reporte.rendimiento_anual(trades, 1661.42, 49585.29, AHORA)
    assert r["disponible"] is True
    assert r["dias"] == 32.0
    assert r["n"] == 81
    assert r["pct_periodo"] == 3.35
    assert r["anual_pct"] == round(3.35 * 365 / 32, 1) or abs(r["anual_pct"] - 38.2) < 0.2
    assert r["muestra_corta"] is True          # < 90 días y < 100 operaciones


def test_no_se_muestra_antes_de_30_dias():
    r = reporte.rendimiento_anual([_t("2026-12-01T00:00:00Z")], 500.0, 50000.0, AHORA)
    assert r["disponible"] is False and r["anual_pct"] is None


def test_muestra_larga_no_se_marca_corta():
    trades = [_t("2026-08-01T00:00:00Z")] * 120
    assert reporte.rendimiento_anual(trades, 1000.0, 50000.0, AHORA)["muestra_corta"] is False


def test_sin_base_o_sin_operaciones_devuelve_none():
    assert reporte.rendimiento_anual([_t("2026-11-01T00:00:00Z")], 10.0, None, AHORA) is None
    assert reporte.rendimiento_anual([], 0.0, 50000.0, AHORA) is None
    assert reporte.rendimiento_anual([_t("2026-11-01T00:00:00Z", estado="abierto")], 0.0, 50000.0, AHORA) is None


def test_perdida_da_anual_negativo():
    r = reporte.rendimiento_anual([_t("2026-10-01T00:00:00Z")] * 10, -1000.0, 50000.0, AHORA)
    assert r["anual_pct"] < 0
