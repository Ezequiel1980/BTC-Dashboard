# Trading Journal

Diario de operaciones con datos **verificados por API del exchange**. No es una
planilla donde se cargan trades a mano: las operaciones las trae el servicio
del exchange, y lo único que se escribe desde la UI son las notas.

Hoy soporta **Bitunix** (futuros perpetuos).

---

## La idea de fondo

Un journal sirve si los números no se pueden maquillar. Por eso hay dos
universos separados, y están separados también en la base:

| | `journal_trades` | `journal_notes` |
|---|---|---|
| Quién lo escribe | el sync, desde el exchange | la persona, desde la UI |
| Se puede editar en la UI | **no** | sí |
| Qué pasa en un resync | se actualiza | **no se toca** |

Podrían ser una sola tabla con más columnas, y sería un error: un resync
pisaría las notas, y un bug de la UI podría ensuciar el P&L que se usa para
medir. Separadas, el P&L que se muestra es siempre el del exchange y las notas
sobreviven a cualquier reimportación del historial.

El estado "pendiente de revisar" no es un flag: es *no tener fila* en
`journal_notes`. Un flag puede quedar en `1` con la nota vacía; esto no.

---

## Sólo lectura contra el exchange

El único endpoint de Bitunix que consume este servicio es el historial de
posiciones. No manda órdenes, no cancela, no mueve fondos, y no hay una sola
ruta de código que pueda hacerlo.

**La API key tiene que ser de sólo lectura.** El servicio funciona igual con
una que tenga permisos de trading, pero guardar ese permiso sin usarlo es
riesgo sin contrapartida.

---

## Métricas: dos criterios que son decisiones

**El break-even es su propia categoría.** Una operación cerrada exactamente en
cero no entra al win rate ni al profit factor, y **corta** las rachas en vez de
continuarlas. Contarla como ganadora inflaría el win rate con operaciones que
no ganaron nada.

**El calendario va en hora local, no UTC.** "Opero mal los domingos a la
noche" es una afirmación sobre la hora de quien opera. La zona se configura con
`JOURNAL_TZ` y viaja en cada respuesta para que la UI diga cuál está usando.

---

## La documentación de Bitunix miente dos veces

Las dos cosas se descubrieron conectando una cuenta real (2026-10-14), no
leyendo la doc. Si se agrega otro exchange, conviene desconfiar igual.

**1. `side` no es LONG/SHORT, es BUY/SELL.** La doc promete `LONG`/`SHORT`; la
API devolvió 25 `BUY` y 24 `SELL` sobre 49 posiciones, ni una sola como dice la
doc. El filtro de dirección devolvía cero resultados. Se normaliza en
`normalize_side()`, que acepta las dos formas.

**2. `realizedPNL` SÍ incluye las comisiones.** La doc dice textual "Realized
PnL (exclude funding fee and transaction fee)". Es falso. Verificado contra la
pantalla de detalle de una posición (BTCUSDT LONG 20x):

```
Beneficio/Pérdida Realizada           -27.46487726   <- lo que da la API
  Pérdidas y ganancias de posiciones   -9.43008
  Comisiones de negociación            18.03479726
  Tarifas de financiación               0
```

Siguiendo la doc, el módulo restaba las comisiones por segunda vez y esa
operación figuraba como **-45.50** en vez de **-27.46**. Sobre las 49
posiciones, el total daba -2477.91 cuando el real era -1548.38.

Por eso `net_pnl` es ahora `realizedPNL` tal cual, y el bruto (la línea
"Pérdidas y ganancias de posiciones cerradas") se **reconstruye** como
`realizedPNL + comisiones − funding`, que da -9.43008 exacto para el caso de
arriba. El término del funding sigue sin confirmarse contra un caso real con
funding distinto de cero: si aparece una diferencia, es ahí.

---

## Sync

Incremental, cada `JOURNAL_SYNC_MINUTES`. La primera corrida trae
`JOURNAL_BACKFILL_DAYS` hacia atrás; las siguientes arrancan en la última
operación conocida **menos dos horas**.

Ese solape no es paranoia: una posición con cierres parciales sigue cambiando
después de aparecer por primera vez (cambia `mtime`, el P&L realizado y las
fees). Pidiendo sólo lo estrictamente nuevo, esa posición quedaría congelada
con los números del primer cierre parcial. Como el upsert es por `positionId`,
reprocesar un rango ya visto no duplica: actualiza.

