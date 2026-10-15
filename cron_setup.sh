#!/bin/bash
###############################################################################
# cron_setup.sh - Instala collector.py como cron job en openclaw-vm2
#
# Uso:
#   ssh user@openclaw-vm2 'bash -s' < cron_setup.sh
#   o
#   bash cron_setup.sh (si ya estás en la VM)
#
# Resultado:
#   - Collector corre cada 15 min (*/15 * * * *)
#   - Output: ~/liq-collector/liq_levels.json
#   - Logs: ~/liq-collector/collector.log
#   - Cachea ultimo estado en ~/liq-collector/liq_cache.json
###############################################################################

set -e

WORK_DIR="${HOME}/liq-collector"
SCRIPT_URL="https://your-repo/collector.py"  # Reemplazar con URL real
VENV_DIR="${WORK_DIR}/venv"
LOG_FILE="${WORK_DIR}/setup.log"

echo "=========================================="
echo "Liquidation Pools Collector - Setup"
echo "=========================================="

# 1. Crea directorio de trabajo
echo "[1/5] Creando directorio de trabajo..."
mkdir -p "${WORK_DIR}"
cd "${WORK_DIR}"

# 2. Descarga el código
echo "[2/5] Verificando collector.py, liq_listener.py y signal_tracker.py..."

# El caso soportado es el que documenta DEPLOY_TO_VM.md: los archivos ya
# llegaron a WORK_DIR por scp/git antes de correr este script. Si ya están
# ahí, se usan tal cual — no tiene sentido "descargarlos de nuevo" desde acá.
if [ -f "collector.py" ] && [ -f "liq_listener.py" ] && [ -f "signal_tracker.py" ] && [ -f "liq_heatmap.py" ]; then
    echo "  ✓ Ya están en ${WORK_DIR}"
else
    echo "⚠ No se encontró collector.py / liq_listener.py / signal_tracker.py / liq_heatmap.py en ${WORK_DIR}."
    echo "  Copialos antes de correr este script:"
    echo "    scp collector.py liq_listener.py signal_tracker.py liq_heatmap.py check_streams.py user@$(hostname):${WORK_DIR}/"
    echo "  o cloná el repo directamente en ${WORK_DIR}."
    exit 1
fi

# 3. Setup Python virtual environment
echo "[3/5] Setup de Python virtual environment..."
python3 -m venv "${VENV_DIR}"
source "${VENV_DIR}/bin/activate"

# Instala dependencias
echo "    Instalando dependencias..."
pip install --upgrade pip
pip install requests websocket-client numpy pandas python-dotenv
echo "    ✓ Dependencias instaladas"

# 4. Permisos
echo "[4/5] Configurando permisos..."
chmod +x collector.py liq_listener.py signal_tracker.py liq_heatmap.py
chmod +x check_streams.py 2>/dev/null || true
chmod 755 "${WORK_DIR}"

# 4b. Instala liq_listener.py como servicio systemd (daemon de larga duración
# que mantiene el WebSocket forceOrder abierto entre corridas del cron)
echo "[4b/5] Instalando liq_listener como servicio systemd..."
if command -v systemctl >/dev/null 2>&1; then
    SERVICE_FILE="${HOME}/.config/systemd/user/liq-listener.service"
    mkdir -p "$(dirname "${SERVICE_FILE}")"
    cat > "${SERVICE_FILE}" << EOF
[Unit]
Description=Liquidation forceOrder WebSocket listener
After=network-online.target

[Service]
Type=simple
WorkingDirectory=${WORK_DIR}
ExecStart=${VENV_DIR}/bin/python3 ${WORK_DIR}/liq_listener.py
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
EOF
    systemctl --user daemon-reload
    systemctl --user enable --now liq-listener.service
    echo "    ✓ liq-listener.service instalado y corriendo"
    echo "    (si el usuario no tiene login lingering habilitado, corré:"
    echo "     sudo loginctl enable-linger \$USER  -- para que sobreviva al logout)"
