# Hyperliquid Whale Tracker

Detección y alertas de movimientos de los traders más rentables de Hyperliquid:
selecciona automáticamente los top traders por PnL histórico (vía el leaderboard
oficial), trackea sus fills, y avisa por Telegram cuando alguno abre/cierra una
posición grande o cambia de sesgo direccional en un activo. **Sólo lectura: no
ejecuta órdenes, no firma transacciones, no tiene wallet ni claves de ningún
tipo.** La salida es material de research, no una señal de compra.

---

## Por qué existe

El usuario vio en HyperDash (dashboard de terceros) traders con PnL histórico
enorme y mucho apalancamiento (ej. "Wintermute #1", +$172M de PnL). Este
servicio reproduce esa misma información yendo directo a la fuente oficial y
gratuita de Hyperliquid — nunca depende de HyperDash ni de ningún scraper.

---

## Lo que se verificó en vivo antes de escribir código (2026-09-09)

- **Leaderboard oficial**: `GET https://stats-data.hyperliquid.xyz/Mainnet/leaderboard`
  — sin auth, sin API key, ~45.000 traders con `accountValue` y
  `windowPerformances` (pnl/roi/volumen por ventana day/week/month/allTime).
  Se confirmó que el 4° puesto por PnL histórico es exactamente la wallet
  "Wintermute #1" que HyperDash mostraba en el mismo puesto — misma fuente.
  `displayName` viene `null` para casi todos: los nombres bonitos los pone
  HyperDash con su propia heurística, no la API oficial.
- **Snapshot de posiciones por wallet**: `POST https://api.hyperliquid.xyz/info`
  con `{"type":"clearinghouseState","user":"0x..."}` — funciona con cualquier
  dirección pública, sin auth.
- **WebSocket descartado a propósito**: se probó `userEvents` por WebSocket
  (funciona sin auth con cualquier wallet) pero **el mensaje recibido NO
  incluye la dirección de wallet que lo generó** — al suscribirse a varias
  wallets en la MISMA conexión, los fills llegan entrelazados sin forma de
  saber cuál corresponde a cuál. Una conexión por wallet evitaría la
  ambigüedad, pero el límite documentado de Hyperliquid es ~10 conexiones WS
  por IP, insuficiente para el `HLWT_TOP_N` por default (30). Por eso este
  servicio usa **REST polling** (`userFillsByTime`), mismo patrón que el
  resto de los módulos de este repo.
- **`userFillsByTime` trunca SIEMPRE a 2000 fills por llamada**, sin importar
  el rango pedido — verificado pidiendo desde `startTime=0` sobre una wallet
  con 180.000+ operaciones históricas: devolvió exactamente 2000. Al menos
  una wallet del top N ("Wintermute #1") es un **market maker algorítmico**
  que genera más de 2000 fills en una ventana de pocos minutos. Sin paginar,
  el cursor de esa wallet avanzaría sólo hasta el fill 2000 en vez de "hasta
  ahora", y el backlog crecería sin límite en cada ciclo en vez de ponerse al
  día — se detectó en vivo (una wallet "poniéndose al día" traía miles de
  fills en corridas consecutivas de segundos) y se corrigió paginando dentro
  de `collector.fetch_all_fills_since` hasta que una página devuelva menos
  del tope, con `MAX_PAGES_PER_WALLET=10` como salvaguarda.
- **El PnL histórico solo elige leyendas retiradas, no traders activos**:
  rankeando el top 30 sólo por PnL de todos los tiempos, **21 de 30 no tenían
  ninguna posición abierta**. El `accountValue` del leaderboard incluye spot y
  staking, mientras que `clearinghouseState` es sólo perps — una wallet puede
  figurar con $225M y tener $0 operando. Exigiendo además volumen de perps en
  el último mes (`HLWT_MIN_MONTH_VOLUME_USD`), la muestra útil pasó de 9 a
  **19 wallets con posiciones abiertas**. Ordenar por PnL del último mes en vez
  del histórico resultó PEOR (1 de 30) — probablemente son wallets que acaban
  de cerrar una ganancia grande y quedaron planas.