---

## La firma de Bitunix

Documentada acá porque es donde se pierde la tarde si se implementa de memoria:

```
digest = SHA256(nonce + timestamp + api_key + query_params + body)
sign   = SHA256(digest + secret_key)
```

`query_params` son los pares clave+valor **concatenados**, ordenados por clave
ascendente y **sin separadores** — no es una query string: no lleva `=` ni `&`.

Las dos vueltas de SHA256 son el error típico: la primera **no** lleva el
secret y la segunda **sí**. Firmar en una sola pasada con el secret adentro
devuelve 401 sin explicar nada.

Hay un test que lo fija (`test_journal.py::test_firma`), incluido uno que
verifica que el secret participe del resultado — sin ese caso, una
implementación que ignorara el secret pasaría igual.

---

## Los trades del LIQ-Bot (referencia)

El Journal también muestra los trades cerrados del LIQ-Bot para poder revisarlos y anotarlos, en **dos cuentas
separadas**: `LIQ-Bot (Bybit demo)` (LIVE, PnL del exchange) y `LIQ-Bot (simulado)` (VIRTUAL y PAPER, PnL = R neto x
riesgo). Mezclarlos mentiría sobre qué pasó de verdad.

- **No toca al bot.** Un cron del host (`journal_feed_bot.py`, cada 5 min) copia los campos necesarios de
  `bot_trades.json` a `~/trading-journal/feed/bot_trades_feed.json`; el contenedor lo monta **de sólo lectura**
  (`/feed`) y `app/bot_import.py` lo importa. Si el cron deja de correr, la pantalla de Cuentas lo marca.
- **No contamina el Journal manual.** Sin elegir una cuenta, los trades del bot NO aparecen ni cuentan en las
  estadísticas. Se ven eligiendo su cuenta.
- **Tiene su R, no el del plan manual.** Cada trade trae su riesgo y su R neto. No pasa por la evaluación de
  disciplina (1R = 200 USDT, 1,2R de pérdida máxima, R:R 3, 2 h): un -1,28R por comisiones es normal en el bot.
- **Telegram no se toca.** `bot_import.py` no usa `alertas.py` y cada trade importado queda registrado como "ya
  avisado": el Journal no puede mandar un mensaje por un trade del bot.
- El stop y el objetivo del bot se muestran como plan del trade, pero no cuentan como "revisado": el trade sigue
  pendiente hasta que lo anotes.

## La clave que cifra las credenciales

Las credenciales cargadas desde la pantalla de Cuentas se guardan cifradas. La clave maestra es `JOURNAL_SECRET_KEY`,
que vive en el `.env` del host (`~/trading-journal/.env`, permisos 600), **fuera del volumen de datos**: quien se lleve el
volumen o un backup de la base no se lleva la clave.

- **Si se pierde esa variable** (o cambia), las credenciales de la base quedan ilegibles: la pantalla de Cuentas lo
  marca y hay que volver a cargarlas. **Guardá una copia de la clave fuera de la VM** (administrador de contraseñas).
  Sin variable definida, el servicio cae a `journal.key`, el archivo viejo del volumen, que ya no abre nada nuevo.
- **Migración (2026-11-21):** `python -m app.migrar_clave` re-cifró las credenciales de `journal.key` a la variable, todo o
  nada y verificado, y NO borró `journal.key` (los backups de antes de esa fecha sólo se leen con ella). `--simular`
  muestra qué haría sin escribir.
- **Para cambiar la clave a futuro:** poner la nueva en el `.env`, detener el servicio y correr
  `docker compose run --rm --no-deps trading-journal python -m app.migrar_clave` con la clave VIEJA disponible en
  `journal.key` (si ya no está, hay que volver a cargar las credenciales).

## Configuración

