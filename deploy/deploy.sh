#!/usr/bin/env bash
###############################################################################
# deploy.sh - Publica el Liquidation Terminal en openclaw-vm2
#
# Uso:
#   bash deploy/deploy.sh                      # deploy completo
#   VM_HOST=otra-vm bash deploy/deploy.sh      # a otra máquina
#   bash deploy/deploy.sh --web-only           # SOLO el front: no toca nginx, ni el código de la VM, ni el crontab
#
# Qué hace:
#   1. Buildea web/ localmente
#   2. rsync de web/dist -> VM:/var/www/liq-terminal
#   3. Instala la config de nginx (sólo la primera vez o con --nginx)
#   4. Arregla permisos para que nginx pueda leer el JSON del collector
#   5. Verifica que el sitio responda
###############################################################################

set -euo pipefail

# SE EJECUTA DESDE UNA COPIA TEMPORAL. bash lee un script de a trozos mientras corre: si el archivo cambia en el medio (un editor, un parche), la
# ejecución sigue en una posición que ya no existe y falla con errores absurdos (pasó el 2026-11-16: "line 589: ntraron: command not found"). Con la
# copia, editar deploy.sh durante una corrida no la toca. DEPLOY_SCRIPT_DIR conserva la carpeta original para ubicar el repo.
if [ -z "${DEPLOY_DESDE_TEMPORAL:-}" ]; then
    DEPLOY_COPIA="$(mktemp "${TMPDIR:-/tmp}/deploy-XXXXXX.sh")"
    cp "${BASH_SOURCE[0]}" "${DEPLOY_COPIA}"
    DEPLOY_DESDE_TEMPORAL=1 DEPLOY_SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)" DEPLOY_COPIA="${DEPLOY_COPIA}" exec bash "${DEPLOY_COPIA}" "$@"
fi
trap 'rm -f "${DEPLOY_COPIA:-}"' EXIT

VM_HOST="${VM_HOST:-openclaw-vm2}"
# El usuario de la VM, no el de la máquina desde la que se deploya. Antes
# esto era $USER: rompía con "unbound variable" en Git Bash (que no lo
# define), y cuando sí estaba definido daba una ruta que no existe en la VM
# (/home/Ezequiel/...). El default correcto es el usuario del servidor.
VM_USER="${VM_USER:-ubuntu}"
WEB_ROOT="${WEB_ROOT:-/var/www/liq-terminal}"
COLLECTOR_DIR="${COLLECTOR_DIR:-/home/${VM_USER}/liq-collector}"
CYCLE_DATA_DIR="${CYCLE_DATA_DIR:-/home/${VM_USER}/btc-cycle-collector}"
INFORME_DATA_DIR="${INFORME_DATA_DIR:-/home/${VM_USER}/informe-collector}"
WHALE_DATA_DIR="${WHALE_DATA_DIR:-/home/${VM_USER}/whale-collector}"
ARCHIVO_DIR="${ARCHIVO_DIR:-/home/${VM_USER}/liq-archivo}"

SCRIPT_DIR="${DEPLOY_SCRIPT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
REPO_DIR="$(dirname "${SCRIPT_DIR}")"
WEB_DIR="${REPO_DIR}/web"

# Dónde está en el repo un archivo que se sube a la VM: la raíz, o vm/liq-collector/ y vm/home/ (los entry points movidos).
fuente() {
    local n="$1" d
    for d in "${REPO_DIR}" "${REPO_DIR}/vm/liq-collector" "${REPO_DIR}/vm/home"; do
        [ -f "${d}/${n}" ] && { echo "${d}/${n}"; return; }
    done
    echo "${REPO_DIR}/${n}"            # no está: que el scp/sed falle con la ruta que se esperaba
}

SKIP_NGINX=0
FORCE_NGINX=0
# --web-only: SOLO el front. No sube código de la VM (bot, motor, informe, sombras) ni toca el crontab. Antes sólo omitía nginx y los
# daemons, y de todas formas copiaba signals/ y execution/ enteros y reescribía el crontab: un "deploy del front" podía poner en
# producción un cambio sin commitear del bot congelado.
WEB_ONLY=0
for arg in "$@"; do
    case "$arg" in
        --web-only) SKIP_NGINX=1; WEB_ONLY=1 ;;
        --nginx)    FORCE_NGINX=1 ;;
        *) echo "Argumento desconocido: $arg" >&2; exit 1 ;;
    esac
done

SSH="ssh ${VM_USER}@${VM_HOST}"

echo "=========================================="
echo "Deploy: ${VM_USER}@${VM_HOST}"
echo "  web root      ${WEB_ROOT}"
echo "  collector     ${COLLECTOR_DIR}"
echo "=========================================="

# --- 1. Build -----------------------------------------------------------------
# Test de píxeles con Chromium real, al final del deploy.
#
# Existe porque los tests de datos daban verde con la pantalla vacía: ninguno
# mira si el canvas tiene un píxel pintado. Encontró dos bugs que nada más
# podía ver — un autoscale apagado que rompía priceToCoordinate, y un encuadre
# temporal que dejaba el mapa entero fuera del área dibujable.
#
# Va DESPUÉS del despliegue porque necesita el sitio servido, así que no puede
# bloquearlo: avisa fuerte y deja las capturas en la VM.
verificar_pixeles() {
    # El test se COPIA antes de correrlo.
    #
    # Durante varias iteraciones no se copiaba, y el paso 6 ejecutaba la
    # versión que había quedado en la VM de un scp manual viejo. O sea: los
    # arreglos al test (esperar a que el dibujo se estabilice, distinguir un
    # bloqueo de Binance de un render vacío) estaban en el repo y no corrían.
    # Un test de verificación que no es el que se editó no verifica nada.
    $SSH "mkdir -p ${COLLECTOR_DIR}/qa"
    scp -q "${REPO_DIR}/qa/captura.py" "${VM_USER}@${VM_HOST}:${COLLECTOR_DIR}/qa/"
    scp -q "${REPO_DIR}/qa/png.py" "${VM_USER}@${VM_HOST}:${COLLECTOR_DIR}/qa/"
    scp -q "${REPO_DIR}/qa/aire_velas.py" "${VM_USER}@${VM_HOST}:${COLLECTOR_DIR}/qa/"
    scp -q "${REPO_DIR}/qa/verificar_aire.py" "${VM_USER}@${VM_HOST}:${COLLECTOR_DIR}/qa/"
    scp -q "${REPO_DIR}/qa/carril_perfil.py" "${VM_USER}@${VM_HOST}:${COLLECTOR_DIR}/qa/"
    echo ""
    echo "[6/6] Test de píxeles del heatmap (Chromium headless)..."
    $SSH "cd ${COLLECTOR_DIR} && ./venv/bin/python3 qa/captura.py --etiqueta deploy 2>&1 | grep -E '^  (OK|FALLA|S/DATO)|heatmap|SIN VERIFICAR|binance:'"         | sed 's/^/      /'         || echo "      ⚠ el test de píxeles no pudo correr"

    # Y sobre esas mismas capturas: que alrededor de las velas no haya mapa.
    #
    # El test de arriba mide que el heatmap PINTE; este mide que no pinte
    # donde no debe. Son las dos mitades de la misma pregunta y conviene que
    # corran juntas: un cambio que apague el mapa pasa el segundo y falla el
    # primero, y uno que lo ensanche hasta tapar las velas, al revés.
    echo ""
    echo "      ¿queda mapa pegado a las velas?"
    # Con UN reintento (captura nueva, esperando a que el gráfico se estabilice) y guardando las capturas fallidas con fecha en qa/fallidas/.
    $SSH "cd ${COLLECTOR_DIR} && python3 qa/verificar_aire.py --simbolo ${VM_SIMBOLO:-BTCUSDT} --tope 1.0 2>&1 | grep -E 'CELDA|OK:|FALLA|SIN VERIFICAR|velas \(|intento|reintentando'"         | sed 's/^/      /' || echo "      ⚠ la sonda de aire no pudo correr"

    # Y que el carril del perfil no tenga mapa adentro. Es la contraparte
    # del anterior — uno pide que no haya mapa alrededor de las velas, este
    # que no lo haya dentro del carril — y por eso conviene que fallen en
    # la misma corrida.
    echo ""
    echo "      ¿el carril es sólo del perfil?"
    $SSH "cd ${COLLECTOR_DIR} && python3 qa/carril_perfil.py qa/deploy-${VM_SIMBOLO:-BTCUSDT}-5m.png qa/deploy-${VM_SIMBOLO:-BTCUSDT}-4H.png --min-barras 1 2>&1 | grep -E 'celdas del|barras del|OK:|FALLA|SIN VERIFICAR'"         | sed 's/^/      /'         || echo "      ⚠ la sonda del carril no pudo correr"
}

