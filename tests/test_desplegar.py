"""deploy/desplegar.py: plan por hash, protección del bot, todo-o-nada, backup, verificación y crontab. Sin red: un destino falso en memoria."""
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

_RUTA = Path(__file__).resolve().parent.parent / "deploy" / "desplegar.py"
if not _RUTA.exists():
    # En la VM se despliegan los tests pero no deploy/: este test es de la máquina de desarrollo.
    pytest.skip("deploy/desplegar.py no está en esta máquina (la VM no lo necesita)", allow_module_level=True)
_spec = importlib.util.spec_from_file_location("desplegar", _RUTA)
D = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(D)


def sha(b: bytes) -> str:
    return hashlib.sha256(b.replace(b"\r\n", b"\n")).hexdigest()


class VMFalsa:
    """Imita DestinoSSH: un dict (destino, ruta) -> bytes."""

    def __init__(self, archivos, cron="", corrupta=None, destinos=None):
        self.archivos = dict(archivos)
        self.cron = cron
        self.subidas = []
        self.backups = []
        self.corrupta = corrupta or set()
        self.cron_backup = None

    def __call__(self, host, destinos):                   # hace de fábrica
        return self

    def leer_estado(self, items):
        hashes = {k: sha(v) for k, v in self.archivos.items() if k in {(i["destino"], i["ruta"]) for i in items}}
        inventario = {k for k in self.archivos if k[0] in ("liq", "ciclo", "informe")}
        return hashes, inventario

    def hash_remoto(self, destino, rel):
        v = self.archivos.get((destino, rel))
        return sha(v) if v is not None else None

    def subir(self, destino, rel, datos, ejecutable, backup_dir):
        if (destino, rel) in self.archivos:
            self.backups.append((backup_dir, destino, rel, self.archivos[(destino, rel)]))
        self.subidas.append((destino, rel, ejecutable))
        self.archivos[(destino, rel)] = b"CORRUPTO" if (destino, rel) in self.corrupta else datos

    def crontab(self):
        return self.cron

    def instalar_crontab(self, texto, backup):
        self.cron_backup = (backup, self.cron)
        self.cron = texto


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    for rel, contenido in {
        "a.py": b"print('a')\r\n",                       # CRLF en el repo (Windows): se compara y se sube con LF
        "b.py": b"print('b')\n",
        "run.sh": b"#!/bin/sh\necho hi\n",
        "execution/bot.py": b"BOT = 1\n",
        "tests/test_x.py": b"def test_x(): pass\n",
        "bot_cron.sh": b"nuevo\n",
    }.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_bytes(contenido)
    man = {
        "version": 1, "destinos": {"liq": "~/liq-collector", "home": "~"},
        "globs": [{"repo": "execution/*.py", "destino": "liq", "carpeta": "execution"}, {"repo": "tests/test_*.py", "destino": "liq", "carpeta": "tests"}],
        "archivos": [["a.py", "liq", "a.py"], ["b.py", "liq", "b.py"], ["run.sh", "liq", "run.sh"]],
        "excluidos": [{"repo": "bot_cron.sh", "destino": "liq", "ruta": "bot_cron.sh", "motivo": "viejo a propósito"}],
        "protegidos": ["execution/*"],
    }
    (tmp_path / "m.json").write_text(json.dumps(man), encoding="utf-8")
    (tmp_path / "crontab.vm").write_text("# comentario\n* * * * * uno\n5 * * * * dos\n", encoding="utf-8")
    monkeypatch.setattr(D, "REPO", repo)
    monkeypatch.setattr(D, "MANIFIESTO", tmp_path / "m.json")
    monkeypatch.setattr(D, "CRONTAB_VM", tmp_path / "crontab.vm")
    monkeypatch.setattr(D.sys, "stdout", D.sys.stdout)
    return repo, tmp_path


