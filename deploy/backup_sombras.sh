#!/usr/bin/env bash
###############################################################################
# backup_sombras.sh - copia diaria, fuera de la VM, de los registros que no se pueden volver a generar:
#   * los JSONL de las sombras (~/liq-sombra/*.jsonl, siguiendo los enlaces: oi_historico_*, liq_events, decisiones, tendencia)
#   * investigacion/intentos.jsonl
#   * el registro de la instancia REAL del bot (~/liq-real): sólo una lista fija de archivos (trades, decisiones, equity, versiones de config,
#     pausas, modos, reconciliación, sesgo). NUNCA el .env, los logs ni bot_status.json (ése trae saldo y ids de órdenes vivas).
# a un repositorio PRIVADO de GitHub, con una deploy key propia (sólo para ese repo).
#
# ANTES DE CADA PUSH se escanea la copia en busca de secretos (deploy/escanear_secretos.py, con los valores reales de los .env).
# Si encuentra algo: NO se hace commit ni push, queda un aviso y el script sale con 3. Nunca imprime lo encontrado.
#
# Variables (todas con default para la VM; los tests las cambian):
#   LIQ_BACKUP_REPO     URL del remoto           (default git@github-liq-backup:Ezequiel1980/liq-backup.git, alias de ~/.ssh/config)
#   LIQ_BACKUP_DIR      clon local               (default ~/liq-backup)
#   LIQ_BACKUP_ORIGEN   dir con los JSONL        (default ~/liq-sombra)
#   LIQ_BACKUP_INTENTOS ruta de intentos.jsonl   (default ~/liq-collector/investigacion/intentos.jsonl)
#   LIQ_BACKUP_REAL     dir de la instancia real (default ~/liq-real)
#   LIQ_BACKUP_ENVS     .env a usar como lista de secretos (separados por espacio)
###############################################################################
set -uo pipefail

REPO="${LIQ_BACKUP_REPO:-git@github-liq-backup:Ezequiel1980/liq-backup.git}"
DIR="${LIQ_BACKUP_DIR:-$HOME/liq-backup}"
ORIGEN="${LIQ_BACKUP_ORIGEN:-$HOME/liq-sombra}"
INTENTOS="${LIQ_BACKUP_INTENTOS:-$HOME/liq-collector/investigacion/intentos.jsonl}"
REAL="${LIQ_BACKUP_REAL:-$HOME/liq-real}"
# Lista FIJA (no un comodín): lo que no está acá no se sube, aunque aparezca un archivo nuevo en ~/liq-real.
REAL_ARCHIVOS="bot_trades.json bot_decisiones.jsonl bot_equity_historial.jsonl bot_config_versions.json bot_pausas.json bot_modos.json bot_reconciliacion.json bot_sesgo_estado.json"
ENVS="${LIQ_BACKUP_ENVS:-$HOME/liq-bot/.env $HOME/liq-collector/alertas.env $HOME/btc-cycle-collector/.env $HOME/hyperliquid-whale-tracker/.env $HOME/liq-bot/panel_token $HOME/liq-real/.env $HOME/liq-real/bitunix.env}"
ESCANER="${LIQ_BACKUP_ESCANER:-$(dirname "$0")/escanear_secretos.py}"
RAMA="${LIQ_BACKUP_RAMA:-main}"

log() { echo "$(date -u '+%Y-%m-%d %H:%M:%S') backup: $*"; }

if [ ! -d "$DIR/.git" ]; then
    log "clonando el repositorio de backup"
    if ! git clone -q "$REPO" "$DIR" 2>/dev/null; then
        log "FALLO: no se pudo clonar (¿falta cargar la deploy key en GitHub?)"
        exit 2
    fi
fi
cd "$DIR" || exit 2
git config user.name  >/dev/null 2>&1 || git config user.name  "liq-backup (openclaw-vm2)"
git config user.email >/dev/null 2>&1 || git config user.email "liq-backup@openclaw-vm2.invalid"
git checkout -q "$RAMA" 2>/dev/null || git checkout -q -b "$RAMA"
git pull -q --rebase origin "$RAMA" 2>/dev/null || true

# La copia, resolviendo enlaces simbólicos (-L): en ~/liq-sombra los históricos son enlaces a ~/liq-collector.
rm -rf sombras real && mkdir -p sombras investigacion real
for f in "$ORIGEN"/*.jsonl; do
    [ -e "$f" ] && cp -L "$f" "sombras/$(basename "$f")"
done
[ -f "$INTENTOS" ] && cp -L "$INTENTOS" investigacion/intentos.jsonl
NOLLENADAS="$(dirname "$INTENTOS")/no_llenadas.jsonl"
[ -f "$NOLLENADAS" ] && cp -L "$NOLLENADAS" investigacion/no_llenadas.jsonl      # Fase 16: señales no llenadas (se genera sola, no se puede reconstruir)

for f in $REAL_ARCHIVOS; do
    [ -f "$REAL/$f" ] && cp -L "$REAL/$f" "real/$f"
done

# El escaneo es sobre lo que se va a subir. Sin escáner no se sube nada.
ENVS_EXISTENTES=""
for e in $ENVS; do [ -f "$e" ] && ENVS_EXISTENTES="$ENVS_EXISTENTES $e"; done
if [ ! -f "$ESCANER" ]; then
    log "FALLO: falta el escáner de secretos ($ESCANER): no se sube nada"
    exit 3
fi
# shellcheck disable=SC2086
if ! python3 "$ESCANER" sombras/*.jsonl investigacion/*.jsonl $(find real -type f) --envs $ENVS_EXISTENTES; then
    log "ABORTADO: el escaneo de secretos encontró algo (arriba, sin el contenido). No se hizo commit ni push."
    git checkout -q -- . 2>/dev/null; git clean -fdq sombras investigacion real 2>/dev/null
    exit 3
fi

git add -A sombras investigacion real
if git diff --cached --quiet; then
    log "sin cambios"
    exit 0
fi
git commit -q -m "backup $(date -u '+%Y-%m-%d %H:%M') UTC" || exit 4
if ! git push -q origin "$RAMA" 2>/dev/null; then
    log "FALLO: no se pudo hacer push"
    exit 5
fi
log "ok: $(git rev-parse --short HEAD), $(find sombras -name '*.jsonl' | wc -l) de sombras, $(find real -type f | wc -l) de la instancia real"