echo ""
echo "[1/5] Build del front..."
cd "${WEB_DIR}"
if [ ! -d node_modules ]; then
    echo "      node_modules no existe, instalando..."
    npm ci 2>/dev/null || npm install
fi
# El smoke test va ANTES del build y lo bloquea. Un test que no se corre
# antes de deployar no protege nada — y este existe justamente porque
# `npm run build` en verde no prueba que la app arranque (TDZ en el store,
# 2026-08-30) ni que pida los JSON en la ruta correcta (/contexto/,
# 2026-10-15).
# El test del carril corre antes del smoke test porque es más rápido y falla
# por un motivo más específico: si una capa del heatmap volvió a dibujar
# dentro del carril del perfil, el smoke test no lo vería (la página monta
# igual, sólo se ve mal).
# El test del mapa por eventos: verifica que el bloque de la prueba de
# aceptacion alcance amarillo con la escala por apalancamiento. Si una
# regresion vuelve a la escala global, el bloque cae a verde y esto lo corta.
echo "      test del mapa por eventos..."
if node test-eventos.mjs > /tmp/eventos.log 2>&1; then
    grep -E "^  OK:" /tmp/eventos.log | sed 's/^/      /'
else
    echo ""
    echo "      ✗ el mapa por eventos no destaca el bloque de la prueba"
    grep -E "FALLA" /tmp/eventos.log | head -5 | sed 's/^/        /'
    exit 1
fi

# El test del perfil por eventos: invariantes de suma, no pantalla. Corre sin
# red, así que sigue hablando cuando el test de píxeles se queda sin velas.
echo "      test del perfil por eventos..."
if node test-perfil-eventos.mjs > /tmp/perfil-eventos.log 2>&1; then
    # El `|| true` no es decorativo: con `set -e` un grep sin resultados
    # aborta el deploy entero. Pasó — el script murió acá en silencio
    # porque el patrón no matcheaba el formato del test.
    grep -E "^OK:|^HAY " /tmp/perfil-eventos.log | sed 's/^/      /' || true
    grep -E "^  i " /tmp/perfil-eventos.log | head -2 | sed 's/^/      /' || true
else
    echo ""
    echo "      ✗ el perfil por eventos no cierra"
    grep -E "FALLA" /tmp/perfil-eventos.log | head -5 | sed 's/^/        /'
    exit 1
fi

# Ninguna celda pintada puede caer dentro del rango de su vela: si el precio
# tocó el nivel, el pool murió ahí. Necesita las velas cacheadas en
# web/dev-data, así que si no están el test lo dice y no bloquea.
echo "      test de velas contra pools..."
if node test-velas-vs-pools.mjs > /tmp/velas-pools.log 2>&1; then
    grep -E "^OK:|^  (OK|FALLA)" /tmp/velas-pools.log | head -8 | sed 's/^/      /' || true
else
    echo ""
    echo "      ✗ hay celdas pintadas dentro del rango de su vela"
    grep -E "FALLA" /tmp/velas-pools.log | head -6 | sed 's/^/        /'
    exit 1
fi

# El mapa no puede volver a las bandas sueltas, y el perfil tiene que
# entrar en su carril. Ver test-mapa-continuo.mjs para por qué el Gini y no
# el % de filas vacías.
echo "      test de mapa continuo..."
if node test-mapa-continuo.mjs > /tmp/mapa-continuo.log 2>&1; then
    grep -E "^OK:|^  (OK|FALLA)" /tmp/mapa-continuo.log | head -10 | sed 's/^/      /' || true
else
    echo ""
    echo "      ✗ el mapa volvió a las bandas, o el perfil no entra en el carril"
    grep -E "FALLA" /tmp/mapa-continuo.log | head -6 | sed 's/^/        /'
    exit 1
fi

echo "      test del carril del perfil..."
if node test-carril.mjs > /tmp/carril.log 2>&1; then
    tail -1 /tmp/carril.log | sed 's/^/      /'
else
    echo ""
    echo "      ✗ alguna capa del heatmap entra al carril del perfil"
    grep -E "FALLA" /tmp/carril.log | head -8 | sed 's/^/        /'
    exit 1
fi

echo "      smoke test de montaje..."
if node smoke-test.mjs; then
    echo "      smoke test OK"
else
    echo ""
    echo "      ✗ el smoke test falló — NO se deploya"
    echo "        (si una página pidió una ruta no declarada, es un fetch"
    echo "         relativo que en producción va a devolver el index.html)"
    exit 1
fi

npm run build
echo "      OK: $(du -sh dist | cut -f1) en dist/"

# --- 2. Subir el build --------------------------------------------------------
echo ""
echo "[2/5] Subiendo build a la VM..."
$SSH "sudo mkdir -p '${WEB_ROOT}' && sudo chown ${VM_USER}:${VM_USER} '${WEB_ROOT}'"

if command -v rsync >/dev/null 2>&1; then
    # --delete deja el web root espejando dist/ y limpia assets de deploys viejos
    rsync -az --delete --info=stats1 dist/ "${VM_USER}@${VM_HOST}:${WEB_ROOT}/"
else
    # Sin rsync (típico en Git Bash de Windows): scp no borra lo que ya no
    # está en dist/, así que se limpia el remoto a mano antes de copiar.
    echo "      (rsync no disponible, usando scp -r)"
    $SSH "rm -rf '${WEB_ROOT}'/* '${WEB_ROOT}'/.[!.]* 2>/dev/null; true"
    scp -rq dist/. "${VM_USER}@${VM_HOST}:${WEB_ROOT}/"
fi

# Cycle/Informe/Ballenas ya son entries del build de Vite (ver
# web/vite.config.js) y quedan servidos por el rsync/scp de arriba, dentro de
# dist/cycle, dist/informe, dist/whales. ANTES de la migración al design
# system unificado eran páginas estáticas de un solo archivo en
# btc_cycle/index.html, informe/index.html y whales/index.html (raíz del
# repo), y este script las copiaba encima a mano. Ese paso quedó sin borrar
# después de la migración: en cada deploy pisaba el build nuevo con esos
# archivos viejos, revirtiendo las tres páginas al diseño anterior sin
# ningún error visible (mismo status 200, mismo tamaño de sobra para no
# notarse). Si hace falta consultar esas versiones viejas, siguen en el
# repo (archivo/paginas-viejas/) — pero no se deployan más.

# --- 3. nginx -----------------------------------------------------------------
if [ "${SKIP_NGINX}" -eq 1 ]; then
    echo ""
    echo "[3/5] nginx: omitido (--web-only)"
else
    NGINX_EXISTS=$($SSH "test -f /etc/nginx/sites-available/liq-terminal && echo yes || echo no")
    if [ "${NGINX_EXISTS}" = "yes" ] && [ "${FORCE_NGINX}" -eq 0 ]; then
        echo ""
        echo "[3/5] nginx: ya instalado (usá --nginx para reinstalar)"
    else
        echo ""
        echo "[3/5] Instalando config de nginx..."
        sed -e "s|__WEB_ROOT__|${WEB_ROOT}|g" \
            -e "s|__COLLECTOR_DIR__|${COLLECTOR_DIR}|g" \
            -e "s|__CYCLE_DATA_DIR__|${CYCLE_DATA_DIR}|g" \
            -e "s|__INFORME_DATA_DIR__|${INFORME_DATA_DIR}|g" \
            -e "s|__WHALE_DATA_DIR__|${WHALE_DATA_DIR}|g" \
            -e "s|__ARCHIVO_DIR__|${ARCHIVO_DIR}|g" \
            "${SCRIPT_DIR}/nginx-liq-terminal.conf" \
            | $SSH "cat > /tmp/liq-terminal.conf"

        $SSH "
            set -e
            sudo mv /tmp/liq-terminal.conf /etc/nginx/sites-available/liq-terminal
            sudo ln -sf /etc/nginx/sites-available/liq-terminal /etc/nginx/sites-enabled/liq-terminal
            sudo rm -f /etc/nginx/sites-enabled/default
            sudo nginx -t
            sudo systemctl reload nginx
        "
        echo "      OK: nginx recargado"
    fi
fi

