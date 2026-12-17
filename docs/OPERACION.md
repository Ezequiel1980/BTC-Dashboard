# Operación: qué corre, qué está respaldado y cuánto margen queda

Escrito el 2026-12-17 a partir de un análisis de escalabilidad (tres revisiones de código y mediciones en la VM). Cada dato lleva su fuente
o dice "a verificar". Lo que no se midió no está estimado acá. Complementa a [ARQUITECTURA.md](ARQUITECTURA.md) (rutas, endpoints, dónde tocar
qué) y no la reemplaza.

---

## 1. Qué corre y dónde

Todo en una sola VM: `openclaw-vm2` (Multipass sobre el Windows de Ezequiel), usuario `ubuntu`, 4 CPU, 7,9 GB de RAM, disco de 38 GB, Python 3.14.4
(en la VM y en su `venv`). Si Windows suspende la VM, se detiene todo, incluidas las alertas (pasó 13 h el 13/11).

| Qué | Cómo corre | Dónde |
|---|---|---|
| Web y proxies | `nginx.service` | `/etc/nginx/sites-available/liq-terminal` (origen: `deploy/nginx-liq-terminal.conf`) |
| VPN para el celular | `tailscaled.service` | |
| Daemons | `systemd --user`: `liq-listener`, `whale-listener`, `liq-liquidaciones-real`, `bot-control` | `~/.config/systemd/user/` |
| Contenedores | Docker Compose | `~/trading-journal` (Journal), `~/hyperliquid-whale-tracker` (ballenas), `~/openclaw` (gateway de OpenClaw; **no borrar ni mover**: es el directorio de trabajo del compose en vivo) |
| Bot demo | cron | datos en `~/liq-collector` |
| Bot real (Bitunix) | cron | datos en `~/liq-real` (hermano de `~/liq-collector`) |
| Sombras (sin dinero) | cron | `~/liq-sombra` |
| Todo lo demás (colectores, mapas, archivos) | cron (unas 50 entradas) | `~/liq-collector`, `~/liq-archivo` |

El crontab vivo (`crontab -l`) es la lista que manda. Sus fuentes en el repo son `deploy/crontab.vm` (demo y colectores) y
`deploy/bot_real/crontab-bot-real.txt` (instancia real). Que `deploy/deploy.sh` también escriba algunas líneas por su cuenta está **a
verificar** (lo señaló una revisión; no se comprobó).

**Regla para cualquier cron nuevo:** backup del crontab (`crontab -l > ~/crontab.bak-<fecha>-<motivo>`), `flock -n`, diff, y comprobar que el log escribe.

## 2. Datos: dónde están y cuánto pesan (medido el 2026-12-17)

| Dato | Tamaño | Crece | Tope |
|---|---|---|---|
| `~/liq-archivo/mapa_ciclo` (BTC+ETH, una foto por hora) | 2,3 GB | ~92 MB por día | 60 días (`archivar_mapa_ciclo.py`): se estabiliza en ~5,5-6,6 GB hacia el 21/01/2027 |
| `~/liq-archivo/mapa_largo` | 181 MB | ~7 MB por día (derivado de 25 días) | **ninguno** ("nunca borra") |
| `~/liq-archivo/replay`, `liquidaciones` | 70 MB, 13 MB | lento | liquidaciones: sin retención |
| `~/liq-collector/snapshots_pools` | 71 MB | 4 fotos por símbolo y día | ninguno encontrado |
| `~/liq-collector/liq_pools_eventos_<SIM>.json` | 30-41 MB cada uno, ~12 símbolos | **no crece con el tiempo**, sí con los símbolos | ventana de 28 días y topes por archivo |
| `iman_bitacora.jsonl` | 83 MB | ~1,7 MB por día (derivado) | ninguno; solo lo usan `investigacion/` y `qa/` |
| `flujos_eventos.jsonl` | 14 MB | sí | ninguno; cada corrida lo lee entero |
| Volumen del tracker de ballenas (Docker) | 2,9 GB | no medido | fills: 14 días (`HLWT_FILLS_RETENCION_DIAS=14`) |
| Volumen del Journal (Docker) | 0,3 MB | muy lento | |
| `~/backups` | 2,6 GB | 14 copias del Journal más el archivo del tracker (476 MB) | un `.db` de 2,2 GB del 22/11 que no genera ningún script actual |
| Docker (imágenes y volúmenes) | 4,6 GB | | |
| `bot_status.json` demo / real | 529 KB / 60 KB | las series (una fila por hora) sin tope; el historial tiene tope de 300 filas | ver §6 |

Disco: 22,1 GB usados y 15,5 GB libres de 37,7 (59 %). **Al ritmo medido el disco no es el problema en el próximo año**, con la salvedad
del volumen del tracker, cuyo ritmo no se midió.

