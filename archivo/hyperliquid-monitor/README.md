# Hyperliquid Monitor

Recolector horario de funding, open interest y volumen de la API pública de
Hyperliquid, con dashboard. **Sólo lectura: no ejecuta órdenes ni tiene claves
de ningún tipo.**

Esto es el **paso 1 de 2**: juntar la serie histórica. El paso 2 —medir si el
score tiene edge contra la tasa base— todavía no está hecho, y hasta que lo
esté ninguno de los números de acá está validado como señal.

---

## Qué hace cada hora

1. `POST /info {"type":"metaAndAssetCtxs"}` → funding, open interest, volumen
   24h y precios de los ~177 activos vivos, en **un solo request**.
2. `POST /info {"type":"predictedFundings"}` → el funding del mismo activo en
   Hyperliquid, Binance y Bybit. Un request para todos.
3. `POST /info {"type":"candleSnapshot"}` → vela de 1h, sólo para los activos
   que superan el piso de volumen (default $1M/día ⇒ 64 activos, el **99,5%
   del volumen del exchange**). Es 1 request por activo, de ahí el filtro.
4. Calcula el divergence score y las anomalías de volumen.
5. Guarda todo en SQLite, **una fila por (ciclo, activo)**. Nada se
   sobreescribe: la serie completa es el insumo del backtest.

Un ciclo completo tarda ~30 s.

---

## El proxy de divergencia: qué es y qué NO es

### El problema

La pregunta que se quiere responder es *"¿qué lado está amontonado?"* — idealmente
comparando el posicionamiento de cuentas grandes contra el del retail. **Esa
data no existe públicamente en Hyperliquid.** Se verificó:

| Endpoint | Resultado |
|---|---|
| `clearinghouseState` | Exige una `user` address. Es el estado de **una** cuenta, no un agregado. Sin address devuelve `Failed to deserialize the JSON body`. |
| `metaAndAssetCtxs` | Da agregados del mercado, pero **sin desglose por cohorte**. |

No hay endpoint público de posicionamiento por tipo de trader. Cualquier cosa
que se afirme sobre "smart money vs retail" en Hyperliquid usando sólo la API
pública es una inferencia, no un dato.

### El proxy que se usa

**Funding anormalmente alto para el propio activo ⇒ un lado está pagando de más
por mantener su posición ⇒ ese lado está amontonado.**

```
funding_z = (funding_actual − media_7d) / desvío_7d
oi_z      = (oi_actual      − media_7d) / desvío_7d

score = tanh( (0.7·funding_z + 0.3·confirmación_oi) / 2 )
```

- **`score > 0`** → funding alto para su norma → **longs amontonados**
  (lectura contraria: bajista).
- **`score < 0`** → funding bajo o negativo → **shorts amontonados**
  (lectura contraria: alcista).
- El OI **sólo amplifica** cuando está por encima de su media. Un OI bajo no
  invierte la señal del funding: sólo no la confirma. El OI no tiene dirección
  propia, únicamente dice cuánto apalancamiento hay.

El umbral de alerta **±0.6 equivale a z ≈ 1.4 desvíos** — `tanh(1.4/2) = 0.60`.
Hay una prueba que fija esa correspondencia, así que cambiar `Z_SCALE` sin
querer no puede mover la sensibilidad de las alertas en silencio.

### Limitaciones (leer antes de usar el número para algo)

1. **Sin calibrar.** Los pesos 0.7/0.3, el divisor 2.0 y el umbral 0.6 son
   puntos de partida razonables, **no resultados de un backtest**. Nadie midió
   si un score de +0.8 predice algo. Mismo estatus que un coeficiente "de la
   literatura" sin ajustar a este mercado.

2. **Compara el activo contra sí mismo, no contra el mercado.** Si sube el
   funding de *todo* el mercado, todos los scores se mueven juntos y el score
   no distingue "este activo está raro" de "hoy está raro el mercado". El
   *spread vs CEX* (abajo) sí lo distingue, en parte.

3. **Necesita 7 días para estar completo.** Con menos de 24 ciclos el score es
   `null` (**no 0** — un 0 se leería como "no hay divergencia", que es una
   afirmación que con n=3 no se puede hacer). Entre 24 y 120 ciclos sale
   marcado como `provisional`. El dashboard muestra el progreso.

4. **Activos con funding casi constante generan z-scores enormes por cambios
   absolutos irrelevantes.** Es consecuencia directa de estandarizar: si el
   desvío de 7 días es diminuto, cualquier movimiento son "muchos desvíos".
   Afecta sobre todo a los ilíquidos. Hay una prueba que documenta el
   comportamiento. Si el desvío es exactamente 0, el score es `null` en vez de
   infinito. **Mitigación práctica: filtrar por volumen en el dashboard.**

