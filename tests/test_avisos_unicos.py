"""
El aviso de pausa por pérdida se manda UNA vez por episodio, no en cada ciclo (2026-11-19: llegaban ~96 mensajes iguales por día).
No toca cuándo el bot pausa ni qué bloquea: sólo si se repite el mensaje.
"""
import importlib

import pytest

from tests.test_bot import datos_aislados  # noqa: F401  (fixture: cada test usa un directorio de datos vacío)


@pytest.fixture
def avisos(datos_aislados, monkeypatch):  # noqa: F811
    from execution import avisos as a
    importlib.reload(a)
    enviados = []
    monkeypatch.setattr(a, "_mandar", lambda texto: enviados.append(texto) or True)
    a.enviados = enviados
    return a


def _pausa(r=-6.20, capital=49695.14, motivos=None):
    return {
        "pausado": True, "capital_bot": capital, "maximo_capital": 50169.18, "pnl_dia_pct": -0.685,
        "pnl_semana_pct": 0.221, "drawdown_pct": 1.352,
        "motivos": motivos or [f"pérdida diaria {r}R (tope -3.0R): se rearma al cambiar el día"],
    }


def test_la_misma_pausa_avisa_una_sola_vez_aunque_cambien_los_numeros(avisos):
    assert avisos.pausa_por_perdida_una_vez(_pausa(-6.20)) is True
    for r, cap in ((-6.20, 49695.14), (-6.80, 49500.0), (-7.5, 49100.0)):       # el ciclo la re-detecta cada 15 min
        assert avisos.pausa_por_perdida_una_vez(_pausa(r, cap)) is False
    assert len(avisos.enviados) == 1


def test_si_cambia_la_causa_vuelve_a_avisar(avisos):
    avisos.pausa_por_perdida_una_vez(_pausa())
    otra = _pausa(motivos=["pérdida diaria -6.20R (tope -3.0R): se rearma al cambiar el día",
                           "pérdida semanal -8.40R (tope -8.0R): se rearma el lunes"])
    assert avisos.pausa_por_perdida_una_vez(otra) is True          # un motivo nuevo es información nueva
    assert avisos.pausa_por_perdida_una_vez(otra) is False
    assert len(avisos.enviados) == 2


def test_levantada_la_pausa_el_proximo_episodio_avisa(avisos):
    avisos.pausa_por_perdida_una_vez(_pausa())
    avisos.olvidar_aviso("pausa")                                  # el ciclo lo llama cuando ya no está pausado
    assert avisos.pausa_por_perdida_una_vez(_pausa(-3.4)) is True
    assert len(avisos.enviados) == 2


def test_si_telegram_falla_se_reintenta_y_no_se_pierde_el_aviso(datos_aislados, monkeypatch):  # noqa: F811
    from execution import avisos as a
    importlib.reload(a)
    intentos = []
    monkeypatch.setattr(a, "_mandar", lambda texto: intentos.append(texto) or False)       # caído / sin configurar
    assert a.pausa_por_perdida_una_vez(_pausa()) is False
    assert a.pausa_por_perdida_una_vez(_pausa()) is False
    assert len(intentos) == 2                                       # no se dio por avisado
    monkeypatch.setattr(a, "_mandar", lambda texto: intentos.append(texto) or True)         # vuelve Telegram
    assert a.pausa_por_perdida_una_vez(_pausa()) is True
    assert a.pausa_por_perdida_una_vez(_pausa()) is False


def test_olvidar_sin_nada_que_olvidar_no_escribe_archivo(avisos, datos_aislados):  # noqa: F811
    avisos.olvidar_aviso("pausa")
    assert not (datos_aislados / "bot_avisos_unicos.json").exists()


def test_el_estado_dañado_no_rompe_el_ciclo(avisos, datos_aislados):  # noqa: F811
    (datos_aislados / "bot_avisos_unicos.json").write_text("{esto no es json", encoding="utf-8")
    assert avisos.pausa_por_perdida_una_vez(_pausa()) is True      # parte de cero: como mucho avisa una vez de más
    assert avisos.pausa_por_perdida_una_vez(_pausa()) is False


def test_el_mensaje_en_si_no_cambia(avisos):
    avisos.pausa_por_perdida_una_vez(_pausa())
    assert "Entradas pausadas" in avisos.enviados[0] and "SE LEVANTA SOLA" in avisos.enviados[0]