# --- 3a. whale-listener: daemon systemd (mismo patrón que liq-listener) ------
if [ "${SKIP_NGINX}" -eq 0 ]; then
    echo ""
    echo "[3a/5] whale-listener..."
    $SSH "mkdir -p '${WHALE_DATA_DIR}'"
    scp -q "${REPO_DIR}/whale_book.py" "$(fuente whale_listener.py)" \
        "${VM_USER}@${VM_HOST}:${COLLECTOR_DIR}/"

    WHALE_UNIT_EXISTS=$($SSH "test -f ~/.config/systemd/user/whale-listener.service && echo yes || echo no")
    $SSH "mkdir -p ~/.config/systemd/user && cat > ~/.config/systemd/user/whale-listener.service" <<EOF
[Unit]
Description=Whale order book listener (Binance Spot + Futuros)
After=network-online.target

[Service]
Type=simple
WorkingDirectory=${COLLECTOR_DIR}
Environment=WHALE_DATA_DIR=${WHALE_DATA_DIR}
ExecStart=${COLLECTOR_DIR}/venv/bin/python3 ${COLLECTOR_DIR}/whale_listener.py
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
EOF
    $SSH "systemctl --user daemon-reload && systemctl --user enable whale-listener.service"

    if [ "${WHALE_UNIT_EXISTS}" = "no" ]; then
        # Primera instalación: arrancar ahora.
        $SSH "systemctl --user restart whale-listener.service"
        echo "      instalado y arrancado"
    else
        # Ya existía: el código puede haber cambiado (whale_book.py/whale_listener.py
        # se subieron arriba), pero un restart automático en cada deploy tira
        # el estado en memoria del book (hay que resincronizar desde cero, y las
        # ballenas confirmadas hasta ahora se pierden). Igual que liq-listener,
        # el reinicio queda a criterio manual:
        echo "      ya estaba instalado (no reiniciado — correr a mano si cambió el código:"
        echo "      ssh ${VM_USER}@${VM_HOST} 'systemctl --user restart whale-listener.service')"
    fi
fi

# --- 3a1. liquidaciones reales (OKX y Bybit): daemon systemd --user, mismo patrón que whale-listener ----------------------
# Archiva cada liquidación real tal cual llega en ~/liq-archivo/liquidaciones/<exchange>/AAAA-MM-DD.jsonl[.gz]. Sólo lee feeds públicos: no manda mensajes
# (nada de Telegram), no toca el modelo ni el bot. Un restart en cada deploy perdería unos segundos de eventos: igual que los otros listeners, queda a mano.
if [ "${SKIP_NGINX}" -eq 0 ]; then
    echo ""
    echo "[3a1/5] liquidaciones reales (OKX y Bybit)..."
    $SSH "mkdir -p /home/${VM_USER}/liq-archivo/liquidaciones"
    scp -q "$(fuente liquidaciones_real_listener.py)" "${VM_USER}@${VM_HOST}:${COLLECTOR_DIR}/"
    LIQREAL_UNIT_EXISTS=$($SSH "test -f ~/.config/systemd/user/liq-liquidaciones-real.service && echo yes || echo no")
    $SSH "mkdir -p ~/.config/systemd/user && cat > ~/.config/systemd/user/liq-liquidaciones-real.service" <<EOF
[Unit]
Description=Liquidaciones reales de OKX y Bybit (archivo de eventos)
After=network-online.target

[Service]
Type=simple
WorkingDirectory=${COLLECTOR_DIR}
Environment=LIQ_DATA_DIR=${COLLECTOR_DIR}
ExecStart=${COLLECTOR_DIR}/venv/bin/python3 ${COLLECTOR_DIR}/liquidaciones_real_listener.py
Restart=always
RestartSec=10
Nice=10
StandardOutput=append:${COLLECTOR_DIR}/liquidaciones_real.log
StandardError=inherit

[Install]
WantedBy=default.target
EOF
    $SSH "systemctl --user daemon-reload && systemctl --user enable liq-liquidaciones-real.service"
    if [ "${LIQREAL_UNIT_EXISTS}" = "no" ]; then
        $SSH "systemctl --user restart liq-liquidaciones-real.service"
        echo "      instalado y arrancado"
    else
        echo "      ya estaba instalado (no reiniciado: si cambió el código, correr a mano:"
        echo "      ssh ${VM_USER}@${VM_HOST} 'systemctl --user restart liq-liquidaciones-real.service')"
    fi
fi

# --- 3a2. bot-control: el servidor del botón "Reanudar el bot" del panel ----------------------
# Servicio de usuario de systemd, igual que los listeners. A diferencia de ellos no guarda estado en
# memoria que valga la pena conservar (sólo el contador de intentos fallidos), así que se reinicia en
# cada deploy. El token (~/liq-bot/panel_token) se crea la primera vez y NO se pisa ni se imprime: se
# lee en la VM con `cat ~/liq-bot/panel_token`.
if [ "${SKIP_NGINX}" -eq 0 ]; then
    echo ""
    echo "[3a2/5] bot-control (botón de reanudar)..."
    scp -q "${REPO_DIR}/bot_control.py" "${VM_USER}@${VM_HOST}:${COLLECTOR_DIR}/"
    $SSH "chmod +x ${COLLECTOR_DIR}/bot_control.py && ${COLLECTOR_DIR}/venv/bin/python3 ${COLLECTOR_DIR}/bot_control.py --crear-token"
    $SSH "mkdir -p ~/.config/systemd/user && cat > ~/.config/systemd/user/bot-control.service" <<EOF
[Unit]
Description=Servidor del boton de reanudar el LIQ-Bot (solo 127.0.0.1, con token)
After=network-online.target

[Service]
Type=simple
WorkingDirectory=${COLLECTOR_DIR}
ExecStart=${COLLECTOR_DIR}/venv/bin/python3 ${COLLECTOR_DIR}/bot_control.py
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
EOF
    $SSH "systemctl --user daemon-reload && systemctl --user enable bot-control.service && systemctl --user restart bot-control.service"
    echo "      OK: bot-control instalado y reiniciado"
fi

# --- 3b. healthcheck: compara precio entre los 4 collectors + estado de los
# dos daemons, avisa por Telegram (reusa el bot/chat_id de OpenClaw en esta
# misma VM) sólo cuando algo cambia de estado. El cron ya está instalado a
# mano (5 * * * *, ver crontab -l); acá sólo se mantiene el código al día.
if [ "${SKIP_NGINX}" -eq 0 ]; then
    echo ""
    echo "[3b/5] healthcheck + contexto del bot..."
    scp -q "$(fuente healthcheck.py)" "${VM_USER}@${VM_HOST}:~/healthcheck.py"
    scp -q "$(fuente dashboard_context.py)" "${VM_USER}@${VM_HOST}:~/dashboard_context.py"
    echo "      OK"
fi

# --- 3c. logrotate y supervivencia a reboots ----------------------------------
if [ "${SKIP_NGINX}" -eq 0 ]; then
    echo ""
    echo "[3c/5] logrotate y arranque automático..."

    sed -e "s|__COLLECTOR_DIR__|${COLLECTOR_DIR}|g" \
        -e "s|__VM_USER__|${VM_USER}|g" \
        -e "s|__CYCLE_DATA_DIR__|${CYCLE_DATA_DIR}|g" \
        -e "s|__INFORME_DATA_DIR__|${INFORME_DATA_DIR}|g" \
        -e "s|__WHALE_DATA_DIR__|${WHALE_DATA_DIR}|g" \
        "${SCRIPT_DIR}/logrotate-liq.conf" \
        | $SSH "cat > /tmp/liq-collector.logrotate"

    $SSH "
        sudo mv /tmp/liq-collector.logrotate /etc/logrotate.d/liq-collector
        sudo chown root:root /etc/logrotate.d/liq-collector
        sudo chmod 644 /etc/logrotate.d/liq-collector
        sudo logrotate --debug /etc/logrotate.d/liq-collector >/dev/null && echo '      logrotate OK'
    "

    # Los servicios systemd --user mueren al cerrar sesión salvo que el usuario
    # tenga lingering. Sin esto el listener no sobrevive un reboot.
    LINGER=$($SSH "loginctl show-user ${VM_USER} -p Linger --value 2>/dev/null || echo unknown")
    if [ "${LINGER}" = "yes" ]; then
        echo "      lingering ya habilitado (el listener sobrevive al reboot)"
    else
        echo "      habilitando lingering para que el listener arranque solo..."
        $SSH "sudo loginctl enable-linger ${VM_USER}" && echo "      OK"
    fi
fi

