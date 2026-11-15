"""
El botón de reanudar el bot: lo que NO puede pasar es que se levante el freno sin chequeos, sin token, o que
alguien pueda adivinar el token a fuerza bruta.
"""

import json
import os
import stat
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bot_control as B  # noqa: E402
from execution import control, kill_switch  # noqa: E402

TOKEN = "t0ken-de-prueba-largo-1234567890"


# --- El servidor ----------------------------------------------------------------------------

@pytest.fixture
def servidor():
    llamadas = []

    def ejecutar(quien):
        llamadas.append(quien)
        return 200, {"ok": True, "codigo": "reanudado", "mensaje": "listo"}

    lim = B.Limitador(maximo=3, ventana=600)
    # `entorno` explícito: sin esto el servidor lee el entorno real de la máquina (bot_status.json / ~/liq-bot/.env), y en la VM
    # (bot en demo) el token no se exige desde 127.0.0.1: el test pasaba en Windows y fallaba en la VM. None = falla cerrado.
    srv = B.crear_servidor("127.0.0.1", 0, TOKEN, ejecutar=ejecutar, limitador=lim, entorno=lambda: None)
    hilo = threading.Thread(target=srv.serve_forever, daemon=True)
    hilo.start()
    yield srv, llamadas, lim
    srv.shutdown()
    srv.server_close()


def _post(srv, ruta="/reanudar", token=TOKEN, cuerpo=None, headers=None):
    url = f"http://127.0.0.1:{srv.server_address[1]}{ruta}"
    datos = json.dumps({"confirmo": True} if cuerpo is None else cuerpo).encode()
    h = {"Content-Type": "application/json", **(headers or {})}
    if token is not None:
        h["X-Panel-Token"] = token
    req = urllib.request.Request(url, data=datos, headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_con_el_token_correcto_reanuda(servidor):
    srv, llamadas, _ = servidor
    codigo, r = _post(srv)
    assert codigo == 200 and r["ok"] and llamadas == ["panel:127.0.0.1"]


def test_sin_token_o_con_token_equivocado_no_ejecuta_nada(servidor):
    srv, llamadas, _ = servidor
    assert _post(srv, token=None)[0] == 401
    assert _post(srv, token="equivocado")[0] == 401
    assert llamadas == []


def test_sin_confirmacion_explicita_no_ejecuta(servidor):
    srv, llamadas, _ = servidor
    assert _post(srv, cuerpo={})[0] == 400
    assert _post(srv, cuerpo={"confirmo": "si"})[0] == 400          # tiene que ser exactamente true
    assert llamadas == []


def test_tras_los_intentos_fallidos_la_ip_queda_bloqueada_incluso_con_el_token_bueno(servidor):
    srv, llamadas, _ = servidor
    for _ in range(3):
        assert _post(srv, token="mal")[0] == 401
    codigo, r = _post(srv, token=TOKEN)                              # ya ni el token bueno sirve
    assert codigo == 429 and r["codigo"] == "bloqueado" and llamadas == []


def test_un_acierto_borra_los_fallos_previos(servidor):
    srv, llamadas, lim = servidor
    _post(srv, token="mal")
    _post(srv, token="mal")
    assert _post(srv)[0] == 200
    assert not lim.bloqueada("127.0.0.1")


def test_el_bloqueo_se_levanta_pasada_la_ventana():
    t = [1000.0]
    lim = B.Limitador(maximo=2, ventana=600, reloj=lambda: t[0])
    lim.fallo("1.2.3.4")
    lim.fallo("1.2.3.4")
    assert lim.bloqueada("1.2.3.4")
    t[0] += 601
    assert not lim.bloqueada("1.2.3.4")
    assert not lim.bloqueada("5.6.7.8")                              # otra IP no se ve afectada


def test_solo_existe_la_accion_de_reanudar(servidor):
    srv, llamadas, _ = servidor
    assert _post(srv, ruta="/frenar")[0] == 404
    assert _post(srv, ruta="/")[0] == 404
    assert llamadas == []


def test_el_cuerpo_invalido_o_enorme_se_rechaza(servidor):
    srv, llamadas, _ = servidor
    req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/reanudar", data=b"no es json",
                                 headers={"X-Panel-Token": TOKEN}, method="POST")
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=5)
    assert e.value.code == 400
    grande = {"confirmo": True, "relleno": "x" * 5000}
    assert _post(srv, cuerpo=grande)[0] == 400
    assert llamadas == []


