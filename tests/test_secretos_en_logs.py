"""El token del bot de Telegram no puede terminar en un log: `requests` lo mete en la URL de sus mensajes de error."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from execution import avisos  # noqa: E402

FALSO = "bot1234567890:AAFakeTokenDePruebaFakeTokenDePrueba12345"


def test_sin_token_oculta_el_token_dentro_de_un_error_de_requests():
    e = RuntimeError(f"HTTPSConnectionPool(host='api.telegram.org'): Max retries exceeded with url: /{FALSO}/sendMessage (Caused by NameResolutionError)")
    limpio = avisos.sin_token(e)
    assert "AAFake" not in limpio and "1234567890" not in limpio and "bot<oculto>" in limpio and "sendMessage" in limpio


def test_sin_token_oculta_el_token_configurado_aunque_no_tenga_el_formato_de_la_url(monkeypatch):
    monkeypatch.setattr(avisos, "TOKEN", "secreto-raro-123")
    assert "secreto-raro-123" not in avisos.sin_token("falló con secreto-raro-123 en el medio")


def test_un_texto_sin_token_queda_igual():
    assert avisos.sin_token("Telegram respondió 500") == "Telegram respondió 500"


def test_mandar_no_escribe_el_token_en_el_log_cuando_falla(monkeypatch, caplog):
    monkeypatch.setattr(avisos, "TOKEN", FALSO.replace("bot", ""))
    monkeypatch.setattr(avisos, "CHAT", "42")

    def falla(*a, **k):
        raise RuntimeError(f"Max retries exceeded with url: /{FALSO}/sendMessage")
    monkeypatch.setattr(avisos.requests, "post", falla)
    with caplog.at_level("WARNING"):
        assert avisos._mandar("hola") is False
    assert "AAFake" not in caplog.text and "no se pudo avisar por Telegram" in caplog.text