# --- 3d. heatmap denso (liq_heatmap.py) ---------------------------------------
# Cron propio cada 5 min, separado del collector: su timeframe más fino es de
# 5m y colgarlo del ciclo de 15 lo dejaría tres velas atrasado. El JSON es
# independiente, así que si esto falla el dashboard sigue andando con el
# heatmap de 4h que escribe collector.py.
if [ "${SKIP_NGINX}" -eq 0 ]; then
    echo ""
    echo "[3d/5] heatmap denso..."
    scp -q "$(fuente liq_heatmap.py)" "${VM_USER}@${VM_HOST}:${COLLECTOR_DIR}/"

    # El modelo por eventos: el mismo ciclo de 5 min que el heatmap de
    # cohortes, encadenado después porque lee su mismo interés abierto y no
    # tiene sentido que corran en paralelo pegándole dos veces a la API.
    # `simbolos_mapa.py` va con ellos: los dos lo importan para saber qué
    # símbolos dibujar. Sin él en la VM, el modelo no arranca.
    scp -q "${REPO_DIR}/liq_pools_eventos.py" "${REPO_DIR}/modelo_cache.py" "${REPO_DIR}/liq_pools_eventos_render.py" "${REPO_DIR}/simbolos_mapa.py"         "${VM_USER}@${VM_HOST}:${COLLECTOR_DIR}/"

    # SIEMPRE por `ciclo_eventos.sh`, nunca el comando suelto.
    #
    # Hasta el 2026-10-24 este paso instalaba la línea de cron directa (sin
    # flock). `ciclo_eventos.sh` existe justo para reemplazarla —toma un
    # candado, así una corrida lenta no se pisa con la siguiente, y avisa
    # por Telegram si el ciclo se pasa de tiempo— y se arregló ESE día. Pero
    # este bloque no se tocó entonces: cada deploy sin --web-only seguía
    # reinstalando la línea suelta al lado de la de ciclo_eventos.sh, las
    # dos corriendo cada 5 minutos, compitiendo por el mismo presupuesto de
    # peso. Reapareció el 2026-10-26, con 8 de los 12 símbolos sin
    # refrescar en todo el día, y esta vez el deploy fue el que lo trajo de
    # vuelta.
    # Los .sh se copian pasando por `sed 's/\r$//'`: una copia de trabajo con finales de línea de Windows
    # (un editor, un parche hecho desde Windows) llega al servidor como "#!/bin/bash^M" y TODO lo que
    # llama el cron falla con "bad interpreter". Ya pasó con correr_bot.sh (2026-11-12).
    sed 's/\r$//' "${REPO_DIR}/deploy/ciclo_eventos.sh" | $SSH "cat > ${COLLECTOR_DIR}/ciclo_eventos.sh"
    $SSH "chmod +x ${COLLECTOR_DIR}/ciclo_eventos.sh"
    EVENTOS_CRON="2-57/5 * * * * ${COLLECTOR_DIR}/ciclo_eventos.sh"
    $SSH "
        crontab -l 2>/dev/null | grep -v 'liq_pools_eventos.py\|ciclo_eventos.sh' > /tmp/ce.txt || true
        echo '${EVENTOS_CRON}' >> /tmp/ce.txt
        crontab /tmp/ce.txt && rm -f /tmp/ce.txt
    "
    echo "      modelo por eventos en cron (cada 5 min, vía ciclo_eventos.sh)"

    # Los crons van DESFASADOS, no todos en el minuto cero.
#
    # Medido el 2026-10-17 con el registro del cliente único: el peso promedio
    # es 716 por minuto sobre un límite de 2400, o sea el 30%. Pero cron arranca
    # todo junto: en el minuto 0 coincidían liq_heatmap (1505), collector
    # (1711), liq_pools_eventos (860), bot_signals (1002) y el resto — 5.699 de
    # peso en el mismo minuto, el 237% del límite. Cada cinco minutos, los tres
    # `*/5` solos sumaban 2.615, el 109%.
#
    # O sea que el 418 no venía de pedir demasiado: venía de pedirlo todo al
    # mismo tiempo. Separados un minuto, el pico más alto es el collector solo
    # con 1.711, que entra sin forzar nada.
    # Caché de velas: el fallback del front cuando Binance no le responde
    # al browser. Cada 10 minutos y no cada 5 porque son 25 símbolos por 4
    # timeframes: lo que importa es tener una copia reciente, no la última.
    scp -q "$(fuente cache_velas.py)" "${VM_USER}@${VM_HOST}:${COLLECTOR_DIR}/"
    # Dos frecuencias, porque los timeframes envejecen distinto. El front ya
    # no le pide velas a Binance —todo sale de acá— así que lo que el caché
    # tenga viejo es lo que se ve en pantalla: una vela de 5m con diez
    # minutos de atraso son dos velas que faltan, y una de 4h con media hora
    # de atraso no se nota.
    VELAS_CRON_FINO="4-59/5 * * * * cd ${COLLECTOR_DIR} && ${COLLECTOR_DIR}/venv/bin/python3 cache_velas.py --intervalos 5m,15m >> ${COLLECTOR_DIR}/cache_velas.log 2>&1"
    VELAS_CRON_GRUESO="8,38 * * * * cd ${COLLECTOR_DIR} && ${COLLECTOR_DIR}/venv/bin/python3 cache_velas.py --intervalos 1h,4h,1d >> ${COLLECTOR_DIR}/cache_velas.log 2>&1"
    $SSH "
        crontab -l 2>/dev/null | grep -v 'cache_velas' > /tmp/cv.txt || true
        echo '${VELAS_CRON_FINO}' >> /tmp/cv.txt
        echo '${VELAS_CRON_GRUESO}' >> /tmp/cv.txt
        crontab /tmp/cv.txt && rm -f /tmp/cv.txt
    "
    echo "      caché de velas en cron (5m/15m cada 5 min · 1h/4h/1d cada 30)"

    HEATMAP_CRON="*/5 * * * * cd ${COLLECTOR_DIR} && ${COLLECTOR_DIR}/venv/bin/python3 liq_heatmap.py >> ${COLLECTOR_DIR}/liq_heatmap.log 2>&1"
    $SSH "
        crontab -l 2>/dev/null | grep -v 'liq_heatmap.py' > /tmp/ch.txt || true
        echo '${HEATMAP_CRON}' >> /tmp/ch.txt
        crontab /tmp/ch.txt && rm -f /tmp/ch.txt
    "
    echo "      cron cada 5 min instalado"

    # Primera corrida en el momento: sin esto el JSON no existe hasta el
    # próximo múltiplo de 5 y la verificación de abajo daría 404.
    $SSH "cd ${COLLECTOR_DIR} && ./venv/bin/python3 liq_heatmap.py >> ${COLLECTOR_DIR}/liq_heatmap.log 2>&1"         && echo "      primera corrida OK"         || echo "      ⚠ la primera corrida falló — ver ${COLLECTOR_DIR}/liq_heatmap.log"
fi

if [ "${WEB_ONLY}" -eq 1 ]; then
    echo ""
    echo "[3e-3g/5] código de la VM y crontab: omitidos (--web-only). Para subirlos: deploy.sh sin --web-only, o deploy/desplegar.py."
else

# --- 3e. LIQ-Bot (signals/ + execution/) --------------------------------------
# El bot NO se instala en cron acá. Se sube el código y se corren los tests; el
# cron del ciclo se habilita aparte, a mano, porque empezar a ejecutar órdenes
# (aunque sean de demo) no tiene que ser un efecto secundario de un deploy del
# dashboard. Para habilitarlo:
#
#     ssh openclaw-vm2 'bash ~/liq-collector/bot_cron.sh'
#
# Las credenciales viven en ~/liq-bot/.env y no se tocan desde acá: el deploy
# nunca escribe ese archivo ni lo lee.
echo ""
echo "[3e/5] LIQ-Bot (señales + ejecución)..."
$SSH "mkdir -p ${COLLECTOR_DIR}/signals ${COLLECTOR_DIR}/execution ${COLLECTOR_DIR}/tests"
scp -q "${REPO_DIR}/signals/"*.py "${VM_USER}@${VM_HOST}:${COLLECTOR_DIR}/signals/"
scp -q "${REPO_DIR}/execution/"*.py "${VM_USER}@${VM_HOST}:${COLLECTOR_DIR}/execution/"
# Todos los tests, no solo test_bot.py: los de estructura, ventanas y
# setups C/S tambien tienen que correr en la VM, con el mismo Python que
# va a correr el bot. Un test que solo pasa en Windows no dice nada sobre
# el zoneinfo o la version de requests que hay alla — y justamente el de
# la ventana de NY depende de la base de datos de zonas horarias.
scp -q "${REPO_DIR}/tests/"test_*.py "${VM_USER}@${VM_HOST}:${COLLECTOR_DIR}/tests/"
scp -q "${REPO_DIR}/backtest_cs.py" "${VM_USER}@${VM_HOST}:${COLLECTOR_DIR}/"
# El scorecard y el seguidor del paper A/B corren por cron (collector.py && signal_tracker.py) y son los que calculan el
# veredicto que decide si un setup puede pasar a LIVE. No se subían con el deploy: el 2026-11-15 el criterio nuevo del scorecard
# tuvo que copiarse a mano.
# El backup diario de las sombras (a un repo privado) y su escáner de secretos. El cron se instala aparte, DESPUÉS de verificar el primer push.
# Las sombras y el panel de "otros bots" (cron) y la Fase 16 (registro de no llenadas y estudio de MAE): también corren en la VM y no se subían con el deploy.
for f in journal_feed_bot.py otros_bots.py sombra_evaluar.py sombra_seguimiento.py gestion_salidas_test.py mae_estudio.py no_llenadas.py h72_sombra.py bot_sim.py scorecard_bot.py validar_simulador_bot.py validar_resolutor_virtual.py; do
    sed 's/\r$//' "$(fuente "${f}")" | $SSH "cat > ${COLLECTOR_DIR}/${f}.new && mv ${COLLECTOR_DIR}/${f}.new ${COLLECTOR_DIR}/${f}"
