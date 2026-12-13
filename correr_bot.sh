#!/bin/bash
###############################################################################
# correr_bot.sh — un ciclo del LIQ-Bot, con el entorno cargado.
#
# Esto es lo que llama el cron. Existe como script y no como una línea de
# crontab porque hay tres cosas que tienen que pasar antes de importar nada:
#
#   1. Cargar ~/liq-bot/.env    las credenciales no están en el entorno de cron
#   2. Entrar al directorio     los módulos se importan como paquete
#   3. Usar el venv             el Python del sistema no tiene requests
#
# Si falta cualquiera de las tres, el bot falla de una forma distinta cada vez
# (ImportError, "sin credenciales", "No module named signals") y el log no
# alcanza para saber cuál fue.
#
# Uso:
#   ./correr_bot.sh              un ciclo
#   ./correr_bot.sh senales      sólo generar señales, sin ejecutar nada
#   ./correr_bot.sh resumen      el resumen diario a Telegram
#   ./correr_bot.sh estado       en qué modo está y si está frenado
#   ./correr_bot.sh reanudar     levantar el kill switch a mano
###############################################################################

set -euo pipefail

DIR="${HOME}/liq-collector"
# LIQ_ENV_FILE permite que otra instancia (el bot real, ver deploy/bot_real/) use su propio .env.
ENV_FILE="${LIQ_ENV_FILE:-${HOME}/liq-bot/.env}"
ALERTAS_ENV="${DIR}/alertas.env"
PY="${DIR}/venv/bin/python3"

if [ ! -f "${ENV_FILE}" ]; then
    echo "falta ${ENV_FILE} — el bot no tiene credenciales" >&2
    exit 1
fi

# `set -a` exporta todo lo que se defina mientras está activo. Es la forma de
# que un .env de KEY=valor llegue al proceso sin parsearlo a mano.
set -a
# shellcheck disable=SC1090
. "${ENV_FILE}"

# Telegram vive en su propio archivo, el mismo que ya usa alertas_niveles.py
# por cron. Se carga aparte y no se copia a ~/liq-bot/.env a propósito: las
# credenciales de Bybit y las de Telegram tienen consecuencias muy distintas
# si se filtran, y tenerlas en un solo archivo invita a tratarlas igual.
#
# Su ausencia NO frena el bot: avisos.py loguea el mensaje y sigue. Que no se
# pueda avisar no es razón para no operar — la decisión ya la tomó el código.
if [ -f "${ALERTAS_ENV}" ]; then
    # shellcheck disable=SC1090
    . "${ALERTAS_ENV}"
else
    echo "aviso: falta ${ALERTAS_ENV} — el bot opera sin notificar" >&2
fi
set +a

cd "${DIR}"

case "${1:-ciclo}" in
    ciclo)    exec "${PY}" -m execution.cli ciclo ;;
    # El generador de señales, que es lo que alimenta el panel del dashboard
    # y `bot_decisiones.jsonl`. Pasa por acá y no directo por el cron para
    # que tenga el .env: sin credenciales no puede leer el equity, y sin
    # equity `tamano.dimensionar` rechaza TODAS las señales con "sin
    # capital". El panel mostraba cero señales válidas siempre, incluso
    # cuando el ciclo real habría tomado la operación, y los 2.013 "no se
    # pudo dimensionar" del resumen diario salían de acá.
    #
    # Sólo LEE el equity. `bot_signals.py` no importa `execution` ni coloca
    # nada: el que manda órdenes es `ciclo`.
    senales)  exec "${PY}" bot_signals.py "${@:2}" ;;
    # Corre por su propio cron: avisa si el ciclo dejó de correr.
    vigia)    exec "${PY}" -m execution.cli vigia ;;
    # Cancela las entradas límite vencidas (> 4 h). Por su propio cron y con su propio candado, así que
    # funciona aunque el ciclo falle, se cuelgue o esté frenado.
    vencidas) exec "${PY}" -m execution.cli vencidas ;;
    resumen)  exec "${PY}" -m execution.cli resumen --enviar ;;
    estado)   exec "${PY}" -m execution.cli estado ;;
    reanudar) exec "${PY}" -m execution.cli reanudar "${2:-manual}" ;;
    # Lo que llama el botón del panel: verifica la cuenta en vivo antes de levantar el freno.
    reanudar-seguro) exec "${PY}" -m execution.cli reanudar-seguro "${2:-cli}" ;;
    gating)   exec "${PY}" -m execution.cli gating ;;
    *)        exec "${PY}" -m execution.cli "$@" ;;
esac
