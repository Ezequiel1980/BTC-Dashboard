# Arquitectura de Liquidation Terminal

Relevamiento hecho el **2026-10-15** contra la VM `openclaw-vm2` y el repo. Todo lo
que está acá fue verificado en vivo (`docker ps`, `crontab -l`, `ss -tlnp`, la
config real de nginx y curl a cada endpoint), no deducido del código.

> Si algo de este documento no coincide con lo que ves, gana lo que devuelva la VM:
> hay rutas y nombres que en el código aparecen con otro valor por defecto.

---

## 1. La máquina

| | |
|---|---|
| Host | `openclaw-vm2` (Multipass sobre el Windows de Ezequiel) |
| IP | `172.26.176.8` |
| Usuario | `ubuntu` |
| Web | `http://172.26.176.8/` — nginx 1.28.3 |

El tráfico saliente de la VM pasa por la conexión del host: **una VPN en el host
rompe todo lo que consulta Binance** (HTTP 451, bloqueo geográfico). Pasó el
2026-10-14 entre las 22:05 y las 00:01 UTC.

---

## 2. Cómo está servido el front

Build único de Vite, multi-página (un entry por sección), servido estático por
nginx. **No hay router SPA**: cada sección es un documento y el sidebar navega con
`<a>` normales.

| Ruta | Entry de Vite | Página React |
|---|---|---|
| `/` | `main` | `components/LiquidationMap.jsx` |
| `/smart-money/` | `smart-money` | `pages/SmartMoneyPage.jsx` |
| `/contexto/` | `contexto` | `pages/ContextoPage.jsx` |
| `/journal/` | `journal` | `pages/JournalPage.jsx` |

**Rutas fusionadas (2026-10-15).** `/whales/` + `/whale-tracker/` →
`/smart-money/`, y `/cycle/` + `/informe/` → `/contexto/`, las dos con
pestañas. Las cuatro rutas viejas devuelven **301** a la nueva; los JSON que
cuelgan de ellas (`/cycle/data.json`, `/informe/data.json`,
`/whales/whale_state.json`) **no** se redirigen, porque el `location` del
redirect es exacto.

Cada página fusionada exporta su contenido sin el `AppShell`
(`WhalesContent`, `WhaleTrackerContent`, `CycleContent`, `InformeContent`)
para que la página contenedora ponga un solo shell y no se aniden dos
sidebars.

**Rutas `/api/` inexistentes devuelven 404 con JSON.** Antes caían en el
fallback del front y respondían el `index.html` con código 200: un cliente que
pedía JSON recibía HTML y parecía funcionar. Eso ya engañó a una verificación
de deploy.

Deploy: `bash deploy/deploy.sh` (buildea y hace rsync a `/var/www/liq-terminal`).
**Con `--nginx` si se agregó una `location`** — si no, no reinstala la config y el
endpoint nuevo devuelve el `index.html` con código 200, que parece funcionar y no
funciona.

---

## 3. Endpoints

Verificados uno por uno con curl. Las `location` salen de
`/etc/nginx/sites-available/liq-terminal`.

### Archivos estáticos (los escribe un cron, nginx hace `alias`)

| Endpoint | Archivo en la VM | Lo escribe | Cada |
|---|---|---|---|
| `/api/liq-levels.json` | `~/liq-collector/liq_levels.json` | `collector.py` | 15 min |
| `/api/liq-heatmap-<SYM>.json` | `~/liq-collector/liq_heatmap_<SYM>.json` | `liq_heatmap.py` | 5 min |
| `/api/liq-heatmap-index.json` | `~/liq-collector/liq_heatmap_index.json` | `liq_heatmap.py` | 5 min |
| `/api/liq-heatmap.json` | `~/liq-collector/liq_heatmap.json` | `liq_heatmap.py` | 5 min |
| `/api/paper-trades.json` | `~/liq-collector/paper_trades.json` | `signal_tracker.py` | 15 min |
| `/cycle/data.json` | `~/btc-cycle-collector/data.json` | `btc_cycle/collector.py` | 30 min |
| `/informe/data.json` | `~/informe-collector/data.json` | `informe/collector.py` | 1 h |
| `/whales/whale_state.json` | `~/whale-collector/whale_state.json` | `whale_listener.py` | continuo |

La `location` del heatmap es un regex (`^/api/liq-heatmap-([A-Za-z0-9]+)\.json$`)
que cubre los 22 símbolos y el índice. Sólo admite alfanuméricos: probado contra
path traversal (`../` sin normalizar → 400; codificado → fallback inocuo).