done
NOLLENADAS_CRON="11,41 * * * * flock -n /tmp/liq-no_llenadas.lock -c \"cd ${COLLECTOR_DIR} && ./venv/bin/python3 no_llenadas.py registrar >> ${COLLECTOR_DIR}/no_llenadas.log 2>&1\""
$SSH "crontab -l 2>/dev/null | grep -v 'no_llenadas.py' > /tmp/cn.txt || true; echo '${NOLLENADAS_CRON}' >> /tmp/cn.txt; crontab /tmp/cn.txt && rm -f /tmp/cn.txt"
echo "      no_llenadas (Fase 16) en cron (cada 30 min)"
# Feed de SÓLO LECTURA con los trades cerrados del bot, para el Trading Journal: el contenedor monta ~/trading-journal/feed
# como :ro. No toca al bot (sólo lee bot_trades.json) y no pisa el último feed bueno si el origen falla.
JOURNALFEED_CRON="2-57/5 * * * * flock -n /tmp/liq-journal_feed.lock -c \"cd ${COLLECTOR_DIR} && ./venv/bin/python3 journal_feed_bot.py >> ${COLLECTOR_DIR}/journal_feed_bot.log 2>&1\""
$SSH "mkdir -p /home/${VM_USER}/trading-journal/feed; crontab -l 2>/dev/null | grep -v 'journal_feed_bot.py' > /tmp/cj.txt || true; echo '${JOURNALFEED_CRON}' >> /tmp/cj.txt; crontab /tmp/cj.txt && rm -f /tmp/cj.txt"
echo "      feed del bot para el Journal en cron (cada 5 min)"
H72_CRON="21,51 * * * * flock -n /tmp/liq-h72_sombra.lock -c \"cd ${COLLECTOR_DIR} && ./venv/bin/python3 h72_sombra.py registrar >> /home/${VM_USER}/liq-sombra/h72_sombra.log 2>&1\""
$SSH "crontab -l 2>/dev/null | grep -v 'h72_sombra.py' > /tmp/ch72.txt || true; echo '${H72_CRON}' >> /tmp/ch72.txt; crontab /tmp/ch72.txt && rm -f /tmp/ch72.txt"
echo "      sombra H72 (Fase 16) en cron (cada 30 min; sólo agrega a ~/liq-sombra/h72_sombra.jsonl)"
SCOREBOT_CRON="26,56 * * * * flock -n /tmp/liq-scorecard_bot.lock -c \"cd ${COLLECTOR_DIR} && ./venv/bin/python3 scorecard_bot.py >> ${COLLECTOR_DIR}/scorecard_bot.log 2>&1\""
$SSH "crontab -l 2>/dev/null | grep -v 'scorecard_bot.py' > /tmp/csb.txt || true; echo '${SCOREBOT_CRON}' >> /tmp/csb.txt; crontab /tmp/csb.txt && rm -f /tmp/csb.txt"
echo "      scorecard v3 (simulador del bot, eventos) en cron (cada 30 min)"
# El mapa de largo plazo (1D de 365 días): se regenera una vez al día desde el interés abierto histórico de Binance Vision. Escribe un archivo
# APARTE por símbolo (liq_eventos_mapa_<SIM>LARGO.json): no toca lo que reescribe el ciclo de 5 minutos. Si falla un símbolo se conserva el
# archivo anterior y el front cae solo al 1D de 28 días. El caché de Vision va fuera del directorio del colector.
for f in mapa_largo_prototipo.py mapa_largo_generar.py mapa_largo_cron.py archivar_mapa_largo.py; do
    sed 's/\r$//' "$(fuente "${f}")" | $SSH "cat > ${COLLECTOR_DIR}/${f}.new && mv ${COLLECTOR_DIR}/${f}.new ${COLLECTOR_DIR}/${f}"
done
$SSH "mkdir -p /home/${VM_USER}/mapa-largo-cache"
MAPALARGO_CRON="40 3 * * * flock -n /tmp/liq-mapa_largo.lock -c \"cd ${COLLECTOR_DIR} && MAPA_LARGO_CACHE=/home/${VM_USER}/mapa-largo-cache nice -n 19 ./venv/bin/python3 mapa_largo_cron.py >> ${COLLECTOR_DIR}/mapa_largo.log 2>&1\""
$SSH "crontab -l 2>/dev/null | grep -v 'mapa_largo_cron.py' > /tmp/cml.txt || true; echo '${MAPALARGO_CRON}' >> /tmp/cml.txt; crontab /tmp/cml.txt && rm -f /tmp/cml.txt"
echo "      mapa largo (1D de 365 días) en cron (03:40 UTC, un símbolo por proceso)"
# Copia diaria del mapa largo (el cron de arriba lo reescribe cada madrugada): ~/liq-archivo/mapa_largo/<SIM>/AAAA-MM-DD.json.gz. Sólo lee; corre 04:30, después del mapa.
ARCHIVOMAPA_CRON="30 4 * * * flock -n /tmp/liq-archivar_mapa_largo.lock -c \"cd ${COLLECTOR_DIR} && ./venv/bin/python3 archivar_mapa_largo.py >> ${COLLECTOR_DIR}/archivar_mapa_largo.log 2>&1\""
$SSH "mkdir -p /home/${VM_USER}/liq-archivo/mapa_largo; crontab -l 2>/dev/null | grep -v 'archivar_mapa_largo.py' > /tmp/cam.txt || true; echo '${ARCHIVOMAPA_CRON}' >> /tmp/cam.txt; crontab /tmp/cam.txt && rm -f /tmp/cam.txt"
echo "      archivo diario del mapa largo en cron (04:30 UTC)"
# Foto horaria del mapa por eventos de BTC y ETH (el ciclo lo reescribe cada 5 min): ~/liq-archivo/mapa_ciclo/<SIM>/AAAAMMDDTHHMMZ.json.xz, rotación a 60 días.
# Sólo lee; la subida del script la hace deploy/desplegar.py. Set de validación del replay intradía.
ARCHIVOCICLO_CRON="31 * * * * flock -n /tmp/liq-archivar_mapa_ciclo.lock -c \"cd ${COLLECTOR_DIR} && ./venv/bin/python3 archivar_mapa_ciclo.py >> ${COLLECTOR_DIR}/archivar_mapa_ciclo.log 2>&1\""
$SSH "mkdir -p /home/${VM_USER}/liq-archivo/mapa_ciclo; crontab -l 2>/dev/null | grep -v 'archivar_mapa_ciclo.py' > /tmp/cac.txt || true; echo '${ARCHIVOCICLO_CRON}' >> /tmp/cac.txt; crontab /tmp/cac.txt && rm -f /tmp/cac.txt"
echo "      foto horaria del mapa del ciclo en cron (minuto 31)"
# Contexto macro con historia (liquidez neta de la Fed, SOFR-IORB, curva, COT de la CFTC) para /contexto/: sólo lee APIs públicas y escribe
# macro_contexto.json (nginx: /api/macro-contexto.json). Dos veces al día (FRED publica los jueves de noche, la CFTC los viernes). Es contexto, no señal.
sed 's/\r$//' "$(fuente contexto_macro.py)" | $SSH "cat > ${COLLECTOR_DIR}/contexto_macro.py.new && mv ${COLLECTOR_DIR}/contexto_macro.py.new ${COLLECTOR_DIR}/contexto_macro.py"
MACRO_CRON="23 6,22 * * * flock -n /tmp/liq-contexto_macro.lock -c \"cd ${COLLECTOR_DIR} && ./venv/bin/python3 contexto_macro.py >> ${COLLECTOR_DIR}/contexto_macro.log 2>&1\""
$SSH "crontab -l 2>/dev/null | grep -v 'contexto_macro.py' > /tmp/cmc.txt || true; echo '${MACRO_CRON}' >> /tmp/cmc.txt; crontab /tmp/cmc.txt && rm -f /tmp/cmc.txt"
echo "      contexto macro en cron (06:23 y 22:23 UTC)"
# Drenaje del Tesoro: emisión neta diaria de bonos y letras (FiscalData) + RRP + activos de comparación -> treasury_drain.json (nginx: /api/treasury-drain.json). Contexto, no señal.
sed 's/$//' "$(fuente treasury_drain.py)" | $SSH "cat > ${COLLECTOR_DIR}/treasury_drain.py.new && mv ${COLLECTOR_DIR}/treasury_drain.py.new ${COLLECTOR_DIR}/treasury_drain.py"
TREASURY_CRON="41 14,22 * * * flock -n /tmp/liq-treasury_drain.lock -c \"cd ${COLLECTOR_DIR} && ./venv/bin/python3 treasury_drain.py >> ${COLLECTOR_DIR}/treasury_drain.log 2>&1\""
$SSH "crontab -l 2>/dev/null | grep -v 'treasury_drain.py' > /tmp/ctd.txt || true; echo '${TREASURY_CRON}' >> /tmp/ctd.txt; crontab /tmp/ctd.txt && rm -f /tmp/ctd.txt"
echo "      drenaje del Tesoro en cron (14:41 y 22:41 UTC)"
# Análisis mensual del contexto macro con Ollama local (la PC de Ezequiel, sin costo; desde 7/12/2026 NO usa la API de Anthropic): el cron corre del 17 al 23 y el script
# actúa el primer día en que el modelo responde (el 23, con frases fijas si nunca respondió). Nada va a Telegram.
sed 's/\r$//' "$(fuente analisis_macro_mensual.py)" | $SSH "cat > ${COLLECTOR_DIR}/analisis_macro_mensual.py.new && mv ${COLLECTOR_DIR}/analisis_macro_mensual.py.new ${COLLECTOR_DIR}/analisis_macro_mensual.py"
ANALISISMACRO_CRON="50 23 17-23 * * flock -n /tmp/liq-analisis_macro.lock -c \"cd ${COLLECTOR_DIR} && ./venv/bin/python3 analisis_macro_mensual.py >> ${COLLECTOR_DIR}/analisis_macro.log 2>&1\""
$SSH "crontab -l 2>/dev/null | grep -v 'analisis_macro_mensual.py' > /tmp/cam2.txt || true; echo '${ANALISISMACRO_CRON}' >> /tmp/cam2.txt; crontab /tmp/cam2.txt && rm -f /tmp/cam2.txt"
echo "      análisis mensual del contexto macro en cron (23:50 UTC, días 17-23; el primer día con Ollama disponible)"
# Lectura SEMANAL (complemento aparte, sin costo): el código decide, un modelo local de Ollama en la PC sólo redacta. Escribe analisis_macro_semanal.json (otro archivo que el
# mensual). Sin Ollama sale igual con frases fijas. No usa la API de Anthropic.
for f in analisis_macro_plantilla.py analisis_macro_semanal.py; do
  sed 's/\r$//' "$(fuente $f)" | $SSH "cat > ${COLLECTOR_DIR}/$f.new && mv ${COLLECTOR_DIR}/$f.new ${COLLECTOR_DIR}/$f"