## 3. Respaldos: qué hay y qué no

| Qué | Dónde queda | Cuándo | Alcance |
|---|---|---|---|
| JSONL de las sombras, `intentos.jsonl`, `no_llenadas.jsonl` | repositorio **privado** de GitHub (`liq-backup`), deploy key propia | 05:05 diario (`backup_sombras.sh`) | **fuera de la VM** |
| **Registro de la instancia real** (desde el 2026-12-17): `bot_trades`, `bot_decisiones`, `bot_equity_historial`, `bot_config_versions`, `bot_pausas`, `bot_modos`, `bot_reconciliacion`, `bot_sesgo_estado` | el mismo repositorio, carpeta `real/` | 05:05 diario | **fuera de la VM**. Lista fija: nunca el `.env`, los logs ni `bot_status.json` (trae saldo e ids de órdenes vivas) |
| Bases del Journal y del tracker | `~/backups` en la **misma VM** | 04:17 diario (`backup_bases.sh`) | protege de un borrado o una corrupción, **no de perder el disco** |
| **Copia completa** `liq-completo-AAAAMMDD.tar.zst` (+ `.sha256`) | `~/backups-completos` en la VM; está pensada para llevarla fuera (OneDrive, disco externo) | cron el día 1 de cada mes a las 02:20 (`deploy/backup_completo.sh`); log en `~/liq-collector/backup_completo.log` | 1,2 GB. Lleva la base del tracker (copia consistente de SQLite), `mapa_largo`, replay, liquidaciones, `liq-collector`, el real, las sombras y el archivo de posiciones del tracker. **No** lleva `mapa_ciclo` (2,3 GB, ya comprimido y rotado a 60 días), ningún `.env`, `panel_token`, claves, `bot_status.json` ni `bot_vivo.json`. Guarda las 2 últimas |

**Cómo llega a OneDrive (desde 2026-12-17):** una tarea programada de Windows, `LIQ - Traer copia completa de la VM`, corre los domingos a las 11:00 (y apenas se
enciende el PC si estaba apagado). Ejecuta `deploy/windows/traer_backup_vm.ps1`: pregunta a la VM cuál es la copia más nueva, la baja por `scp` a
`%LOCALAPPDATA%\liq-backup\staging`, compara el SHA-256 con el de la VM y **solo si coincide** la mueve a `OneDrive\Backups-LIQ`, donde OneDrive la sube. Después
borra las copias viejas y deja las últimas 2 (≈ 2,4 GB de los 5 GB de la cuenta). Si el SHA no coincide, borra la descarga y no copia nada. Es idempotente (sin copia nueva
no hace nada) y **no avisa por ningún medio**: el resultado queda en `%LOCALAPPDATA%\liq-backup\traer_backup.log` y en `Get-ScheduledTaskInfo`. Se registra con
`deploy/windows/registrar_tarea_backup.ps1` (y `-Quitar` la borra). Probado el 2026-12-17: descarga y verificación reales, segunda corrida sin repetir, rechazo de un SHA falso
y ejecución desde el Programador de tareas.

Antes de cada subida a GitHub, `deploy/escanear_secretos.py` revisa lo que se va a subir contra los valores reales de los `.env`; si encuentra algo no hace commit ni push y
no imprime lo encontrado.

**Sin ninguna copia fuera de la VM:**
- `~/liq-archivo` completo (mapas por hora y de largo plazo, replay, liquidaciones).
- El estado del bot **demo** en `~/liq-collector` (trades, decisiones, pausas). Una parte llega al Journal, que sí tiene copia, pero en la misma VM.
- Del tracker, dentro del volumen: de los 2,2 GB de la base, los fills (968 mil filas) se reconstruyen desde la API (lo dice `backup_bases.sh`); no se reconstruyen `rhwt_wallet_snapshots`, `rhwt_alerts`, `rhwt_runs` ni el archivo de posiciones. La copia completa los incluye.
- Los `.env` y tokens (por diseño no se suben; ver §4).

Lo que sigue **sin copia fuera de la VM**: `mapa_ciclo` (2,3 GB, que la VM rota a 60 días) y lo que pase entre dos copias mensuales. Un PC apagado o una VM suspendida el día 1 puede dejar un mes sin copia nueva: revisar `backup_completo.log` y el log de Windows de vez en cuando.

## 4. Rearmar la VM (lista, **no probada de punta a punta**)

Esto es el orden que sale de los archivos del repo. Nadie lo ejecutó completo sobre una VM vacía: el primer intento va a encontrar huecos y hay que
corregir este documento con lo que aparezca.

