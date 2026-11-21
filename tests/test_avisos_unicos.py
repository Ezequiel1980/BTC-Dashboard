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


def test_aviso_de_cierre_lleva_el_monto(monkeypatch):
    """El aviso de un trade cerrado es un recuadro con el monto en USD junto al R."""
    from execution import avisos
    enviados = []
    monkeypatch.setattr(avisos, "_mandar", lambda t: enviados.append(t) or True)
    avisos.trade_cerrado({"symbol": "ETHUSDT", "setup": "A", "side": "short", "a": "cerrado", "r_multiple": 3.837,
                          "pnl_usd": 211.01, "motivo": "cerrado en el exchange", "entry": 1755.91, "salida": 1716.12})
    avisos.trade_cerrado({"symbol": "BTCUSDT", "setup": "A", "side": "short", "a": "cerrado", "r_multiple": -1.283,
                          "pnl_usd": -70.4431, "motivo": "cerrado en el exchange"})
    a, b = enviados
    assert a.startswith("🟢 <b>ETHUSDT</b> SHORT · Setup A" + chr(10) + "<pre>")
    assert "Resultado +211.01 USD  (+3.84R)" in a and "Entrada   1755.91" in a and "Salida    1716.12" in a
    assert a.endswith("</pre>") and "cerrado por cerrado" not in a
    assert "Resultado -70.44 USD  (-1.28R)" in b and "Entrada" not in b      # sin precios, se omiten las dos filas


def test_aviso_de_orden_es_un_recuadro(monkeypatch):
    from execution import avisos
    enviados = []
    monkeypatch.setattr(avisos, "_mandar", lambda t: enviados.append(t) or True)
    avisos.señal_colocada(
        {"symbol": "ETHUSDT", "setup": "A", "side": "short", "entry": 1755.91, "entry_type": "limit", "stop": 1765.91, "targets": [1717.64], "rr": 3.83,
         "context": {"tamaño": {"cantidad": 5.5, "notional_usd": 9657.51, "margen_usd": 3219.17, "margen_pct_capital": 6.487, "riesgo_usd": 55.0,
                                "riesgo_pct_capital": 0.111, "distancia_stop_pct": 0.57}, "volatilidad": {"atr_pct": 0.417, "stop_en_atr": 1.37}}},
        {"modo": "LIVE", "entorno": "demo", "orden_id": "f566334d"})
    m = enviados[0]
    assert m.startswith("<b>🟡 DEMO (demo)</b> · <b>ETHUSDT</b> SHORT · Setup A" + chr(10) + "<pre>")
    for fila in ("Entrada   1755.91 (limit)", "Stop      1765.91  (-0.57%)", "Objetivo  1717.64  R:R 3.83", "Riesgo    55.0 USD (0.111%)",
                 "ATR 15m   0.417% · stop 1.37 ATR"):
        assert fila in m, fila
    assert "<code>f566334d</code>" in m
