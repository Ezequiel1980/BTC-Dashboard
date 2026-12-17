"""backup_sombras.sh contra un remoto local (bare): sube, no repite, y NO sube nada si el escaneo encuentra un secreto."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
SH = RAIZ / "deploy" / "backup_sombras.sh"


def _bash():
    """En Windows `bash` suele ser el de WSL (sin distro instalada): se prefiere el de Git for Windows."""
    for c in (r"C:\Program Files\Gitinash.exe", r"C:\Program Files (x86)\Gitinash.exe", shutil.which("bash")):
        if c and os.path.exists(c):
            try:
                if subprocess.run([c, "-c", "echo ok"], capture_output=True, text=True, timeout=20).stdout.strip() == "ok":
                    return c
            except (OSError, subprocess.SubprocessError):
                pass
    return None


BASH = _bash()
if not SH.exists() or BASH is None or shutil.which("git") is None:
    pytest.skip("hace falta deploy/backup_sombras.sh, un bash que ande y git", allow_module_level=True)


def _git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True).stdout


@pytest.fixture
def entorno(tmp_path):
    remoto = tmp_path / "remoto.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remoto)], check=True)
    origen = tmp_path / "sombra"
    origen.mkdir()
    (origen / "a.jsonl").write_text('{"x": 1}\n')
    real = tmp_path / "real.jsonl"                                  # un enlace: el backup tiene que copiar el contenido
    real.write_text('{"oi": 5}\n')
    try:
        (origen / "oi.jsonl").symlink_to(real)
    except OSError:
        (origen / "oi.jsonl").write_text('{"oi": 5}\n')
    intentos = tmp_path / "intentos.jsonl"
    intentos.write_text('{"fase": 15}\n')
    env = tmp_path / "bot.env"
    env.write_text("BYBIT_API_SECRET=Zq8vL2mN4pR7tY1wAAAA\n")
    real_dir = tmp_path / "liq-real"
    real_dir.mkdir()
    (real_dir / "bot_trades.json").write_text('{"trades": [1]}')
    (real_dir / ".env").write_text("BITUNIX_API_SECRET=Zq8vL2mN4pR7tY1wBBBB" + chr(10))
    (real_dir / "bot_status.json").write_text('{"saldo": 1}')
    (real_dir / "bot.log").write_text("log")
    e = {**os.environ, "LIQ_BACKUP_REAL": str(real_dir), "LIQ_BACKUP_REPO": str(remoto), "LIQ_BACKUP_DIR": str(tmp_path / "clon"),
         "LIQ_BACKUP_ORIGEN": str(origen), "LIQ_BACKUP_INTENTOS": str(intentos), "LIQ_BACKUP_ENVS": str(env),
         "LIQ_BACKUP_ESCANER": str(RAIZ / "deploy" / "escanear_secretos.py"), "HOME": str(tmp_path),
         "GIT_CONFIG_GLOBAL": str(tmp_path / "gitconfig")}
    return e, remoto, origen


def _correr(e):
    return subprocess.run([BASH, str(SH)], env=e, capture_output=True, text=True)


def test_sube_los_jsonl_y_el_segundo_dia_sin_cambios_no_sube_nada(entorno):
    e, remoto, origen = entorno
    r = _correr(e)
    assert r.returncode == 0 and "ok:" in r.stdout, r.stdout + r.stderr
    assert "a.jsonl" in _git(remoto, "ls-tree", "-r", "--name-only", "main")
    assert "investigacion/intentos.jsonl" in _git(remoto, "ls-tree", "-r", "--name-only", "main")
    assert '"oi": 5' in _git(remoto, "show", "main:sombras/oi.jsonl")
    n = _git(remoto, "rev-list", "--count", "main").strip()
    assert "sin cambios" in _correr(e).stdout and _git(remoto, "rev-list", "--count", "main").strip() == n
    (origen / "a.jsonl").write_text('{"x": 1}\n{"x": 2}\n')
    assert _correr(e).returncode == 0 and int(_git(remoto, "rev-list", "--count", "main")) == int(n) + 1


def test_si_el_escaneo_encuentra_un_secreto_no_hay_commit_ni_push(entorno):
    e, remoto, origen = entorno
    assert _correr(e).returncode == 0
    antes = _git(remoto, "rev-parse", "main").strip()
    (origen / "a.jsonl").write_text('{"nota": "Zq8vL2mN4pR7tY1wAAAA"}\n')
    r = _correr(e)
    assert r.returncode == 3 and "ABORTADO" in r.stdout
    assert "Zq8vL2mN4pR7tY1wAAAA" not in r.stdout + r.stderr          # nunca imprime lo encontrado
    assert _git(remoto, "rev-parse", "main").strip() == antes
    assert "Zq8v" not in _git(remoto, "log", "-p", "--all")


def test_sin_escaner_no_sube_nada(entorno):
    e, remoto, _ = entorno
    e["LIQ_BACKUP_ESCANER"] = "/no/existe.py"
    r = _correr(e)
    assert r.returncode == 3
    assert subprocess.run(["git", "rev-parse", "main"], cwd=remoto, capture_output=True).returncode != 0


def test_sube_solo_la_lista_fija_de_la_instancia_real(entorno):
    e, remoto, _ = entorno
    assert _correr(e).returncode == 0
    arch = _git(remoto, "ls-tree", "-r", "--name-only", "main")
    assert "real/bot_trades.json" in arch
    for no in ("real/.env", "real/bot_status.json", "real/bot.log"):
        assert no not in arch


def test_si_un_secreto_del_real_aparece_en_lo_que_se_sube_no_hay_push(entorno):
    e, remoto, _ = entorno
    real_dir = Path(e["LIQ_BACKUP_REAL"])
    e["LIQ_BACKUP_ENVS"] = str(real_dir / ".env")
    (real_dir / "bot_trades.json").write_text('{"nota": "Zq8vL2mN4pR7tY1wBBBB"}')
    r = _correr(e)
    assert r.returncode == 3 and "ABORTADO" in r.stdout
    assert "Zq8vL2mN4pR7tY1wBBBB" not in r.stdout + r.stderr
    assert subprocess.run(["git", "rev-parse", "main"], cwd=remoto, capture_output=True).returncode != 0