def vm_igual():
    return VMFalsa({("liq", "a.py"): b"print('a')\n", ("liq", "b.py"): b"print('b')\n", ("liq", "run.sh"): b"#!/bin/sh\necho hi\n",
                    ("liq", "execution/bot.py"): b"BOT = 1\n", ("liq", "tests/test_x.py"): b"def test_x(): pass\n",
                    ("liq", "bot_cron.sh"): b"viejo\n"}, cron="* * * * * uno\n5 * * * * dos\n")


def correr(argv, vm, entorno):
    repo, _ = entorno

    def main():
        import sys
        # main() usa REPO y MANIFIESTO del módulo (parcheados); la fábrica devuelve la VM falsa
        return D.main(argv, fabrica=vm)
    return main()


def test_plan_sin_cambios_devuelve_0_y_no_sube_nada(entorno):
    vm = vm_igual()
    assert correr([], vm, entorno) == 0
    assert vm.subidas == []


def test_crlf_del_repo_no_cuenta_como_diferencia(entorno):
    vm = vm_igual()                                       # a.py en la VM tiene LF y en el repo CRLF
    assert correr(["--json"], vm, entorno) == 0


def test_plan_detecta_actualizar_y_nuevo_sin_aplicar(entorno):
    vm = vm_igual()
    vm.archivos[("liq", "b.py")] = b"print('viejo')\n"
    del vm.archivos[("liq", "run.sh")]
    assert correr([], vm, entorno) == 1                   # hay diferencias
    assert vm.subidas == []                               # planificar NUNCA cambia nada


def test_aplicar_sube_hace_backup_y_verifica(entorno):
    vm = vm_igual()
    vm.archivos[("liq", "b.py")] = b"print('viejo')\n"
    del vm.archivos[("liq", "run.sh")]
    assert correr(["--aplicar"], vm, entorno) == 0
    assert vm.archivos[("liq", "b.py")] == b"print('b')\n"
    assert ("liq", "run.sh", True) in vm.subidas          # los .sh quedan ejecutables
    assert [b[1:3] for b in vm.backups] == [("liq", "b.py")] and vm.backups[0][3] == b"print('viejo')\n"
    assert vm.backups[0][0].startswith("deploy-backups/")
    assert ("liq", "a.py", False) not in vm.subidas       # lo idéntico no se vuelve a subir


def test_lo_que_se_sube_va_con_lf_aunque_el_repo_tenga_crlf(entorno):
    vm = vm_igual()
    del vm.archivos[("liq", "a.py")]                      # a.py está con CRLF en el repo
    assert correr(["--aplicar"], vm, entorno) == 0
    assert vm.archivos[("liq", "a.py")] == b"print('a')\n" and b"\r" not in vm.archivos[("liq", "a.py")]


def test_protegidos_abortan_todo_antes_de_subir_nada(entorno):
    vm = vm_igual()
    vm.archivos[("liq", "b.py")] = b"print('viejo')\n"                 # cambio permitido
    vm.archivos[("liq", "execution/bot.py")] = b"BOT = 0\n"            # cambio PROTEGIDO
    assert correr(["--aplicar"], vm, entorno) == 3
    assert vm.subidas == [] and vm.archivos[("liq", "b.py")] == b"print('viejo')\n"      # ni siquiera lo permitido: todo o nada
    assert correr(["--aplicar", "--incluir-protegidos"], vm, entorno) == 0
    assert vm.archivos[("liq", "execution/bot.py")] == b"BOT = 1\n"


def test_hash_remoto_distinto_es_error(entorno):
    vm = vm_igual()
    vm.archivos[("liq", "b.py")] = b"print('viejo')\n"
    vm.corrupta = {("liq", "b.py")}
    assert correr(["--aplicar"], vm, entorno) == 4


def test_excluidos_no_se_suben_aunque_difieran(entorno):
    vm = vm_igual()                                       # bot_cron.sh en la VM es "viejo" y en el repo "nuevo"
    assert correr(["--aplicar"], vm, entorno) == 0
    assert vm.archivos[("liq", "bot_cron.sh")] == b"viejo\n" and vm.subidas == []


