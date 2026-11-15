"""El vigía avisa una vez al caerse el ciclo y una vez al recuperarse."""
import json
from datetime import datetime, timedelta, timezone

from execution import vigia

AHORA = datetime(2026, 11, 13, 12, 0, tzinfo=timezone.utc)


def _estado(d, hace_min):
    t = (AHORA - timedelta(minutes=hace_min)).isoformat()
    (d / "bot_status.json").write_text(json.dumps({"ultima_corrida": {"at": t}}), encoding="utf-8")


def _rev(d, enviados):
    return vigia.revisar(ahora=AHORA, data_dir=d, enviar=lambda t, c: enviados.append(t))


def test_ciclo_al_dia_no_avisa(tmp_path):
    _estado(tmp_path, 10)
    env = []
    r = _rev(tmp_path, env)
    assert r["accion"] == "nada" and not r["caido"] and env == []


def test_caida_avisa_una_sola_vez(tmp_path):
    _estado(tmp_path, 50)
    env = []
    assert _rev(tmp_path, env)["accion"] == "aviso_caida"
    assert _rev(tmp_path, env)["accion"] == "nada"
    assert len(env) == 1


def test_recuperacion_avisa_y_rearma(tmp_path):
    _estado(tmp_path, 50)
    env = []
    _rev(tmp_path, env)
    _estado(tmp_path, 3)
    assert _rev(tmp_path, env)["accion"] == "aviso_recuperado"
    _estado(tmp_path, 60)
    assert _rev(tmp_path, env)["accion"] == "aviso_caida"
    assert len(env) == 3


def test_sin_archivo_de_estado_cuenta_como_caido(tmp_path):
    env = []
    r = _rev(tmp_path, env)
    assert r["caido"] and r["accion"] == "aviso_caida"


def test_usa_la_fecha_del_archivo_si_no_hay_latido(tmp_path):
    (tmp_path / "bot_status.json").write_text("{}", encoding="utf-8")
    assert vigia.ultimo_latido(tmp_path) is not None


def test_estado_del_vigia_ilegible_no_rompe(tmp_path):
    _estado(tmp_path, 5)
    (tmp_path / "bot_vigia.json").write_text("{basura", encoding="utf-8")
    assert _rev(tmp_path, [])["accion"] == "nada"


def test_series_de_la_cuenta_sale_del_historial(tmp_path, monkeypatch):
    from execution import pausas, reporte
    monkeypatch.setattr(pausas, "HISTORIAL_PATH", tmp_path / "h.jsonl")
    (tmp_path / "h.jsonl").write_text(
        '{"ts": "2026-11-12T14:31:04Z", "equity_total": 174500.45, "usdt": 49585.29}\n'
        '{"ts": "2026-11-12T15:31:03Z", "equity_total": 172804.09, "usdt": 49590.1}\n', encoding="utf-8")
    c = reporte.series()["cuenta"]
    assert [x["usdt"] for x in c] == [49585.29, 49590.1] and c[1]["equity_total"] == 172804.09


# --- Huecos de actividad (la máquina estuvo parada) -------------------------------------------------------------

def test_un_hueco_largo_entre_corridas_avisa_que_la_maquina_estuvo_parada(tmp_path):
    _estado(tmp_path, 5)                                                       # el bot acaba de volver
    (tmp_path / "bot_vigia.json").write_text(json.dumps(
        {"caido": False, "revisado_at": (AHORA - timedelta(hours=13, minutes=11)).isoformat(timespec="seconds")}), encoding="utf-8")
    env = []
    r = vigia.revisar(ahora=AHORA, data_dir=tmp_path, enviar=lambda t, c: env.append((t, c)))
    assert r["accion"] == "aviso_hueco" and r["hueco_min"] == 791
    assert len(env) == 1 and "hueco" in env[0][0].lower() and "13.2 h" in env[0][1] and "suspend" in env[0][1]


def test_tras_un_hueco_no_se_dispara_ademas_el_aviso_de_bot_caido(tmp_path):
    _estado(tmp_path, 800)                                                     # el último ciclo es de hace 13 h
    (tmp_path / "bot_vigia.json").write_text(json.dumps(
        {"caido": False, "revisado_at": (AHORA - timedelta(hours=13)).isoformat(timespec="seconds")}), encoding="utf-8")
    env = []
    r = vigia.revisar(ahora=AHORA, data_dir=tmp_path, enviar=lambda t, c: env.append(t))
    assert env == ["Hubo un hueco de actividad"] and r["caido"] is False       # el próximo ciclo lo dirá si sigue caído
    # y si diez minutos después el bot sigue sin correr, ahí sí avisa
    (tmp_path / "bot_vigia.json").write_text(json.dumps(
        {"caido": False, "revisado_at": (AHORA - timedelta(minutes=10)).isoformat(timespec="seconds")}), encoding="utf-8")
    r2 = vigia.revisar(ahora=AHORA, data_dir=tmp_path, enviar=lambda t, c: env.append(t))
    assert r2["accion"] == "aviso_caida"


def test_las_corridas_normales_cada_10_minutos_no_son_un_hueco(tmp_path):
    _estado(tmp_path, 5)
    (tmp_path / "bot_vigia.json").write_text(json.dumps(
        {"caido": False, "revisado_at": (AHORA - timedelta(minutes=10)).isoformat(timespec="seconds")}), encoding="utf-8")
    r = vigia.revisar(ahora=AHORA, data_dir=tmp_path, enviar=lambda t, c: None)
    assert r["accion"] == "nada" and r["hueco_min"] is None
