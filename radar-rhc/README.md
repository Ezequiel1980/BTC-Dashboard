# Radar RHC

Detección de narrativas emergentes tempranas en Robinhood Chain: tokens
nuevos que se lanzan pareados contra un Stock Token tokenizado (NVDA, TSLA,
AAPL, etc.) en vez de ETH o una stablecoin. **Sólo lectura: no ejecuta
órdenes, no firma transacciones, no tiene wallet ni claves de ningún tipo.**
La salida es un feed rankeado de candidatos para research humano, no señales
de compra.

Ver `docs/radar_rhc_discovery.md` en la raíz del repo para cómo se verificó
cada dirección de contrato que usa este servicio — nada acá salió de memoria
ni de un placeholder plausible.

---

## Estado: Fase 1-2 (ingesta + schema)

Lo que hay hoy: descubrimiento de tokens nuevos vía `eth_getLogs` sobre los
factories de **Pons** y **Flap** (los dos únicos verificados en vivo contra
logs reales — ver discovery doc), con cursor persistido por launchpad y
resolución de symbol/name/quote asset. Snapshots de holders/tx/compradores
únicos vía el evento ERC-20 `Transfer` estándar. Scoring, alertas, API real
y frontend son fases posteriores (4-7 del pedido original), todavía no
implementadas.

**Long.xyz y Bankr NO están soportados todavía** — no se encontró el factory
de Long.xyz, y Bankr resultó rutear directo por Uniswap v4 en vez de tener
un factory propio (falta confirmar el `PoolManager` de esta chain). Agregar
un launchpad nuevo es extender `LAUNCHPADS` en `config.py`, no tocar el
collector — pero el paso previo obligatorio es el mismo método que se usó acá:
factory/evento reportado por una fuente → calcular el topic0 real → **confirmarlo
contra `eth_getLogs` con datos reales** antes de confiar en él (ver discovery
doc, sección 4, para el ejemplo completo con Pons y Flap).

---

## Qué hace cada ciclo

**Descubrimiento** (cada `RHC_DISCOVERY_INTERVAL_MIN`, default 5 min):

1. Para cada launchpad soportado, `eth_getLogs` desde el último cursor
   guardado hasta el bloque actual (paginado de a `RHC_BLOCKS_PER_PAGE`
   bloques — un rango grande de una vez sobre una chain de bloques de
   ~100ms puede devolver demasiados logs).
2. Timestamps de los bloques involucrados **en batch** (`eth_getBlockByNumber`
   agrupado, no uno por log — ver "Lo que se midió en vivo" más abajo, es la
   diferencia entre segundos y minutos por ciclo).
3. Para tokens sin symbol/name en el propio evento (el de Pons no los trae),
   se piden con `eth_call` a `symbol()`/`name()` del contrato — también en
   batch.
4. El quote asset se resuelve contra el registro de Stock Tokens (API oficial
   de Robinhood, cacheada).
5. `INSERT OR IGNORE` en SQLite: reprocesar el mismo token dos veces (por
   ejemplo tras un crash antes de guardar el cursor) es un no-op, nunca una
   fila duplicada.
6. El cursor avanza recién al final del ciclo — si algo falla a mitad de
   camino, el próximo ciclo retoma desde el cursor viejo, sin gaps.

**Snapshots** (cada `RHC_SNAPSHOT_INTERVAL_MIN` durante las primeras
`RHC_SNAPSHOT_YOUNG_MAX_HOURS` horas de vida del token, cada
`RHC_SNAPSHOT_INTERVAL_OLD_MIN` después): holders/tx/compradores únicos vía
`Transfer`. **`liquidity_quote` y `volume_quote_window` quedan en NULL** — ver
"Qué falta" más abajo, es un gap real y documentado, no un 0 disfrazado.

**Retiro**: tokens con más de `RHC_RETIRE_AFTER_DAYS` días salen de
`tracking_active`. El spec pide además "score bajo sostenido" — el score
llega en Fase 4, así que por ahora sólo se aplica el criterio de edad
(queda explícito en el código, no escondido).

---

## Lo que se midió en vivo (no está en ningún doc de Binance ni de nadie)

- **Un solo ciclo de descubrimiento de Pons puede traer 1000+ logs** en una
  ventana de sólo 30 minutos. Pedir el timestamp de cada uno con una llamada
  RPC separada (~300-500ms medidos por llamada) hubiera tardado varios
  MINUTOS por ciclo, con un ciclo programado cada 5 — por eso el batching de
  `eth_getBlockByNumber` y de `eth_call` no es una optimización opcional,
  es lo que hace que el servicio pueda correr en su propia cadencia.
- **El rate limit del RPC público no es por tamaño de batch, parece ser por
  cantidad de sub-llamadas en una ventana de tiempo.** Se probó reducir el
  batch a la mitad ante un 429 (asumiendo que el límite era por payload) y
  con el backoff acortado para poder iterar más rápido, TODOS los tamaños de
  batch probados (100, 50, 25) fallaron sus reintentos seguidos. Con el
  backoff normal (1s/2s/4s/8s/16s, sin acortar) un batch de 100 sub-llamadas
  sí pasaba, típicamente al segundo o tercer intento. La conclusión práctica:
  reintentar el MISMO batch con backoff exponencial completo — no partirlo
  ni acelerar el reintento.
