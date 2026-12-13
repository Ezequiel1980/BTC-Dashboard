#!/bin/bash
###############################################################################
# correr_bot_real.sh — la instancia PARALELA del LIQ-Bot para la cuenta real.
#
# Mismo código que el bot demo, pero con todo lo suyo aparte:
#   datos y estado   ~/liq-real/            (kill switch, pausas, trades, historial, status)
#   credenciales     ~/liq-real/.env        (BYBIT_ENV=mainnet + claves de la subcuenta)
#   mensajes         llevan el prefijo [REAL] en Telegram
# No comparte NADA que escriba con el bot demo. Lo único compartido son los datos de
# mercado que genera el colector (mapa, heatmaps, calendario), que se enlazan de sólo lectura.
#
# Uso: igual que correr_bot.sh   (ciclo | senales | vigia | vencidas | estado | modo A LIVE | ...)
###############################################################################
set -euo pipefail

COLECTOR="${HOME}/liq-collector"
REAL="${HOME}/liq-real"

mkdir -p "${REAL}"

# Datos de mercado del colector: enlaces de sólo lectura. Se refrescan en cada corrida porque
# aparecen símbolos nuevos (liq_heatmap_<símbolo>.json). NUNCA se enlaza nada que empiece con bot_.
for f in "${COLECTOR}"/liq_heatmap_*.json "${COLECTOR}/liq_levels.json" \
         "${COLECTOR}/liq_listener_status.json" "${COLECTOR}/calendario_macro.json" \
         "${COLECTOR}/informe_data.json"; do
    [ -e "$f" ] && ln -sfn "$f" "${REAL}/$(basename "$f")"
done
# El libro de muestras de liquidez arranca con una copia del demo (acumula su propia historia desde ahí).
[ -f "${REAL}/bot_libro_muestras.json" ] || { [ -f "${COLECTOR}/bot_libro_muestras.json" ] && cp "${COLECTOR}/bot_libro_muestras.json" "${REAL}/"; } || true

export LIQ_DATA_DIR="${REAL}"
export LIQ_ENV_FILE="${REAL}/.env"
export BOT_NOMBRE="${BOT_NOMBRE:-REAL}"

exec "${COLECTOR}/correr_bot.sh" "$@"