### Contenedores (nginx hace `proxy_pass`)

| Endpoint | Contenedor | Puerto | Estado al relevar |
|---|---|---|---|
| `/api/hlwhale/*` | `hyperliquid-whale-tracker` | 8090 | up 2 semanas, healthy |
| `/api/journal/*` | `trading-journal` | 8091 | up 5 horas, healthy |

Todos bindean `127.0.0.1`: al exterior sólo se llega por nginx.

**`/quant/`, `hyperliquid-monitor` (8088) y `hyperliquid-paper-trader` (8089)
se dieron de baja el 2026-10-24.** Esa página existía para validar si el
divergence score de Hyperliquid predecía algo; con 1203 trades simulados en
~7 semanas el PnL relativo al mercado salió negativo (−0,11%) — sin ventaja,
y la pregunta que la página hacía ya tiene respuesta. Ver
`hl-score-momentum-no-reversion` en memoria.

---

## 4. Procesos

### Cron (`crontab -l` del usuario `ubuntu`)

```
*/15  collector.py && signal_tracker.py      -> liq_levels.json, paper_trades.json
*/30  btc-cycle-collector/collector.py       -> cycle/data.json
0 *   informe-collector/collector.py         -> informe/data.json
5 *   healthcheck.py                         -> alerta por Telegram si algo se desactualiza
*/5   dashboard_context.py                   -> contexto para el bot
*/5   liq_heatmap.py                         -> los 22 mapas densos + índice
```

### Daemons (`systemd --user`)

| Servicio | Qué hace | Estado |
|---|---|---|
| `liq-listener.service` | WebSocket `forceOrder` de Binance → `liq_events.jsonl` | running |
| `whale-listener.service` | Libro spot/futuros → `whale_state.json` | running |

### Liquidaciones ejecutadas: la fuente es OKX

Binance **no sirve** este stream a esta red. Medido el 2026-10-15: ni
`btcusdt@forceOrder` ni `!forceOrder@arr` (el agregado de TODO el mercado)
entregaron un solo mensaje en 70 segundos.

Alternativas probadas en la misma ventana:

| fuente | resultado |
|---|---|
| OKX `liquidation-orders` (SWAP) | **8 eventos en 65 s** ✓ |
| Bybit `allLiquidation.BTCUSDT` | 0 eventos en 65 s |

`liq_listener.py` conecta a las dos: OKX como fuente real y Binance por si
alguna vez vuelve. Cada evento guarda de qué `exchange` vino.

Del canal de OKX se capturan **todos los símbolos del mapa**, no sólo BTC: en
una ventana de 60 s aparecieron NEAR, ZEC, SOL y ETH, que son activos que se
operan. El `sz` de OKX viene en **contratos** (un contrato de BTC-USDT-SWAP es
0,01 BTC), así que se convierte antes de guardar — sin eso los volúmenes
saldrían cien veces más grandes que los de Binance.

---

## 5. Las dos fuentes de liquidez

Conviven a propósito y responden preguntas distintas. Confundirlas es el error más
fácil de cometer en este repo.

| | `collector.py` → pools | `liq_heatmap.py` → mapa denso |
|---|---|---|
| Qué publica | niveles con decay + scorecard + cascadas | grilla precio × tiempo |
| Apalancamientos | 10, 25, 50, 100 | 10, 25, 50, 100 |
| Filtro | sólo ΔOI en el top 30% (percentil 70) | todas las velas con apertura |
| Grano | 4 h | 5m / 15m / 1h / 4h |
| Símbolos | **sólo BTCUSDT** | 22 |
| Estado | acumulado entre corridas (cohortes, dedupe, evaluaciones) | sin estado, se recalcula entero |

**Los dos controles de apalancamiento de la UI vienen de acá** (Fase 2.5): el de
arriba filtra los pools (x3–x25) y el de la barra del mapa filtra el mapa denso
(x10–x100). Son universos distintos, por eso hoy son dos controles.

### Límite duro del interés abierto

`openInterestHist` de Binance **rechaza cualquier `startTime` de más de 30 días**
(error −1130), en todos los períodos. Verificado el 2026-10-14. Por eso el mapa es
híbrido: los últimos ~30 días usan ΔOI real y lo anterior se estima desde el
volumen de cada vela, calibrado contra la mediana del ΔOI reciente. Cada timeframe
informa en `oi_from_col` dónde empieza el dato real.

