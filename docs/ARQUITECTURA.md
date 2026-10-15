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
| `/whales/` | `whales` | `pages/WhalesPage.jsx` |
| `/cycle/` | `cycle` | `pages/CyclePage.jsx` |
| `/informe/` | `informe` | `pages/InformePage.jsx` |
| `/quant/` | `quant` | `pages/QuantPage.jsx` |
| `/whale-tracker/` | `whale-tracker` | `pages/WhaleTrackerPage.jsx` |
| `/journal/` | `journal` | `pages/JournalPage.jsx` |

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
| `/api/hl/*` | `hyperliquid-monitor` | 8088 | up 2 semanas, healthy |
| `/api/hlpaper/*` | `hyperliquid-paper-trader` | 8089 | up 2 semanas, healthy |
| `/api/hlwhale/*` | `hyperliquid-whale-tracker` | 8090 | up 2 semanas, healthy |
| `/api/journal/*` | `trading-journal` | 8091 | up 5 horas, healthy |

Todos bindean `127.0.0.1`: al exterior sólo se llega por nginx.

> **Dato para la Fase 2.4:** `hyperliquid-paper-trader` aparece **sin puertos
> publicados** en `docker ps`, pero `curl http://127.0.0.1:8089/api/summary`
> devuelve **200**. O sea que el contenedor responde y el error de `/quant` no es
> "el servicio está caído". Hay que mirar qué pide exactamente la página.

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

> **Dato para la Fase 2.2:** `liq-listener` está *running* pero
> **`liq_events.jsonl` no existe**. El stream `@forceOrder` no entrega nada desde
> esta red — ya estaba documentado antes de este relevamiento. Por eso
> `liquidations_executed` viene siempre vacío. Las liquidaciones que sí se ven en
> el mapa llegan por el stream `@trade` del browser, no por este daemon.

---

## 5. Las dos fuentes de liquidez

Conviven a propósito y responden preguntas distintas. Confundirlas es el error más
fácil de cometer en este repo.

| | `collector.py` → pools | `liq_heatmap.py` → mapa denso |
|---|---|---|
| Qué publica | niveles con decay + scorecard + cascadas | grilla precio × tiempo |
| Apalancamientos | 3, 5, 10, 25 | 10, 25, 50, 100 |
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