def test_un_origen_distinto_del_host_se_rechaza(servidor):
    srv, llamadas, _ = servidor
    codigo, _ = _post(srv, headers={"Origin": "http://sitio-malicioso.example"})
    assert codigo == 403 and llamadas == []


def test_la_ip_real_viene_del_encabezado_de_nginx(servidor):
    srv, llamadas, _ = servidor
    _post(srv, headers={"X-Real-IP": "192.168.1.50"})
    assert llamadas == ["panel:192.168.1.50"]


def test_la_salud_responde_sin_token(servidor):
    srv, _, _ = servidor
    with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/salud", timeout=5) as r:
        # sin bot_status.json no se conoce el entorno: falla cerrado, hace falta token
        assert json.loads(r.read()) == {"ok": True, "requiere_token": True}


# --- El token ---------------------------------------------------------------------------------

def test_crear_token_genera_uno_largo_con_permisos_600_y_no_lo_pisa(tmp_path):
    ruta = tmp_path / "liq-bot" / "panel_token"
    assert B.crear_token(ruta) is True
    token = B.leer_token(ruta)
    assert token and len(token) >= B.TOKEN_MIN_LARGO
    if os.name != "nt":
        assert stat.S_IMODE(os.stat(ruta).st_mode) == 0o600
    assert B.crear_token(ruta) is False                              # idempotente
    assert B.leer_token(ruta) == token


def test_un_token_corto_o_ausente_no_es_valido(tmp_path):
    assert B.leer_token(tmp_path / "no-existe") is None
    corto = tmp_path / "corto"
    corto.write_text("1234\n")
    assert B.leer_token(corto) is None


def test_sin_token_el_servidor_no_arranca(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "TOKEN_PATH", tmp_path / "nada")
    assert B.main([]) == 2


# --- La ejecución real: llama al corredor del bot --------------------------------------------------

def test_ejecutar_traduce_las_salidas_del_corredor(tmp_path, monkeypatch):
    script = tmp_path / "corredor.sh"
    script.write_text('#!/bin/sh\necho \'{"ok": false, "codigo": "chequeos", "problemas": ["x"]}\'\nexit 1\n')
    script.chmod(0o755)
    monkeypatch.setattr(B, "CORREDOR", str(script))
    if os.name == "nt":
        pytest.skip("necesita /bin/sh")
    codigo, r = B.ejecutar_reanudar("panel:1.2.3.4")
    assert codigo == 409 and r["problemas"] == ["x"]
    script.write_text('#!/bin/sh\necho \'{"ok": true, "codigo": "reanudado"}\'\n')
    assert B.ejecutar_reanudar("panel:1.2.3.4")[0] == 200
    script.write_text("#!/bin/sh\necho basura\n")
    assert B.ejecutar_reanudar("panel:1.2.3.4")[0] == 500


# --- Los chequeos antes de levantar el freno -------------------------------------------------------

@pytest.fixture
def freno(tmp_path, monkeypatch):
    monkeypatch.setattr(kill_switch, "DATA_DIR", tmp_path)
    for nombre in ("ESTADO_PATH", "PATH"):
        if hasattr(kill_switch, nombre):
            monkeypatch.setattr(kill_switch, nombre, tmp_path / "bot_kill_switch.json")
    monkeypatch.setattr(control, "REGISTRO", tmp_path / "bot_reanudaciones.jsonl")
    kill_switch.disparar("pérdida diaria -3.76R (tope -3.0R)")
    return tmp_path


def _rec(monkeypatch, puede=True, desacuerdos=None, motivo=None):
    from signals import reconciliacion
    monkeypatch.setattr(reconciliacion, "reconciliar", lambda: {
        "puede_operar": puede, "ok": puede, "desacuerdos": desacuerdos or [], "motivo": motivo})


def _capital(monkeypatch, valor=49_585.0):
    from signals import capital
    monkeypatch.setattr(capital, "capital_del_bot", lambda forzar=False: valor)


def _sin_telegram(monkeypatch):
    from execution import avisos
    enviados = []
    monkeypatch.setattr(avisos, "alarma", lambda t, c: enviados.append((t, c)) or True)
    return enviados