---

## 6. Trading Journal

| | |
|---|---|
| Código | `trading-journal/` (FastAPI + APScheduler + SQLite) |
| Datos | volumen `journal-data`, archivo `/data/journal.db` |
| Credenciales | `~/trading-journal/.env`, permisos 600, **sólo lectura** |
| Sync | cada 10 min, incremental con 2 h de solape |
| Fuente | `GET /api/v1/futures/position/get_history_positions` de Bitunix |

Dos tablas separadas a propósito: `journal_trades` (lo que dice el exchange, nunca
se edita desde la UI) y `journal_notes` (lo que escribe quien operó, nunca lo toca
el sync). El estado "pendiente de revisar" es *no tener fila* en `journal_notes`.

### Dos campos donde la documentación de Bitunix miente

1. `side` se documenta como `LONG`/`SHORT` y la API devuelve **`BUY`/`SELL`**.
2. `realizedPNL` se documenta como "excluye funding fee y transaction fee" y en
   realidad **ya las incluye**. Confirmado contra la pantalla de detalle:
   `-27.46487726 = -9.43008 (precio) - 18.03479726 (comisiones)`.

---

## 7. Estado del journal al momento del relevamiento

| | |
|---|---|
| Operaciones | 50 |
| P&L neto | **−1.689,55 USDT** |
| P&L antes de comisiones | −740,63 |
| Comisiones | **949,02** (56% del resultado) |
| Profit factor | 0,62 |
| Payoff | 0,73 (ganadora media 121,65 · perdedora media −166,20) |
| Win rate | 46,0% |

**El 8/10 fue una sola operación**, no dos: `SOLUSDT LONG`, −2.251,00 USDT =
**−11,26R**, aguantada **35,9 horas**. Es el caso que la Fase 1 tiene que marcar.

Las otras cuatro pérdidas mayores a 1R son todas de BTCUSDT y rondan −1,0R a
−1,3R, lo que sugiere que ahí el stop sí se respetó y que el 8/10 es un evento
aislado de disciplina, no un patrón de dimensionamiento.

---

## 7b. Eliminado en la Fase 0 de LIQ-Bot (2026-10-15)

| Qué | Por qué |
|---|---|
| Simulador de cascadas (código y UI) | su modelo de impacto nunca se validó y reportaba casi siempre lo mismo |
| x3 y x5 de `LEVERAGE_LEVELS` | sus niveles caen a más del 10% del precio y su volumen distorsionaba los percentiles con los que se decide qué nivel es "mayor" |
| Link "Derivados y sentimiento" | apuntaba a un ancla dentro del informe, que ahora vive en `/contexto/` |
| KPI "Cohortes activas" | número interno del modelo, sin lectura operativa |

Las zonas de concentración además se acotaron a **1,5% de ancho**: el
agrupamiento sólo miraba el hueco entre niveles consecutivos, así que una
cadena de niveles separados por 1,4% formaba una sola "zona" de 10% de ancho.
Una zona tiene que ser algo a lo que se le pueda poner una orden.

---

## 8. Dónde tocar qué

| Para cambiar… | Archivo |
|---|---|
| Pools, scorecard, cascadas, zonas | `collector.py` |
| Mapa denso (símbolos, timeframes, ventanas) | `liq_heatmap.py` |
| Paper A/B de los setups | `signal_tracker.py` |
| Expansión del mapa en el browser | `web/src/lib/denseHeatmap.js` |
| Dibujo del mapa (performance, color) | `web/src/lib/heatmapPrimitive.js` |
| Rampa de color | `web/src/lib/heatColor.js` |
| Página del mapa | `web/src/components/LiquidationMap.jsx` |
| Journal (API y métricas) | `trading-journal/app/` |
| Rutas nuevas | `deploy/nginx-liq-terminal.conf` + `deploy.sh --nginx` |
| Datos de dev sin VM | `web/dev-data/` + `web/vite.config.js` |

Tests: `node web/smoke-test.mjs` (monta las 7 páginas en jsdom) y
`python trading-journal/test_journal.py`.

---

## Memoria y solapes (2026-11-15)

La VM tenía 3,9 GB de RAM (el 2026-11-22 muestra ~8 GB y 4 CPU en `/proc/meminfo`: se agrandó después). Desde esta fecha tiene **swap de 2 GB** (`/swapfile`, en `/etc/fstab`) y:

