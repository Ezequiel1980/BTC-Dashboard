#!/usr/bin/env bash
###############################################################################
# verificar.sh - todo lo que hay que correr antes de commitear / desplegar (el repo no tiene CI).
#
#   bash verificar.sh            # todo
#   bash verificar.sh rapido     # sin pytest lento (sólo front y subproyectos)
#
# Línea base al 2026-12-17: pytest tests -> 1487 passed, 1 skipped (eran 892 el 2026-11-21). Si el conteo baja sin que hayas borrado tests, algo dejó de
# colectarse (revisá tests/conftest.py y los imports). Los subproyectos se prueban en procesos separados porque tienen su propio
# paquete `app` y su propio test_db.py: juntos chocarían.
###############################################################################
set -u
cd "$(dirname "$0")"
PY="${PYTHON:-python}"
FALLOS=0
paso() { echo; echo "=== $1"; }
falla() { echo "!!! FALLÓ: $1"; FALLOS=$((FALLOS+1)); }

if [ "${1:-}" != "rapido" ]; then
    paso "pytest tests/ (producción: bot, motor, mapa, colectores)"
    "$PY" -m pytest tests -q || falla "pytest tests"
fi

paso "Trading Journal (python test_journal.py)"
( cd trading-journal && "$PY" test_journal.py ) || falla "trading-journal"

paso "Whale Tracker (cada test_*.py en su propio proceso: son scripts independientes)"
for t in hyperliquid-whale-tracker/test_*.py; do
    nombre="$(basename "$t")"
    salida="$( cd hyperliquid-whale-tracker && "$PY" "$nombre" 2>&1 )"; rc=$?
    echo "${nombre}: $(echo "$salida" | tail -1)"
    [ "$rc" -eq 0 ] || falla "hyperliquid-whale-tracker/${nombre}"
done

paso "Front: pruebas de lib + build"
( cd web && npm run test:lib && npm run build ) || falla "web"

paso "Sintaxis de deploy.sh y scripts de la VM"
for f in deploy/*.sh correr_bot.sh; do [ -f "$f" ] && { bash -n "$f" || falla "bash -n $f"; }; done

echo
if [ "$FALLOS" -eq 0 ]; then echo "TODO OK"; else echo "$FALLOS paso(s) con fallos"; fi
exit "$FALLOS"