- **Primer ciclo real capturado**: 1193 tokens nuevos en la primera pasada
  (1190 Pons + 3 Flap) sobre 18.000 bloques (~30 min), en ~100s. La cadencia
  en régimen (cada 5 min sobre bloques nuevos únicamente, no un catch-up
  histórico) es bastante más liviana.

---

## Estructura

```
radar-rhc/
├── docker-compose.yml     proyecto propio (name: radar-rhc), red y volumen propios
├── Dockerfile
├── requirements.txt
├── test_onchain.py        decodificación de logs, sin red (fija los topic0 verificados en Fase 0)
├── test_db.py             cursores, upsert idempotente, retiro
└── app/
    ├── main.py             FastAPI + APScheduler
    ├── config.py           TODAS las direcciones/ABIs/cadencias verificadas — nada suelto en otro lado
    ├── rpc.py              cliente RPC con backoff y batching
    ├── stock_tokens.py     registro de Stock Tokens (quote assets), cacheado
    ├── db.py               esquema SQLite + queries
    └── collectors/
        └── onchain.py      descubrimiento + snapshots
```

---

## Deploy

```bash
cd ~/radar-rhc
docker compose up -d --build
docker compose logs -f
```

Primer ciclo: arranca solo al levantar (`RHC_RUN_ON_START=1`). Para forzar
uno sin esperar al scheduler:

```bash
curl -X POST http://127.0.0.1:8090/api/collect
```

### Puertos

Ya en uso en la VM (verificado con `ss -tlnp`): 22, 53, 80, 3978, 18789,
18790, 8088, 8089. Este servicio usa **8090**, libre. Bind `127.0.0.1`
únicamente.

### Aislamiento

Proyecto de Compose propio, con su propia red y su propia SQLite
(`radar_rhc.db`, volumen `rhc-data`) — nunca comparte archivo ni volumen con
`hyperliquid-monitor`, `hyperliquid-paper-trader` ni con el stack de
OpenClaw. A diferencia de `hyperliquid-paper-trader`, este servicio no
necesita hablar con ningún otro contenedor de la VM (sólo hace requests
salientes al RPC público y a la API de Robinhood), así que usa una red
bridge normal — no hace falta `network_mode: host`.

### Variables

| Variable | Default | Para qué |
|---|---|---|
| `RHC_RPC_URL` | `https://rpc.mainnet.chain.robinhood.com` | RPC de Robinhood Chain |
| `RHC_DISCOVERY_INTERVAL_MIN` | `5` | Cadencia de descubrimiento |
| `RHC_SNAPSHOT_INTERVAL_MIN` | `15` | Cadencia de snapshot, tokens jóvenes |
| `RHC_SNAPSHOT_INTERVAL_OLD_MIN` | `360` | Cadencia de snapshot, después de 48h |
| `RHC_RETIRE_AFTER_DAYS` | `7` | Edad para salir de tracking activo |
| `RHC_BLOCKS_PER_PAGE` | `5000` | Rango de bloques por página de `eth_getLogs` |
| `RHC_RPC_MAX_RETRIES` | `5` | Reintentos ante rate limit |
| `RHC_RUN_ON_START` | `1` | Ciclo al arrancar |

---

## Pruebas

```bash
docker cp test_onchain.py test_db.py radar-rhc:/srv/
docker exec -w /srv radar-rhc python3 test_onchain.py
docker exec -w /srv radar-rhc python3 test_db.py
```

`test_onchain.py` fija los topic0 verificados en Fase 0 contra logs reales —
si algún día cambian solos (no deberían, son inmutables una vez calculados),
esta prueba lo detecta antes que un despliegue silencioso.

---

## API (parcial — Fase 5 agrega el resto)

| Endpoint | Qué devuelve |
|---|---|
| `GET /api/health` | Últimas corridas, conteo de tokens, config vigente |
| `POST /api/collect` | Dispara un ciclo de descubrimiento a mano |
| `POST /api/snapshot-now` | Dispara un ciclo de snapshots a mano |

---

## Qué falta (fases futuras, ninguna inventada para "completar" esto)

1. **`liquidity_quote` real.** Pons gradúa a Uniswap v4 con un hook propio;
   antes de graduar vive en una curva de bonding cuyo ABI no está verificado
   todavía. Ninguno de los dos se lee hoy — el campo queda NULL a propósito
   en vez de simular un número.
2. **Long.xyz y Bankr.** Ver discovery doc — factory no encontrado (Long.xyz)
   y arquitectura distinta a la asumida (Bankr rutea por Uniswap v4 directo).
3. **Retención de 30 días** (colapsar `rhc_snapshots` viejos a
   `rhc_snapshots_daily`): la tabla existe, la tarea de compactación no —
   no tiene sentido antes de que haya datos con esa antigüedad.
4. **Fases 3 (social), 4 (scoring), 5 (API completa), 6 (alertas) y 7
   (frontend)** del pedido original, todas pendientes.
5. **Símbolo/nombre que quedan en `NULL` si el batch de `eth_call` agota sus
   reintentos** (pasa bajo carga sostenida del RPC — se midió en vivo
   probando este mismo servicio). Hoy no hay reintento posterior: un token
   así se descubre igual (con la dirección, el quote asset, todo lo demás),
   pero symbol/name quedan vacíos para siempre salvo que se agregue un paso
   de "backfill de metadata faltante" aparte del descubrimiento. No se
   implementó todavía porque no es parte de lo que pidió esta fase — queda
   anotado para no perderlo de vista.