def test_huerfanos_se_informan_y_no_se_tocan(entorno):
    vm = vm_igual()
    vm.archivos[("liq", "resto.py")] = b"x"
    plan = D.armar_plan(*_args_plan(entorno, vm))
    assert plan["huerfanos"] == [("liq", "resto.py")]
    assert correr(["--aplicar"], vm, entorno) == 0 and ("liq", "resto.py") in vm.archivos


def _args_plan(entorno, vm):
    man = D.cargar_manifiesto()
    rh, _ = D._leer_repo(man["items"], D.REPO)
    vh, inv = vm.leer_estado(man["items"])
    return man["items"], man["excluidos"], rh, vh, inv


def test_solo_limita_el_alcance(entorno):
    vm = vm_igual()
    vm.archivos[("liq", "b.py")] = b"print('viejo')\n"
    vm.archivos[("liq", "tests/test_x.py")] = b"viejo\n"
    assert correr(["--aplicar", "--solo", "tests/*"], vm, entorno) == 0
    assert vm.archivos[("liq", "tests/test_x.py")] == b"def test_x(): pass\n"
    assert vm.archivos[("liq", "b.py")] == b"print('viejo')\n"


def test_manifiesto_invalido(entorno, tmp_path):
    repo, base = entorno
    m = json.loads((base / "m.json").read_text())
    m["archivos"].append(["no_existe.py", "liq", "no_existe.py"])
    m["archivos"].append(["b.py", "liq", "a.py"])                       # destino repetido
    m["excluidos"].append({"repo": "a.py", "destino": "liq", "ruta": "a.py", "motivo": "x"})
    (base / "m2.json").write_text(json.dumps(m), encoding="utf-8")
    with pytest.raises(ValueError) as e:
        D.cargar_manifiesto(base / "m2.json", repo)
    msg = str(e.value)
    assert "no_existe.py: no existe en el repo" in msg and "ya lo ocupa" in msg and "en excluidos" in msg


def test_crontab_se_compara_y_se_instala_con_backup(entorno):
    vm = vm_igual()
    vm.cron = "* * * * * uno\n9 9 * * * extra\n"
    assert correr(["--aplicar"], vm, entorno) == 0 and vm.cron_backup is None       # sin --cron no se toca
    assert correr(["--aplicar", "--cron"], vm, entorno) == 0
    assert vm.cron_backup[1] == "* * * * * uno\n9 9 * * * extra\n"                  # lo anterior queda respaldado
    assert "5 * * * * dos" in vm.cron
    assert D.diferencias_crontab(vm.cron, (entorno[1] / "crontab.vm").read_text()) == {"solo_en_vm": [], "solo_en_archivo": [], "duplicadas_en_vm": []}


def test_diferencias_crontab_ignora_comentarios_y_orden_y_marca_duplicadas():
    d = D.diferencias_crontab("# x\n\nb\na\na\n", "a\nb\n")
    assert d == {"solo_en_vm": [], "solo_en_archivo": [], "duplicadas_en_vm": ["a"]}


def test_normalizacion_de_fin_de_linea():
    assert D.normalizar(b"a\r\nb\r\n") == b"a\nb\n" and D.normalizar(b"a\nb\n") == b"a\nb\n"
    assert D.sha_contenido(b"x\r\ny\r\n") == D.sha_contenido(b"x\ny\n") == hashlib.sha256(b"x\ny\n").hexdigest()
    assert D.sha_contenido(b"x\ny\n") != D.sha_contenido(b"x\ny\nz\n")


def test_es_protegido():
    p = ["execution/*", "bot_*.py", "correr_bot.sh"]
    assert D.es_protegido("execution/ciclo.py", p) and D.es_protegido("bot_sim.py", p) and D.es_protegido("correr_bot.sh", p)
    assert not D.es_protegido("qa/captura.py", p) and not D.es_protegido("healthcheck.py", p)