- **La mayor parte del dinero corto NO es una apuesta bajista, es carry de
  funding.** Al agregar el posicionamiento apareció "98% corto en BTC / 99% en
  ETH", que parecía una señal bajista enorme. Mirando los libros uno por uno:
  las 6 wallets más grandes estaban 100% cortas en TODO su libro, habían
  cobrado **$108M de funding acumulado** y estaban **perdiendo $138M en
  precio** (una sola, -$53.4M sobre $599M de notional). Eso es vender el
  perpetuo para cobrar la tasa, cubierto con spot que desde `clearinghouseState`
  no se ve. Presentarlo como consenso direccional habría inducido exactamente
  la operación equivocada. Por eso `positions.classify_book` separa `carry` de
  `directional` y el consenso NUNCA los suma: mirando sólo lo direccional, BTC
  queda 70% corto sobre $16M (no 98% sobre $284M), y varios "100% corto" son
  una sola ballena — de ahí también la columna de concentración.
- **El leaderboard ya trae la señal para distinguir bots de traders
  discrecionales, sin esperar acumular historia propia**: `windowPerformances`
  incluye volumen (`vlm`) por ventana. Se calculó el turnover mensual
  (`month_vlm / accountValue`) sobre las 30 wallets del top real y apareció
  un salto claro: sólo 2 superaban 50x (168x y 200x — ambas HFT/market
  making confirmado), la siguiente más alta era Fasanara Capital con ~33x
  (que HyperDash mismo etiqueta como discrecional, posiciones de días), y la
  gran mayoría del top estaba por debajo de 1x — mayormente inactivas en
  volumen reciente pese al PnL histórico alto. Ver `leaderboard.classify_trading_style`.

---

## Cómo se eligen las wallets a trackear

`app/leaderboard.py`, cada `HLWT_LEADERBOARD_REFRESH_HOURS` (default 6 — el
conjunto de "top traders" no rota en minutos, no tiene sentido refrescar más
seguido un payload de ~35-40MB):

1. Descarga el leaderboard completo.
2. Ordena por PnL **allTime**.
3. Aplica un piso `HLWT_MIN_ACCOUNT_VALUE_USD` (default $1M) — sin esto, una
   cuenta chica con una racha corta y afortunada podría colarse en el top
   antes que un trader consistente con más capital. Mismo criterio de
   "contra qué tasa base" que el resto del repo.
4. Exige volumen de perps en el último mes (`HLWT_MIN_MONTH_VOLUME_USD`) —
   sin esto el ranking se llena de leyendas retiradas, ver hallazgo arriba.
5. Toma el top `HLWT_TOP_N` (default 30).
6. Clasifica cada una por estilo de trading según su turnover mensual
   (volumen del mes / capital): `high_frequency` si supera
   `HLWT_ALGO_TURNOVER_THRESHOLD` (default 50x, calibrado con datos reales —
   ver hallazgo arriba), `normal` si no. Las `high_frequency` **quedan
   registradas y visibles** (`/api/wallets`, nunca ocultas del todo) pero se
   excluyen del polling de fills: su volumen de microtrading de spread no es
   la señal que interesa seguir, y pollearlas igual sería gastar recursos en
   datos que nunca van a alertar. Una wallet sin turnover calculable
   (`trading_style IS NULL`) nunca se excluye por eso — dato ausente no es
   lo mismo que "confirmado HFT".

Las wallets que salen del top en un refresh se desactivan (`tracking_active=0`)
pero conservan su historial de fills ya capturado — nunca se borran.

---

## Qué hace cada ciclo

**Refresh de leaderboard** (`HLWT_LEADERBOARD_REFRESH_HOURS`): ver arriba.

**Snapshot de posiciones** (`HLWT_POSITIONS_POLL_MINUTES`, default 15): para
cada wallet no-HFT, pide `clearinghouseState` y guarda sus posiciones abiertas.
Clasifica el libro en `carry` / `directional` / `flat` (ver
`positions.classify_book` y el hallazgo del carry más arriba) y de ahí sale
`/api/consensus`: el posicionamiento agregado por activo, con los dos grupos
SIEMPRE separados y nunca sumados.

**Polling de fills** (`HLWT_FILLS_POLL_MINUTES`, default 2): para cada wallet
activa, pide fills nuevos desde su cursor (`last_fill_time`) vía
`userFillsByTime`, paginando si hace falta (ver hallazgo de arriba). Por cada
fill nuevo (nunca visto, `UNIQUE(tx_hash, wallet, coin)`):