* **El modelo por eventos** (`ciclo_eventos.sh`) corre con `oom_score_adj` +500 y en un scope de systemd con `MemoryMax` y
  `MemorySwapMax` (`LIQ_MEMORY_MAX` / `LIQ_SWAP_MAX`). Si se pasa, muere solo (137, con aviso por Telegram) sin llevarse al bot.
  Sin `systemd --user` corre sin tope y lo anota en el log.
* **Los contenedores** del Whale Tracker y el Journal llevan `oom_score_adj: 500` en su compose (y se aplicó en vivo, sin reiniciar).
* **El crontab**: cada tarea va envuelta en `flock -n /tmp/liq-<nombre>.lock -c '...'` (`deploy/cron_flock.py`, idempotente) para que una
  corrida no se pise con la anterior. Excepciones: el modelo (tiene su propio candado), el ciclo y `vencidas` del bot (usan
  `execution/bloqueo.py`), la vigía (debe correr siempre) y el gzip de archivo.
* **El journal de systemd** está limitado a 200 MB (`/etc/systemd/journald.conf.d/limite.conf`); antes llegó a 1,7 GB.

**Ampliación del 2026-11-15** (Multipass, `multipass set local.openclaw-vm2.{cpus,memory,disk}` con la VM detenida): 4 CPU, 8 GiB de RAM y
40 GiB de disco (antes 2 / 3,9 / 20). La raíz creció sola en el arranque (cloud-init). Con esa RAM el modelo (pico medido 1,9 GB) ya no
compite por memoria: `MemoryMax` quedó en 3000M como tope sólo para un modelo desbocado, y el swap de 2 GB queda de red de seguridad.

---

## Modelo de pools: caché de descarga y regla de identidad (2026-11-16)

El modelo (`liq_pools_eventos.py`) ya no baja 28 días por símbolo en cada ciclo: `modelo_cache.py` guarda en `~/liq-collector/cache_modelo/`
las velas (5m y 1m), el openInterestHist y el topLongShortPositionRatio, y cada ciclo pide sólo lo nuevo. Se vuelven a pedir las últimas 3 velas
(la última está en curso) y las últimas 6 h de OI/LS (por si Binance revisa lo reciente; en una prueba de 42 minutos sobre 3 símbolos no se
observó ninguna revisión, pero el margen es barato), y cada 24 h se baja todo de cero. Si el caché falta, está dañado o no cubre la ventana, se
baja todo como antes (`LIQ_EVENTOS_CACHE=0` lo apaga). Además `correr()` ya no devuelve el resultado completo de cada símbolo, sólo sus métricas:
el pico de memoria del ciclo bajó de ~2,2 GB a ~1,5 GB.

**REGLA: la salida del mapa tiene que ser idéntica, byte a byte (salvo `generado_at`), antes de reemplazar el modelo, y comparada sobre los
MISMOS datos de entrada.** `qa/modelo_identico.py` baja UNA vez los datos crudos de Binance (`capturar`) y corre la versión actual y la nueva contra
un Binance falso que sirve esa copia con el reloj congelado (`comparar`): bajar cada una por su cuenta difiere por el momento de la descarga, no por el
código. Escenarios: caché vacío, un ciclo previo (con la vela en curso y las muestras recientes sin revisar), cuatro ciclos seguidos, y un control
negativo (ventana de revisión ~0) que tiene que DIFERIR. Cualquier diferencia = no desplegar. La referencia congelada para el test del repo es
`tests/fixtures/liq_pools_eventos_referencia.py`. `qa/medir_modelo.py` mide CPU y memoria por configuración; `qa/medir_revision_oi.py`, las revisiones del OI.

Medido en la VM con los 12 símbolos reales (28 días): salida idéntica en los tres escenarios, requests 828 → 48 por ciclo. Ciclo real: 248 s → 131 s
(modelo 208 → 92 s; el render, 40 s, no cambió). Con hilos: 2 → 92 s y 0,85 GB, 4 → 95 s y 1,2 GB, 8 → 98 s y 2,4 GB, 12 → 97 s y 3,3 GB: el cálculo es Python
puro y los hilos no lo paralelizan (GIL), así que más hilos sólo suman memoria (`LIQ_EVENTOS_HILOS`; el default sigue en 4).

---

## Mapa de largo plazo: el 1D de 365 días (2026-11-19)

