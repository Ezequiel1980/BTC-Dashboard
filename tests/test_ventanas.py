"""
Tests de las ventanas: apertura de NY con DST y veda por noticias.

El DST es lo que importa probar acá. El spec lo describía como "13:30 UTC
hasta el 1/11 y 14:30 después", que es correcto para 2026 y falso para
cualquier otro año: en EE.UU. el horario de verano termina el PRIMER DOMINGO
de noviembre, y esa fecha se mueve. Los tests verifican los dos lados del
cambio de 2026 Y el de 2027, que cae otro día — si alguien reemplaza el
cálculo por fechas fijas, el de 2027 falla.

    python -m pytest tests/test_ventanas.py -q
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from signals import ventanas as v  # noqa: E402


def utc(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc)


# ── DST ────────────────────────────────────────────────────────────────────

def test_en_horario_de_verano_la_apertura_es_1330_utc():
    # Jueves 22 de octubre de 2026: todavía rige el horario de verano.
    assert v.apertura_utc(utc(2026, 10, 22, 12)) == utc(2026, 10, 22, 13, 30)


def test_en_horario_de_invierno_la_apertura_es_1430_utc():
    # El DST de 2026 termina el domingo 1 de noviembre.
    assert v.apertura_utc(utc(2026, 11, 2, 12)) == utc(2026, 11, 2, 14, 30)


def test_el_cambio_de_2027_cae_otro_dia():
    """
    En 2027 el primer domingo de noviembre es el 7, no el 1.

    Este es el test que falla si alguien reemplaza el cálculo por las fechas
    fijas del spec: el 3 de noviembre de 2027 todavía es horario de verano.
    """
    assert v.apertura_utc(utc(2027, 11, 3, 12)) == utc(2027, 11, 3, 13, 30)
    assert v.apertura_utc(utc(2027, 11, 9, 12)) == utc(2027, 11, 9, 14, 30)


# ── Ventana ────────────────────────────────────────────────────────────────

def test_la_ventana_abre_15_min_antes_y_cierra_90_despues():
    assert v.ventana_ny(utc(2026, 10, 22, 13, 14))["abierta"] is False
    assert v.ventana_ny(utc(2026, 10, 22, 13, 15))["abierta"] is True
    assert v.ventana_ny(utc(2026, 10, 22, 14, 30))["abierta"] is True
    assert v.ventana_ny(utc(2026, 10, 22, 15, 0))["abierta"] is True
    assert v.ventana_ny(utc(2026, 10, 22, 15, 1))["abierta"] is False


def test_la_ventana_se_corre_con_el_dst():
    """La misma hora UTC está adentro en octubre y afuera en noviembre."""
    assert v.ventana_ny(utc(2026, 10, 22, 13, 30))["abierta"] is True
    assert v.ventana_ny(utc(2026, 11, 2, 13, 30))["abierta"] is False
    assert v.ventana_ny(utc(2026, 11, 2, 14, 30))["abierta"] is True


def test_no_hay_ventana_el_fin_de_semana():
    # Sábado 24 y domingo 25 de octubre de 2026.
    assert v.ventana_ny(utc(2026, 10, 24, 13, 30))["abierta"] is False
    assert v.ventana_ny(utc(2026, 10, 25, 13, 30))["abierta"] is False


def test_el_dia_de_la_semana_se_mira_en_nueva_york():
    """
    A las 00:30 UTC del sábado en Nueva York son las 20:30 del viernes.

    Mirar el día en UTC daría "sábado" y cerraría una ventana que allá
    todavía es de un día hábil. En este caso puntual la ventana está cerrada
    igual por la hora, pero la razón tiene que ser la correcta.
    """
    r = v.ventana_ny(utc(2026, 10, 24, 0, 30))
    assert r["abierta"] is False
    assert "fin de semana" not in (r.get("motivo") or "")


def test_dice_cuanto_falta_para_abrir():
    r = v.ventana_ny(utc(2026, 10, 22, 12, 15))
    assert r["abierta"] is False
    assert r["minutos_para_abrir"] == 60.0


# ── Noticias ───────────────────────────────────────────────────────────────

EVENTOS = [{"cuando": utc(2026, 10, 22, 13, 30), "que": "CPI"}]


def test_no_se_opera_cerca_de_un_dato_macro():
    assert v.en_noticia(utc(2026, 10, 22, 13, 20), EVENTOS) is not None
    assert v.en_noticia(utc(2026, 10, 22, 13, 40), EVENTOS) is not None
    assert "CPI" in v.en_noticia(utc(2026, 10, 22, 13, 30), EVENTOS)


def test_lejos_del_dato_se_opera():
    assert v.en_noticia(utc(2026, 10, 22, 13, 14), EVENTOS) is None
    assert v.en_noticia(utc(2026, 10, 22, 13, 46), EVENTOS) is None


def test_sin_calendario_no_bloquea(tmp_path):
    """
    Que el calendario no esté cargado no es razón para no operar nunca.
    """
    assert v.en_noticia(utc(2026, 10, 22, 13, 30), []) is None
    assert v.cargar_calendario(tmp_path / "no-existe.json") == []


def test_un_evento_con_fecha_rota_no_tira_abajo_el_calendario(tmp_path):
    ruta = tmp_path / "cal.json"
    ruta.write_text('{"eventos": [{"cuando": "ayer", "que": "CPI"}, '
                    '{"cuando": "2026-10-22T13:30:00Z", "que": "NFP"}]}',
                    encoding="utf-8")
    evs = v.cargar_calendario(ruta)
    assert len(evs) == 1 and evs[0]["que"] == "NFP"
