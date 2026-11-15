"""
Config v8: la pérdida diaria (3R) y la semanal (8R) son PAUSAS que se rearman solas, no frenos manuales.
El kill switch sigue frenando por lo que el bot no sabe de sí mismo (posición desconocida / sin stop, feed, errores).
"""
import importlib
import json
from datetime import datetime, timedelta, timezone

import pytest

from tests.test_bot import datos_aislados  # noqa: F401  (fixture)


def _ts(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _trades(dir_, *pares):
    """pares de (hora de cierre, R)."""
    (dir_ / "bot_trades.json").write_text(json.dumps({"trades": [
        {"estado": "cerrado", "modo": "LIVE", "r_multiple": r, "cerrado_at": _ts(t)} for t, r in pares
    ]}), encoding="utf-8")


@pytest.fixture
def pausas(datos_aislados):  # noqa: F811
    from execution import pausas as p
    importlib.reload(p)
    return p


def _ahora_operativo():
    """Un instante bien adentro del día operativo en curso (≥ 1 h después de su inicio), para no cruzar el corte."""
    from execution import modos
    ahora = datetime.now(timezone.utc)
    inicio = modos.inicio_del_dia(ahora)
    return max(ahora, inicio + timedelta(hours=1)), inicio


def test_tres_stops_en_el_dia_pausan_y_no_frenan(datos_aislados, pausas):
    from execution import kill_switch
    ahora, inicio = _ahora_operativo()
    _trades(datos_aislados, *[(inicio + timedelta(minutes=10 + i), -1.2) for i in range(3)])
    kill_switch.revisar(reconciliar=False, feed_edad_seg=1)
    assert not kill_switch.activo(), "la pérdida diaria ya no frena el bot"
    r = pausas.revisar(50000.0, 49000.0)
    assert r["pausado"] and any("pérdida diaria" in m for m in r["motivos"])
    assert r["r_hoy"] == pytest.approx(-3.6)


def test_la_pausa_diaria_se_rearma_sola_al_cambiar_el_dia(datos_aislados, pausas, monkeypatch):
    from execution import modos
    ahora, inicio = _ahora_operativo()
    ayer = inicio - timedelta(hours=2)                    # cerraron antes del corte: es de ayer
    _trades(datos_aislados, *[(ayer - timedelta(minutes=i), -1.2) for i in range(3)])
    r = pausas.revisar(50000.0, 49000.0)
    assert not any("diaria" in m and "R" in m.split("(")[0] for m in r["motivos"]), r
    assert r["r_hoy"] == 0.0
    assert modos.inicio_del_dia(ahora) == inicio


def test_la_semana_es_de_calendario_y_se_rearma_el_lunes(datos_aislados, pausas):
    from execution import modos
    ahora = datetime.now(timezone.utc)
    lunes = modos.inicio_de_semana(ahora)
    assert lunes <= ahora and (ahora - lunes) < timedelta(days=7)
    assert lunes.astimezone(__import__("zoneinfo").ZoneInfo(modos.TZ_OPERATIVA)).weekday() == 0
    assert modos.inicio_de_semana(lunes) == lunes                          # el instante exacto del corte ya es la semana nueva
    assert modos.inicio_de_semana(lunes - timedelta(seconds=1)) == lunes - timedelta(days=7)

    # 9 R perdidos la semana pasada no pausan esta semana; 9 R de esta semana sí
    _trades(datos_aislados, *[(lunes - timedelta(hours=1 + i), -3.0) for i in range(3)])
    assert not pausas.revisar(50000.0, 49000.0)["pausado"]
    _trades(datos_aislados, *[(lunes + timedelta(seconds=1 + i), -3.0) for i in range(3)])
    r = pausas.revisar(50000.0, 49000.0)
    assert r["pausado"] and any("semanal" in m and "lunes" in m for m in r["motivos"])


def test_sin_capital_igual_pausa_por_r(datos_aislados, pausas):
    ahora, inicio = _ahora_operativo()
    _trades(datos_aislados, *[(inicio + timedelta(minutes=5 + i), -1.2) for i in range(3)])
    r = pausas.revisar(None)
    assert r["pausado"] and r["sin_evaluar"]


def test_las_virtuales_no_pausan(datos_aislados, pausas):
    ahora, inicio = _ahora_operativo()
    (datos_aislados / "bot_trades.json").write_text(json.dumps({"trades": [
        {"estado": "cerrado", "modo": "VIRTUAL", "r_multiple": -1.2, "cerrado_at": _ts(inicio + timedelta(minutes=5 + i))}
        for i in range(5)]}), encoding="utf-8")
    assert not pausas.revisar(50000.0, 49000.0)["pausado"]


@pytest.mark.parametrize("disparo", ["feed", "errores"])
def test_el_kill_switch_sigue_frenando_por_lo_que_no_sabe(datos_aislados, disparo):
    from execution import kill_switch
    if disparo == "feed":
        kill_switch.revisar(reconciliar=False, feed_edad_seg=600)
    else:
        for _ in range(kill_switch.MAX_ERRORES_SEGUIDOS):
            kill_switch.registrar_error("x")
    assert kill_switch.activo()


def test_posicion_desconocida_y_sin_stop_siguen_frenando(datos_aislados, monkeypatch):
    from execution import kill_switch
    from signals import reconciliacion
    for tipo in ("huerfana", "sin_proteger"):
        kill_switch.reanudar("test")
        monkeypatch.setattr(reconciliacion, "reconciliar", lambda t=tipo: {
            "ok": False, "desacuerdos": [{"tipo": t, "symbol": "BTCUSDT"}]})
        kill_switch.revisar(reconciliar=True, feed_edad_seg=1)
        assert kill_switch.activo(), tipo


def test_el_kill_switch_ya_no_tiene_topes_de_perdida():
    from execution import kill_switch
    assert not hasattr(kill_switch, "MAX_PERDIDA_DIARIA_R") and "diario_r" not in kill_switch.estado_legible()["topes"]


def test_la_version_de_logica_subio_para_crear_la_config_v8():
    from execution import config_version as cv
    assert int(cv.LOGICA_VERSION) >= 7


def test_publicar_estado_no_depende_de_los_topes_en_r_del_kill_switch(datos_aislados, monkeypatch):
    """El 15/11 20:01 el ciclo real falló con KeyError: 'diario_r' porque publicar_estado seguía leyéndolos del freno."""
    from execution import ciclo
    monkeypatch.setattr(ciclo, "capital_completo", lambda: {})
    monkeypatch.setattr(ciclo, "_composicion", lambda: None)
    try:
        out = ciclo.publicar_estado()
    except KeyError as e:
        pytest.fail(f"publicar_estado depende de una clave que ya no existe: {e}")
    topes = json.loads((datos_aislados / "bot_status.json").read_text(encoding="utf-8"))["topes"]
    assert set(topes["freno_r"]) == {"piso_micro_usd", "feed_seg", "errores"}
    assert topes["pausa_pct"]["diaria_r"] == 3.0 and topes["pausa_pct"]["semanal_r"] == 8.0
