"""Bitcoin nativo: qué cuenta como movimiento grande, qué se descarta y cómo se etiqueta lo que se ve."""
import btc_colector as B

PX = 70000.0
HOY = 1_800_000_000


def _in(addr, btc, txid="aa"):
    return {"txid": txid, "vout": 0, "prevout": {"scriptpubkey_address": addr, "value": int(btc * 1e8)}}


def _out(addr, btc):
    return {"scriptpubkey_address": addr, "value": int(btc * 1e8)}


def _tx(vin, vout, txid="t1"):
    return {"txid": txid, "vin": vin, "vout": vout, "status": {"block_time": HOY}}


def _a(tx, etiquetas=None, edad=None):
    return B.analizar_tx(tx, PX, etiquetas or {}, HOY, (lambda v: edad) if edad is not None else None)


def test_una_transferencia_grande_se_registra_con_su_monto_en_dolares():
    e = _a(_tx([_in("1Origen", 900)], [_out("bc1destino", 700), _out("bc1otro", 199.9)]))
    assert e["tipo"] == "transferencia" and e["activo"] == "BTC" and e["cadena"] == "bitcoin"
    assert abs(e["monto"] - 899.9) < 1e-6 and e["usd"] == round(899.9 * PX) and e["a"] == "bc1destino"


def test_lo_que_vuelve_a_las_mismas_direcciones_no_cuenta_como_movimiento():
    assert _a(_tx([_in("1Mismo", 1000)], [_out("1Mismo", 999.9)])) is None
    e = _a(_tx([_in("1Mismo", 1000)], [_out("1Mismo", 400), _out("bc1otra", 599.9)]))
    assert abs(e["monto"] - 599.9) < 1e-6


def test_por_debajo_del_umbral_no_se_registra():
    assert _a(_tx([_in("1A", 250)], [_out("bc1b", 249.9)])) is None
    assert _a(_tx([_in("1A", 310)], [_out("bc1b", 309.9)])) is not None


def test_la_coinbase_se_ignora():
    tx = _tx([{"is_coinbase": True}], [_out("bc1minero", 3.125)])
    assert _a(tx) is None


def test_consolidacion_y_reparto_por_la_forma_de_la_transaccion():
    cons = _a(_tx([_in(f"1in{i}", 60) for i in range(12)], [_out("bc1grande", 719.9)]))
    assert cons["tipo"] == "btc_consolidacion" and cons["n_entradas"] == 12
    rep = _a(_tx([_in("1una", 1000)], [_out(f"bc1o{i}", 80) for i in range(12)]))
    assert rep["tipo"] == "btc_reparto" and rep["n_salidas"] == 12


def test_monedas_dormidas_aunque_el_monto_no_llegue_al_umbral():
    tx = _tx([_in("1vieja", 150)], [_out("bc1nueva", 149.9)])
    assert _a(tx) is None                                  # sin consulta de edad, 150 BTC no alcanzan
    e = _a(tx, edad=9.3)
    assert e["tipo"] == "btc_dormidas" and e["edad_anios"] == 9.3


def test_una_entrada_joven_no_es_dormida():
    assert _a(_tx([_in("1joven", 150)], [_out("bc1x", 149.9)]), edad=0.2) is None


def test_no_se_consulta_la_edad_de_entradas_chicas():
    llamadas = []
    B.analizar_tx(_tx([_in("1chica", 50)], [_out("bc1x", 49.9)]), PX, {}, HOY, lambda v: llamadas.append(v) or 10.0)
    assert llamadas == []                                  # por debajo de DORMIDA_MIN_BTC: ni se pregunta


def test_con_etiquetas_exactas_pasa_a_entrada_y_salida_de_exchange():
    et = {"1ExCHANGEdeposito": ("Exchange X", "exchange")}
    ent = _a(_tx([_in("1retail", 900)], [_out("1ExCHANGEdeposito", 899.9)]), et)
    assert ent["tipo"] == "entrada_exchange" and ent["a_nombre"] == "Exchange X"
    sal = _a(_tx([_in("1ExCHANGEdeposito", 900)], [_out("bc1cliente", 899.9)]), et)
    assert sal["tipo"] == "salida_exchange" and sal["de_nombre"] == "Exchange X"
    # base58 distingue mayúsculas: la misma dirección en minúsculas NO es la etiquetada
    assert _a(_tx([_in("1retail", 900)], [_out("1exchangedeposito", 899.9)]), et)["tipo"] == "transferencia"


def test_las_direcciones_de_bitcoin_conservan_las_mayusculas():
    e = _a(_tx([_in("1AbCdEf", 900)], [_out("3XyZ", 899.9)]))
    assert e["de"] == "1AbCdEf" and e["a"] == "3XyZ"


def test_etiquetas_btc_sin_archivo_es_vacio(tmp_path):
    assert B.cargar_etiquetas_btc(tmp_path / "no.json") == {}


