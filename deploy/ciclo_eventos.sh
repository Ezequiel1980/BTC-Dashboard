#!/usr/bin/env bash
#
# El ciclo del modelo por eventos: modelo + render, una sola corrida por vez.
#
# POR QUE UN ENVOLTORIO Y NO DOS COMANDOS EN EL CRON
# --------------------------------------------------
# El cron dispara cada 5 minutos y el ciclo tarda ~265 s. No hay margen: si
# una corrida se demora —un reintento contra Binance, la VM con el disco
# ocupado— la siguiente arranca encima. Dos corridas a la vez duplican la
# memoria, y el modelo ya llego a que el kernel lo matara por OOM una vez.
# `flock -n` hace que la segunda no arranque: prefiere saltearse un ciclo
# antes que tirar las dos.
#
# Y el ciclo se mide. Si pasa de TOPE_S queda en el log y sale un aviso por
# Telegram, el mismo canal que usa healthcheck.py. El tope no es el periodo
# del cron sino un escalon antes: cuando el ciclo toca el periodo ya es
# tarde, porque las corridas empezaron a pisarse.
#
# MEDIDO EL 2026-10-17
#
#     modelo   210 s   (28 dias de klines y OI por simbolo, 12 simbolos)
#     render    54 s   (con el kernel de filas; eran 35 s sin el)
#     total    264 s   de los 300 del cron
#
# Va justo a proposito: LIQ_EVENTOS_PASOS_TIER baja los escalones de
# apalancamiento si hace falta aire, y es lo primero que conviene tocar.
#
#     */5 * * * * /home/ubuntu/liq-collector/ciclo_eventos.sh
#
set -u

DIR="${LIQ_DIR:-/home/ubuntu/liq-collector}"
PY="${DIR}/venv/bin/python3"
LOG="${DIR}/liq_eventos.log"
LOCK="${DIR}/.liq_eventos.lock"
ESTADO="${DIR}/.liq_eventos_ciclo.json"

# Segundos a partir de los cuales el ciclo se considera en riesgo.
TOPE_S="${LIQ_CICLO_TOPE_S:-270}"

anotar() {
    echo "$(date -u '+%Y-%m-%d %H:%M:%S') CICLO $*" >> "${LOG}"
}

avisar() {
    # Reusa el bot de Telegram que ya tiene configurado OpenClaw en esta
    # misma VM, igual que healthcheck.py. Sin config, no avisa y sigue.
    "${PY}" - "$1" <<'PY' >> "${LOG}" 2>&1
import json
import sys
from pathlib import Path

try:
    import requests
except ImportError:
    sys.exit(0)

cfg = Path.home() / ".openclaw" / "openclaw.json"
try:
    tg = (json.loads(cfg.read_text()).get("channels") or {}).get("telegram") or {}
    token = tg.get("botToken")
    chat = (tg.get("allowFrom") or [None])[0]
except Exception:
    token = chat = None

if not token or not chat:
    print("CICLO sin config de Telegram, no se pudo avisar")
    sys.exit(0)

try:
    requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                  json={"chat_id": chat, "text": sys.argv[1]}, timeout=10)
except Exception as e:  # noqa: BLE001
    # El mensaje de `requests` trae la URL con el token del bot: sólo el tipo de error.
    print(f"CICLO fallo el aviso ({type(e).__name__})")
PY
}

# ── El candado ────────────────────────────────────────────────────────────
#
# `flock -n` sobre un descriptor propio. Sin `-n` la segunda corrida
# esperaria a la primera y terminariamos con una cola de corridas atrasadas,
# que es peor que saltearse una: el dato que produciria ya seria viejo.
exec 9>"${LOCK}" || exit 0
if ! flock -n 9; then
    anotar "ya hay una corrida en curso, me salteo este ciclo"
    exit 0
fi

# ── Memoria: el modelo es lo PRIMERO que tiene que caer, no lo último ─────────────────────────────
#
# La VM tiene 3,9 GB y el modelo llega a 1,4 GB. Con un solo proceso desbocado (o una reconstrucción de
# contenedor encima) el kernel elegía a quién matar, y puede elegir al bot o al servidor web.
#   * oom_score_adj +500: si hay que matar algo, que sea esto (un ciclo del mapa se pierde y se repone en
#     5 minutos; una orden sin supervisar, no). Subir el valor no necesita privilegios.
#   * MemoryMax 3000M + hasta 1 GB de swap (la VM tiene 8 GB desde el 15/11): un tope propio (cgroup) para que un modelo desbocado muera SOLO, sin llevarse a nadie.
#     MEDIDO el 2026-11-15: el modelo llega a ~1,9 GB de pico. Con 2000M y sin swap lo mataba en cada ciclo (137): el tope tiene que
#     quedar POR ENCIMA de lo normal y sólo cortar lo anormal.
# Si systemd --user no está disponible (otro entorno, cron sin sesión) corre igual, sin tope.
echo "${LIQ_OOM_SCORE_ADJ:-500}" > /proc/self/oom_score_adj 2>/dev/null || true
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
LIMITE=()
if systemd-run --user --scope --quiet -p MemoryMax="${LIQ_MEMORY_MAX:-3000M}" -p MemorySwapMax=${LIQ_SWAP_MAX:-1G} true 2>/dev/null; then
    LIMITE=(systemd-run --user --scope --quiet -p MemoryMax="${LIQ_MEMORY_MAX:-3000M}" -p MemorySwapMax=${LIQ_SWAP_MAX:-1G} --)
else
    anotar "sin systemd --user: el modelo corre sin tope de memoria"
fi

inicio=$(date +%s)

"${LIMITE[@]}" "${PY}" "${DIR}/liq_pools_eventos.py" >> "${LOG}" 2>&1
rc_modelo=$?
t_modelo=$(( $(date +%s) - inicio ))

if [ "${rc_modelo}" -ne 0 ]; then
    anotar "el modelo salio con ${rc_modelo} despues de ${t_modelo}s"
    # 137 es SIGKILL: casi siempre el OOM killer. Vale avisar aunque el
    # ciclo no se haya pasado de tiempo, porque el mapa dejo de refrescarse
    # y eso no se ve mirando la pagina — se ve mirando la hora del dato.
    if [ "${rc_modelo}" -eq 137 ]; then
        avisar "LIQ: el modelo por eventos fue matado (OOM) a los ${t_modelo}s. El mapa no se esta actualizando."
    fi
    exit "${rc_modelo}"
fi

"${LIMITE[@]}" "${PY}" "${DIR}/liq_pools_eventos_render.py" >> "${LOG}" 2>&1
rc_render=$?

total=$(( $(date +%s) - inicio ))
t_render=$(( total - t_modelo ))

if [ "${rc_render}" -ne 0 ]; then
    anotar "el render salio con ${rc_render} (modelo ${t_modelo}s, render ${t_render}s)"
    exit "${rc_render}"
fi

anotar "ok en ${total}s (modelo ${t_modelo}s, render ${t_render}s)"

printf '{"t":%s,"total":%s,"modelo":%s,"render":%s,"tope":%s}\n' \
    "$(date +%s)" "${total}" "${t_modelo}" "${t_render}" "${TOPE_S}" > "${ESTADO}"

if [ "${total}" -gt "${TOPE_S}" ]; then
    anotar "AVISO: ${total}s supera el tope de ${TOPE_S}s"
    avisar "LIQ: el ciclo del mapa tardo ${total}s (modelo ${t_modelo}s, render ${t_render}s), por encima del tope de ${TOPE_S}s. El cron corre cada 300s: si sigue subiendo, las corridas se van a pisar."
fi