- Calcula el notional (`sz * px`).
- Marca `is_large` si supera `HLWT_MIN_NOTIONAL_USD` **o**
  `HLWT_MIN_NOTIONAL_PCT_OF_ACCOUNT` del capital conocido de esa wallet —
  cualquiera de los dos dispara (ver `app/detector.py`).
- Marca `is_bias_flip` si el fill invierte el signo de la posición neta en
  ese activo (usa `startPosition`, que la propia API ya da — no hace falta
  ningún request extra para saberlo). Abrir desde cero NO cuenta como flip.
- Si `is_large` o `is_bias_flip`, dispara una alerta por Telegram.

Todos los fills se guardan (no sólo los que alertan) — sirve como base para
análisis retrospectivo más adelante, aunque esta entrega no lo expone todavía.

---

## Qué NO hace esta entrega (a propósito, no un olvido)

1. ~~Sesgo agregado de toda la cuenta~~ — **resuelto**: `positions.py` toma
   snapshots de `clearinghouseState` cada `HLWT_POSITIONS_POLL_MINUTES` y
   `/api/consensus` los agrega por activo, con los libros de carry separados
   de los direccionales (ver hallazgo arriba).
2. **Nombres de traders** ("Wintermute #1") — la API oficial no los da, se
   trabaja con direcciones. Se podría agregar un mapeo manual
   `address -> alias` en config si el usuario identifica wallets de interés
   particular, pero no se inventa ni se scrapea de HyperDash.
3. ~~Frontend~~ — **resuelto**: panel "Whale Tracker" en `/whale-tracker/`
   del dashboard (grupo "Smart Money" del sidebar), con el consenso por
   activo arriba de todo.
4. **Ejecución de trades** — sólo lectura, igual que todo lo demás en este
   repo.