El 1D del mapa por eventos ya no es el de 28 días del ciclo de 5 minutos: es un mapa de **365 columnas diarias** que se arma aparte, una vez al día.

| | |
|---|---|
| Generador | `mapa_largo_generar.py` (usa `mapa_largo_prototipo.py` para los datos y el modelo de producción SIN tocarlo) |
| Ejecutor | `mapa_largo_cron.py`: cron `40 3 * * *` UTC, un proceso por símbolo, `nice 19`, candado `/tmp/liq-mapa_largo.lock` |
| Salida | `~/liq-collector/liq_eventos_mapa_<SIM>LARGO.json` (atómica; nginx lo sirve con el regex de `/api/liq-eventos-<SIM>.json`, sin `location` nueva) |
| Estado | `~/liq-collector/mapa_largo_estado.json` (por símbolo: cuándo salió, segundos, liquidez viva vs OI, exponente, error) y `mapa_largo.log` |
| Datos | historial de **Binance Vision** (`data.binance.vision`, metrics y klines de 5 min por día, sin peso de API), cola de hoy por API; caché en `~/mapa-largo-cache` (~0,2 GB/año, sin poda) |
| Modelo | variante A del estudio de validación: reparto de producción (x10/x25/x50/x100) y caída de lo viejo por cierres de OI con un exponente **calibrado por símbolo** (0,10–0,60) para que la liquidez viva de hoy sume el OI real |
| Front | `LiquidationChart.jsx`: al mirar 1D pide el archivo `…LARGO.json` y lo mezcla en `timeframes['1d']`; si no existe, cae al 1D de 28 días. Encuadre ±30 %. Muestra la antigüedad del mapa (aviso en pantalla si pasa de 30 h, **sin Telegram**) |

Es un archivo APARTE del que reescribe el ciclo de 5 minutos: no lo toca, y la regla de identidad byte a byte del modelo no se ve afectada.
La validación (`mapa_largo_validar.py`, memoria `mapa-largo-validacion-predictiva`) encontró que el historial de más de 28 días **no mejora la
predicción de toques dentro de ±10 %**: el valor del mapa largo es de contexto, no de señal.

## Herramientas de dibujo dinámicas (2026-11-19)

`web/src/lib/drawingTools/`: `edicion.js` (manijas, hit-test, mover/estirar, imán, ids; puro y testeado en `edicion.test.mjs`), `interaccion.js`
(arrastre sobre el chart, apaga el pan/zoom mientras se arrastra) y `DrawingToolsPrimitive.js` (dibujo). Barra flotante con color, grosor, estilo,
clonar, bloquear y borrar; deshacer/rehacer (Ctrl+Z / Ctrl+Y); imán a OHLC. **Trampa:** `crypto.randomUUID` no existe en HTTP (la VM): el id sale de
`nuevoId()`. Los dibujos se guardan en el `localStorage` del navegador, por símbolo.

## Telegram: qué se manda y qué no (2026-11-19)

Por decisión de Ezequiel sólo se mandan **las operaciones y los reportes del bot** (`execution/avisos.py`: señales, cierres, pausas, kill switch,
degradación, sesgo, resumen diario; y la vigía del bot).

Apagados el 2026-11-19: (1) las alertas "cerca de un pool" de `alertas_niveles.py` (se sacó su cron `*/15`; el código sigue en el repo y
`~/liq-collector/alertas.env` quedó intacto; respaldo del crontab: `~/crontab-antes-apagar-alertas-*.txt`); (2) los avisos "cambio de sesgo" del Whale
Tracker (`~/hyperliquid-whale-tracker/.env` quedó con las credenciales vacías; el original está en `.env.telegram-activo.bak`, permisos 600; el
contenedor sigue detectando y registrando alertas en su base con `sent_ok=0`). Para reactivarlos: volver a poner el cron / restaurar ese `.env` y
`docker compose up -d` (sin `--build`).

**Los avisos no se repiten (2026-11-19):** la pausa por pérdida (`Entradas pausadas`) se avisa UNA vez por episodio y no en cada ciclo de 15 min (llegaban ~96
iguales por día). `execution/avisos.py::pausa_por_perdida_una_vez` recuerda la huella de la pausa (sus motivos sin los números) en
`~/liq-collector/bot_avisos_unicos.json`; avisa de nuevo si cambia la causa, si la pausa se levantó y llega otra, o si el envío anterior falló. No cambia
cuándo el bot pausa ni qué bloquea. Los demás avisos del bot ya se deduplicaban (trades trabados con `ya_avisado`, la vigía una vez al caer y una al recuperarse).