1. VM Ubuntu con Python 3.14, nginx, Docker y Tailscale. Usuario `ubuntu`.
2. Clonar el repo y desplegar: `bash deploy/deploy.sh` (web, nginx y colectores) y `python deploy/desplegar.py --aplicar` (código verificado por hash).
3. Secretos, **a mano** (no están en el repo ni en el backup): `~/liq-bot/.env`, `~/liq-real/.env`, `~/liq-real/bitunix.env`, `~/liq-collector/alertas.env`,
   `~/btc-cycle-collector/.env`, `~/hyperliquid-whale-tracker/.env`, `~/liq-bot/panel_token`. `JOURNAL_SECRET_KEY` (`trading-journal/app/secretos.py`) cifra las credenciales guardadas en el
   Journal y, si no está definida, se genera una vez: sin la clave original esas credenciales **no se pueden descifrar**; no cambiarla sin migrar.
4. Journal y tracker: `scp` de `app/` y `docker compose up -d --build` en cada carpeta (no los instala `deploy.sh`).
5. Daemons de `systemd --user` y crons: `crontab-bot-real.txt` se instala con `deploy/bot_real/activar_real.sh`.
6. Datos: lo más completo es la copia `liq-completo-*.tar.zst`: `sha256sum -c` y `zstd -dc liq-completo-*.tar.zst | tar -xf - -C <destino>` (sale con rutas relativas al HOME). **Extraer en el disco, no en `/tmp`**: es un tmpfs de 3,9 GB y la copia descomprimida pesa 3,9 GB. La base del tracker queda como `whale_tracker.db`, que va en el volumen `/data` del contenedor. Probado el 2026-12-17 sobre la copia real: `quick_check` ok, mismas filas que la base viva y `mapa_largo` y `tracker-archivo` con la misma cantidad de archivos. Si no hay copia completa, el registro del real y las sombras están en el repo `liq-backup` (`real/`, `sombras/`); las bases del Journal y del tracker salen de `~/backups`, que **se pierde con la VM**.
7. Verificar el **contenido** servido, no el 200 (nginx devuelve `index.html` con 200 para cualquier ruta que falte).

## 5. Medir si todavía entra: `medir_escala.py`

Cron diario a las 06:41. Agrega una línea a `~/liq-collector/escala_historial.jsonl` (≈1 KB) con: el último ciclo del modelo (total, modelo, render, tope), disco,
tamaño de las carpetas que crecen, tamaño de los JSON que baja el panel y volúmenes de Docker. **Solo mide: no avisa por Telegram ni toca nada.**

Primera línea (2026-12-17): ciclo de eventos 204 s sobre un tope de 270 s con 12 símbolos (≈17 s por símbolo). Con cuenta lineal, cerca del símbolo 15 se llega
al tope. Revisar la tendencia con `tail ~/liq-collector/escala_historial.jsonl` antes de agregar símbolos.

## 6. Límites conocidos, por prioridad

| Riesgo | Evidencia | Estado |
|---|---|---|
| Perder la VM o el disco | §3 | Parcialmente cubierto desde hoy (registro del real). Falta decidir el destino de lo grande |
| Ciclo del modelo cerca del tope por cantidad de símbolos | `.liq_eventos_ciclo.json`; `ciclo_eventos.sh:19-23,39` | Medido a diario desde hoy. El comentario "3,9 GB" de `ciclo_eventos.sh:92` está viejo |
| Todas las alertas salen de la propia VM | `healthcheck.py`, `latido.py` | `LIQ_HEARTBEAT_URL` está cargada en `~/liq-bot/.env`; a verificar si el ciclo del real la usa |
| Tres contadores de peso de Binance (uno por carpeta de datos: demo, real y sombra) sobre la misma IP | existen tres `binance_peso.json` | Verificado que son tres. Que haya pedidos que no pasen por el cliente: según una revisión, a verificar |
| `iman_bitacora.jsonl`, `flujos_eventos.jsonl`, `mapa_largo`, `snapshots_pools` y `liquidaciones` crecen sin poda | §2 | Pesos chicos hoy; vigilar con `medir_escala.py` |
| Dependencias de Python sin versión exacta ni lockfile (`requirements.txt`, a propósito) | `README.md` | Journal y tracker sí fijan versiones |
| Sin CI: la verificación completa tarda unos 211 s y existe `verificar.sh rapido` | `verificar.sh` | Correr la completa antes de desplegar código del bot |

Cambios del 2026-12-17 que ya reducen riesgos: rotación de 20 logs más (`deploy/logrotate-liq.conf`, incluidos los de `~/liq-real`), el front deja de pedir en
pestañas ocultas y usa respuestas 304 en vez de descargar el JSON completo cada 30 s, y el panel de los dos bots refresca posiciones y órdenes pendientes cada
minuto con una tarea de solo lectura (`execution/vivo.py`, `bot_vivo.json`).

**Bot, motor y sombras siguen congelados:** `binance_cliente.py`, `motor._registrar` y los candados se documentan acá, no se modifican.