| Variable | Default | Para qué |
|---|---|---|
| `JOURNAL_BITUNIX_API_KEY` | — | API key **de sólo lectura** |
| `JOURNAL_BITUNIX_SECRET_KEY` | — | secret de esa key |
| `JOURNAL_BITUNIX_LABEL` | `Bitunix` | nombre de la cuenta en la UI |
| `JOURNAL_SYNC_MINUTES` | `10` | cada cuánto sincroniza |
| `JOURNAL_BACKFILL_DAYS` | `365` | historial de la primera corrida |
| `JOURNAL_TZ` | `Europe/Madrid` | zona de calendario y cortes por hora |
| `JOURNAL_DB_PATH` | `/data/journal.db` | SQLite propia |

Sin credenciales el servicio **arranca igual** y sirve lo que tenga: es el
estado normal mientras no haya cuenta conectada, no un error. La UI lo dice con
las instrucciones a mano en vez de mostrar una grilla de ceros.

---

## API

| Método | Ruta | Qué hace |
|---|---|---|
| GET | `/api/health` | estado, cuentas, si hay credenciales |
| GET | `/api/trades` | operaciones + anotaciones, con todos los filtros |
| GET | `/api/summary` | el panel de métricas completo |
| GET | `/api/filters` | valores ya usados, para poblar los selectores |
| PATCH | `/api/trades/{id}` | guarda la anotación (vaciarla la vuelve pendiente) |
| POST | `/api/sync` | sync manual, para no esperar al scheduler |

En producción nginx proxea `/api/journal/*` → `127.0.0.1:8091/api/*`.

---

## Deploy

```bash
cd ~/trading-journal
cp .env.example .env     # y cargar las credenciales
docker compose up -d --build
docker compose logs -f
```

### Puertos

Ya en uso en la VM: 22, 53, 80, 3978, 18789, 18790, 8088
(`hyperliquid-monitor`), 8089 (`hyperliquid-paper-trader`), 8090
(`hyperliquid-whale-tracker`). Este servicio usa **8091**. Bind `127.0.0.1`
únicamente: al exterior sólo se llega por el proxy de nginx.

### Aislamiento

Proyecto de Compose propio, con su propia red y su propia SQLite
(`journal.db`, volumen `journal-data`) — nunca comparte archivo ni volumen con
ningún otro módulo del repo.

---

## Tests

```bash
python test_journal.py
```

Más de 70 verificaciones sin red y sin credenciales: firma, normalización de la
respuesta de Bitunix, métricas (incluido el trato del break-even), zona
horaria, base de datos y API.

Los fixtures tienen la forma exacta de la respuesta de
`get_history_positions` (números como string, `ctime`/`mtime` en epoch ms).
Mientras no haya una cuenta conectada, esto es lo único que puede demostrar que
el adaptador normaliza bien.

---

## Estructura

```
trading-journal/
├── app/
│   ├── config.py     variables de entorno
│   ├── db.py         SQLite: las dos tablas y por qué están separadas
│   ├── bitunix.py    cliente firmado + normalización (sólo lectura)
│   ├── sync.py       sincronización incremental con solape
│   ├── metrics.py    todo el panel de resumen
│   └── main.py       FastAPI + APScheduler
└── test_journal.py
```


---

## Quién puede llegar al servicio

El Journal **no tiene login**: lo protege estar en una red privada. Hay tres capas, de afuera hacia adentro:

1. **nginx** (`/api/journal/`): sólo atiende IP de loopback y de redes privadas (10/8, 172.16/12, 192.168/16, 100.64/10 de
   Tailscale, fc00::/7). Desde una IP pública da 403. El contenedor además sólo escucha en `127.0.0.1:8091`.
2. **Host conocido** (`host_permitido` en `app/main.py`): el servicio rechaza (403) cualquier petición, de lectura o de
   escritura, cuyo `Host` no sea una IP, `localhost` u `openclaw-vm2`. Es la defensa contra *DNS rebinding*: sin ella, una página
   ajena podía hacer que su dominio apuntara a la VM y entonces `Origin` y `Host` coincidían, así que la escritura pasaba y los
   datos se podían leer. Si abrís el Journal por otro nombre, agregalo en `~/trading-journal/.env`:
   `JOURNAL_ALLOWED_HOSTS=nombre1,nombre2` y `docker compose up -d`.
3. **Mismo origen** (`solo_mismo_origen`): toda escritura tiene que traer un `Origin` igual al `Host`.

Qué NO es: autenticación. Quien esté dentro de la red privada y use un navegador normal puede leer y anotar.
