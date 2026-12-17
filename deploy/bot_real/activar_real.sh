#!/bin/bash
###############################################################################
# activar_real.sh — pasa la instancia REAL a operar con dinero real en Bitunix.
# Lo corre EZEQUIEL, a mano, en la VM. Es idempotente: se puede repetir sin duplicar nada.
#   1) verifica que bitunix.env tenga claves y que el saldo se lea
#   2) agrega BITUNIX_ESCRITURA=1 a ~/liq-real/.env
#   3) pasa el modo A a LIVE (sólo BTC/ETH, como el bot)
#   4) instala los crons de la instancia real (con copia previa del crontab)
# Para frenar todo:  ~/liq-collector/correr_bot_real.sh frenar "motivo"
###############################################################################
set -euo pipefail
COL="${HOME}/liq-collector"; REAL="${HOME}/liq-real"
echo "== 1) Lectura de saldo (sin escribir nada)"
"${COL}/correr_bot_real.sh" saldo | grep -E '"(entorno|saldo|disponible)"'
read -r -p "¿Es el saldo esperado? Escribí SI para seguir: " r
[ "${r^^}" = "SI" ] || { echo "Cancelado."; exit 1; }
echo "== 2) Habilitar escritura"
grep -qE '^BITUNIX_ESCRITURA=1' "${REAL}/.env" || echo 'BITUNIX_ESCRITURA=1' >> "${REAL}/.env"
echo "== 3) Modo A en LIVE"
"${COL}/correr_bot_real.sh" modo A LIVE
echo "== 4) Crons"
cp_dir="${HOME}/deploy-backups"; mkdir -p "$cp_dir"
crontab -l > "${cp_dir}/crontab-antes-real-$(date +%Y%m%d-%H%M%S).txt" 2>/dev/null || true
if crontab -l 2>/dev/null | grep -q 'correr_bot_real.sh'; then
  echo "(los crons reales ya estaban instalados)"
else
  { crontab -l 2>/dev/null; grep -vE '^\s*#|^\s*$' "${REAL}/crontab-bot-real.txt"; } | crontab -
  echo "crons instalados"
fi
echo "Listo. Señales: minutos 7/22/37/52; ciclo: 2/17/32/47 (ver crontab-bot-real.txt)."
