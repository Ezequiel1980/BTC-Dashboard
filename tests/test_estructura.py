"""
Tests del módulo de estructura: pools, barrido vs ruptura, zonas y DOL.

Las velas se construyen a mano con la forma que el test quiere probar. No se
usan velas reales de fixture: un test de "esto es un barrido" sobre datos
reales depende de que ese día haya habido un barrido, y cuando el fixture se
actualiza el test empieza a probar otra cosa sin que nadie lo note.

    python -m pytest tests/test_estructura.py -q
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from signals import estructura as e  # noqa: E402


H = 3_600_000  # una hora en ms

# Un lunes a las 00:00 UTC, para que los cortes de sesión y de semana caigan
# donde el test espera sin depender de cuándo se corra.
BASE = int(datetime(2026, 10, 19, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)


def vela(i, o, h, l, c):
    """Una vela en la hora `i` desde BASE."""
    return {"t": BASE + i * H, "open": o, "high": h, "low": l, "close": c}


def planas(n, precio=100.0, desde=0):
    """`n` velas quietas, para rellenar sin crear estructura."""
    return [vela(desde + i, precio, precio + 0.1, precio - 0.1, precio)
            for i in range(n)]


# ── ATR ────────────────────────────────────────────────────────────────────

def test_atr_necesita_suficientes_velas():
    assert e.atr(planas(5)) is None
    assert e.atr(planas(20)) == pytest.approx(0.2, abs=0.01)


# ── Pools ──────────────────────────────────────────────────────────────────

def test_dos_maximos_iguales_son_un_pool():
    """
    Un techo tocado dos veces es liquidez; uno solo es un extremo cualquiera.
    """
    velas = planas(20)
    velas += [vela(20, 100, 105.0, 99.9, 100),   # primer techo
              vela(21, 100, 101, 99.9, 100),
              vela(22, 100, 105.02, 99.9, 100),  # segundo, casi igual
              vela(23, 100, 101, 99.9, 100)]
    velas += planas(2, desde=24)

    # Se busca el pool DE ESE NIVEL y no el de mayor score: las velas planas
    # comparten su propio máximo y forman un pool legítimo con muchos más
    # toques, así que el más grande del mapa no es el que prueba esto.
    ps = [p for p in e.pools(velas)
          if p["lado"] == "arriba" and abs(p["precio"] - 105.0) < 0.5]
    assert ps, "no detectó el doble techo"
    assert ps[0]["toques"] >= 2
    assert ps[0]["precio"] == pytest.approx(105.01, abs=0.05)


def test_un_solo_toque_no_es_pool_de_iguales():
    velas = planas(20) + [vela(20, 100, 110.0, 99.9, 100)] + planas(2, desde=21)
    ps = [p for p in e.pools(velas)
          if p["origen"] == "iguales" and p["lado"] == "arriba"]
    assert not ps, "un máximo único no puede ser un pool de máximos iguales"


def test_el_score_suma_cuando_dos_origenes_caen_en_el_mismo_nivel():
    """
    Un nivel que es a la vez doble techo y cluster pesa más que cualquiera
    de los dos solo. Por eso el score se suma en vez de elegir uno.
    """
    velas = planas(20)
    velas += [vela(20, 100, 105.0, 99.9, 100), vela(21, 100, 101, 99.9, 100),
              vela(22, 100, 105.0, 99.9, 100)]
    velas += planas(2, desde=23)

    solo = e.pools(velas)
    con_cluster = e.pools(velas, clusters=[{"precio": 105.0, "lado": "arriba",
                                            "score": 7.0}])
    def nivel(ps):
        return next(p for p in ps
                    if p["lado"] == "arriba" and abs(p["precio"] - 105.0) < 0.5)
    assert nivel(con_cluster)["score"] == pytest.approx(nivel(solo)["score"] + 7.0)


def test_un_pool_atravesado_queda_tomado():
    """
    La liquidez que estaba ahí ya se la llevaron: sirve de contexto pero no
    es objetivo.
    """
    velas = planas(20)
    velas += [vela(20, 100, 105.0, 99.9, 100), vela(21, 100, 105.0, 99.9, 100)]
    velas += [vela(22, 100, 108.0, 99.9, 107)]   # se lo lleva
    velas += planas(2, desde=23)

    arriba = [p for p in e.pools(velas)
              if p["lado"] == "arriba" and abs(p["precio"] - 105.0) < 0.5]
    assert arriba and arriba[0]["tomado"] is True


def test_la_ultima_vela_no_crea_pools():
    """
    La vela en curso puede darse vuelta: un extremo suyo todavía no existe.
    """
    velas = planas(20) + [vela(20, 100, 130.0, 99.9, 129)]
    assert not [p for p in e.pools(velas) if abs(p["precio"] - 130.0) < 0.1]


# ── Barrido vs ruptura ─────────────────────────────────────────────────────

POOL_ARRIBA = {"precio": 105.0, "lado": "arriba"}
POOL_ABAJO = {"precio": 95.0, "lado": "abajo"}


def test_barrido_es_mecha_afuera_y_cierre_adentro():
    assert e.barrido(vela(0, 100, 106.0, 99, 104.0), POOL_ARRIBA) is True
    assert e.barrido(vela(0, 100, 94.0, 94.0, 96.0), POOL_ABAJO) is True


def test_cerrar_del_otro_lado_no_es_barrido():
    """
    Es la condición que separa un barrido de una ruptura. Sin ella, cada
    nivel roto generaría una señal de reversión justo cuando el precio se
    está yendo en contra.
    """
    assert e.barrido(vela(0, 100, 107.0, 99, 106.5), POOL_ARRIBA) is False
    assert e.barrido(vela(0, 100, 101, 93.0, 93.5), POOL_ABAJO) is False


def test_no_llegar_al_pool_no_es_barrido():
    assert e.barrido(vela(0, 100, 104.0, 99, 103.0), POOL_ARRIBA) is False


def _velas_con_ruptura():
    """20 velas quietas, un hueco alcista y una vela de cuerpo grande."""
    velas = planas(20)
    velas += [vela(20, 100, 101, 99, 100.5),
              vela(21, 101, 112, 101, 111.5),   # desplazamiento, deja FVG
              vela(22, 111, 113, 102.0, 112)]   # confirma: low > high de la 20
    return velas


def test_ruptura_pide_cierre_cuerpo_grande_y_fvg():
    r = e.ruptura(_velas_con_ruptura(), POOL_ARRIBA)
    assert r is not None
    assert r["direccion"] == "alcista"
    assert r["cuerpo_atr"] >= e.CUERPO_DESPLAZAMIENTO_ATR
    assert r["fvg"]["direccion"] == "alcista"


def test_un_cierre_apenas_afuera_no_es_ruptura():
    """
    Sin cuerpo de desplazamiento es indecisión, y la mitad de las veces
    vuelve. Es justo el caso que un filtro de "cerró del otro lado" a secas
    dejaría pasar.
    """
    velas = planas(20) + [vela(20, 105.0, 105.3, 104.8, 105.1),
                          vela(21, 105.1, 105.4, 104.9, 105.2),
                          vela(22, 105.2, 105.5, 105.0, 105.3)]
    assert e.ruptura(velas, POOL_ARRIBA) is None


def test_un_movimiento_sin_hueco_no_es_ruptura():
    """
    Si no dejó FVG, el lado contrario acompañó: no hay desequilibrio que
    retestear, que es de lo que viven los setups de retroceso.
    """
    velas = planas(20)
    velas += [vela(20, 100, 101, 99, 100.5),
              vela(21, 101, 112, 101, 111.5),
              vela(22, 111, 113, 100.5, 112)]  # el low tapa el hueco
    assert e.ruptura(velas, POOL_ARRIBA) is None


def test_barrido_y_ruptura_son_excluyentes():
    """
    La misma vela no puede ser las dos cosas: una cierra adentro y la otra
    afuera. Si alguna vez lo fuera, los setups de reversión y de continuación
    dispararían juntos sobre el mismo evento.
    """
    velas = _velas_con_ruptura()
    assert e.ruptura(velas, POOL_ARRIBA) is not None
    assert e.barrido(velas[-1], POOL_ARRIBA) is False


# ── Zonas ──────────────────────────────────────────────────────────────────

def test_fvg_alcista_y_su_mitad():
    velas = [vela(0, 100, 101, 99, 100), vela(1, 100, 110, 100, 109),
             vela(2, 109, 112, 103, 111)]
    g = e.fvgs(velas)
    assert len(g) == 1 and g[0]["direccion"] == "alcista"
    assert g[0]["desde"] == 101 and g[0]["hasta"] == 103
    assert g[0]["mitad"] == 102


def test_sin_hueco_no_hay_fvg():
    velas = [vela(0, 100, 105, 99, 104), vela(1, 104, 110, 103, 109),
             vela(2, 109, 112, 104, 111)]
    assert e.fvgs(velas) == []


def test_ote_es_el_62_79_del_impulso():
    imp = {"direccion": "alcista", "desde": 100.0, "hasta": 200.0}
    z = e.ote(imp)
    assert z["desde"] == pytest.approx(138.0)
    assert z["hasta"] == pytest.approx(121.0)


def test_premium_y_descuento_dependen_de_la_direccion():
    alcista = {"direccion": "alcista", "desde": 100.0, "hasta": 200.0}
    assert e.premium_descuento(180, alcista) == "premium"
    assert e.premium_descuento(120, alcista) == "descuento"
    # Las etiquetas NO se invierten con la dirección: son dónde está el
    # precio en el rango, no si conviene comprar o vender ahí.
    bajista = {"direccion": "bajista", "desde": 200.0, "hasta": 100.0}
    assert e.premium_descuento(120, bajista) == "descuento"
    assert e.premium_descuento(180, bajista) == "premium"


def test_un_order_block_tocado_no_cuenta():
    """
    Un OB ya visitado perdió lo que lo hacía interesante: las órdenes que
    quedaban ahí se ejecutaron en ese toque.
    """
    # 20 y no 10: el ATR necesita 15 velas y sin él no se detecta nada.
    velas = planas(20)
    velas += [vela(20, 101, 101.2, 100.0, 100.2),   # vela roja: el OB
              vela(21, 100.2, 112, 100.2, 111.5),   # impulso con FVG y BOS
              vela(22, 111, 113, 102.0, 112)]
    assert any(o["direccion"] == "alcista" for o in e.order_blocks(velas))

    # Ahora el precio vuelve y lo toca.
    velas += [vela(23, 112, 112, 100.0, 101.0)]
    assert not [o for o in e.order_blocks(velas) if o["t"] == BASE + 20 * H]


# ── DOL ────────────────────────────────────────────────────────────────────

def test_el_dol_es_el_pool_mas_grande_sin_tomar():
    ps = [{"precio": 110, "lado": "arriba", "score": 3, "tomado": False},
          {"precio": 120, "lado": "arriba", "score": 9, "tomado": True},
          {"precio": 90, "lado": "abajo", "score": 5, "tomado": False}]
    d = e.dol(ps, ultimo_barrido=None, sesgo_1h=None)
    assert d["precio"] == 90, "el de score 9 está tomado y no debería ganar"


def test_el_dol_mira_al_lado_opuesto_del_ultimo_barrido():
    """
    El precio acaba de agarrar la liquidez de un lado: va a buscar la del
    otro.
    """
    ps = [{"precio": 110, "lado": "arriba", "score": 9, "tomado": False},
          {"precio": 90, "lado": "abajo", "score": 3, "tomado": False}]
    d = e.dol(ps, ultimo_barrido={"lado": "arriba"}, sesgo_1h=None)
    assert d["precio"] == 90


def test_el_sesgo_lateral_no_filtra():
    """
    Un rango no tiene lado preferido: exigirle uno devolvería None la mitad
    de las veces por una condición que no aplica.
    """
    ps = [{"precio": 110, "lado": "arriba", "score": 9, "tomado": False}]
    assert e.dol(ps, None, "lateral") is not None
    assert e.dol(ps, None, "bajista") is not None, \
        "sin candidatos del lado pedido, no se devuelve vacío"