5. **No distingue causa.** Un funding alto puede ser posicionamiento
   amontonado, o simplemente el costo de mantener un basis trade delta-neutral
   — que no es direccional en absoluto.

### Señal complementaria: spread vs CEX

`predictedFundings` da el funding del mismo activo en Hyperliquid, Binance y
Bybit. La diferencia (columna **vs CEX**) es lo más parecido a posicionamiento
diferencial que expone la API pública: si en Hyperliquid se paga mucho más que
en los centralizados, hay algo específico de ese libro, no del mercado entero.

**Trampa evitada:** Hyperliquid cobra funding **cada 1 hora**, Binance y Bybit
cada 4 u 8. Comparar las tasas crudas es un error de factor 4 a 8. Todas se
normalizan a *por hora* usando el `fundingIntervalHours` que viene en la misma
respuesta.

---

## Anomalías de volumen

Una hora cerrada cuyo volumen notional sea **≥ 3×** el promedio horario de las
últimas 24 h (`dayNtlVlm / 24`).

Detalles que importan:

- Se usa la **penúltima** vela, no la última: la última está en formación y
  compararla contra horas completas daría falsas anomalías hacia abajo todo
  el tiempo.
- Se verificó que `dayNtlVlm` **sí** equivale a la suma de 24 velas horarias
  (medido: 0.92–0.96× en BTC/ETH/SOL), así que el denominador es correcto.
- La ventana de 24 h **incluye** la hora que se evalúa, así que el ratio está
  sesgado ~4% hacia abajo. No cambia ninguna decisión con umbral 3×.
- **En movimientos de mercado amplios se activa en muchos activos a la vez.**
  Observado el 2026-09-03: 24 de 64 activos marcaron anomalía en la misma
  hora, junto con un +4,9% de BTC. No era un bug — era el mercado. Como señal
  *idiosincrática* pierde valor en esos momentos; una medida transversal
  (activo contra el resto del mercado) lo aislaría mejor. Pendiente para la
  fase 2.

---

## Retorno forward: ¿el score predijo algo?

Para cada snapshot con score, qué hizo el precio **+1h, +4h y +24h** después.
Es el insumo del backtest, **no el backtest**: todavía no compara contra la
tasa base ni mide significancia. Sirve para mirar la relación con los ojos
antes de formalizarla.

### Los tres estados (no dos)

Una celda sin número puede significar cosas distintas, y colapsarlas sería
mentir:

| Estado | Qué pasó | ¿Se resuelve solo? |
|---|---|---|
| **ok** | Hay precio en el horizonte | — |
| **pending** | El horizonte **todavía no transcurrió** | **Sí**, con el tiempo |
| **missing** | El horizonte ya pasó y **no hay snapshot** dentro de ±10 min (colector caído) | **No, nunca** |

Mostrar `missing` como `pending` deja esperando un dato que no va a llegar.
Mostrar cualquiera de los dos como `0` es peor: **0 es un retorno válido** y
afirmaría "el precio no se movió" cuando en realidad no sabemos qué hizo.
Además, así no se pueden promediar por accidente.

El dashboard los distingue visualmente (`pending` gris, `missing` ámbar, ambos
en itálica para que no se confundan con un número) y el endpoint trae un
`tally` con cuántas celdas cayó en cada estado por horizonte.

### Sin look-ahead

Nunca se usa un snapshot fechado después de `now`. En producción da igual —los
datos sólo existen a medida que pasa el tiempo— pero `now` es inyectable, y si
alguien usa este módulo para reconstruir *"qué se veía en el momento X"*, tomar
un precio posterior a X sería **look-ahead bias**: el error que invalida un
backtest entero sin dar ningún síntoma. Hay un test que lo fija.

### Detalles de implementación

- **Tolerancia ±10 min** alrededor del horizonte exacto: tolera la deriva
  normal del scheduler (un ciclo tarda ~30 s) sin llegar a agarrar la hora de
  al lado. Si el contenedor se reinicia, el horario del ciclo se corre y la
  tolerancia puede quedar corta — subir `TOLERANCE_MIN` si aparecen muchos
  `missing` sin caídas reales del colector.