def test_btc_y_wbtc_suman_en_la_misma_clase_del_resumen():
    import flujos_colector as F
    from datetime import datetime, timezone
    ahora = datetime(2026, 11, 13, 12, 0, tzinfo=timezone.utc)
    et = {"0xb": ("Binance 14", "exchange")}
    evs = [F.evento("ethereum", "WBTC", 100, 7e6, "0xu", "0xb", "0xt1", 0, ahora, et)]
    evs.append({**evs[0], "id": "bitcoin:x:0", "activo": "BTC", "cadena": "bitcoin", "usd": 30e6})
    r = F.resumen_24h(evs, ahora)
    assert set(r["por_clase"]) == {"BTC"} and r["por_clase"]["BTC"]["entradas_usd"] == 37e6


# --- Fuentes con failover -------------------------------------------------------------------------

def _con_fuentes(monkeypatch, tmp_path, respuestas):
    """respuestas: {base: callable(url) -> str | lanza}. Devuelve la lista de URLs pedidas."""
    pedidos = []
    monkeypatch.setattr(B, "BASES", list(respuestas))
    monkeypatch.setattr(B, "ESTADO_FUENTES", tmp_path / "fuentes.json")
    monkeypatch.setattr(B, "PAUSA", 0)

    def abrir(url):
        pedidos.append(url)
        for base, f in respuestas.items():
            if url.startswith(base):
                return f(url)
        raise AssertionError(url)
    monkeypatch.setattr(B, "_abrir", abrir)
    return pedidos


def _http(code):
    import urllib.error
    def f(url):
        raise urllib.error.HTTPError(url, code, "x", {}, None)
    return f


def test_si_una_fuente_limita_se_pasa_a_la_siguiente_en_la_misma_peticion(monkeypatch, tmp_path):
    pedidos = _con_fuentes(monkeypatch, tmp_path, {"https://a": _http(429), "https://b": lambda u: "975700"})
    assert B._get("/blocks/tip/height", texto=True) == "975700"
    assert pedidos == ["https://a/blocks/tip/height", "https://b/blocks/tip/height"]


def test_la_fuente_limitada_descansa_y_no_se_vuelve_a_pedir(monkeypatch, tmp_path):
    pedidos = _con_fuentes(monkeypatch, tmp_path, {"https://a": _http(429), "https://b": lambda u: "1"})
    B._get("/x", texto=True)
    pedidos.clear()
    B._get("/y", texto=True)
    assert pedidos == ["https://b/y"]


def test_el_descanso_termina(monkeypatch, tmp_path):
    pedidos = _con_fuentes(monkeypatch, tmp_path, {"https://a": lambda u: "ok", "https://b": lambda u: "b"})
    (tmp_path / "fuentes.json").write_text('{"https://a": 1}')           # descanso vencido (epoch 1)
    assert B._get("/z", texto=True) == "ok"


def test_si_todas_limitan_es_error_controlado_y_main_no_se_cae(monkeypatch, tmp_path, capsys):
    _con_fuentes(monkeypatch, tmp_path, {"https://a": _http(429), "https://b": _http(503)})
    import pytest
    with pytest.raises(B.ErrorApi):
        B._get("/x", texto=True)
    monkeypatch.setattr(B.F, "DIR", tmp_path)
    monkeypatch.setattr(B, "_main", lambda: (_ for _ in ()).throw(B.ErrorApi("todas limitadas")))
    assert B.main() == 0 and "sin datos este ciclo" in capsys.readouterr().out


def test_un_error_http_que_no_es_de_limite_no_prueba_otra_fuente(monkeypatch, tmp_path):
    import pytest
    _con_fuentes(monkeypatch, tmp_path, {"https://a": _http(404), "https://b": lambda u: "no debería"})
    with pytest.raises(B.ErrorApi):
        B._get("/block-height/999999999", texto=True)


def test_las_claves_con_guion_bajo_son_metadatos_y_no_etiquetas(tmp_path):
    import json
    ruta = tmp_path / "e.json"
    ruta.write_text(json.dumps({"_fuente": "https://ejemplo", "1Hot": ["Bitfinex (hot)", "exchange"]}), encoding="utf-8")
    assert B.cargar_etiquetas_btc(ruta) == {"1Hot": ("Bitfinex (hot)", "exchange")}


def test_el_archivo_de_etiquetas_del_repo_es_valido_y_tiene_las_de_bitfinex():
    from pathlib import Path
    et = B.cargar_etiquetas_btc(Path(__file__).resolve().parent.parent / "btc_etiquetas.json")
    assert len(et) == 3 and all(v[1] == "exchange" and v[0].startswith("Bitfinex") for v in et.values())
    assert "1Kr6QSydW9bFQG1mXiPNNu6WpJGmUa9i1g" in et
