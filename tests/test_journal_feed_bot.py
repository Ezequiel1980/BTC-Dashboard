"""
El feed que alimenta al Journal con los trades del bot: sólo lo necesario, sin tocar al bot, y sin pisar el último feed
bueno si el origen falla.
"""

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import journal_feed_bot as F  # noqa: E402

ORIGEN = {
    "actualizado_at": "2026-11-21T12:00:00Z",
    "trades": [
        {"order_link_id": "liqA", "estado": "cerrado", "modo": "LIVE", "symbol": "ETHUSDT", "side": "short", "setup": "A",
         "entry": 1.0, "stop": 2.0, "targets": [0.5], "qty": 5.0, "pnl_usd": 10.0, "r_multiple": 1.5, "riesgo_usd": 7.0,
         "cerrado_at": "2026-11-20T15:10:14Z", "order_id": "ID-SECRETO", "trazabilidad": {"x": 1}, "variantes": {"V1": 1},
         "campo_raro": "no debe salir"},
        {"order_link_id": "liqB", "estado": "cancelado", "modo": "LIVE", "symbol": "BTCUSDT"},
        {"order_link_id": "liqC", "estado": "descartado_prueba", "modo": "PAPER"},
        {"order_link_id": "liqD", "estado": "cerrado", "modo": "VIRTUAL", "symbol": "SOLUSDT", "side": "long"},
    ],
}
AHORA = datetime(2026, 11, 21, 12, 5, 0, tzinfo=timezone.utc)


def test_solo_salen_los_trades_cerrados():
    feed = F.construir(ORIGEN, AHORA)
    assert [t["order_link_id"] for t in feed["trades"]] == ["liqA", "liqD"]
    assert feed["formato"] == 1 and feed["generado_at"] == "2026-11-21T12:05:00Z"
    assert feed["bot_actualizado_at"] == "2026-11-21T12:00:00Z"


def test_no_sale_nada_que_el_journal_no_use():
    t = F.construir(ORIGEN, AHORA)["trades"][0]
    assert set(t) == set(F.CAMPOS)
    for prohibido in ("order_id", "trazabilidad", "variantes", "campo_raro"):
        assert prohibido not in t
    assert "ID-SECRETO" not in json.dumps(F.construir(ORIGEN, AHORA))


def test_un_origen_vacio_o_raro_no_rompe():
    assert F.construir({}, AHORA)["trades"] == []
    assert F.construir({"trades": [None, "x", 3]}, AHORA)["trades"] == []


def test_escribe_atomico_y_legible_por_otros(tmp_path):
    destino = tmp_path / "feed" / "bot_trades_feed.json"
    F.escribir_atomico(destino, F.construir(ORIGEN, AHORA))
    assert json.loads(destino.read_text(encoding="utf-8"))["trades"][0]["order_link_id"] == "liqA"
    assert not list(destino.parent.glob("*.tmp"))
    if os.name == "posix":
        assert destino.stat().st_mode & 0o777 == 0o644


def test_main_genera_el_feed_y_no_toca_el_origen(tmp_path):
    origen = tmp_path / "bot_trades.json"
    origen.write_text(json.dumps(ORIGEN), encoding="utf-8")
    antes = origen.read_bytes()
    salida = tmp_path / "out" / "feed.json"
    assert F.main(["--origen", str(origen), "--salida", str(salida)]) == 0
    assert len(json.loads(salida.read_text(encoding="utf-8"))["trades"]) == 2
    assert origen.read_bytes() == antes


def test_si_el_origen_falla_no_se_pisa_el_ultimo_feed_bueno(tmp_path, capsys):
    salida = tmp_path / "feed.json"
    salida.write_text('{"ultimo": "bueno"}', encoding="utf-8")
    roto = tmp_path / "bot_trades.json"
    roto.write_text("{ no es json", encoding="utf-8")
    assert F.main(["--origen", str(roto), "--salida", str(salida)]) == 1
    assert json.loads(salida.read_text(encoding="utf-8")) == {"ultimo": "bueno"}
    assert "No se toca el feed anterior" in capsys.readouterr().err
    assert F.main(["--origen", str(tmp_path / "no_existe.json"), "--salida", str(salida)]) == 1
    assert json.loads(salida.read_text(encoding="utf-8")) == {"ultimo": "bueno"}


def test_el_feed_lo_entiende_el_journal(tmp_path):
    """El contrato entre los dos lados: lo que escribe este script lo valida el lector del Journal."""
    ruta = Path(__file__).resolve().parents[1] / "trading-journal"
    sys.path.insert(0, str(ruta))
    os.environ.setdefault("JOURNAL_DB_PATH", str(tmp_path / "j.db"))
    try:
        from app import bot_import
    except ImportError:
        import pytest
        pytest.skip("el Journal necesita sus dependencias (fastapi, apscheduler)")
    destino = tmp_path / "feed.json"
    F.escribir_atomico(destino, F.construir(ORIGEN, AHORA))
    feed = bot_import.leer_feed(destino)
    assert feed is not None and len(feed["trades"]) == 2