- **El match "más cercano" se hace en Python, no en SQL.** No es preferencia:
  SQLite **no admite referencias correlacionadas al query externo dentro del
  `ORDER BY` de un subquery** (verificado en 3.46.1 — devuelve
  `no such column: s.ts`). Las alternativas en SQL puro (window functions con
  un CTE por horizonte) quedan bastante menos legibles, y el volumen está
  acotado por el `LIMIT`. Son 2 queries en total, no N+1.
- Precio: `COALESCE(mark_px, mid_px, oracle_px)`.
- Sólo entran scores con `n_samples >= 24` (configurable con `min_samples`).

### Dónde se ve

La tabla vive en **dos lugares**, a propósito:

1. **Liquidation Terminal → `Quant & Validación → Retorno forward`**
   (`http://172.29.28.8/quant/`). Es la vista principal: React, con el design
   system del terminal. nginx proxea `/api/hl/*` a este servicio en
   `127.0.0.1:8088`, así que el navegador habla con un solo origen y no hace
   falta CORS. Sólo se expone `/api/` — el dashboard propio del servicio
   **no** se publica ahí.

2. **Dashboard propio del servicio** (`127.0.0.1:8088`, sólo por túnel SSH o
   Tailscale). Sigue existiendo porque es autocontenido: si el terminal está
   caído o se rehace el front, este no depende de nada externo.

El módulo va como quinta sección del sidebar y no dentro de "Derivatives"
porque responde una pregunta de otra naturaleza: las otras cuatro **muestran
el mercado**, esta **mide si nuestras propias señales sirven**.

### Cuándo se va a poblar

Vacío hasta que haya historia:

1. **~24 h** desde el primer ciclo → aparecen los primeros scores.
2. **+1h / +4h** → se resuelven a la hora / a las 4 horas de cada score.
3. **+24h** → un día después de cada score.

O sea: la tabla empieza a tener filas mañana, y las columnas se completan de
izquierda a derecha. Mientras tanto muestra un mensaje explicando por qué está
vacía, no un error.

---

## Estructura

```
hyperliquid-monitor/
├── docker-compose.yml        stack propio, aislado del de OpenClaw
├── Dockerfile                python:3.11-slim, usuario sin privilegios
├── requirements.txt
├── test_scoring.py           lógica de scoring (sin red ni DB)
├── test_db.py                ventana temporal y formato de timestamp
├── test_forward_returns.py   los tres estados, huecos y look-ahead
└── app/
    ├── main.py               FastAPI + APScheduler
    ├── collector.py          el ciclo horario
    ├── hyperliquid.py        cliente de la API
    ├── scoring.py            score y anomalías
    ├── forward_returns.py    retorno a +1h/+4h/+24h y sus tres estados
    ├── db.py                 esquema y consultas SQLite
    ├── config.py             variables de entorno
    └── static/index.html     dashboard (Chart.js por CDN, sin build)
```

---

## Deploy

El servicio corre en su **propio proyecto de Compose** (`name:
hyperliquid-monitor`), con su red y su volumen. No comparte nada con
`/home/ubuntu/openclaw/docker-compose.yml`: un `docker compose down` acá no
puede tocar los bots.

```bash
cd ~/hyperliquid-monitor
docker compose up -d --build
docker compose logs -f
```

Primer ciclo: arranca solo al levantar (`HLM_RUN_ON_START=1`). Para forzar uno:

```bash
curl -X POST http://127.0.0.1:8088/api/collect
```

### Puertos

Ya en uso en la VM (verificado con `ss -tlnp`): **22, 53, 80, 3978, 18789,
18790**. Este servicio usa **8088**, libre.

El bind es **`127.0.0.1:8088`**, no `0.0.0.0`. El dashboard **no** queda
expuesto en la LAN ni en internet, ni siquiera si la VM tuviera IP pública.

### Variables

| Variable | Default | Para qué |
|---|---|---|
| `HLM_PORT` | `8088` | Puerto en el host (siempre sobre loopback) |
| `HLM_POLL_MINUTES` | `60` | Frecuencia del ciclo |
| `HLM_CANDLE_VOLUME_FLOOR_USD` | `1000000` | Piso para pedir vela horaria |
| `HLM_CANDLE_DELAY_S` | `0.15` | Pausa entre velas |
| `HLM_RUN_ON_START` | `1` | Ciclo al arrancar |

---

## Acceso remoto por Tailscale

> **Importante:** en esta VM **Tailscale no está instalado** (verificado el
> 2026-09-03: `which tailscale` no devuelve nada). Hoy se accede por SSH sobre
> la red interna de Multipass/Hyper-V (`172.29.28.8`). Los pasos de abajo la
> dejan lista; si preferís no instalarla, saltá a *Alternativa sin Tailscale*.

