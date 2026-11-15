import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
if not (RAIZ / "deploy" / "cron_flock.py").exists():          # en la VM el script de deploy no se sube
    pytest.skip("deploy/cron_flock.py no está desplegado acá", allow_module_level=True)
ANTES = """# comentario
13,28,43,58 * * * * cd /home/ubuntu/liq-collector && ./venv/bin/python3 collector.py >> a.log 2>&1 && ./venv/bin/python3 signal_tracker.py >> a.log 2>&1
*/30 * * * * cd /home/ubuntu/btc-cycle-collector && /x/python3 /home/ubuntu/btc-cycle-collector/collector.py >> b.log 2>&1
10 * * * * cd /home/ubuntu/informe-collector && /x/python3 /home/ubuntu/informe-collector/collector.py >> c.log 2>&1
6,21,36,51 * * * * /h/correr_bot.sh senales >> s.log 2>&1
5 11 * * * /h/correr_bot.sh resumen >> r.log 2>&1
1,16,31,46 * * * * /h/correr_bot.sh ciclo >> bot.log 2>&1
*/10 * * * * /h/correr_bot.sh vigia >> v.log 2>&1
3-58/5 * * * * timeout 300 /h/correr_bot.sh vencidas >> v.log 2>&1
2-57/5 * * * * /h/ciclo_eventos.sh
3-58/5 * * * * cd /h && flock -n /tmp/flujos.lock ./venv/bin/python3 flujos_colector.py
40 4 * * * gzip -c /h/x.jsonl > /h/x_$(date +\%Y\%m\%d).gz
"""


def _correr(entrada):
    return subprocess.run([sys.executable, str(RAIZ / "deploy" / "cron_flock.py")], input=entrada, capture_output=True,
                          text=True, check=True).stdout.replace("\r\n", "\n")


def test_envuelve_las_tareas_y_deja_intactas_las_excepciones():
    out = _correr(ANTES).splitlines()
    ent = ANTES.splitlines()
    assert len(out) == len(ent)
    cambiadas = {i for i, (a, b) in enumerate(zip(ent, out)) if a != b}
    assert cambiadas == {1, 2, 3, 4, 5}                       # collector, btc-cycle, informe, senales, resumen
    assert out[1].startswith("13,28,43,58 * * * * flock -n /tmp/liq-collector.lock -c 'cd /home/ubuntu/liq-collector && ")
    assert out[1].endswith("signal_tracker.py >> a.log 2>&1'")     # la cadena entera bajo el mismo candado


def test_los_tres_collector_py_no_comparten_candado():
    out = _correr(ANTES)
    locks = [l.split("flock -n ")[1].split()[0] for l in out.splitlines() if "flock -n /tmp/liq-" in l]
    assert len(locks) == len(set(locks)), locks


def test_es_idempotente():
    una = _correr(ANTES)
    assert _correr(una) == una