done
SEMANAL_CRON="0 14 * * 6,0 flock -n /tmp/liq-analisis_macro_semanal.lock -c \"cd ${COLLECTOR_DIR} && ./venv/bin/python3 analisis_macro_semanal.py >> ${COLLECTOR_DIR}/analisis_macro_semanal.log 2>&1\""
$SSH "crontab -l 2>/dev/null | grep -v 'analisis_macro_semanal.py' > /tmp/cams.txt || true; echo '${SEMANAL_CRON}' >> /tmp/cams.txt; crontab /tmp/cams.txt && rm -f /tmp/cams.txt"
echo "      lectura semanal del contexto en cron (sábado y domingo 14:00 UTC)"
# Brief matinal: lo genera Claude web (artefacto) y se importa a mano con brief_importar.py. NO usa la API de Anthropic ni tiene cron (el uso de la API cuesta y
# Ezequiel no quiere pagarlo, 2026-12-01).
sed 's/\r$//' "$(fuente brief_importar.py)" | $SSH "cat > ${COLLECTOR_DIR}/brief_importar.py.new && mv ${COLLECTOR_DIR}/brief_importar.py.new ${COLLECTOR_DIR}/brief_importar.py"
sed 's/\r$//' "$(fuente brief_desde_html.py)" | $SSH "cat > ${COLLECTOR_DIR}/brief_desde_html.py.new && mv ${COLLECTOR_DIR}/brief_desde_html.py.new ${COLLECTOR_DIR}/brief_desde_html.py"
echo "      brief matinal: importador y lector de la Mesa subidos (sin cron, sin API)"
for f in backup_sombras.sh backup_bases.sh escanear_secretos.py; do
    sed 's/\r$//' "${REPO_DIR}/deploy/${f}" | $SSH "cat > ${COLLECTOR_DIR}/${f}"
done
$SSH "chmod +x ${COLLECTOR_DIR}/backup_sombras.sh"
BACKUP_CRON="5 5 * * * flock -n /tmp/liq-backup_sombras.lock -c \"${COLLECTOR_DIR}/backup_sombras.sh >> ${COLLECTOR_DIR}/backup_sombras.log 2>&1\""
$SSH "crontab -l 2>/dev/null | grep -v 'backup_sombras.sh' > /tmp/cb.txt || true; echo '${BACKUP_CRON}' >> /tmp/cb.txt; crontab /tmp/cb.txt && rm -f /tmp/cb.txt"
echo "      backup diario de las sombras en cron (05:05 UTC)"
# Copias locales con rotación del journal.db (anotaciones) y del archivo de posiciones del tracker. Ver el encabezado del script.
$SSH "chmod +x ${COLLECTOR_DIR}/backup_bases.sh"
BASES_CRON="17 4 * * * flock -n /tmp/liq-backup_bases.lock -c \"${COLLECTOR_DIR}/backup_bases.sh >> ${COLLECTOR_DIR}/backup_bases.log 2>&1\""
$SSH "crontab -l 2>/dev/null | grep -v 'backup_bases.sh' > /tmp/cbb.txt || true; echo '${BASES_CRON}' >> /tmp/cbb.txt; crontab /tmp/cbb.txt && rm -f /tmp/cbb.txt"
echo "      backup diario de journal.db y archivo del tracker en cron (04:17 UTC)"
for f in signal_scorecard.py signal_tracker.py; do
    scp -q "$(fuente "${f}")" "${VM_USER}@${VM_HOST}:${COLLECTOR_DIR}/${f}"
done
# Con los finales de línea normalizados: ver el comentario de ciclo_eventos.sh más arriba.
sed 's/\r$//' "${REPO_DIR}/correr_bot.sh" | $SSH "cat > ${COLLECTOR_DIR}/correr_bot.sh"
$SSH "chmod +x ${COLLECTOR_DIR}/correr_bot.sh"

# El muestreador del libro va en cron cada minuto, SIEMPRE: no ejecuta nada,
# sólo junta datos, y sin él la liquidez no se puede medir por mediana y todas
# las señales se rechazan con "sólo N muestras de libro". A diferencia del
# ciclo del bot, habilitarlo no tiene consecuencias.
scp -q "$(fuente muestreador_libro.py)" "${VM_USER}@${VM_HOST}:${COLLECTOR_DIR}/"
MUESTREADOR_CRON="* * * * * cd ${COLLECTOR_DIR} && ${COLLECTOR_DIR}/venv/bin/python3 muestreador_libro.py >> ${COLLECTOR_DIR}/muestreador.log 2>&1"
$SSH "
    crontab -l 2>/dev/null | grep -v 'muestreador_libro.py' > /tmp/cm.txt || true
    echo '${MUESTREADOR_CRON}' >> /tmp/cm.txt
    crontab /tmp/cm.txt && rm -f /tmp/cm.txt
"
echo "      muestreador del libro en cron (cada minuto)"