### 1. Instalar y unir a la tailnet

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up --hostname=hl-monitor
```

### 2. Publicar el dashboard sólo dentro de la tailnet

`tailscale serve` toma el puerto de loopback y lo expone **únicamente** a los
dispositivos de tu tailnet, con HTTPS y certificado propio. No abre ningún
puerto al exterior:

```bash
sudo tailscale serve --bg 8088
sudo tailscale serve status
```

Desde cualquier equipo de la tailnet:

```
https://hl-monitor.<tu-tailnet>.ts.net/
```

**No usar `tailscale funnel`**: eso sí publica en internet, que es exactamente
lo que se quiere evitar.

### 3. Verificar que no quedó expuesto

```bash
sudo ss -tlnp | grep 8088     # debe decir 127.0.0.1:8088, nunca 0.0.0.0:8088
```

### Alternativa sin Tailscale (túnel SSH)

Funciona hoy mismo, sin instalar nada:

```bash
ssh -L 8088:127.0.0.1:8088 ubuntu@172.29.28.8
# y abrir http://localhost:8088 en el navegador local
```

---

## API

| Endpoint | Qué devuelve |
|---|---|
| `GET /` | Dashboard |
| `GET /api/health` | Última corrida, cuántos ciclos hay, config vigente |
| `GET /api/snapshots` | Último ciclo ordenado por \|score\|. Filtros: `limit`, `min_volume_usd`, `only_scored` |
| `GET /api/series/{coin}` | Serie histórica de un activo. `hours` (default 168) |
| `GET /api/forward-returns` | Retorno a +1h/+4h/+24h por snapshot con score, con `state` explícito por celda. Filtros: `coin`, `hours`, `limit`, `min_samples` |
| `GET /api/runs` | Bitácora de corridas — distingue "nunca corrió" de "corrió y falló" |
| `POST /api/collect` | Dispara un ciclo a mano |

---

## Base de datos

SQLite en el volumen nombrado `hlm-data` (sobrevive a `down` y a rebuilds).

| Tabla | Contenido |
|---|---|
| `snapshots` | Una fila por (ciclo, activo). Crudo de la API **y** derivados, para poder recalcular scores con otra fórmula sin volver a pedir nada. |
| `venue_funding` | Funding por venue, normalizado a por-hora. |
| `runs` | Bitácora: ok/error, duración, cantidad de activos y velas. |

**Formato del timestamp: `YYYY-MM-DD HH:MM:SS`, siempre UTC.** No es ISO 8601 a
propósito, y no es cosmético: las consultas comparan contra `datetime('now',
'-168 hours')`, que devuelve ese formato. Con ISO (`...T10:00:00+00:00`), la
`T` ordena **después** del espacio en la comparación de texto de SQLite, y
cualquier fila del mismo día pasaba el filtro aunque fuera anterior al corte —
metía hasta 24 h de más en la ventana de referencia y corrompía los z-scores
sin ningún síntoma. `test_db.py` lo fija.

### Backup

Es la serie del backtest: perderla es perder semanas de recolección.

```bash
docker exec hyperliquid-monitor \
  sqlite3 /data/hyperliquid.db ".backup /tmp/b.db" \
  && docker cp hyperliquid-monitor:/tmp/b.db ./hl-$(date +%F).db
```

Crecimiento: ~177 filas/hora ≈ **1,5 M filas/año**, decenas de MB. No es un
problema en los 10 GB libres de la VM.

---

## Pruebas

Corren dentro del contenedor, que es donde están las dependencias:

```bash
for t in test_scoring.py test_db.py test_forward_returns.py; do
  docker cp $t hyperliquid-monitor:/srv/
  docker exec -w /srv hyperliquid-monitor python3 $t
done
```

Cubren los bordes donde este tipo de código falla en silencio: historia
insuficiente, desvío cero, división por cero, el signo del score (si se
invierte, invierte la lectura del mercado entera), la ventana temporal, los
huecos del colector y el look-ahead.

---

## Qué falta para la fase 2

1. **Medir el score contra la tasa base.** Con 2-4 semanas de serie: ¿un score
   >0.6 precede movimientos distintos de los que da el azar? Sin este paso, el
   número es decorativo.
2. **Calibrar** pesos, `Z_SCALE` y umbral con lo que salga de (1) — no antes.
3. **Medida transversal** que aísle lo idiosincrático de los movimientos de
   mercado amplios (limitación 2 y la de anomalías de volumen).
4. Recién después: ejecución. **Este servicio no la implementa ni la necesita.**
