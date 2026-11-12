#!/bin/bash
###############################################################################
# correr_sombra.sh — la instancia de SOMBRA del bot (Fase 9).
#
# Genera señales de los símbolos que el bot real NO opera, para medir sobre una
# muestra más grande qué habría pasado. No puede operar, por construcción:
#
#   - NO carga ~/liq-bot/.env: sin credenciales de Bybit no hay forma de
#     colocar una orden, ni por error;
#   - corre el motor de señales (`bot_signals.py`) y nada de `execution/`;
#   - escribe sólo en ~/liq-sombra. El estado del bot real (bot_trades.json,
#     bot_signals.json, kill switch, versión de config) ni se lee ni se toca.
#
# Lo del mapa (niveles, pools, OI, velas) lo lee del directorio del bot real por
# enlaces simbólicos. Sin cache de velas compartido: dos procesos escribiendo el
# mismo archivo es el tipo de cosa que falla una vez al mes.
#
# Uso:
#   ./correr_sombra.sh senales    un ciclo de señales (cron, cada 15 min)
#   ./correr_sombra.sh libro      una muestra del libro (cron, cada minuto)
###############################################################################

set -euo pipefail

DIR="${HOME}/liq-collector"
SOMBRA="${HOME}/liq-sombra"
PY="${DIR}/venv/bin/python3"

SIMBOLOS="AAVEUSDT,ARBUSDT,BNBUSDT,HYPEUSDT,NEARUSDT,RUNEUSDT,SOLUSDT,XAUTUSDT,XRPUSDT,ZECUSDT"

mkdir -p "${SOMBRA}"

# Entradas de sólo lectura, enlazadas. `ln -sf` en cada corrida: si el mapa
# genera un archivo nuevo aparece solo.
for f in "${DIR}"/liq_pools_eventos_* "${DIR}"/liq_eventos_* "${DIR}"/liq_heatmap_* \
         "${DIR}"/niveles_del_dia_* "${DIR}"/historia_velas_* "${DIR}"/oi_historico_* \
         "${DIR}"/liq_levels.json "${DIR}"/liq_events.jsonl "${DIR}"/calendario_macro.json; do
    [ -e "${f}" ] && ln -sf "${f}" "${SOMBRA}/$(basename "${f}")"
done

export LIQ_DATA_DIR="${SOMBRA}"
export BOT_SYMBOLS="${SIMBOLOS}"
export BOT_VARIANTE_ACTIVA="V1"

cd "${DIR}"

case "${1:-senales}" in
    senales)
        "${PY}" bot_signals.py
        # El log de decisiones del bot está acotado a 5.000 filas: se archiva lo
        # de cada corrida para no perder lo que el análisis necesita.
        "${PY}" - <<'PYEOF'
import json, os
d = os.path.expanduser("~/liq-sombra")
try:
    s = json.load(open(f"{d}/bot_signals.json"))
except Exception:
    raise SystemExit(0)
filas = (s.get("señales") or []) + (s.get("rechazadas") or [])
with open(f"{d}/sombra_archivo.jsonl", "a", encoding="utf-8") as f:
    for r in filas:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
PYEOF
        ;;
    libro)
        exec "${PY}" muestreador_libro.py
        ;;
    *)
        echo "uso: $0 senales|libro" >&2
        exit 2
        ;;
esac
