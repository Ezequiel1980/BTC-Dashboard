#!/usr/bin/env bash
###############################################################################
# backup_completo.sh - UN archivo comprimido con todo lo que no se puede reconstruir, para llevarlo fuera de la VM (OneDrive, disco externo).
#
#   liq-completo-AAAAMMDD.tar.zst  +  liq-completo-AAAAMMDD.tar.zst.sha256
#
# Qué lleva (rutas relativas al HOME del usuario):
#   * Base del tracker de ballenas: copia CONSISTENTE con la API de backup de SQLite (igual que el Journal en backup_bases.sh), sin frenar el servicio.
#   * liq-archivo/{mapa_largo,replay,liquidaciones}. NO mapa_ciclo: son .xz que ya vienen comprimidos (2,3 GB) y la VM los rota a 60 días.
#   * liq-collector (sin venv, caché del modelo, qa ni logs), liq-real, liq-sombra, liq-bot y los colectores chicos.
#   * backups/tracker-archivo (única copia de las posiciones que el tracker purgó) y backups/journal.
#
# Qué NO lleva, nunca: .env, *.env, .env.*, panel_token, claves (*.key, *.pem), bot_status.json ni bot_vivo.json (traen saldo e ids de órdenes vivas).
# Antes de darla por buena se lee el tar y se busca el VALOR REAL de cada .env (deploy/escanear_tar.py): si aparece uno, se borra la copia y sale con 3.
#
# Solo LEE los datos del bot y de los colectores: no escribe en ellos. Corre con nice/ionice para no competir con el ciclo del modelo.
# Guarda las últimas BACKUP_COMPLETO_GUARDAR copias (2 por defecto) y SOLO después de una copia buena y verificada.
#
# Uso:  bash backup_completo.sh        (desde cron, una vez al mes)
# Variables (todas con default para la VM; las pruebas las cambian):
#   BACKUP_COMPLETO_DIR (~/backups-completos)   BACKUP_COMPLETO_GUARDAR (2)   BACKUP_COMPLETO_HOME ($HOME)
#   BACKUP_COMPLETO_ENVS (lista de .env cuyos valores se buscan)   BACKUP_COMPLETO_TRACKER (contenedor; vacío = no copiar la base)
# Códigos de salida: 0 todo bien · 1 copia hecha pero sin la base del tracker · 2 falló · 3 el escaneo encontró un secreto.
###############################################################################
set -u
umask 077

HOME_DIR="${BACKUP_COMPLETO_HOME:-$HOME}"
DEST="${BACKUP_COMPLETO_DIR:-$HOME_DIR/backups-completos}"
GUARDAR="${BACKUP_COMPLETO_GUARDAR:-2}"
CONTENEDOR="${BACKUP_COMPLETO_TRACKER-hyperliquid-whale-tracker}"
ENVS="${BACKUP_COMPLETO_ENVS:-$HOME_DIR/liq-bot/.env $HOME_DIR/liq-real/.env $HOME_DIR/liq-real/bitunix.env $HOME_DIR/liq-collector/alertas.env $HOME_DIR/btc-cycle-collector/.env $HOME_DIR/hyperliquid-whale-tracker/.env $HOME_DIR/trading-journal/.env $HOME_DIR/liq-bot/panel_token}"
ESCANER="${BACKUP_COMPLETO_ESCANER:-$(cd "$(dirname "$0")" && pwd)/escanear_tar.py}"
FECHA="$(date +%Y%m%d)"
NOMBRE="liq-completo-${FECHA}.tar.zst"
FALLOS=0

log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) backup_completo: $*"; }

command -v zstd >/dev/null 2>&1 || { log "FALLO: falta zstd"; exit 2; }
[ -f "$ESCANER" ] || { log "FALLO: falta el escáner ($ESCANER): no se hace la copia"; exit 2; }

mkdir -p "$DEST" && chmod 700 "$DEST"
# La copia de la base del tracker (2-3 GB) y el archivo (1-2 GB) pasan un rato por el disco: hace falta lugar.
LIBRE_MB="$(df -Pm "$DEST" | awk 'NR==2{print $4}')"
if [ "${LIBRE_MB:-0}" -lt "${BACKUP_COMPLETO_MINIMO_MB:-8000}" ]; then
    log "FALLO: quedan ${LIBRE_MB:-?} MB libres en $DEST (hacen falta ${BACKUP_COMPLETO_MINIMO_MB:-8000}): no se hace la copia"
    exit 2
fi
TMP="$(mktemp -d "$DEST/.tmp.XXXXXX")" || exit 2
trap 'rm -rf "$TMP"' EXIT