def test_si_todo_esta_bien_reanuda_deja_registro_y_avisa(freno, monkeypatch):
    _rec(monkeypatch)
    _capital(monkeypatch)
    avisos = _sin_telegram(monkeypatch)
    r = control.reanudar_con_chequeos("panel:192.168.1.50")
    assert r["ok"] and r["codigo"] == "reanudado"
    assert not kill_switch.activo()
    assert kill_switch.leer()["reanudado_por"] == "panel:192.168.1.50"
    lineas = (freno / "bot_reanudaciones.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(lineas[-1])["ok"] is True and "pérdida diaria" in json.loads(lineas[-1])["motivo_freno"]
    assert avisos and "Bot reanudado" in avisos[0][0]


def test_una_posicion_desconocida_impide_reanudar(freno, monkeypatch):
    _rec(monkeypatch, puede=False, desacuerdos=[{"tipo": "huerfana", "symbol": "BTCUSDT", "detalle": "abierta y el bot no la puso"}])
    _capital(monkeypatch)
    _sin_telegram(monkeypatch)
    r = control.reanudar_con_chequeos("panel:x")
    assert not r["ok"] and r["codigo"] == "chequeos"
    assert any("huerfana" in p and "BTCUSDT" in p for p in r["problemas"])
    assert kill_switch.activo()                                      # el freno SIGUE puesto


def test_si_no_se_puede_consultar_bybit_no_se_reanuda(freno, monkeypatch):
    _rec(monkeypatch, puede=False, motivo="no se pudo consultar el exchange")
    _capital(monkeypatch)
    r = control.reanudar_con_chequeos("panel:x")
    assert not r["ok"] and "no se pudo consultar el exchange" in r["problemas"][0] and kill_switch.activo()


def test_si_la_reconciliacion_revienta_no_se_reanuda(freno, monkeypatch):
    from signals import reconciliacion

    def mal():
        raise RuntimeError("API caída")
    monkeypatch.setattr(reconciliacion, "reconciliar", mal)
    _capital(monkeypatch)
    r = control.reanudar_con_chequeos("panel:x")
    assert not r["ok"] and "API caída" in r["problemas"][0] and kill_switch.activo()


def test_sin_saldo_en_usdt_no_se_reanuda(freno, monkeypatch):
    _rec(monkeypatch)
    _capital(monkeypatch, valor=None)
    r = control.reanudar_con_chequeos("panel:x")
    assert not r["ok"] and any("saldo en USDT" in p for p in r["problemas"]) and kill_switch.activo()


def test_se_acumulan_todos_los_problemas(freno, monkeypatch):
    _rec(monkeypatch, puede=False, desacuerdos=[{"tipo": "sin_stop", "symbol": "ETHUSDT", "detalle": "sin stop"}])
    _capital(monkeypatch, valor=None)
    r = control.reanudar_con_chequeos("panel:x")
    assert len(r["problemas"]) == 2


def test_no_se_reanuda_lo_que_no_esta_frenado(freno, monkeypatch):
    kill_switch.reanudar("manual")
    _rec(monkeypatch)
    _capital(monkeypatch)
    r = control.reanudar_con_chequeos("panel:x")
    assert not r["ok"] and r["codigo"] == "no_frenado"


def test_un_rechazo_tambien_queda_registrado(freno, monkeypatch):
    _rec(monkeypatch, puede=False, motivo="desacuerdo")
    _capital(monkeypatch)
    control.reanudar_con_chequeos("panel:x")
    ultimo = json.loads((freno / "bot_reanudaciones.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert ultimo["ok"] is False and ultimo["problemas"]


def test_si_falla_el_aviso_igual_reanuda(freno, monkeypatch):
    from execution import avisos
    _rec(monkeypatch)
    _capital(monkeypatch)

    def mal(t, c):
        raise RuntimeError("telegram caído")
    monkeypatch.setattr(avisos, "alarma", mal)
    assert control.reanudar_con_chequeos("panel:x")["ok"] is True
    assert not kill_switch.activo()


# --- El comando de la línea de comandos --------------------------------------------------------------

@pytest.fixture
def cli_aislado():
    """
    Importar `execution.cli` trae consigo `resumen`, que fija su carpeta de datos al importarse. Si eso
    pasa antes de que otro test fije la suya, el módulo queda con la ruta equivocada para todos los
    siguientes. Se quita todo lo que el import dejó, en sys.modules y como atributo del paquete.
    """
    import execution
    antes_modulos = set(sys.modules)
    antes_attrs = set(vars(execution))
    yield
    for nombre in set(sys.modules) - antes_modulos:
        if nombre.startswith("execution"):
            del sys.modules[nombre]
    for nombre in set(vars(execution)) - antes_attrs:
        delattr(execution, nombre)


def test_el_cli_devuelve_solo_json_y_el_codigo_de_salida(freno, monkeypatch, capsys, cli_aislado):
    from execution import cli
    _rec(monkeypatch, puede=False, motivo="desacuerdo")
    _capital(monkeypatch)
    rc = cli.main(["reanudar-seguro", "panel:1.1.1.1"])
    salida = capsys.readouterr().out
    assert rc == 1 and json.loads(salida)["codigo"] == "chequeos"
    _rec(monkeypatch)
    _sin_telegram(monkeypatch)
    rc = cli.main(["reanudar-seguro", "panel:1.1.1.1"])
    assert rc == 0 and json.loads(capsys.readouterr().out)["ok"] is True



# --- Sin token desde la red propia y con el bot en DEMO -----------------------------------------

def test_requiere_token_solo_se_omite_en_demo_y_red_propia():
    assert B.requiere_token("192.168.1.20", "demo") is False
    assert B.requiere_token("172.26.176.1", "demo") is False
    assert B.requiere_token("127.0.0.1", "demo") is False
    assert B.requiere_token("186.22.17.13", "demo") is True, "una dirección pública siempre exige token"
    assert B.requiere_token("192.168.1.20", "mainnet") is True, "con plata real siempre exige token"
    assert B.requiere_token("192.168.1.20", None) is True, "si no se puede confirmar el entorno, falla cerrado"
    assert B.requiere_token("no-es-una-ip", "demo") is True


def test_la_variable_de_entorno_puede_apagar_la_excepcion(monkeypatch):
    monkeypatch.setattr(B, "SIN_TOKEN_EN_RED_PROPIA", False)
    assert B.requiere_token("192.168.1.20", "demo") is True


@pytest.fixture
def servidor_demo():
    llamadas = []
    entorno = {"v": "demo"}

    def ejecutar(quien):
        llamadas.append(quien)
        return 200, {"ok": True, "codigo": "reanudado", "mensaje": "listo"}

    srv = B.crear_servidor("127.0.0.1", 0, TOKEN, ejecutar=ejecutar, limitador=B.Limitador(maximo=3, ventana=600),
                           entorno=lambda: entorno["v"])
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv, llamadas, entorno
    srv.shutdown()
    srv.server_close()


def test_desde_la_red_propia_y_en_demo_reanuda_sin_token(servidor_demo):
    srv, llamadas, _ = servidor_demo
    codigo, r = _post(srv, token=None, headers={"X-Real-IP": "192.168.1.20"})
    assert codigo == 200 and r["ok"] and llamadas == ["panel:192.168.1.20"]


def test_sin_token_sigue_exigiendo_la_confirmacion_explicita(servidor_demo):
    srv, llamadas, _ = servidor_demo
    assert _post(srv, token=None, cuerpo={}, headers={"X-Real-IP": "192.168.1.20"})[0] == 400 and llamadas == []


def test_desde_una_ip_publica_pide_token_aunque_sea_demo(servidor_demo):
    srv, llamadas, _ = servidor_demo
    assert _post(srv, token=None, headers={"X-Real-IP": "186.22.17.13"})[0] == 401 and llamadas == []
    assert _post(srv, token=TOKEN, headers={"X-Real-IP": "186.22.17.13"})[0] == 200


def test_en_mainnet_pide_token_incluso_desde_la_red_propia(servidor_demo):
    srv, llamadas, entorno = servidor_demo
    entorno["v"] = "mainnet"
    assert _post(srv, token=None, headers={"X-Real-IP": "192.168.1.20"})[0] == 401 and llamadas == []


def test_la_salud_informa_si_hace_falta_token(servidor_demo):
    srv, _, entorno = servidor_demo

    def salud(ip):
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/salud", headers={"X-Real-IP": ip})
        return json.loads(urllib.request.urlopen(req, timeout=5).read())
    assert salud("192.168.1.20") == {"ok": True, "requiere_token": False}
    assert salud("186.22.17.13")["requiere_token"] is True
    entorno["v"] = "mainnet"
    assert salud("192.168.1.20")["requiere_token"] is True


def test_los_intentos_sin_token_desde_la_red_propia_no_bloquean_ni_cuentan_fallos(servidor_demo):
    srv, llamadas, _ = servidor_demo
    for _ in range(5):
        assert _post(srv, token=None, headers={"X-Real-IP": "192.168.1.20"})[0] == 200
    assert len(llamadas) == 5
