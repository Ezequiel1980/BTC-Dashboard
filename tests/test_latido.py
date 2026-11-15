import logging

import pytest

from execution import cli, latido

URL = "https://hc-ping.example/ABC-SECRETA-123"


class R:
    def __init__(self, code=200):
        self.status_code = code


def test_sin_url_no_hace_nada(monkeypatch):
    monkeypatch.delenv(latido.VARIABLE, raising=False)
    import requests
    monkeypatch.setattr(requests, "get", lambda *a, **k: pytest.fail("no debía llamar"))
    assert latido.ping() is False


def test_con_url_hace_el_ping(monkeypatch):
    import requests
    llamadas = []
    monkeypatch.setenv(latido.VARIABLE, URL)
    monkeypatch.setattr(requests, "get", lambda u, timeout: llamadas.append((u, timeout)) or R())
    assert latido.ping() is True and llamadas == [(URL, latido.TIMEOUT_SEG)]


def test_la_url_nunca_aparece_en_los_logs(monkeypatch, caplog):
    import requests
    monkeypatch.setenv(latido.VARIABLE, URL)

    def boom(u, timeout):
        raise requests.ConnectionError(f"HTTPSConnectionPool: Max retries exceeded with url: {u}")
    monkeypatch.setattr(requests, "get", boom)
    with caplog.at_level(logging.DEBUG):
        assert latido.ping() is False
        monkeypatch.setattr(requests, "get", lambda u, timeout: R(500))
        assert latido.ping() is False
    assert "ABC-SECRETA" not in caplog.text and "hc-ping" not in caplog.text
    assert "ConnectionError" in caplog.text


def test_el_ciclo_manda_el_latido_solo_si_termino(monkeypatch):
    from execution import bloqueo, ciclo
    from contextlib import contextmanager
    vistos = []
    monkeypatch.setattr(latido, "ping", lambda: vistos.append("ping"))

    @contextmanager
    def libre(**kw):
        yield
    monkeypatch.setattr(bloqueo, "exclusivo", libre)
    monkeypatch.setattr(ciclo, "correr", lambda **k: {"ejecutado": True})
    assert cli.main(["ciclo"]) == 0 and vistos == ["ping"]

    vistos.clear()

    def falla(**k):
        raise RuntimeError("x")
    monkeypatch.setattr(ciclo, "correr", falla)
    with pytest.raises(RuntimeError):
        cli.main(["ciclo"])
    assert vistos == []


def test_el_repo_no_contiene_la_url():
    import pathlib, re
    raiz = pathlib.Path(__file__).resolve().parents[1]
    for ext in ("*.py", "*.sh", "*.md"):
        for f in list(raiz.glob(ext)) + list((raiz / "execution").glob(ext)) + list((raiz / "docs").glob(ext)):
            assert not re.search(r"hc-ping\.com/[0-9a-f-]{8,}", f.read_text(encoding="utf-8", errors="ignore")), f
