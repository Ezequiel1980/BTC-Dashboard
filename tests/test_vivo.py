"""bot_vivo.json: refresca posiciones y pendientes del panel, sólo lectura, y no publica un [] por un fallo del exchange."""
import json

from execution import reporte, vivo
from signals import bitunix_auth as AA


def _exchange(monkeypatch, ok=True, posiciones=None, pendientes=None, tpsl_ok=True):
    from signals.exchange import bybit_auth
    monkeypatch.setenv("BOT_EXCHANGE", "bitunix")
    monkeypatch.setattr(bybit_auth, "posiciones", lambda *a, **k: {"ok": ok, "result": {"list": []}})
    monkeypatch.setattr(bybit_auth, "ordenes_abiertas", lambda *a, **k: {"ok": True, "result": {"list": []}})
    monkeypatch.setattr(AA, "posiciones", lambda *a, **k: {"ok": True, "posiciones": []})
    monkeypatch.setattr(AA, "tpsl_pendientes", lambda *a, **k: {"ok": tpsl_ok, "ordenes": []})
    monkeypatch.setattr(reporte, "posiciones_vivas", lambda: posiciones if posiciones is not None else [])
    monkeypatch.setattr(reporte, "ordenes_pendientes", lambda: pendientes if pendientes is not None else [])


def test_escribe_las_dos_secciones(monkeypatch, tmp_path):
    _exchange(monkeypatch, posiciones=[{"symbol": "BTCUSDT"}], pendientes=[{"symbol": "BTCUSDT", "tipo": "Stop loss"}])
    r = vivo.publicar(tmp_path)
    assert r["escrito"] and r["posiciones"] == 1 and r["pendientes"] == 1
    d = json.loads((tmp_path / "bot_vivo.json").read_text(encoding="utf-8"))
    assert d["posiciones"][0]["symbol"] == "BTCUSDT" and d["pendientes"][0]["tipo"] == "Stop loss"
    assert d["generado_at"].endswith("Z") and "publico" in d


def test_si_el_exchange_falla_no_escribe_ni_pisa_el_archivo_anterior(monkeypatch, tmp_path):
    (tmp_path / "bot_vivo.json").write_text('{"anterior": true}', encoding="utf-8")
    _exchange(monkeypatch, ok=False)
    assert vivo.publicar(tmp_path)["escrito"] is False
    assert json.loads((tmp_path / "bot_vivo.json").read_text(encoding="utf-8")) == {"anterior": True}


def test_si_falla_la_lista_de_stops_de_bitunix_tampoco_escribe(monkeypatch, tmp_path):
    _exchange(monkeypatch, tpsl_ok=False)
    assert vivo.publicar(tmp_path)["escrito"] is False
    assert not (tmp_path / "bot_vivo.json").exists()


def test_sin_posiciones_publica_listas_vacias_cuando_el_exchange_respondio(monkeypatch, tmp_path):
    _exchange(monkeypatch)
    assert vivo.publicar(tmp_path)["escrito"] is True
    d = json.loads((tmp_path / "bot_vivo.json").read_text(encoding="utf-8"))
    assert d["posiciones"] == [] and d["pendientes"] == []


def test_no_toca_el_estado_del_bot(monkeypatch, tmp_path):
    for n in ("bot_trades.json", "bot_status.json"):
        (tmp_path / n).write_text('{"x": 1}', encoding="utf-8")
    antes = {n: (tmp_path / n).read_bytes() for n in ("bot_trades.json", "bot_status.json")}
    _exchange(monkeypatch)
    vivo.publicar(tmp_path)
    assert antes == {n: (tmp_path / n).read_bytes() for n in antes}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["bot_status.json", "bot_trades.json", "bot_vivo.json"]


def test_pool_de_lee_el_nivel_guardado_y_mide_la_distancia():
    from execution import reporte
    t = {"trazabilidad": {"nivel": 42923.87, "nivel_medido": True}}
    r = reporte._pool_de(t, 44768.2)
    assert r["pool_objetivo"] == 42923.87
    assert r["pool_medido"] is True
    assert r["pool_dist_pct"] == round(100 * (42923.87 - 44768.2) / 44768.2, 3)


def test_pool_de_sin_nivel_no_inventa_nada():
    from execution import reporte
    assert reporte._pool_de({}, 100) == {}
    assert reporte._pool_de({"trazabilidad": {"nivel": None}}, 100) == {}
