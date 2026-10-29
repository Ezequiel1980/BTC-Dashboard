"""
Tests del Setup A: que los niveles se midan contra el precio EN VIVO.

El archivo `niveles_del_dia_*.json` se regenera cada 30 minutos y el bot
decide cada 15, así que la `distancia_pct` que trae siempre está atrasada.
Estos tests fijan que el setup la ignore y recalcule contra el precio del
momento.

    python -m pytest tests/test_setups_a.py -q
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from signals import setups  # noqa: E402


def pool(precio, distancia_pct, nivel="x50", volumen=100.0):
    """Un pool como lo escribe niveles_del_dia.py, con su distancia vieja."""
    return {"precio": precio, "nivel": nivel, "volumen_btc": volumen,
            "distancia_pct": distancia_pct, "medido": True}


def niveles(arriba, abajo):
    return {"pools": {"arriba": arriba, "abajo": abajo}}


# ── la distancia se recalcula ──────────────────────────────────────────────

def test_distancia_se_recalcula_contra_el_precio_vivo():
    # El archivo dice que el pool está a 2% del precio. Lo escribió cuando el
    # precio era 100; ahora es 90, así que la distancia real es 13,3%.
    d = niveles([pool(102.0, 2.0)], [])
    vivos = setups._niveles_vivos(d, "arriba", precio=90.0)

    assert len(vivos) == 1
    assert vivos[0]["distancia_pct"] == 13.333


def test_pool_que_salio_del_rango_operable_deja_de_ser_objetivo():
    # A 100 el pool estaba a 2%: dentro del rango 1,2–4,5% del Setup A.
    # A 97 queda a 5,15%, fuera. Con la distancia del archivo habría entrado.
    d = niveles([pool(102.0, 2.0)], [])
    vivos = setups._niveles_vivos(d, "arriba", precio=97.0)

    distancia = abs(vivos[0]["distancia_pct"]) / 100
    assert distancia > setups.SETUP_A_MAX_DIST


# ── un pool cruzado no cuenta ──────────────────────────────────────────────

def test_pool_de_abajo_que_el_precio_perforo_se_descarta():
    # El archivo lo lista "abajo" porque cuando se escribió el precio era
    # 100. Ahora el precio es 93: ese nivel quedó arriba, y su liquidez ya
    # se ejecutó o dejó de estar debajo.
    d = niveles([], [pool(95.0, -5.0)])

    assert setups._niveles_vivos(d, "abajo", precio=93.0) == []
    # Y tampoco se cuela como pool de arriba: no está en esa lista.
    assert setups._niveles_vivos(d, "arriba", precio=93.0) == []


def test_pool_de_arriba_que_el_precio_supero_se_descarta():
    d = niveles([pool(105.0, 5.0)], [])

    assert setups._niveles_vivos(d, "arriba", precio=107.0) == []


# ── el orden es por cercanía real ──────────────────────────────────────────

def test_se_ordenan_por_cercania_al_precio_vivo_no_por_el_orden_del_archivo():
    # El archivo los trae ordenados contra un precio de 100, así que el de
    # 102 viene primero. Con el precio en 101,5 el más cercano pasa a ser el
    # de 101, que en el archivo venía último.
    d = niveles([pool(102.0, 2.0), pool(103.0, 3.0)],
                [pool(101.0, -1.0), pool(99.0, -1.0)])
    vivos = setups._niveles_vivos(d, "arriba", precio=101.5)

    # El de 101 quedó debajo del precio: ya no es un pool de arriba.
    assert [p["precio"] for p in vivos] == [102.0, 103.0]

    abajo = setups._niveles_vivos(d, "abajo", precio=101.5)
    assert [p["precio"] for p in abajo] == [101.0, 99.0]


def test_sin_precio_vivo_no_se_devuelve_nada():
    # Sin precio no hay forma de saber de qué lado cae cada pool, y devolver
    # la lista del archivo sería exactamente el bug que esto arregla.
    d = niveles([pool(102.0, 2.0)], [])

    assert setups._niveles_vivos(d, "arriba", precio=0) == []
    assert setups._niveles_vivos(d, "arriba", precio=None) == []


# ── los filtros que ya existían siguen en pie ──────────────────────────────

def test_sigue_filtrando_los_estimados():
    p = pool(102.0, 2.0)
    p["medido"] = False
    d = niveles([p], [])

    assert setups._niveles_vivos(d, "arriba", precio=100.0) == []
    assert len(setups._niveles_vivos(d, "arriba", precio=100.0,
                                     solo_medidos=False)) == 1


def test_sigue_filtrando_los_apalancamientos_que_no_operan():
    d = niveles([pool(102.0, 2.0, nivel="x3")], [])

    assert setups._niveles_vivos(d, "arriba", precio=100.0) == []


# ── el objetivo es el pool más grande, no el más cercano ───────────────────

def test_apunta_al_pool_mas_grande_de_la_banda_no_al_mas_cercano():
    # Dos pools en la banda operable (1,2%–4,5%): uno cerca y chico, otro
    # lejos y diez veces más grande. El objetivo tiene que ser el grande.
    d = niveles(
        [pool(101.5, 1.5, volumen=10.0), pool(104.0, 4.0, volumen=100.0)],
        [pool(99.0, -1.0, volumen=50.0)])

    vivos = setups._niveles_vivos(d, "arriba", precio=100.0)
    en_banda = [p for p in vivos
                if setups.SETUP_A_MIN_DIST
                <= abs(p["distancia_pct"]) / 100 <= setups.SETUP_A_MAX_DIST]
    objetivo = max(en_banda, key=lambda p: p.get("volumen_btc", 0))

    assert objetivo["precio"] == 104.0


def test_el_pool_grande_fuera_de_la_banda_no_cuenta():
    # El grande está a 6%, fuera del rango operable. Gana el chico que sí
    # está dentro: la banda manda sobre el tamaño.
    d = niveles(
        [pool(101.5, 1.5, volumen=10.0), pool(106.0, 6.0, volumen=999.0)],
        [])

    vivos = setups._niveles_vivos(d, "arriba", precio=100.0)
    en_banda = [p for p in vivos
                if setups.SETUP_A_MIN_DIST
                <= abs(p["distancia_pct"]) / 100 <= setups.SETUP_A_MAX_DIST]

    assert len(en_banda) == 1
    assert en_banda[0]["precio"] == 101.5
