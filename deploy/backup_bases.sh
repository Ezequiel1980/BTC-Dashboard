#!/usr/bin/env bash
###############################################################################
# backup_bases.sh - copias locales, con rotación, de lo que NO se puede reconstruir.
#
#   * Journal (journal.db): tus anotaciones, etiquetas y revisiones. Copia consistente con la API de backup de
#     SQLite (no frena el servicio), verificada con integrity_check, comprimida y rotada (se guardan 14).
#   * Tracker (archivo de posiciones): los .jsonl.gz que escribe el tracker antes de purgar su base. Son la única copia
#     (la API no devuelve ese historial) y se escriben una sola vez: se copian sin rotar, nunca se borran.
#
# NO se copia la clave que cifra las credenciales de Bitunix: un backup con la base y la clave juntas dejaría las
# credenciales legibles. Desde el 2026-11-21 esa clave es JOURNAL_SECRET_KEY, en ~/trading-journal/.env (fuera del volumen).
# Sin ella las credenciales cifradas no se pueden leer y hay que volver a cargarlas; las anotaciones sí se recuperan.
# Ojo: un backup hecho ANTES de esa fecha sólo se lee con la clave vieja (journal.key, respaldada aparte en
# ~/journal-clave-backup-*/).
#
# NO se copia la base de fills del tracker (>2 GB, se reconstruye de la API): sí lo que ya salió de ella.
#
# ALCANCE: son copias en la MISMA máquina. Protegen contra un borrado, una corrupción o un `docker volume rm`; no
# contra perder el disco de la VM. Para eso hay que llevarlas a otro lado (ver `ls ~/backups`).
#
# Uso:  bash backup_bases.sh        (desde cron, una vez por día)
###############################################################################

set -u
umask 077

DEST="${BACKUP_BASES_DIR:-$HOME/backups}"
GUARDAR="${BACKUP_JOURNAL_GUARDAR:-14}"
FECHA="$(date +%Y%m%d)"
FALLOS=0

log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) backup_bases: $*"; }

mkdir -p "${DEST}/journal" "${DEST}/tracker-archivo"
chmod 700 "${DEST}"

# --- Journal ------------------------------------------------------------------
if docker ps --format '{{.Names}}' | grep -qx trading-journal; then
    TMP="$(mktemp -d)"
    if docker exec trading-journal python -c "import sqlite3; s=sqlite3.connect('file:/data/journal.db?mode=ro',uri=True); d=sqlite3.connect('/tmp/j.bak.db'); s.backup(d); d.close()" \
       && docker cp trading-journal:/tmp/j.bak.db "${TMP}/j.db"; then
        docker exec trading-journal rm -f /tmp/j.bak.db
        if python3 -c "import sqlite3,sys; sys.exit(0 if sqlite3.connect(sys.argv[1]).execute('pragma integrity_check').fetchone()[0]=='ok' else 1)" "${TMP}/j.db"; then
            DESTINO="${DEST}/journal/journal-${FECHA}.db.gz"
            gzip -c "${TMP}/j.db" > "${DESTINO}.tmp" && gzip -t "${DESTINO}.tmp" && mv "${DESTINO}.tmp" "${DESTINO}" \
                && log "journal OK -> ${DESTINO} ($(du -k "${DESTINO}" | cut -f1) KB)" \
                || { log "ERROR: no se pudo comprimir o verificar el backup del journal"; rm -f "${DESTINO}.tmp"; FALLOS=$((FALLOS+1)); }
        else
            log "ERROR: la copia del journal no pasa integrity_check; NO se guarda"
            FALLOS=$((FALLOS+1))
        fi
    else
        log "ERROR: no se pudo copiar journal.db del contenedor"
        FALLOS=$((FALLOS+1))
    fi
    rm -rf "${TMP}"
    # Rotación: sólo después de un backup bueno, así un día fallido no vacía la carpeta.
    if [ "${FALLOS}" -eq 0 ]; then
        ls -1t "${DEST}"/journal/journal-*.db.gz 2>/dev/null | tail -n +"$((GUARDAR + 1))" | xargs -r rm -f
    fi
else
    log "AVISO: el contenedor trading-journal no está corriendo; se saltea el journal"
fi

# --- Archivo de posiciones del tracker ----------------------------------------
if docker ps --format '{{.Names}}' | grep -qx hyperliquid-whale-tracker; then
    if docker exec hyperliquid-whale-tracker test -d /data/archivo; then
        if docker cp hyperliquid-whale-tracker:/data/archivo/. "${DEST}/tracker-archivo/"; then
            log "tracker-archivo OK ($(find "${DEST}/tracker-archivo" -type f -name '*.gz' | wc -l) archivos, $(du -sk "${DEST}/tracker-archivo" | cut -f1) KB)"
        else
            log "ERROR: no se pudo copiar el archivo del tracker"
            FALLOS=$((FALLOS+1))
        fi
    else
        log "tracker-archivo: todavía no hay nada que copiar (se crea con la primera purga)"
    fi
else
    log "AVISO: el contenedor hyperliquid-whale-tracker no está corriendo; se saltea el archivo"
fi

exit "${FALLOS}"
