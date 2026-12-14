"""
deploy.sh --web-only tiene que ser SOLO el front: nada del código de la VM (bot, motor, sombras) ni del crontab.

Se corre el script de verdad con ssh/scp/rsync/node/npm/python SIMULADOS (anotan lo que se les pide y no tocan ninguna
máquina), y se mira qué comandos habría mandado.
"""
import os
import shutil
import stat
import subprocess
import textwrap
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
DEPLOY = RAIZ / "deploy" / "deploy.sh"
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(not DEPLOY.exists() or not BASH or not (RAIZ / "web" / "dist").exists()
                                or not (RAIZ / "web" / "node_modules").exists(),
                                reason="necesita deploy.sh, bash y web/ construido (corre en la máquina de desarrollo)")

FALSO = textwrap.dedent("""\
    #!/usr/bin/env bash
    # {nombre} simulado: anota lo que le piden y contesta lo mínimo para que deploy.sh siga.
    echo "{nombre} $*" >> "$LOG_FALSO"
    # los tests de front que deploy.sh corre con node imprimen líneas "  OK: ..." que el script después busca con grep
    [ "{nombre}" = node ] && echo "  OK: simulado"
    case "$*" in
      *content_type*) printf 'application/json' ;;
      *http_code*)    printf '200' ;;
      *"test -f /etc/nginx"*) printf 'yes' ;;
    esac
    exit 0
    """)


def _correr(tmp_path, *args):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    log = tmp_path / "log.txt"
    log.write_text("", encoding="utf-8")
    for n in ("ssh", "scp", "rsync", "node", "npm", "python", "python3", "curl"):
        f = bin_ / n
        f.write_text(FALSO.format(nombre=n), encoding="utf-8", newline="\n")
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ, PATH=f"{bin_}{os.pathsep}{os.environ['PATH']}", LOG_FALSO=str(log), TMPDIR=str(tmp_path))
    r = subprocess.run([BASH, str(DEPLOY), *args], cwd=RAIZ, env=env, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=300)
    return r, log.read_text(encoding="utf-8").splitlines()


def test_web_only_no_sube_codigo_ni_toca_el_crontab(tmp_path):
    r, log = _correr(tmp_path, "--web-only")
    assert r.returncode == 0, r.stdout[-800:] + r.stderr[-800:]
    assert "omitidos (--web-only)" in r.stdout
    todo = "\n".join(log)
    for prohibido in ("crontab", "/signals", "/execution", "/tests", "bot_control", "backtest_cs"):
        assert prohibido not in todo, f"--web-only mandó algo con {prohibido!r}:\n" + "\n".join(
            l for l in log if prohibido in l)
    # systemctl: la verificación final puede CONSULTAR el estado (is-active), pero no arrancar/parar/habilitar nada
    for l in log:
        if "systemctl" in l:
            assert "is-active" in l and not any(
                x in l for x in ("restart", "enable", "start ", "stop", "reload")), l
    # y sí subió el front y verificó
    assert any(l.startswith("rsync") for l in log) or any("scp -rq dist" in l or l.startswith("scp -rq") for l in log)
    assert any("http://localhost/" in l for l in log)


def test_el_deploy_completo_si_sube_el_codigo_del_bot_y_el_crontab(tmp_path):
    """Control: sin --web-only el script sigue haciendo todo lo que hacía (si no, el test de arriba no probaría nada)."""
    r, log = _correr(tmp_path)
    assert r.returncode == 0, r.stdout[-800:] + r.stderr[-800:]
    todo = "\n".join(log)
    assert "/signals" in todo and "/execution" in todo and "crontab" in todo
    assert "omitidos (--web-only)" not in r.stdout
