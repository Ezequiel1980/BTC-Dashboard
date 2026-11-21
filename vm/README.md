# vm/ — lo que corre en la VM, con la misma forma que tiene allá

| Carpeta del repo | Carpeta de la VM | Qué hay |
|---|---|---|
| `vm/liq-collector/` | `~/liq-collector/` | Colectores y procesos de cron/systemd (flujos, capitalizaciones, rescates, OI, snapshots, heatmap, velas, muestreador, macro, feed del Journal, archivo del mapa largo, listeners) |
| `vm/home/` | `~/` | `healthcheck.py` y `dashboard_context.py` (viven suelto en el home, no en una carpeta propia) |

**Regla:** cada archivo de acá es **idéntico** al de la VM (se compara por `sha256`, con fin de línea normalizado). El criterio de aceptación de
cualquier cambio en esta carpeta es `python deploy/desplegar.py` sin diferencias (o con las que querés subir, vía `--aplicar`).
Para agregar un proceso nuevo: poner el archivo acá, agregarlo a `archivos` en `deploy/manifiesto.json` y, si tiene cron, a `deploy/crontab.vm`.

## Qué se movió y qué NO (2026-11-21)

Se movieron los **19 entry points** de la VM que nadie más importa. Quedaron en la raíz, a propósito:

* **Bot, motor del mapa y sombras** (`execution/`, `signals/`, `bot_*.py`, `liq_pools_eventos*.py`, `mapa_largo_*.py`, `sombra_*.py`, `tendencia_*.py`, ...): congelados hasta sus veredictos (el más cercano, 2027-01-15; ver `docs/INVESTIGACION_ESTRATEGIAS.md`).
* **Librerías compartidas** que importan el bot y el modelo: `binance_cliente.py`, `model_version.py`, `estrategias.py`, `whale_book.py`, `signal_scorecard.py`, `validar_simulador_bot.py`.
* `collector.py` (lo importa `backtest.py`), `mapa_largo_cron.py` (lanza `mapa_largo_generar.py` por ruta) y `otros_bots.py` (carga las sombras desde dentro de funciones).
* `qa/` y `tests/`: son herramientas de desarrollo; el manifiesto las mapea a la VM sin importar dónde estén en el repo.

### Por qué no se movió todo: el cuaderno de investigación

Nueve archivos desplegados (`validacion.py`, `mae_estudio.py`, `sombra_evaluar.py`, `h72_sombra.py`, `no_llenadas.py`, `gestion_salidas_test.py`,
`tendencia_estudio.py`, `transversal_estudio.py`, `mapa_largo_prototipo.py`) leen y escriben en `Path(__file__).parent / "investigacion"`: **la carpeta
hermana del archivo**. Hoy eso es `investigacion/` del repo (cuaderno de resultados, registro `intentos.jsonl` y 279 MB de caché); en la VM es
`~/liq-collector/investigacion/`. Si esos archivos pasaran a `vm/liq-collector/`, empezarían a escribir en `vm/liq-collector/investigacion/`: el
registro de intentos (que alimenta el control de comparaciones múltiples de `validacion.py`) quedaría partido en silencio y la caché se re-descargaría.
No se pueden editar para evitarlo sin cambiar su hash (son justo los protegidos).

**Antes de mover esos archivos** hay que decidir esto: (a) mover también `investigacion/` a `vm/liq-collector/investigacion/` (cero cambios de código,
pero ~47 referencias en docs), o (b) cambiar el default de esas rutas por una variable de entorno y desplegarlo con `--incluir-protegidos`.
`validacion.py` ya acepta `INTENTOS_PATH`, el prototipo del mapa acepta `MAPA_LARGO_CACHE` y `MAPA_LARGO_SALIDA`; los demás no.

Fase final prevista (después de los veredictos): mover el resto de lo desplegado, resolver el punto anterior y archivar los estudios cerrados.
