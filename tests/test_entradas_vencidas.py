"""
Tarea de vencimiento independiente del ciclo: cancela entradas límite de más de 4 h aunque el ciclo falle.
"""
import importlib
import json
import subprocess
import sys
import textwrap
import time
from datetime import datetime, timedelta, timezone

import pytest

from tests.test_bot import datos_aislados  # noqa: F401  (fixture)


def _ts(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def seg(datos_aislados):  # noqa: F811
    from execution import bloqueo, seguimiento
    importlib.reload(bloqueo)
    importlib.reload(seguimiento)
    return seguimiento


def _escribir(dir_, trades):
    (dir_ / "bot_trades.json").write_text(json.dumps({"trades": trades}), encoding="utf-8")


def _leer(dir_):
    return json.loads((dir_ / "bot_trades.json").read_text(encoding="utf-8"))["trades"]


def _trade(horas, estado="colocada", modo="LIVE", symbol="ETHUSDT"):
    return {"symbol": symbol, "setup": "A", "side": "short", "modo": modo, "estado": estado,
            "order_link_id": f"x-{symbol}-{horas}", "abierto_at": _ts(datetime.now(timezone.utc) - timedelta(hours=horas))}


class FakeBybit:
    def __init__(self, posiciones=None, cancela_ok=True, pos_ok=True):
        self.posiciones_ = posiciones or {}
        self.cancela_ok, self.pos_ok = cancela_ok, pos_ok
        self.cancelaciones = []

    def posiciones(self, symbol):
        if not self.pos_ok:
            return {"ok": False, "motivo": "timeout"}
        return {"ok": True, "result": {"list": [{"size": str(self.posiciones_.get(symbol, 0))}]}}

    def post(self, path, body):
        assert path == "/v5/order/cancel"
        self.cancelaciones.append(body["orderLinkId"])
        return {"ok": self.cancela_ok, "motivo": None if self.cancela_ok else "order not exists"}


@pytest.fixture
def bybit(monkeypatch):
    from signals import bybit_auth
    fake = FakeBybit()
    monkeypatch.setattr(bybit_auth, "posiciones", fake.posiciones)
    monkeypatch.setattr(bybit_auth, "post", fake.post)
    return fake


def test_cancela_la_entrada_de_mas_de_4_horas(seg, datos_aislados, bybit):
    _escribir(datos_aislados, [_trade(5.0)])
    out = seg.cancelar_entradas_vencidas()
    assert len(out) == 1 and bybit.cancelaciones
    t = _leer(datos_aislados)[0]
    assert t["estado"] == "cancelado" and t["r_multiple"] is None and "no se llenó en 4 h" in t["motivo_cierre"]


def test_no_toca_las_que_todavia_valen(seg, datos_aislados, bybit):
    _escribir(datos_aislados, [_trade(3.9)])
    assert seg.cancelar_entradas_vencidas() == [] and not bybit.cancelaciones
    assert _leer(datos_aislados)[0]["estado"] == "colocada"


def test_funciona_con_el_bot_frenado_y_sin_ciclo(seg, datos_aislados, bybit):
    """No depende del freno ni de las pausas: ése es el punto."""
    from execution import kill_switch
    kill_switch.disparar("posición sin stop")
    _escribir(datos_aislados, [_trade(47.0)])
    assert len(seg.cancelar_entradas_vencidas()) == 1


def test_solo_toca_trades_live_pendientes(seg, datos_aislados, bybit):
    _escribir(datos_aislados, [_trade(9, estado="abierto"), _trade(9, modo="VIRTUAL", estado="abierto_paper"),
                               _trade(9, estado="cerrado"), _trade(9, estado="cancelado")])
    assert seg.cancelar_entradas_vencidas() == [] and not bybit.cancelaciones


def test_con_posicion_abierta_no_cancela_ni_marca(seg, datos_aislados, bybit):
    """Una orden llenada (o a medias) deja una posición: cancelar y marcar 'cancelado' la escondería."""
    bybit.posiciones_ = {"ETHUSDT": 1.5}
    _escribir(datos_aislados, [_trade(6.0)])
    assert seg.cancelar_entradas_vencidas() == [] and not bybit.cancelaciones
    assert _leer(datos_aislados)[0]["estado"] == "colocada"


def test_si_bybit_no_confirma_no_inventa_la_cancelacion(seg, datos_aislados, bybit):
    bybit.cancela_ok = False
    _escribir(datos_aislados, [_trade(6.0)])
    assert seg.cancelar_entradas_vencidas() == []
    assert _leer(datos_aislados)[0]["estado"] == "colocada"      # el seguimiento del ciclo preguntará qué pasó


def test_si_no_puede_consultar_posiciones_no_cancela(seg, datos_aislados, bybit):
    bybit.pos_ok = False
    _escribir(datos_aislados, [_trade(6.0)])
    assert seg.cancelar_entradas_vencidas() == [] and not bybit.cancelaciones


def test_un_error_en_un_trade_no_corta_a_los_demas(seg, datos_aislados, monkeypatch, bybit):
    llamadas = []
    original = seg._cancelar_orden

    def rota(t):
        llamadas.append(t["symbol"])
        if t["symbol"] == "BTCUSDT":
            raise RuntimeError("boom")
        return original(t)
    monkeypatch.setattr(seg, "_cancelar_orden", rota)
    _escribir(datos_aislados, [_trade(6.0, symbol="BTCUSDT"), _trade(6.0, symbol="ETHUSDT")])
    out = seg.cancelar_entradas_vencidas()
    assert [c["symbol"] for c in out] == ["ETHUSDT"] and llamadas == ["BTCUSDT", "ETHUSDT"]


def test_el_comando_cli_cancela_y_avisa(seg, datos_aislados, bybit, monkeypatch, capsys):
    from execution import avisos, cli
    enviados = []
    monkeypatch.setattr(avisos, "alarma", lambda t, c: enviados.append((t, c)) or True)
    _escribir(datos_aislados, [_trade(6.0)])
    assert cli.main(["vencidas"]) == 0
    assert enviados and "ETHUSDT" in enviados[0][1]
    assert json.loads(capsys.readouterr().out)["canceladas"][0]["symbol"] == "ETHUSDT"


def test_el_candado_hace_que_corran_de_a_uno(datos_aislados):
    """Un proceso aparte lo tiene tomado: el otro espera y, si no se libera, desiste (no se cuelga)."""
    from execution import bloqueo
    importlib.reload(bloqueo)
    codigo = textwrap.dedent(f"""
        import os, sys, time
        os.environ["LIQ_DATA_DIR"] = {str(datos_aislados)!r}
        sys.path.insert(0, {str(__import__('pathlib').Path(__file__).resolve().parents[1])!r})
        from execution import bloqueo
        with bloqueo.exclusivo(esperar_seg=5):
            print("tomado", flush=True)
            time.sleep(4)
    """)
    hijo = subprocess.Popen([sys.executable, "-c", codigo], stdout=subprocess.PIPE, text=True)
    assert hijo.stdout.readline().strip() == "tomado"
    t0 = time.monotonic()
    with pytest.raises(bloqueo.SinCandado):
        with bloqueo.exclusivo(esperar_seg=1):
            pass
    assert 0.9 < time.monotonic() - t0 < 3.5
    hijo.wait(timeout=10)
    with bloqueo.exclusivo(esperar_seg=2):              # ya liberado
        pass


def test_el_ciclo_se_saltea_si_no_consigue_el_candado(datos_aislados, monkeypatch):
    from execution import bloqueo, cli
    from contextlib import contextmanager

    @contextmanager
    def ocupado(**kw):
        raise bloqueo.SinCandado("ocupado")
        yield
    monkeypatch.setattr(bloqueo, "exclusivo", ocupado)
    assert cli.main(["ciclo"]) == 1
