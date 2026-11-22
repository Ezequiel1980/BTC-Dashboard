"""liquidaciones_real_listener.py: interpretación de los mensajes, escritura por día, compresión de días cerrados sin perder eventos tardíos, y decisión de reconexión."""
import gzip
import json
import threading

import pytest

import liquidaciones_real_listener as L

MS = 1_795_308_454_939                              # 2026-11-21 ~00:07 UTC (un número real de OKX)
OKX = {"arg": {"channel": "liquidation-orders", "instType": "SWAP"}, "data": [
    {"details": [{"bkLoss": "0", "bkPx": "0.0209", "ccy": "", "posSide": "short", "side": "buy", "sz": "60", "ts": str(MS)},
                 {"bkLoss": "0", "bkPx": "0.0210", "ccy": "", "posSide": "long", "side": "sell", "sz": "5", "ts": str(MS + 1000)}],
     "instFamily": "IRYS-USDT", "instId": "IRYS-USDT-SWAP", "instType": "SWAP", "uly": "IRYS-USDT"}]}
BYBIT = {"topic": "allLiquidation.BTCUSDT", "type": "snapshot", "ts": MS, "data": [{"T": MS - 5, "s": "BTCUSDT", "S": "Buy", "v": "0.003", "p": "96800.5"}]}


def test_okx_saca_cada_liquidacion_con_su_instrumento():
    evs = L.eventos_okx(OKX)
    assert [e["sz"] for e in evs] == ["60", "5"] and all(e["instId"] == "IRYS-USDT-SWAP" and e["instFamily"] == "IRYS-USDT" for e in evs)
    assert evs[0]["posSide"] == "short" and evs[0]["bkPx"] == "0.0209" and evs[0]["ts"] == str(MS)       # el evento llega CRUDO, no se reinterpreta


def test_okx_ignora_lo_que_no_es_una_liquidacion():
    assert L.eventos_okx({"event": "subscribe", "arg": {"channel": "liquidation-orders", "instType": "SWAP"}}) == []
    assert L.eventos_okx({"event": "notice", "msg": "WebSocket port 8443 will be retired"}) == []
    assert L.eventos_okx({"arg": {"channel": "otro"}, "data": [{"details": [{"x": 1}]}]}) == []
    assert L.eventos_okx({"arg": {"channel": "liquidation-orders"}, "data": None}) == []
    assert L.eventos_okx({"arg": {"channel": "liquidation-orders"}, "data": [None, {"details": None}]}) == []
    assert L.eventos_okx(None) == [] and L.eventos_okx("pong") == [] and L.eventos_okx([]) == []


def test_bybit_saca_las_liquidaciones_y_descarta_el_resto():
    assert L.eventos_bybit(BYBIT) == [{"T": MS - 5, "s": "BTCUSDT", "S": "Buy", "v": "0.003", "p": "96800.5"}]
    assert L.eventos_bybit({"success": True, "ret_msg": "", "op": "subscribe"}) == []
    assert L.eventos_bybit({"topic": "publicTrade.BTCUSDT", "data": [{"x": 1}]}) == []
    assert L.eventos_bybit({"topic": "allLiquidation.ETHUSDT", "data": [None, "x", {"T": 1}]}) == [{"T": 1}]
    assert L.eventos_bybit(None) == []


def test_ts_evento():
    assert L.ts_evento("okx", {"ts": str(MS)}) == MS and L.ts_evento("bybit", {"T": MS}) == MS
    assert L.ts_evento("okx", {}) is None and L.ts_evento("okx", {"ts": "x"}) is None
    assert L.ts_evento("bybit", {"T": 1739502302}) is None                     # en segundos: no sirve para fechar
    assert L.ts_evento("bybit", {"ts": MS}) is None                            # el campo de Bybit es T, no ts


def test_topics_de_bybit_van_de_a_diez():
    s = [f"S{i}USDT" for i in range(12)]
    g = L.topics_bybit(s)
    assert [len(x) for x in g] == [10, 2] and g[0][0] == "allLiquidation.S0USDT" and sum(g, []) == [f"allLiquidation.{x}" for x in s]
    assert L.topics_bybit([]) == []


def test_reconexion_solo_con_silencio_largo():
    ahora = 10_000_000
    assert not L.debe_reconectar(None, ahora)                                   # nunca conectó: lo maneja el bucle, no el vigía
    assert not L.debe_reconectar(ahora - 74_000, ahora)
    assert L.debe_reconectar(ahora - 76_000, ahora)
    assert not L.debe_reconectar(ahora - 100_000, ahora, limite_s=120)