5. ~~Análisis de wallets HFT/algorítmicas~~ — **resuelto**: se clasifican por
   turnover mensual y se excluyen del polling (ver "Cómo se eligen las
   wallets a trackear"). Queda como mejora futura afinar el criterio con más
   señales si el turnover solo no alcanza (ej. tamaño promedio de fill,
   frecuencia medida de nuestra propia base una vez que haya historia).

---

## Estructura

```
hyperliquid-whale-tracker/
├── docker-compose.yml     proyecto propio (name: hyperliquid-whale-tracker), red y volumen propios
├── Dockerfile
├── requirements.txt
├── test_detector.py       umbrales y detección de reversión de signo, sin DB ni red
├── test_leaderboard.py    selección top N + piso de account value + clasificación de estilo, sin red
├── test_db.py             sync de wallets, filtro de polling por estilo, migración legacy
├── test_positions.py      clasificación de libro (carry vs direccional) y agregación del consenso
└── app/
    ├── main.py            FastAPI + APScheduler
    ├── config.py          TODA la configuración — nada suelto en otro lado
    ├── db.py               esquema SQLite + queries
    ├── leaderboard.py     fetch + selección de wallets
    ├── collector.py       polling de fills, paginado, con cursor por wallet
    ├── detector.py        matemática pura: notional, umbrales, reversión de signo
    ├── positions.py       snapshots de posiciones + clasificación de libro + consenso por activo
    └── alerts.py          Telegram, formato del mensaje
```

---

## Deploy

```bash
cd ~/hyperliquid-whale-tracker
docker compose up -d --build
docker compose logs -f
```

### Puertos

Ya en uso en la VM (verificado con `ss -tlnp`): 22, 53, 80, 3978, 18789,
18790, 8088 (`hyperliquid-monitor`), 8089 (`hyperliquid-paper-trader`). Este
servicio usa **8090**, libre (lo usaba `radar-rhc`, cancelado y eliminado
antes de llegar a desplegarse). Bind `127.0.0.1` únicamente.

### Aislamiento

Proyecto de Compose propio, con su propia red y su propia SQLite
(`whale_tracker.db`, volumen `hlwt-data`) — nunca comparte archivo ni volumen
con ningún otro módulo del repo.

### Telegram

Reusa el bot de OpenClaw ya configurado en la VM (mismo mecanismo ya
aprobado por el usuario para el proyecto anterior): las credenciales se
copian a mano a un `.env` **propio** de este servicio — nunca se monta ni se
lee `~/.openclaw/openclaw.json` desde el contenedor.

```
HLWT_TELEGRAM_BOT_TOKEN=...
HLWT_TELEGRAM_CHAT_ID=...
```

### Variables

| Variable | Default | Para qué |
|---|---|---|
| `HLWT_TOP_N` | `30` | Cantidad de wallets a trackear |
| `HLWT_MIN_ACCOUNT_VALUE_USD` | `1000000` | Piso de capital para entrar al top |
| `HLWT_LEADERBOARD_REFRESH_HOURS` | `6` | Cadencia de refresh del leaderboard |
| `HLWT_FILLS_POLL_MINUTES` | `2` | Cadencia de polling de fills |
| `HLWT_MIN_NOTIONAL_USD` | `500000` | Piso absoluto para "fill grande" |
| `HLWT_MIN_NOTIONAL_PCT_OF_ACCOUNT` | `0.05` | Piso relativo al capital de la wallet |
| `HLWT_ALGO_TURNOVER_THRESHOLD` | `50.0` | Turnover mensual desde el cual se excluye una wallet por "high_frequency" |
| `HLWT_MIN_MONTH_VOLUME_USD` | `0` | Volumen mínimo de perps del último mes para entrar al top (filtra retiradas) |
| `HLWT_POSITIONS_POLL_MINUTES` | `15` | Cadencia de snapshots de posiciones |
| `HLWT_POSITIONS_RETENTION_DAYS` | `7` | Días de detalle de posiciones antes de purgar (los resúmenes no se purgan) |
| `HLWT_CARRY_ONE_SIDED_PCT` | `0.90` | Concentración de un solo lado desde la cual un libro se considera carry |
| `HLWT_CARRY_MIN_POSITIONS` | `5` | Posiciones mínimas para que aplique la regla de carry |
| `HLWT_TELEGRAM_BOT_TOKEN` | — | Bot de Telegram (reusa el de OpenClaw) |
| `HLWT_TELEGRAM_CHAT_ID` | — | Chat/usuario destino de las alertas |
| `HLWT_RUN_ON_START` | `1` | Refresh de leaderboard al arrancar |

---

## Pruebas

```bash
docker cp test_detector.py test_leaderboard.py test_db.py test_positions.py hyperliquid-whale-tracker:/srv/
docker exec -w /srv hyperliquid-whale-tracker python3 test_detector.py
docker exec -w /srv hyperliquid-whale-tracker python3 test_leaderboard.py
docker exec -w /srv hyperliquid-whale-tracker python3 test_db.py
docker exec -w /srv hyperliquid-whale-tracker python3 test_positions.py
```

---

## API

| Endpoint | Qué devuelve |
|---|---|
| `GET /api/health` | Últimas corridas, conteo de wallets, últimos fills, config vigente |
| `GET /api/wallets` | Wallets actualmente trackeadas (incluye las `high_frequency`, con su `trading_style`/`month_turnover` visibles) |
| `GET /api/consensus` | Posicionamiento agregado por activo, con carry y direccional SEPARADOS |
| `GET /api/fills` | Fills recientes (`wallet`, `only_flagged`, `limit`) |
| `GET /api/alerts` | Alertas ya enviadas |
| `POST /api/refresh-leaderboard` | Dispara un refresh del leaderboard a mano |
| `POST /api/positions-now` | Dispara un snapshot de posiciones a mano |
| `POST /api/poll-now` | Dispara un ciclo de polling de fills a mano |

## Muestra ampliada (sólo posiciones)

`HLWT_MUESTRA_N` (0 = apagada) suma las N cuentas más grandes que operaron perps este mes, no son bots de alta frecuencia y no están ya seguidas. Se miran únicamente por sus posiciones abiertas (`clearinghouseState` cada 15 min): no se les piden fills, no generan alertas, no entran al ranking ni al consenso. Alimentan `GET /api/muestra-posiciones` (cada wallet trae `origen`: `curada` o `muestra`), que usa el mapa de liquidación real de Smart Money. `GET /api/positions` y el consenso no cambian.

`HLWT_FILLS_RETENCION_DIAS` (0 = apagada) deja sólo los últimos N días de fills crudos; lo anterior se archiva en `/data/archivo/fills/` y se resume en tablas `rhwt_agg_*` que el ranking suma, de modo que sus resultados no cambian. Simular: `docker exec hyperliquid-whale-tracker python -m app.retener --simular`.
Interna: columna `solo_posiciones` en `rhwt_tracked_wallets` (migración no destructiva) y `tracking_active=0` para que ninguna consulta previa las vea.