# El vencimiento de entradas límite (> 4 h), fuera del ciclo del bot: si el ciclo falla o está frenado, la orden igual se cancela.
# Sólo cancela lo ya vencido (ver execution/seguimiento.cancelar_entradas_vencidas), así que habilitarlo no abre riesgo.
VENCIDAS_CRON="3-58/5 * * * * timeout 300 ${COLLECTOR_DIR}/correr_bot.sh vencidas >> ${COLLECTOR_DIR}/bot_vencidas.log 2>&1"
$SSH "
    crontab -l 2>/dev/null | grep -v 'correr_bot.sh vencidas' > /tmp/cv2.txt || true
    echo '${VENCIDAS_CRON}' >> /tmp/cv2.txt
    crontab /tmp/cv2.txt && rm -f /tmp/cv2.txt
"
echo "      vencimiento de entradas en cron (cada 5 min)"

# Los tests corren EN LA VM y con el mismo Python que va a correr el bot. Que
# pasen en Windows no dice nada sobre la versión de requests o el zoneinfo que
# hay allá.
# Sólo los tests de lo que está desplegado (tests/conftest.py ignora —y lista— los de módulos que no se suben, como los estudios
# de investigación). Y el resultado sale del exit code de pytest: antes salía del `tail`, que siempre da 0, y el "OK" no decía nada.
if $SSH "cd ${COLLECTOR_DIR} && LIQ_TESTS_SOLO_DESPLEGADO=1 ./venv/bin/python3 -m pytest tests/ -q 2>&1 | tail -12; exit \${PIPESTATUS[0]}"; then
    echo "      tests del bot OK"
else
    echo "      ⚠ los tests del bot fallaron — el bot NO debería operar así"
fi

# Estado actual, para que el deploy diga si el bot está frenado o en qué modo.
$SSH "cd ${COLLECTOR_DIR} && set -a && . ~/liq-bot/.env && set +a && ./venv/bin/python3 -m execution.cli estado 2>/dev/null | head -20" || true

# --- 3f. informe-collector (collector.py + newsflow.py) -----------------------
# No estaba acá hasta el 2026-10-22: el collector corría sólo con lo que se
# había subido a mano alguna vez, y el repo pudo divergir sin que nada lo
# notara. Pasó de verdad — un cambio local (enrutar Binance por el cliente
# compartido) quedó con un import roto que nunca se probó contra el layout
# real de la VM, y si se hubiera deployado así habría tumbado el cron cada
# hora. Por eso syntax-check ANTES de pisar el archivo que ya está corriendo,
# y una corrida de prueba después para confirmar que no rompió nada — no
# alcanza con que el scp funcione.
echo ""
echo "[3f/5] informe-collector (régimen, flujos, newsflow)..."
# El chequeo le pasa el ARCHIVO POR STDIN, no una ruta como argumento.
#
# Primer intento: le pasaba la ruta de REPO_DIR a `open()` de Python. En Git
# Bash, REPO_DIR sale de `dirname`/`$0` con la sintaxis MSYS (`/c/Users/...`),
# pero `python3` en este Windows resuelve al Python NATIVO (vía el stub de
# la Microsoft Store, que si está registrado apunta al real) — y un Python
# nativo no entiende una ruta `/c/...`, tira FileNotFoundError. El error se
# tragaba con `2>/dev/null` y quedaba indistinguible de un syntax error real.
# Pasándolo por stdin, quien abre el archivo es bash (que sí entiende sus
# propias rutas) y Python nunca necesita saber dónde está.
LOCAL_PY=""
for cand in python3 python; do
    if command -v "${cand}" >/dev/null 2>&1 && "${cand}" -c "print(1)" >/dev/null 2>&1; then
        LOCAL_PY="${cand}"
        break
    fi
done
if [ -z "${LOCAL_PY}" ]; then
    echo "      (sin python local utilizable — se salta el chequeo de sintaxis, queda sólo la corrida de prueba en la VM)"
    LOCAL_PY_OK=1
elif PYTHONIOENCODING=utf-8 "${LOCAL_PY}" -c "import ast, sys; ast.parse(sys.stdin.read())" < "${REPO_DIR}/informe/collector.py" 2>/tmp/local_py_err.txt; then
    # Sin PYTHONIOENCODING, Python en Windows lee stdin con el codepage de
    # la consola (no UTF-8): el acentuado del comentario de arriba — este
    # mismo archivo, en español — rompía con "UnicodeEncodeError: surrogates
    # not allowed" en vez de parsear. Segundo error real y distinto del de
    # la ruta MSYS; los dos se encontraron corriendo el bloque suelto con los
    # errores visibles en vez de confiar en que "no compila" quería decir
    # sintaxis rota.
    LOCAL_PY_OK=1
else
    LOCAL_PY_OK=0
fi
if [ "${LOCAL_PY_OK}" = "0" ]; then
    echo "      ⚠ informe/collector.py no compila — NO se sube"
    [ -s /tmp/local_py_err.txt ] && sed 's/^/        /' /tmp/local_py_err.txt
else
    scp -q "${REPO_DIR}/informe/collector.py" "${REPO_DIR}/informe/newsflow.py" \
        "${VM_USER}@${VM_HOST}:${INFORME_DATA_DIR}/"
    if $SSH "cd ${INFORME_DATA_DIR} && set -a && . ~/btc-cycle-collector/.env && set +a && ~/liq-collector/venv/bin/python3 collector.py 2>&1 | tail -3"; then
        echo "      corrida de prueba OK"
    else
        echo "      ⚠ la corrida de prueba falló — revisar ${INFORME_DATA_DIR}/setup.log"
    fi
fi

# --- 4. Permisos --------------------------------------------------------------
# nginx corre como www-data y necesita atravesar el home del usuario para
# llegar al JSON del collector. Los homes suelen venir en 750, que lo bloquea.
echo ""
# --- 3g. Candados (flock) en el crontab ---------------------------------------
# Las secciones de arriba reinstalan sus líneas de cron SIN candado (cache_velas, liq_heatmap, muestreador): el 2026-11-15 un deploy
# deshizo así los flock recién puestos. Se aplican al final, y cron_flock.py es idempotente (no toca lo que ya tiene flock).
echo ""
echo "[3g/5] Candados (flock) en el crontab..."
scp -q "${REPO_DIR}/deploy/cron_flock.py" "${VM_USER}@${VM_HOST}:/tmp/cron_flock.py"
$SSH "
    crontab -l > ~/crontab-antes-flock.bak 2>/dev/null || exit 0
    python3 /tmp/cron_flock.py < ~/crontab-antes-flock.bak > /tmp/cron_con_flock.txt || exit 1
    # Sólo se instala si quedó el mismo número de líneas y no vacío: ante la duda, el crontab queda como estaba.
    [ -s /tmp/cron_con_flock.txt ] && [ \"\$(wc -l < /tmp/cron_con_flock.txt)\" = \"\$(wc -l < ~/crontab-antes-flock.bak)\" ]         && crontab /tmp/cron_con_flock.txt && echo '      crontab con candados' || echo '      ⚠ crontab sin cambios (el filtro no devolvió lo esperado)'
    rm -f /tmp/cron_flock.py /tmp/cron_con_flock.txt
"
fi

echo "[4/5] Ajustando permisos de lectura para nginx..."
$SSH "
    chmod o+x /home/${VM_USER} 2>/dev/null || true
    chmod o+rx '${COLLECTOR_DIR}' 2>/dev/null || true
    chmod o+r '${COLLECTOR_DIR}/liq_levels.json' 2>/dev/null || true
    # paper_trades.json puede no existir todavía en un deploy fresco (recién
    # lo crea signal_tracker.py en su primera corrida) — no falla si falta.
    chmod o+r '${COLLECTOR_DIR}/paper_trades.json' 2>/dev/null || true
    # Un archivo por símbolo (liq_heatmap_BTCUSDT.json, …) más el índice.
    chmod o+r '${COLLECTOR_DIR}'/liq_heatmap*.json 2>/dev/null || true
    chmod o+x '${CYCLE_DATA_DIR}' 2>/dev/null || true
    chmod o+r '${CYCLE_DATA_DIR}/data.json' 2>/dev/null || true
    chmod o+x '${INFORME_DATA_DIR}' 2>/dev/null || true
    chmod o+r '${INFORME_DATA_DIR}/data.json' 2>/dev/null || true
    chmod o+x '${WHALE_DATA_DIR}' 2>/dev/null || true
    chmod o+r '${WHALE_DATA_DIR}/whale_state.json' 2>/dev/null || true
"
echo "      OK"

# --- 5. Verificación ----------------------------------------------------------
echo ""
echo "[5/5] Verificando..."

HTML_CODE=$($SSH "curl -s -o /dev/null -w '%{http_code}' http://localhost/")
echo "      GET /                     -> ${HTML_CODE}"

# Cada JSON que piden las páginas, verificado por CONTENT-TYPE y no por código.
#
# Un 200 no prueba nada: nginx contesta 200 con el index.html a cualquier ruta
# sin location propia. Eso fue el bug de /contexto/ del 2026-10-15 —
# /contexto/data.json devolvía HTML con 200 y el front moría con "Unexpected
# token '<'". Lo que se verifica acá es que el content-type sea JSON.
echo "      JSON de las páginas (content-type, no código):"
JSON_FAIL=0
for RUTA in /api/liq-levels.json /api/liq-heatmap-index.json /api/informe.json \
            /api/ciclo.json /api/bot-status.json /whales/whale_state.json \
            /api/paper-trades.json; do
    TIPO=$($SSH "curl -s -o /dev/null -w '%{content_type}' http://localhost${RUTA}")
    case "${TIPO}" in
        application/json*)
            printf '        %-32s %s\n' "${RUTA}" "OK ${TIPO}" ;;
        *)
            printf '        %-32s ✗ %s\n' "${RUTA}" "${TIPO:-sin respuesta}"
            JSON_FAIL=1 ;;
    esac