def test_el_escritor_va_al_dia_del_evento_y_guarda_el_evento_crudo(tmp_path):
    e = L.Escritor(tmp_path)
    ev = L.eventos_okx(OKX)[0]
    ruta = e.escribir("okx", ev, recibido_ms=MS + 50)
    assert ruta == tmp_path / "okx" / f"{L.dia_de(MS)}.jsonl"
    linea = json.loads(ruta.read_text(encoding="utf-8").strip())
    assert linea == {"r": MS + 50, "e": ev}
    # sin hora de evento legible: cae al día de recepción
    otro = e.escribir("bybit", {"s": "BTCUSDT", "T": "basura"}, recibido_ms=MS + 86_400_000)
    assert otro.name == f"{L.dia_de(MS + 86_400_000)}.jsonl"
    e.escribir("okx", ev, MS + 60)
    assert len(ruta.read_text(encoding="utf-8").splitlines()) == 2             # se agrega, no se pisa


def test_escritura_concurrente_no_mezcla_lineas(tmp_path):
    e = L.Escritor(tmp_path)
    def tarea(i):
        for j in range(50):
            e.escribir("okx", {"ts": str(MS), "sz": f"{i}-{j}", "instId": "X"}, MS)
    hilos = [threading.Thread(target=tarea, args=(i,)) for i in range(6)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    lineas = (tmp_path / "okx" / f"{L.dia_de(MS)}.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lineas) == 300 and all(json.loads(l)["e"]["instId"] == "X" for l in lineas)      # cada línea es un JSON entero


def test_comprimir_solo_dias_cerrados_y_verificado(tmp_path):
    e = L.Escritor(tmp_path)
    ayer, hoy = L.dia_de(MS), L.dia_de(MS + 86_400_000)
    ev = L.eventos_okx(OKX)[0]
    e.escribir("okx", ev, MS)
    e.escribir("okx", {**ev, "ts": str(MS + 86_400_000)}, MS + 86_400_000)                # un evento de "hoy"
    original = (tmp_path / "okx" / f"{ayer}.jsonl").read_bytes()
    assert e.comprimir_cerrados(hoy) == 1
    assert not (tmp_path / "okx" / f"{ayer}.jsonl").exists()
    assert gzip.decompress((tmp_path / "okx" / f"{ayer}.jsonl.gz").read_bytes()) == original
    assert (tmp_path / "okx" / f"{hoy}.jsonl").exists(), "el día en curso no se toca"
    assert e.comprimir_cerrados(hoy) == 0                                                   # idempotente
    assert not list(tmp_path.rglob("*.tmp"))


def test_un_evento_tardio_de_un_dia_ya_comprimido_se_fusiona_no_se_pisa(tmp_path):
    e = L.Escritor(tmp_path)
    ayer, hoy = L.dia_de(MS), L.dia_de(MS + 86_400_000)
    ev = L.eventos_okx(OKX)[0]                                                              # su ts es de AYER
    e.escribir("okx", {**ev, "sz": "PRIMERO"}, MS)
    assert e.comprimir_cerrados(hoy) == 1                                                   # ayer ya quedó comprimido
    e.escribir("okx", {**ev, "sz": "TARDIO"}, MS + 90_000_000)                              # llega ya pasada la medianoche, pero el evento es de ayer
    assert (tmp_path / "okx" / f"{ayer}.jsonl").exists(), "el evento tardío va al archivo de SU día"
    assert e.comprimir_cerrados(hoy) == 1
    gz = tmp_path / "okx" / f"{ayer}.jsonl.gz"
    tamanos = [json.loads(l)["e"]["sz"] for l in gzip.decompress(gz.read_bytes()).decode("utf-8").splitlines()]
    assert tamanos == ["PRIMERO", "TARDIO"], tamanos                                        # lo viejo sigue y lo nuevo se agregó al final (no se pisó)
    assert not (tmp_path / "okx" / f"{ayer}.jsonl").exists()


def test_si_la_copia_no_verifica_no_se_borra_el_original(tmp_path, monkeypatch):
    e = L.Escritor(tmp_path)
    ev = L.eventos_okx(OKX)[0]
    e.escribir("okx", ev, MS)
    real = gzip.compress                                                                    # la real, ANTES de parchear (si no, el parche se llama a sí mismo)
    monkeypatch.setattr(L.gzip, "compress", lambda *a, **k: real(b"corrupto"))
    with pytest.raises(RuntimeError, match="no coincide"):
        e.comprimir_cerrados(L.dia_de(MS + 86_400_000))
    assert (tmp_path / "okx" / f"{L.dia_de(MS)}.jsonl").exists() and not list(tmp_path.rglob("*.gz")) and not list(tmp_path.rglob("*.tmp"))


def test_el_estado_se_escribe_atomico(tmp_path):
    class F:                                                            # una fuente de mentira
        def estado(self):
            return {"conectado": True, "eventos": 3}
    ruta = tmp_path / "estado.json"
    L.escribir_estado({"okx": F(), "bybit": F()}, 123, ruta)
    d = json.loads(ruta.read_text(encoding="utf-8"))
    assert d["iniciado_ms"] == 123 and d["okx"]["eventos"] == 3 and d["bybit"]["conectado"] is True
    assert not list(tmp_path.glob("*.tmp"))


# ── reenvíos de la suscripción: OKX manda la última liquidación al conectar (visto: de hace 14 h) ──
def test_es_reenvio_solo_si_es_anterior_a_la_conexion():
    abierto = MS + 100_000
    assert L.es_reenvio("okx", {"ts": str(MS)}, abierto)                                   # de antes de conectar
    assert not L.es_reenvio("okx", {"ts": str(abierto - 4_000)}, abierto)                   # dentro del margen: es en vivo
    assert not L.es_reenvio("okx", {"ts": str(abierto + 1)}, abierto)
    assert not L.es_reenvio("okx", {"sz": "1"}, abierto)                                    # sin hora legible no se descarta nada
    assert L.es_reenvio("bybit", {"T": MS}, abierto) and not L.es_reenvio("bybit", {"ts": MS}, abierto)


def test_ya_esta_busca_en_el_archivo_del_dia_plano_o_comprimido(tmp_path):
    e = L.Escritor(tmp_path)
    ev = L.eventos_okx(OKX)[0]
    assert not e.ya_esta("okx", ev)
    e.escribir("okx", ev, MS)
    assert e.ya_esta("okx", ev)
    assert not e.ya_esta("okx", {**ev, "sz": "999"}), "un evento distinto no cuenta como repetido"
    assert not e.ya_esta("okx", {"sz": "1"}), "sin hora no se puede ubicar el día: no se descarta"
    e.comprimir_cerrados(L.dia_de(MS + 86_400_000))                                          # ahora sólo existe el .gz
    assert e.ya_esta("okx", ev) and not e.ya_esta("okx", {**ev, "sz": "999"})


def _fuente(tmp_path, abierto_ms):
    f = L.Fuente("okx", "wss://x", [], lambda: "ping", L.eventos_okx, L.Escritor(tmp_path), threading.Event())
    f.abierto_ms = abierto_ms
    return f


def test_la_fuente_no_duplica_el_reenvio_pero_si_escribe_lo_en_vivo(tmp_path):
    f = _fuente(tmp_path, abierto_ms=MS + 500_000)
    msg = json.dumps(OKX)                                                                    # sus eventos son de ANTES de conectar
    f._on_message(None, msg)
    f._on_message(None, msg)                                                                 # el mismo reenvío en una reconexión
    ruta = tmp_path / "okx" / f"{L.dia_de(MS)}.jsonl"
    assert len(ruta.read_text(encoding="utf-8").splitlines()) == 2, "los 2 eventos del mensaje, una sola vez"
    assert f.eventos == 2 and f.reenvios_omitidos == 2
    # un evento EN VIVO idéntico a otro ya escrito se escribe igual: no se pierden liquidaciones repetidas
    vivo = json.loads(json.dumps(OKX))
    vivo["data"][0]["details"] = [{**vivo["data"][0]["details"][0], "ts": str(MS + 600_000)}]
    for _ in range(2):
        f._on_message(None, json.dumps(vivo))
    todas = [json.loads(l) for l in ruta.read_text(encoding="utf-8").splitlines()]
    assert sum(1 for t in todas if t["e"]["ts"] == str(MS + 600_000)) == 2
    assert f.estado()["reenvios_omitidos"] == 2


def test_la_fuente_ignora_pong_y_basura_y_avisa_rechazos(tmp_path, caplog):
    f = _fuente(tmp_path, abierto_ms=0)
    f._on_message(None, "pong")
    f._on_message(None, "esto no es json")
    assert f.eventos == 0 and not list(tmp_path.rglob("*.jsonl"))
    with caplog.at_level("WARNING"):
        f._on_message(None, json.dumps({"success": False, "ret_msg": "error:handler not found"}))
    assert "rechaz" in caplog.text
    assert f.ultimo_msg_ms is not None



def test_al_abrir_se_suscribe_y_se_fija_el_instante_de_conexion(tmp_path):
    class WS:
        def __init__(self):
            self.enviados = []

        def send(self, t):
            self.enviados.append(t)
    sub = [{"op": "subscribe", "args": ["a"]}, {"op": "subscribe", "args": ["b"]}]
    f = L.Fuente("bybit", "wss://x", sub, lambda: "ping", L.eventos_bybit, L.Escritor(tmp_path), threading.Event())
    assert f.abierto_ms == 0 and not f.conectado
    ws = WS()
    antes = L.time.time() * 1000
    f._on_open(ws)
    assert f.conectado and antes - 5 <= f.abierto_ms <= L.time.time() * 1000 + 5
    assert [json.loads(x) for x in ws.enviados] == sub                                       # se suscribió a TODO
    # lo anterior a esa conexión es un reenvío; lo posterior, en vivo
    assert L.es_reenvio("bybit", {"T": int(f.abierto_ms) - 60_000}, f.abierto_ms)
    assert not L.es_reenvio("bybit", {"T": int(f.abierto_ms) + 60_000}, f.abierto_ms)
