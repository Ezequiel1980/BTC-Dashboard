import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "deploy" / "escanear_secretos.py"
if not SCRIPT.exists():
    import pytest
    pytest.skip("deploy/escanear_secretos.py no está desplegado acá", allow_module_level=True)
sys.path.insert(0, str(RAIZ / "deploy"))
import escanear_secretos as E  # noqa: E402

TG = "123456789:AAH" + "x" * 32
HC = "https://hc-ping.com/aaaabbbb-cccc-dddd-eeee-ffff00001111"


def _arch(tmp, nombre, texto):
    p = tmp / nombre
    p.write_text(texto, encoding="utf-8")
    return p


def test_detecta_formas_conocidas(tmp_path):
    for texto, tipo in ((f'{{"t": "{TG}"}}\n', "Telegram"), (f"ping {HC}\n", "healthchecks"),
                        ("-----BEGIN OPENSSH PRIVATE KEY-----\n", "privada"), ('api_key = "abcdefghijklmnop1234"\n', "clave=valor")):
        h = E.escanear([_arch(tmp_path, "a.jsonl", texto)])
        assert h and tipo in h[0][2], (texto, h)


def test_detecta_el_valor_real_de_un_env_aunque_no_tenga_forma_conocida(tmp_path):
    env = _arch(tmp_path, ".env", "BYBIT_ENV=demo\nBYBIT_API_SECRET=Zq8vL2mN4pR7tY1w\nBOT_VARIANTE_ACTIVA=V1\n")
    f = _arch(tmp_path, "datos.jsonl", '{"ok": 1}\n{"nota": "Zq8vL2mN4pR7tY1w"}\n')
    h = E.escanear([f], [env])
    assert h == [(str(f), 2, "valor real de un .env")]


def test_un_archivo_que_es_solo_el_secreto_tambien_cuenta(tmp_path):
    env = _arch(tmp_path, "panel_token", "t0ken-de-prueba-largo-1234567890\n")
    assert E.valores_secretos([env]) == ["t0ken-de-prueba-largo-1234567890"]


def test_no_marca_valores_inocuos(tmp_path):
    env = _arch(tmp_path, ".env", "BYBIT_ENV=demo\nBOT_VARIANTE_ACTIVA=V1\nX_KEY=on\n")
    assert E.valores_secretos([env]) == []
    assert E.escanear([_arch(tmp_path, "a.jsonl", '{"modo": "demo", "variante": "V1", "px": 65000.5}\n')], [env]) == []


def test_nunca_imprime_lo_encontrado(tmp_path):
    f = _arch(tmp_path, "a.jsonl", f'{{"t": "{TG}"}}\n')
    r = subprocess.run([sys.executable, str(SCRIPT), str(f)], capture_output=True, text=True)
    assert r.returncode == 1 and TG not in r.stdout + r.stderr and "a.jsonl:1" in r.stdout


def test_limpio_sale_con_cero(tmp_path):
    f = _arch(tmp_path, "a.jsonl", '{"symbol": "BTCUSDT", "px": 65000}\n')
    r = subprocess.run([sys.executable, str(SCRIPT), str(f)], capture_output=True, text=True)
    assert r.returncode == 0 and "sin hallazgos" in r.stdout