Siguen mandando mensajes, a propósito: `healthcheck.py` (cron `5 * * * *`, avisa cuando un servicio se desactualiza), la alarma de ciclo lento de
`deploy/ciclo_eventos.sh`, y el journal (`trading-journal`, tiene credenciales pero no tiene operaciones que avisar).

---

## Actualizaciones del 2026-11-21

Lo que cambió desde el relevamiento original (el resto del documento sigue valiendo):

* **Journal con los trades del bot**, en dos cuentas (`LIQ-Bot (Bybit demo)` y `LIQ-Bot (simulado)`, exchange `LIQBOT`). Lo alimenta `journal_feed_bot.py`
  (cron `2-57/5`), que escribe `~/trading-journal/feed/bot_trades_feed.json`, montado de solo lectura en el contenedor. No pasan por las
  estadísticas manuales ni por las alertas de disciplina; Telegram no se toca. El Journal tiene además la pestaña **Calculadora** (aritmética, no predicción).
* **Seguridad del Journal:** las escrituras exigen `Origin` del mismo host; la clave que cifra las credenciales es `JOURNAL_SECRET_KEY`
  en `~/trading-journal/.env` (ya no `journal.key` del volumen; migración con `python -m app.migrar_clave`). nginx limita `/api/hlwhale/` a GET.
* **Tracker:** wallets fijas (`HLWT_FIJAS`, `python -m app.fijar`), `rhwt_runs` con id propio y archivo de posiciones por día antes de purgar
  (`/data/archivo/positions/AAAA-MM-DD.jsonl.gz`).
* **Archivos y copias (todo en la misma VM):** `backup_bases.sh` (04:17: `journal.db` rotado x14 y el archivo del tracker) y
  `archivar_mapa_largo.py` (04:30: copia diaria del mapa largo en `~/liq-archivo/mapa_largo/<SIM>/AAAA-MM-DD.json.gz`, para poder repetir el mapa 1D de un día pasado).
* **VM vs repo:** relevamiento por hash en `deploy/estado_vm/` (`python deploy/comparar_vm.py`): producción coincide con el repo; se limpiaron
  restos viejos de la VM con respaldo en `~/liq-archivo/restos/`.
* **Repo:** se retiró lo muerto a `archivo/` (README original, guías de la primera etapa, `cron_setup.sh`, `hyperliquid-monitor/`,
  `hyperliquid-paper-trader/`, páginas HTML viejas); ver `archivo/README.md`. `bash verificar.sh` corre todas las pruebas.

* **Repetición del mapa 1D** (`/repeticion/`, `pages/RepeticionPage.jsx`, `lib/repeticion.js`): estado del mapa largo al cierre de cada día, cortando el JSON en esa
  columna (`cortarEnColumna`); no modifica `eventosMapa.js` ni `perfilEventos.js`. Sólo 1D: el mapa de 5m/15m/1h/4h pinta cada pool con su valor final y mostraría el futuro.
  Ayuda visual, no mide estrategia (el exponente `f` se calibró con el OI de hoy). Lee `/api/liq-eventos-<SIM>LARGO.json` y `/api/velas-<SIM>-1d.json`.
* **Mapa de liquidación real de Hyperliquid** (pestaña Ballenas de `/smart-money/`, `components/PerfilHyperliquid.jsx`, `lib/perfilHyperliquid.js`): suma por precio de liquidación las posiciones abiertas que informa el exchange
  (`/api/hlwhale/positions`, sin backend nuevo). Es una muestra de las wallets seguidas; el carry queda fuera por defecto y todo lo excluido se declara con su monto.
* **Macro y liquidez** (pestaña de `/contexto/`, `components/MacroLiquidez.jsx`, `lib/macroContexto.js`): `contexto_macro.py` (cron 06:23 y 22:23 UTC, flock, log `contexto_macro.log`) lee FRED y la CFTC y
  escribe `macro_contexto.json` (nginx: `/api/macro-contexto.json`): liquidez neta de la Fed semanal desde 2021, SOFR−IORB, curva 10−2 y COT de BTC y ETH en CME por categoría (5 años). Módulo aparte:
  no toca `classify_regime`. Es contexto sin validación predictiva y la pantalla lo dice. La clave de FRED sale de `~/btc-cycle-collector/.env`.
