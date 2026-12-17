"""escanear_tar.py: busca valores reales de .env dentro de un tar, sin imprimirlos, y rechaza archivos que no deben ir en una copia."""
import importlib.util
import io
import tarfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("escanear_tar", RAIZ / "deploy" / "escanear_tar.py")
et = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(et)

SECRETO = "Zq8vL2mN4pR7tY1wCCCC"


def _tar(miembros: dict) -> io.BytesIO:
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w") as tf:
        for nombre, datos in miembros.items():
            raw = datos if isinstance(datos, bytes) else datos.encode()
            ti = tarfile.TarInfo(nombre)
            ti.size = len(raw)
            tf.addfile(ti, io.BytesIO(raw))
    b.seek(0)
    return b


def _env(tmp_path):
    e = tmp_path / "x.env"
    e.write_text(f"BYBIT_API_SECRET={SECRETO}\n")
    return [e]


def test_copia_limpia_no_da_hallazgos(tmp_path):
    h, leidos = et.escanear_tar(_tar({"liq-real/bot_trades.json": '{"trades": []}', "a/b.jsonl": '{"x": 1}\n'}), _env(tmp_path))
    assert h == [] and leidos == 2


def test_encuentra_el_valor_real_de_un_env_y_no_lo_devuelve(tmp_path):
    h, _ = et.escanear_tar(_tar({"liq-real/bot_trades.json": f'{{"nota": "{SECRETO}"}}'}), _env(tmp_path))
    assert h == [("liq-real/bot_trades.json", "valor real de un .env")]
    assert SECRETO not in repr(h)


def test_un_hash_de_transaccion_no_es_un_hallazgo(tmp_path):
    """El tracker guarda miles de hashes 0x + 64 hex: el escáner genérico los marcaría; este no."""
    tx = "0x" + "ab12" * 16
    h, _ = et.escanear_tar(_tar({"hl/fills.jsonl": f'{{"hash": "{tx}"}}'}), _env(tmp_path))
    assert h == []


def test_rechaza_archivos_que_no_deben_ir(tmp_path):
    m = {"liq-bot/.env": "x=1", "liq-bot/panel_token": "t", "liq-real/bitunix.env": "x", "liq-real/.env.bak-1": "x", "k/id.key": "x", "a/ok.json": "{}"}
    nombres = {n for n, _ in et.escanear_tar(_tar(m), _env(tmp_path))[0]}
    assert nombres == {"liq-bot/.env", "liq-bot/panel_token", "liq-real/bitunix.env", "liq-real/.env.bak-1", "k/id.key"}


def test_no_lee_binarios_por_extension(tmp_path):
    h, leidos = et.escanear_tar(_tar({"a/x.db": SECRETO.encode(), "a/y.xz": SECRETO.encode()}), _env(tmp_path))
    assert h == [] and leidos == 0


def test_main_sin_valores_de_env_no_da_la_copia_por_limpia(monkeypatch, capsys):
    monkeypatch.setattr(et.sys, "stdin", type("S", (), {"buffer": _tar({"a.json": "{}"})})())
    assert et.main(["--envs"]) == 2
