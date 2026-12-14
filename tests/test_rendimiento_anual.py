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
    assert r["anual_pct"] == 38.2              # 1661,42/49585,29 = 3,3506 % -> x365/32; valor exacto, no un rango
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


def test_muestra_corta_por_dias_aunque_haya_muchas_operaciones():
    # 40 días y 120 operaciones: corta SOLO por la ventana (la rama `dias < 90`)
    r = reporte.rendimiento_anual([_t("2026-11-03T12:00:00Z")] * 120, 1000.0, 50000.0, AHORA)
    assert r["dias"] == 40.0 and r["muestra_corta"] is True


def test_muestra_corta_por_cantidad_aunque_la_ventana_sea_larga():
    # 200 días y 50 operaciones: corta SOLO por la cantidad (la rama `n < 100`)
    r = reporte.rendimiento_anual([_t("2026-05-27T12:00:00Z")] * 50, 1000.0, 50000.0, AHORA)
    assert r["dias"] >= 200 and r["muestra_corta"] is True


def test_borde_de_30_dias():
    justo = reporte.rendimiento_anual([_t("2026-11-13T12:00:00Z")], 500.0, 50000.0, AHORA)       # exactamente 30,0 días
    assert justo["dias"] == 30.0 and justo["disponible"] is True and justo["anual_pct"] is not None
    antes = reporte.rendimiento_anual([_t("2026-11-13T12:01:00Z")], 500.0, 50000.0, AHORA)      # 29,999 días
    assert antes["disponible"] is False and antes["anual_pct"] is None


def test_base_del_historial_en_el_momento_del_primer_trade():
    filas = [
        {"ts": "2026-10-01T00:00:00Z", "usdt": 40000.0},
        {"ts": "2026-11-11T13:00:00Z", "usdt": 50000.0},   # la primera posterior al primer trade
        {"ts": "2026-12-01T00:00:00Z", "usdt": 60000.0},
    ]
    r = reporte.rendimiento_anual([_t("2026-11-11T12:00:00Z")], 1000.0, None, AHORA, filas)
    assert r["base_usd"] == 50000.0 and r["base_ts"] == "2026-11-11T13:00:00Z"


def test_historial_posterior_al_primer_trade_usa_su_primera_fila():
    filas = [{"ts": "2026-11-12T14:31:04Z", "usdt": 49585.29}, {"ts": "2026-11-12T15:31:03Z", "usdt": 49585.29}]
    r = reporte.rendimiento_anual([_t("2026-10-24T12:00:00Z")], 1000.0, None, AHORA, filas)
    assert r["base_usd"] == 49585.29 and r["base_ts"] == "2026-11-12T14:31:04Z"


def test_filas_sin_saldo_se_saltean_y_sin_ninguna_devuelve_none():
    filas = [{"ts": "2026-11-12T00:00:00Z", "usdt": 0}, {"ts": "2026-11-13T00:00:00Z"}]
    assert reporte.rendimiento_anual([_t("2026-11-01T00:00:00Z")], 10.0, None, AHORA, filas) is None