* **Deploy modular** (`deploy/desplegar.py`, `deploy/manifiesto.json`, `deploy/crontab.vm`): el manifiesto lista qué archivo del repo va a qué carpeta de la VM (globs para `execution/`, `signals/` y `tests/`, el resto explícito), los
  **excluidos** con su motivo (`bot_cron.sh`, `btc_cycle/collector.py`: la VM usa otra versión a propósito) y los **protegidos** (bot, motor, sombras, modelo del mapa). Sin argumentos planifica por `sha256` (fin de línea normalizado);
  `--aplicar` sube lo que cambió con backup en `~/deploy-backups/<fecha>/` y relee el hash remoto; si hay algún protegido en el plan aborta TODO antes de subir nada. No reinicia servicios, no toca nginx/Docker ni sube el front (eso sigue en `deploy.sh`, que
  ahora termina informando la deriva). Los archivos de la VM que no están en el manifiesto se informan como huérfanos y nunca se borran.
* **`vm/` (2026-11-21):** los 19 entry points de la VM que nadie más importa (colectores, listeners, feed del Journal, archivo del mapa largo, macro, `healthcheck.py`, `dashboard_context.py`) viven en `vm/liq-collector/` y `vm/home/`,
  idénticos a la VM (`python deploy/desplegar.py` en 0 diferencias). Bot, modelo del mapa, sombras y librerías compartidas siguen en la raíz hasta los veredictos: nueve archivos desplegados escriben en la carpeta hermana
  `investigacion/` por ruta relativa a su propio archivo y moverlos partiría el registro de intentos; el detalle y las dos salidas posibles están en `vm/README.md`.