def test_el_manifiesto_real_es_valido():
    """El manifiesto del repo carga, no tiene destinos repetidos y los protegidos cubren el bot y el modelo."""
    real = Path(__file__).resolve().parent.parent
    man = D.cargar_manifiesto(real / "deploy" / "manifiesto.json", real)
    repos = {i["repo"]: i for i in man["items"]}
    for ruta in ("execution/ciclo.py", "signals/motor.py", "bot_signals.py", "correr_bot.sh", "correr_bot_real.sh", "liq_pools_eventos.py", "mapa_largo_generar.py", "validacion.py"):
        assert repos[ruta]["protegido"], ruta
    for ruta in ("vm/home/healthcheck.py", "vm/liq-collector/contexto_macro.py", "vm/liq-collector/archivar_mapa_largo.py", "qa/captura.py"):
        assert ruta in repos and not repos[ruta]["protegido"], ruta
    assert "bot_cron.sh" not in repos and "btc_cycle/collector.py" not in repos             # excluidos con motivo
    assert all(e["motivo"] for e in man["excluidos"])


# ── Crons de la instancia REAL: `--cron` no puede borrarlos ──────────────────────────────

REAL1 = "14,29,44,59 * * * * flock -n /tmp/liq-real-senales.lock -c '/home/ubuntu/liq-collector/correr_bot_real.sh senales >> /home/ubuntu/liq-real/bot_signals.log 2>&1'"
REAL2 = "12,27,42,57 * * * * flock -n /tmp/liq-real-ciclo.lock -c '/home/ubuntu/liq-collector/correr_bot_real.sh ciclo >> /home/ubuntu/liq-real/bot.log 2>&1'"
DEMO = "3-58/5 * * * * timeout 300 /home/ubuntu/liq-collector/correr_bot.sh vencidas >> /home/ubuntu/liq-collector/bot_vencidas.log 2>&1"


def test_aplicar_cron_preserva_las_lineas_de_la_instancia_real(entorno):
    vm = vm_igual()
    vm.cron = f"* * * * * uno\n9 9 * * * extra\n{REAL1}\n{REAL2}\n"
    assert correr(["--aplicar", "--cron"], vm, entorno) == 0
    assert REAL1 in vm.cron and REAL2 in vm.cron                  # no se borraron
    assert "9 9 * * * extra" not in vm.cron                       # lo demás sigue gestionado por crontab.vm
    assert "5 * * * * dos" in vm.cron
    assert vm.cron_backup[1].count("correr_bot_real.sh") == 2     # y el crontab anterior quedó respaldado entero


def test_las_lineas_reales_no_cuentan_como_deriva(entorno):
    """Si sólo difieren las reales, el plan no pide reinstalar el crontab ni marca 'sólo en la VM'."""
    vm = vm_igual()
    vm.cron = f"* * * * * uno\n5 * * * * dos\n{REAL1}\n"
    assert correr(["--aplicar", "--cron"], vm, entorno) == 0 and vm.cron_backup is None
    d = D.diferencias_crontab(vm.cron, (entorno[1] / "crontab.vm").read_text())
    assert d["solo_en_vm"] == [] and d["solo_en_archivo"] == []


def test_el_cron_del_bot_demo_no_se_confunde_con_el_real(entorno):
    """correr_bot.sh (demo) NO es una marca de la instancia real: si no está en crontab.vm, se saca como siempre."""
    assert not D.es_cron_real(DEMO) and D.es_cron_real(REAL1) and D.es_cron_real(REAL2)
    vm = vm_igual()
    vm.cron = f"* * * * * uno\n5 * * * * dos\n{DEMO}\n"
    assert correr(["--aplicar", "--cron"], vm, entorno) == 0
    assert DEMO not in vm.cron


def test_crontab_a_instalar():
    deseado = "# c\na\nb\n"
    assert D.crontab_a_instalar("a\n", deseado) == deseado                        # sin reales: igual que antes
    out = D.crontab_a_instalar(f"a\n{REAL1}\n", deseado)
    assert out.startswith(deseado.rstrip("\n")) and out.rstrip("\n").endswith(REAL1) and "preservadas" in out
    # si crontab.vm ya la trae, no se duplica
    assert D.crontab_a_instalar(f"{REAL1}\n", deseado + REAL1 + "\n").count(REAL1) == 1