else
    echo "    ⚠ systemctl no disponible. Corré liq_listener.py manualmente en background:"
    echo "      nohup ${VENV_DIR}/bin/python3 ${WORK_DIR}/liq_listener.py &"
fi

# 5. Instala cron job
echo "[5/5] Instalando cron job..."

# Define el comando del cron
# signal_tracker.py encadenado con &&: corre siempre sobre el liq_levels.json
# que collector.py acaba de escribir, nunca sobre uno viejo de un ciclo atrás.
CRON_CMD="*/15 * * * * cd ${WORK_DIR} && ${VENV_DIR}/bin/python3 collector.py >> ${LOG_FILE} 2>&1 && ${VENV_DIR}/bin/python3 signal_tracker.py >> ${LOG_FILE} 2>&1"

# El heatmap denso va en su propio cron y cada 5 min: su timeframe más fino es
# justamente de 5m, y colgarlo del ciclo de 15 lo dejaría tres velas atrasado.
# No depende del estado del collector, así que un fallo de uno no toca al otro.
HEATMAP_CRON_CMD="*/5 * * * * cd ${WORK_DIR} && ${VENV_DIR}/bin/python3 liq_heatmap.py >> ${WORK_DIR}/liq_heatmap.log 2>&1"

# Obtiene cron actual del usuario
CRON_TMP=$(mktemp)
crontab -l > "${CRON_TMP}" 2>/dev/null || true

# Verifica si ya existe
if grep -q "collector.py" "${CRON_TMP}"; then
    echo "⚠ Cron job ya existe. Actualizando..."
    # Remove old entry
    grep -v "collector.py" "${CRON_TMP}" > "${CRON_TMP}.new"
    mv "${CRON_TMP}.new" "${CRON_TMP}"
fi

if grep -q "liq_heatmap.py" "${CRON_TMP}"; then
    grep -v "liq_heatmap.py" "${CRON_TMP}" > "${CRON_TMP}.new"
    mv "${CRON_TMP}.new" "${CRON_TMP}"
fi

# Añade los cron jobs
echo "${CRON_CMD}" >> "${CRON_TMP}"
echo "${HEATMAP_CRON_CMD}" >> "${CRON_TMP}"

# Instala
crontab "${CRON_TMP}"
rm "${CRON_TMP}"

echo ""
echo "=========================================="
echo "✓ Instalación completada!"
echo "=========================================="
echo ""
echo "📋 Detalles:"
echo "   Directorio de trabajo: ${WORK_DIR}"
echo "   Collector: ${WORK_DIR}/collector.py"
echo "   Listener (systemd): liq-listener.service"
echo "   Eventos de liquidación: ${WORK_DIR}/liq_events.jsonl"
echo "   Output JSON: ${WORK_DIR}/liq_levels.json"
echo "   Heatmap denso: ${WORK_DIR}/liq_heatmap.json (cron cada 5 min)"
echo "   Paper trading: ${WORK_DIR}/paper_trades.json"
echo "   Logs: ${LOG_FILE}"
echo "   Cron jobs: cada 15 min (collector.py && signal_tracker.py), cada 5 min (liq_heatmap.py)"
echo ""
echo "🔍 Para ver el listener:"
echo "   systemctl --user status liq-listener.service"
echo "   journalctl --user -u liq-listener.service -f"
echo ""
echo "⚠  Si el listener no captura ninguna liquidación, el sospechoso es el"
echo "   stream, no el daemon. Algunos streams de Binance conectan y después"
echo "   se quedan mudos. Verificalo con:"
echo "   ${VENV_DIR}/bin/python3 ${WORK_DIR}/check_streams.py 60"
echo ""
echo "⏱  Próxima ejecución: próximo quarter de hora"
echo ""
echo "📊 Para ver logs:"
echo "   tail -f ${LOG_FILE}"
echo ""
echo "🧪 Para probar manualmente:"
echo "   cd ${WORK_DIR}"
echo "   source ${VENV_DIR}/bin/activate"
echo "   python3 collector.py"
echo ""
echo "🛑 Para desinstalar:"
echo "   crontab -e (y elimina la línea)"
echo ""