done

# Y que una ruta .json inexistente dé 404 JSON, no el index.html. Si esto
# falla, el fallback del SPA se volvió a comer los .json y el próximo bug de
# ruta relativa va a ser igual de difícil de encontrar.
FALSO=$($SSH "curl -s -o /dev/null -w '%{http_code} %{content_type}' http://localhost/contexto/data.json")
case "${FALSO}" in
    404\ application/json*)
        echo "        ruta .json inexistente         OK 404 JSON" ;;
    *)
        echo "        ruta .json inexistente         ✗ ${FALSO} (debería ser 404 JSON)"
        JSON_FAIL=1 ;;
esac

if [ "${JSON_FAIL}" -eq 1 ]; then
    echo ""
    echo "      ⚠ hay JSON que no se sirven como JSON — las páginas que los"
    echo "        piden van a fallar con 'Unexpected token' en la consola"
fi

API_CODE=$($SSH "curl -s -o /dev/null -w '%{http_code}' http://localhost/api/liq-levels.json")
echo "      GET /api/liq-levels.json  -> ${API_CODE}"

# Se verifica el CONTENIDO y no sólo el código: nginx responde 200 con el
# index.html a cualquier ruta que no tenga location propia, así que un 200 acá
# no prueba que el endpoint exista (pasó exactamente eso el 2026-10-14).
HEATMAP_TYPE=$($SSH "curl -s -o /dev/null -w '%{content_type}' http://localhost/api/liq-heatmap-BTCUSDT.json")
HEATMAP_SYMS=$($SSH "curl -s http://localhost/api/liq-heatmap-index.json | grep -o '\"symbol\"' | wc -l")
echo "      GET /api/liq-heatmap-*.json -> ${HEATMAP_TYPE}, ${HEATMAP_SYMS} símbolos en el índice"
if [ "${HEATMAP_TYPE}" != "application/json" ]; then
    echo "      ⚠ el mapa denso NO se está sirviendo (¿falta correr con --nginx?)"
fi

CYCLE_HTML_CODE=$($SSH "curl -s -o /dev/null -w '%{http_code}' http://localhost/cycle/")
echo "      GET /cycle/               -> ${CYCLE_HTML_CODE}"
CYCLE_DATA_CODE=$($SSH "curl -s -o /dev/null -w '%{http_code}' http://localhost/cycle/data.json")
echo "      GET /cycle/data.json      -> ${CYCLE_DATA_CODE} $([ "${CYCLE_DATA_CODE}" = "404" ] && echo '(normal si el cron de btc_cycle todavía no corrió)')"

INFORME_HTML_CODE=$($SSH "curl -s -o /dev/null -w '%{http_code}' http://localhost/informe/")
echo "      GET /informe/             -> ${INFORME_HTML_CODE}"
INFORME_DATA_CODE=$($SSH "curl -s -o /dev/null -w '%{http_code}' http://localhost/informe/data.json")
echo "      GET /informe/data.json    -> ${INFORME_DATA_CODE} $([ "${INFORME_DATA_CODE}" = "404" ] && echo '(normal hasta la primera corrida del cron diario)')"

WHALE_HTML_CODE=$($SSH "curl -s -o /dev/null -w '%{http_code}' http://localhost/whales/")
echo "      GET /whales/              -> ${WHALE_HTML_CODE}"
WHALE_DATA_CODE=$($SSH "curl -s -o /dev/null -w '%{http_code}' http://localhost/whales/whale_state.json")
echo "      GET /whales/whale_state.json -> ${WHALE_DATA_CODE} $([ "${WHALE_DATA_CODE}" = "404" ] && echo '(normal si whale_listener.py todavía no escribió)')"

WHALE_LISTENER=$($SSH "systemctl --user is-active whale-listener.service 2>/dev/null || echo inactive")
echo "      whale-listener            -> ${WHALE_LISTENER}"

if [ "${API_CODE}" = "200" ]; then
    TS=$($SSH "python3 -c \"
import json
d = json.load(open('${COLLECTOR_DIR}/liq_levels.json'))
niveles = sum(len(p) for p in d['pools'].values())
print(d['timestamp'], '| precio', d['price'], '|', niveles, 'niveles')
\"" 2>/dev/null || echo "(no se pudo leer el JSON)")
    echo "      Datos: ${TS}"
fi

# El listener es opcional para los pools, pero si está caído no hay
# liquidaciones reales y conviene enterarse ahora y no en tres semanas.
LISTENER=$($SSH "systemctl --user is-active liq-listener.service 2>/dev/null || echo inactive")
echo "      listener                  -> ${LISTENER}"
if [ "${LISTENER}" = "active" ]; then
    # test -f primero: "wc -l < archivo_inexistente 2>/dev/null" no alcanza a
    # silenciar el error, porque bash falla la redirección de entrada ANTES
    # de aplicar la de stderr que viene después en la misma línea.
    EVENTS=$($SSH "test -f '${COLLECTOR_DIR}/liq_events.jsonl' && wc -l < '${COLLECTOR_DIR}/liq_events.jsonl' || echo 0")
    echo "      liquidaciones capturadas  -> ${EVENTS}"
    if [ "${EVENTS}" = "0" ]; then
        echo "      (si sigue en 0 después de un rato, puede ser el stream mudo:"
        echo "       ssh ${VM_USER}@${VM_HOST} '${COLLECTOR_DIR}/venv/bin/python3 ${COLLECTOR_DIR}/check_streams.py 60')"
    fi
fi

verificar_pixeles || true

# Deriva entre el repo y el CÓDIGO de la VM (sólo informa; no cambia nada). Si aparece algo en ACTUALIZAR/NUEVO, este deploy no lo subió:
# `python deploy/desplegar.py --aplicar` lo sube con backup y verificación por sha256 (ver su encabezado). Los archivos protegidos
# (bot, motor, sombras) exigen --incluir-protegidos a propósito.
echo ""
echo "Deriva repo <-> VM (deploy/desplegar.py, sólo lectura):"
if command -v python >/dev/null 2>&1; then
    python "${DEPLOY_SCRIPT_DIR:-$(dirname "${BASH_SOURCE[0]}")}/desplegar.py" --host "${VM_HOST}" | sed -n '1p;/^ACTUALIZAR/,/^$/p;/^NUEVO/,/^$/p;/^CRONTAB/,$p' || true
else
    echo "      (python no está disponible: se saltea)"
fi

echo ""
if [ "${HTML_CODE}" = "200" ] && [ "${API_CODE}" = "200" ]; then
    echo "=========================================="
    echo "Deploy OK -> http://${VM_HOST}/"
    echo "=========================================="
    echo ""
    echo "Para HTTPS, si tenés un dominio apuntando a la VM:"
    echo "  ssh ${VM_USER}@${VM_HOST} 'sudo apt install -y certbot python3-certbot-nginx'"
    echo "  ssh ${VM_USER}@${VM_HOST} 'sudo certbot --nginx -d tu-dominio.com'"
    echo "certbot edita la config de nginx y deja la renovación automática."
else
    echo "=========================================="
    echo "Algo no responde. Para diagnosticar:"
    echo "  ssh ${VM_USER}@${VM_HOST} 'sudo tail -20 /var/log/nginx/liq-terminal.error.log'"
    [ "${API_CODE}" != "200" ] && echo "  El 404/403 en /api suele ser permisos: revisá el paso 4"
    echo "=========================================="
    exit 1
fi
