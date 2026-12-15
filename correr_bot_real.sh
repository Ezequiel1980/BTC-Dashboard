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

# GUARDAS DE AISLAMIENTO. Esta instancia opera dinero real: si algo de su configuración pudiera
# arrastrarla a los datos del demo o a otro modo, mejor no arrancar.
ENV_REAL="${REAL}/.env"
ALERTAS="${COLECTOR}/alertas.env"
abortar() { echo "correr_bot_real: ABORTO — $1" >&2; exit 78; }
_define() { grep -Eq "^[[:space:]]*(export[[:space:]]+)?$2=" "$1" 2>/dev/null; }
_valor()  { grep -E "^[[:space:]]*(export[[:space:]]+)?$2=" "$1" | tail -1 | sed -E 's/^[^=]*=//; s/\r$//; s/^["'"'"']//; s/["'"'"']$//'; }
if [ -f "${ENV_REAL}" ]; then
    [ "$(tr -cd '\r' < "${ENV_REAL}" | wc -c)" -eq 0 ] || abortar "${ENV_REAL} tiene fines de línea de Windows (CRLF): convertilo con dos2unix"
    for v in LIQ_DATA_DIR LIQ_ENV_FILE; do
        _define "${ENV_REAL}" "$v" && abortar "${ENV_REAL} define $v: lo fija este script, no el .env"
    done
    [ "$(_valor "${ENV_REAL}" BYBIT_ENV)" = "mainnet" ] || abortar "BYBIT_ENV de ${ENV_REAL} debe ser exactamente 'mainnet'"
    # Sin estas tres variables el real opera DISTINTO sin avisar: sin BOT_ESPEJO_DEMO_DIR calcula su propia estrategia en vez de
    # copiar al demo; sin BOT_SYMBOLS vuelve al universo por defecto; sin BOT_EXCHANGE habla con el exchange por defecto.
    for v in BOT_ESPEJO_DEMO_DIR BOT_SYMBOLS BOT_EXCHANGE; do
        _define "${ENV_REAL}" "$v" || abortar "${ENV_REAL} no define $v: sin eso el real operaría distinto al esperado"
    done
    if _define "${ENV_REAL}" BOT_MODO_DEFECTO; then
        case "$(_valor "${ENV_REAL}" BOT_MODO_DEFECTO | tr a-z A-Z)" in
            PAPER|OFF) ;;
            *) abortar "BOT_MODO_DEFECTO debe ser PAPER u OFF; el paso a LIVE se hace con 'modo A LIVE', nunca por defecto" ;;
        esac
    fi
fi
# alertas.env lo comparten el demo y el real y se carga DESPUÉS del .env de la instancia: lo único que puede
# traer son las credenciales de Telegram. Cualquier otra variable pisaría en silencio la configuración del real.
if [ -f "${ALERTAS}" ]; then
    ajenas="$(grep -Eo '^[[:space:]]*(export[[:space:]]+)?[A-Za-z_][A-Za-z0-9_]*=' "${ALERTAS}" | sed -E 's/^[[:space:]]*(export[[:space:]]+)?//; s/=$//' | grep -v '^LIQ_TELEGRAM_' || true)"
    [ -z "${ajenas}" ] || abortar "${ALERTAS} define variables que no son de Telegram ($(echo ${ajenas} | tr '
' ' ')): pisarían la configuración del real"
fi

# Datos de mercado del colector: enlaces de sólo lectura. Se refrescan en cada corrida porque
# aparecen símbolos nuevos. NUNCA se enlaza nada que empiece con bot_ (salvo la excepción de más abajo). La lista es EXACTAMENTE lo que
# el bot lee de su carpeta de datos (signals/ y execution/): calendario, liq_levels, liq_heatmap_<símbolo> y
# niveles_del_dia_<símbolo> (más su índice, que mira signals/salud.py). Sin los niveles del día el motor no
# generaría ninguna señal.
for f in "${COLECTOR}"/liq_heatmap_*.json "${COLECTOR}"/niveles_del_dia_*.json          "${COLECTOR}/liq_levels.json" "${COLECTOR}/liq_listener_status.json"          "${COLECTOR}/calendario_macro.json" "${COLECTOR}/informe_data.json"          "${COLECTOR}/bot_libro_muestras.json"; do
    # `|| true`: el ciclo y el vigía caen en el mismo minuto (:17 y :47) y los dos corren este bucle a la vez; `ln -sfn` no es
    # atómico y el segundo recibe "File exists". Con `set -e` eso abortaba la corrida entera (15/12/2026: el ciclo de las 12:47 no
    # corrió y el bot real quedó con su registro y sus pausas viejas). El enlace que ya está apunta al mismo archivo.
    [ -e "$f" ] || continue
    destino="${REAL}/$(basename "$f")"
    # Si el enlace ya apunta ahí no se toca: `ln -sfn` lo borra y lo vuelve a crear, y en ese instante otro job que lo
    # lea ve "no existe" (salud pausa, o el feed queda sin verificar). Sólo se rehace cuando falta o apunta a otro lado.
    [ "$(readlink "$destino" 2>/dev/null || true)" = "$f" ] && continue
    ln -sfn "$f" "$destino" || [ -L "$destino" ]
done
# EXCEPCIÓN a la regla de no enlazar bot_*: bot_libro_muestras.json. No es estado del bot: lo escribe SOLO el
# muestreador (muestreador_libro.py, cron de 1 minuto, os.replace atómico) y el bot lo LEE (signals/liquidez.py). Si el real
# tuviera su copia, la vería ver '0 muestras' y rechazará toda señal por liquidez, distinto del demo. Enlazado, ve la misma
# mediana. No hay escritura cruzada: el bot real no escribe ese archivo.

# BITUNIX. Las claves viven en su propio archivo (nunca en el .env de la instancia, que se puede mostrar sin riesgo). Se
# cargan acá y no en correr_bot.sh para que el demo no las vea jamás. BITUNIX_ESCRITURA=1 (el interruptor que deja salir
# órdenes de verdad) NO se pone acá: lo prende a mano quien activa el bot real.
BITUNIX_ENV="${REAL}/bitunix.env"
if [ -f "${BITUNIX_ENV}" ]; then
    [ "$(tr -cd '' < "${BITUNIX_ENV}" | wc -c)" -eq 0 ] || abortar "${BITUNIX_ENV} tiene fines de línea de Windows (CRLF): convertilo con dos2unix"
    set -a
    # shellcheck disable=SC1090
    . "${BITUNIX_ENV}"
    set +a
fi

export LIQ_DATA_DIR="${REAL}"
export LIQ_ENV_FILE="${REAL}/.env"
export BOT_NOMBRE="${BOT_NOMBRE:-REAL}"

exec "${COLECTOR}/correr_bot.sh" "$@"
