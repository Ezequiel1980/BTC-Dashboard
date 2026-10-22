#!/bin/bash
###############################################################################
# bot_cron.sh — habilita el LIQ-Bot en cron.
#
# Está SEPARADO de deploy.sh a propósito. Un deploy del dashboard no tiene que
# poder dejar un bot operando como efecto secundario: la decisión de que el bot
# empiece a mandar órdenes —aunque sean de demo— se toma una vez, a mano, y se
# ve en el historial del shell.
#
#   bash bot_cron.sh            instala el cron
#   bash bot_cron.sh --quitar   lo saca (el bot deja de operar, nada más)
#
# Los tres jobs:
#
#   ciclo     cada 15 min, en el minuto 1. No en el 0: el collector corre en
#             el minuto 0 y los niveles del día dependen de él. Arrancar un
#             minuto después evita leer el JSON a mitad de escritura.
#
#   senales   cada 15 min, en el minuto 6. Sólo genera señales: alimenta el
#             panel del dashboard y `bot_decisiones.jsonl`, y NO coloca nada.
#             Va acá y no suelto en el crontab porque `limpiar()` borra toda
#             línea de correr_bot.sh — si no estuviera en este script, correr
#             `bot_cron.sh` se llevaría puesto el generador de señales.
#
#   resumen   una vez al día a las 8:05 de Argentina. Después de que cerró la
#             sesión asiática y antes de que empiece la europea, que es cuando
#             alguien lo va a leer.
#
# Quitar el cron NO cierra posiciones abiertas: siguen con su stop y su take
# profit en el exchange, que es lo que corresponde. Para frenar el bot en
# serio, incluido lo que ya está abierto, es `correr_bot.sh frenar`.
###############################################################################

set -euo pipefail

DIR="${HOME}/liq-collector"
RUNNER="${DIR}/correr_bot.sh"
LOG="${DIR}/bot.log"
RESUMEN_LOG="${DIR}/bot_resumen.log"
SENALES_LOG="${DIR}/bot_signals.log"

if [ ! -x "${RUNNER}" ]; then
    echo "falta ${RUNNER} o no es ejecutable — correr deploy.sh primero" >&2
    exit 1
fi

# El cron corre con TZ del sistema. La VM está en UTC, así que 8:05 de
# Argentina (UTC-3) son 11:05 UTC. Se escribe explícito en vez de depender de
# que la VM tenga la zona configurada.
CRON_CICLO="1,16,31,46 * * * * ${RUNNER} ciclo >> ${LOG} 2>&1"
CRON_SENALES="6,21,36,51 * * * * ${RUNNER} senales >> ${SENALES_LOG} 2>&1"
CRON_RESUMEN="5 11 * * * ${RUNNER} resumen >> ${RESUMEN_LOG} 2>&1"

limpiar() {
    crontab -l 2>/dev/null | grep -v 'correr_bot.sh' > /tmp/bc.txt || true
}

if [ "${1:-}" = "--quitar" ]; then
    limpiar
    crontab /tmp/bc.txt && rm -f /tmp/bc.txt
    echo "cron del bot quitado (ciclo, senales y resumen) — las posiciones"
    echo "abiertas siguen con su SL/TP"
    echo "para frenar todo: ${RUNNER} frenar 'motivo'"
    exit 0
fi

limpiar
echo "${CRON_CICLO}" >> /tmp/bc.txt
echo "${CRON_SENALES}" >> /tmp/bc.txt
echo "${CRON_RESUMEN}" >> /tmp/bc.txt
crontab /tmp/bc.txt && rm -f /tmp/bc.txt

echo "cron instalado:"
crontab -l | grep correr_bot.sh | sed 's/^/  /'
echo ""
echo "estado actual:"
"${RUNNER}" estado | head -25
