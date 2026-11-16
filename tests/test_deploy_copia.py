"""deploy.sh se ejecuta desde una copia temporal: editarlo mientras corre no rompe la corrida (pasó el 2026-11-16)."""
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
DEPLOY = RAIZ / "deploy" / "deploy.sh"


def _bash():
    for c in (r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files (x86)\Git\bin\bash.exe", shutil.which("bash")):
        if c and os.path.exists(c):
            try:
                if subprocess.run([c, "-c", "echo ok"], capture_output=True, text=True, timeout=20).stdout.strip() == "ok":
                    return c
            except (OSError, subprocess.SubprocessError):
                pass
    return None


BASH = _bash()
if BASH is None or not DEPLOY.exists():
    pytest.skip("hace falta bash y deploy/deploy.sh", allow_module_level=True)


def _preambulo():
    """Desde `set -euo pipefail` hasta el `trap` (el bloque que hace la copia)."""
    t = DEPLOY.read_text(encoding="utf-8").replace("\r\n", "\n")
    i = t.index("set -euo pipefail")
    j = t.index("trap 'rm -f", i)
    return t[i:t.index("\n", j) + 1]


def test_el_deploy_arranca_con_el_bloque_de_la_copia_temporal():
    t = DEPLOY.read_text(encoding="utf-8")
    assert "DEPLOY_DESDE_TEMPORAL" in t and 'SCRIPT_DIR="${DEPLOY_SCRIPT_DIR:-' in t and "exec bash" in t


def test_editar_el_script_mientras_corre_no_rompe_la_corrida(tmp_path):
    script = tmp_path / "lento.sh"
    script.write_text(_preambulo() + 'echo "carpeta=$(basename "${DEPLOY_SCRIPT_DIR}")"\nsleep 4\necho "paso_dos"\necho "fin"\n', encoding="utf-8", newline="\n")
    p = subprocess.Popen([BASH, str(script)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={**os.environ, "TMPDIR": str(tmp_path)})
    time.sleep(1.5)
    # un editor que mete texto al principio y cambia todos los offsets
    script.write_text("# editado en caliente\n" * 50 + script.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    out, err = p.communicate(timeout=30)
    assert p.returncode == 0, err
    assert "carpeta=" + tmp_path.name in out and "paso_dos" in out and out.strip().endswith("fin"), (out, err)
    assert not list(tmp_path.glob("deploy-*.sh")), "la copia temporal se borra al terminar"