# --- 1. Base del tracker, copia consistente ----------------------------------------------------------------------------------------------
BASE_TRACKER=""
if [ -n "$CONTENEDOR" ] && docker ps --format '{{.Names}}' 2>/dev/null | grep -qx "$CONTENEDOR"; then
    if docker exec "$CONTENEDOR" python -c "import sqlite3; s=sqlite3.connect('file:/data/whale_tracker.db?mode=ro',uri=True); d=sqlite3.connect('/tmp/t.bak.db'); s.backup(d); d.close()" \
       && docker cp "$CONTENEDOR:/tmp/t.bak.db" "$TMP/whale_tracker.db"; then
        docker exec "$CONTENEDOR" rm -f /tmp/t.bak.db
        if python3 -c "import sqlite3,sys; sys.exit(0 if sqlite3.connect(sys.argv[1]).execute('pragma quick_check').fetchone()[0]=='ok' else 1)" "$TMP/whale_tracker.db"; then
            BASE_TRACKER="whale_tracker.db"
            log "base del tracker copiada y verificada ($(du -m "$TMP/whale_tracker.db" | cut -f1) MB)"
        else
            log "ERROR: la copia de la base del tracker no pasa quick_check: NO se incluye"
            rm -f "$TMP/whale_tracker.db"; FALLOS=1
        fi
    else
        log "ERROR: no se pudo copiar la base del tracker: NO se incluye"
        docker exec "$CONTENEDOR" rm -f /tmp/t.bak.db 2>/dev/null; FALLOS=1
    fi
else
    log "AVISO: sin contenedor del tracker ('$CONTENEDOR'): la copia va SIN su base"
    FALLOS=1
fi

# --- 2. El tar, comprimido --------------------------------------------------------------------------------------------------------------
RUTAS=""
for r in liq-archivo/mapa_largo liq-archivo/replay liq-archivo/liquidaciones liq-collector liq-real liq-sombra liq-bot \
         btc-cycle-collector informe-collector whale-collector backups/tracker-archivo backups/journal; do
    [ -e "$HOME_DIR/$r" ] && RUTAS="$RUTAS $r"
done
[ -n "$RUTAS" ] || { log "FALLO: no hay nada que copiar en $HOME_DIR"; exit 2; }

EXCLUIR=(--exclude='.env' --exclude='.env.*' --exclude='*.env' --exclude='panel_token' --exclude='*.key' --exclude='*.pem'
         --exclude='venv' --exclude='.venv' --exclude='node_modules' --exclude='__pycache__' --exclude='cache_modelo' --exclude='qa'
         --exclude='*.log' --exclude='*.log.*' --exclude='*.tmp' --exclude='bot_status.json' --exclude='bot_vivo.json')

EXTRA=()
[ -n "$BASE_TRACKER" ] && EXTRA=(-C "$TMP" "$BASE_TRACKER")

SALIDA="$DEST/$NOMBRE"
log "armando $NOMBRE"
# shellcheck disable=SC2086
{ nice -n 19 ionice -c3 tar --warning=no-file-changed --ignore-failed-read "${EXCLUIR[@]}" -cf - -C "$HOME_DIR" $RUTAS \
        "${EXTRA[@]}" 2>"$TMP/tar.err"; } \
    | nice -n 19 zstd -T2 -3 -q > "$SALIDA.tmp"
if [ "${PIPESTATUS[0]}" -gt 1 ] || ! zstd -tq "$SALIDA.tmp" 2>/dev/null; then
    log "ERROR: falló el tar o la compresión ($(head -c 300 "$TMP/tar.err" | tr '\n' ' '))"
    rm -f "$SALIDA.tmp"; exit 2
fi

# --- 3. Escaneo de secretos sobre lo ya comprimido --------------------------------------------------------------------------------------
ENVS_EXISTENTES=""
for e in $ENVS; do [ -f "$e" ] && ENVS_EXISTENTES="$ENVS_EXISTENTES $e"; done
# shellcheck disable=SC2086
zstd -dcq "$SALIDA.tmp" | python3 "$ESCANER" --envs $ENVS_EXISTENTES
RC=$?
if [ "$RC" -eq 1 ]; then
    log "ABORTADO: el escaneo encontró un secreto en la copia (arriba, sin el contenido). Se borró la copia."
    rm -f "$SALIDA.tmp"; exit 3
elif [ "$RC" -ne 0 ]; then
    log "ABORTADO: el escaneo no pudo hacerse (código $RC): no se da la copia por buena"
    rm -f "$SALIDA.tmp"; exit 2
fi

# --- 4. Verificada: se publica con su suma, y recién ahí se rota --------------------------------------------------------------------------
mv "$SALIDA.tmp" "$SALIDA"
( cd "$DEST" && sha256sum "$NOMBRE" > "$NOMBRE.sha256" )
log "ok: $NOMBRE ($(du -m "$SALIDA" | cut -f1) MB), sha256 $(cut -c1-16 "$SALIDA.sha256")..."
ls -1t "$DEST"/liq-completo-*.tar.zst 2>/dev/null | tail -n +"$((GUARDAR + 1))" | while read -r viejo; do rm -f "$viejo" "$viejo.sha256"; done
exit "$FALLOS"