* **Repetición intradía** (`/repeticion/#intradia`, `components/RepeticionIntradia.jsx`, `qa/replay_intradia.py`): el mapa 5m/15m/1h/4h "como lo calcula el modelo con los datos asentados hasta el instante t". Cortar el JSON actual NO sirve (pinta cada pool con su valor final y descarta los cerrados: mostraría el futuro), así que `replay_intradia.py` vuelve a correr el modelo y el render REALES con reloj congelado y un mercado falso que sólo sirve velas CERRADAS (el del arnés `modelo_identico.py` también sirve la vela en curso con sus valores finales: en un replay filtraría el futuro). Se corre en la máquina de desarrollo (cada instante ~17 s y ~1,9 GB; el ciclo de producción de la VM usa `flock -n` y un job largo lo haría saltear ciclos), escribe `replay_frames/<SIM>/<AAAAMMDDTHHMMZ>.json.gz` + `indice.json` (reanudable, idempotente) y `subir` los copia a `~/liq-archivo/replay/<SIM>/`; nginx los sirve en `/api/replay/<SIM>/` (cuadros inmutables). OI: API los últimos ~27 días y Binance Vision antes (94,5% de muestras idénticas); cada cuadro declara su fuente. Es lo que el modelo calcula con datos asentados, no la captura de lo que mostraba el mapa en vivo (allí la última vela venía parcial). Ayuda visual.
* **Muestra ampliada del Whale Tracker (2026-11-22):** `HLWT_MUESTRA_N=150` suma las cuentas MÁS GRANDES (por tamaño, no por desempeño; sin bots de alta frecuencia, que operaron perps en el mes) seguidas SÓLO por sus posiciones, para el mapa de liquidación real. Quedan con `tracking_active=0` + `solo_posiciones=1`, así que fills, alertas, ranking y consenso no las ven (verificado: el consenso sigue sumando las activas). Sólo las junta el ciclo de posiciones (`wallets_para_posiciones`, con pausa de 0,15 s entre pedidos y un reintento ante 429) y `/api/muestra-posiciones` (`/api/positions` no cambia). `latest_positions_snapshot_at()` ahora devuelve el último snapshot COMPLETO (el que ya tiene su registro `positions_poll`): con ~200 wallets un ciclo dura 1-2 min y antes se habría mostrado a medias. Si una wallet de la muestra sube al top curado, su `added_at` se reinicia (el ranking sólo mide lo posterior a empezar a seguirla) salvo que ya tuviera fills sondeados.
* **Mapa avanzado** (`/mapa-avanzado/`, `pages/MapaAvanzadoPage.jsx`; P1 resuelta en página aparte para NO tocar `LiquidationChart.jsx` ni `MapaSimple.jsx`): dos vistas del mismo mapa por eventos. *Mapa simple completo* (`MapaSimpleCompleto.jsx`): barras por precio apiladas por apalancamiento, ventana de rango arbitraria con vista general y exportación CSV/JSON; los acumulados cuentan SIEMPRE desde el precio aunque la ventana no incluya la zona cercana (`ventanaDeMapa`). *Mapa de calor* (`MapaPersonalizado.jsx`): apalancamientos, lados, agrupamiento de filas, liquidez mínima por celda en USD, antigüedad, umbral/opacidad/escala, aviso de 'demasiados datos' (> 60.000 celdas) y disposiciones guardadas en localStorage (`lib/mapaAvanzado.js`, con configuración normalizada: lo inválido vuelve al valor por defecto). Todo es vista; el modelo y sus cifras no cambian.
* **P5 · foto horaria del mapa por eventos** (`archivar_mapa_ciclo.py`, cron minuto 31, flock): `~/liq-archivo/mapa_ciclo/<SIM>/AAAAMMDDTHHMMZ.json.xz` de BTC y ETH, nombre = `generado_at`, copia verificada, no archiva un mapa de más de 25 min y rota a 60 días (por la fecha del nombre, sólo tras un archivo bueno). ~1,8 MB/hora (xz) = ~2,6 GB a 60 días. Es lo que el sistema MOSTRÓ: set de validación del replay intradía (que lo reconstruye).
* **Bitácora del imán v3 y estudio de relevancia** (`iman_bitacora.jsonl`, una fila por símbolo y ciclo): `iman_v` 1 = score de ±20%; 2 = incluye pools lejanos en 1h/4h (desde 2026-11-22 ~14:43 UTC); 3 = v2 + `ext` con variantes de relevancia (`a5`, `b5`, `naive`, `bnear`, `dnear`, `ref`, `bnear_dist`, `bnear_notional`; `variantes_iman` en el render). `ext` es sólo registro: no toca el `score`. Es la única fuente as-of limpia de las variantes (reconstruir el pasado desde la salida del modelo tiene anticipación: `investigacion/iman_sesgo_snapshots.py`). Evaluación única prevista el 2027-03-23; regla y límites en `investigacion/iman_relevancia.py` y `iman_confusor.py`.
* **P4 · liquidaciones reales** (`liquidaciones_real_listener.py`, servicio `systemd --user` `liq-liquidaciones-real`): OKX (canal `liquidation-orders`, todos los swaps, puerto 443; su REST da 403 desde la VM) y Bybit (`allLiquidation.<símbolo>` de los 12 del mapa) escritos TAL CUAL llegan en `~/liq-archivo/liquidaciones/<exchange>/AAAA-MM-DD.jsonl[.gz]` ({r: recibido, e: evento crudo}; día = hora del evento). Los días cerrados se comprimen verificados y un evento tardío se FUSIONA con el .gz. OKX reenvía la última liquidación al suscribirse (vista una de hace 14 h): un evento anterior a la conexión se escribe sólo si no está ya (los en vivo siempre). Estado en `liq-collector/liquidaciones_real_estado.json`. No manda mensajes (sin Telegram) ni toca modelo/bot; no está en healthcheck a propósito. Binance sigue mudo.
* **P6 · retención de fills del tracker** (`hyperliquid-whale-tracker/app/retencion.py`, `HLWT_FILLS_RETENCION_DIAS=14` en el `.env` de la VM, job diario 03:40 UTC; a mano: `docker exec hyperliquid-whale-tracker python -m app.retener [--simular]`): `rhwt_fills` crecía ~30-45 MB/día. El ranking sólo usa SUMAS por tramo de 15 min (precios de todas las wallets, entradas/cierres/totales de las activas), así que cada día UTC anterior al corte se archiva completo y verificado en `/data/archivo/fills/AAAA-MM-DD.jsonl.gz`, se pasa a tablas `rhwt_agg_*` (INSERT estricto) y se borran los crudos, todo en una transacción por día; `ranking.cargar` une agregados (< corte) y crudos (>= corte). Medido en la base real el 22/11/2026: 3,58 M de fills (72 %) a 230 MB de gz, ranking de la API idéntico (0 diferencias); contra la suma exacta los totales difieren 2e-9 USD (punto flotante, no es byte a byte). El archivo de la base no se achica solo (páginas libres que se reutilizan; un VACUUM pediría 2x de disco): lo que se logra es que deje de crecer. Backup previo: `~/backups/tracker-pre-retencion-20261122.db`.
