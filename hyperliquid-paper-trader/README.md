# Hyperliquid Paper Trader

Simulador de trades sobre el *divergence score* de [`hyperliquid-monitor`](../hyperliquid-monitor/README.md).
**Sin dinero real: no tiene ninguna clave de Hyperliquid, no firma órdenes, no
puede tocar fondos de ningún tipo.** Registra qué hubiera pasado si se operara
la señal con una regla fija, para juntar evidencia de si esa señal sirve para
algo antes de arriesgar plata real.

---

## Por qué existe (y por qué no ejecuta órdenes)

El README de `hyperliquid-monitor` es explícito: el *divergence score*
**todavía no está validado contra la tasa base** — hacen falta 2-4 semanas de
serie para responder *"¿un score >0.6 precede movimientos distintos de los
que da el azar?"*. Sin ese paso, el número es decorativo, y ese mismo README
cierra con: *"Recién después: ejecución. Este servicio no la implementa ni
la necesita."*

Este servicio es el paso intermedio: mientras esa validación termina de
juntar historia, un motor de reglas fijo simula qué hubiera pasado operando
la señal tal cual está hoy — así cuando la validación esté lista, ya hay
semanas de PnL simulado real para decidir con datos, no sólo con la teoría
del score.

**Ejecución real es una fase futura aparte**, que requiere su propio pedido
explícito y su propio diseño de seguridad. Ver la última sección.

---

## Qué hace cada hora

1. Para cada posición simulada **abierta**: pide la serie reciente del activo
   a `hyperliquid-monitor` (`GET /api/series/{coin}`) y busca el precio más
   cercano al horizonte de salida (+4h desde la entrada, ±10 min de
   tolerancia). Si lo encuentra, cierra la posición y calcula el PnL. Si el
   horizonte ya pasó y nunca apareció un snapshot cercano, la marca
   `expired_missing_price` — no se va a resolver sola.
2. Para los activos **sin posición abierta**: pide el último ciclo con score
   (`GET /api/snapshots?only_scored=true`) y abre una posición simulada donde
   la regla de entrada lo indique (ver abajo).
3. Guarda todo en SQLite. Nada se sobreescribe salvo la propia posición al
   cerrarse.

Un ciclo tarda unos pocos segundos (no pega a la API pública de Hyperliquid
directamente, sólo a `hyperliquid-monitor`).

---

## Estrategia v1: deliberadamente simple, sin optimizar

Calibrar antes de validar es exactamente el error que el README de
`hyperliquid-monitor` ya advierte no cometer. Esta v1 usa tal cual la lectura
que ese servicio ya documenta — nada acá se ajustó mirando resultados, porque
todavía no hay resultados que mirar.

- **Entrada:** `|score| ≥ 0.6` (mismo umbral que las alertas de
  `hyperliquid-monitor`) y al menos 24 ciclos de historia (score no nulo).
  Lectura **contraria** al score: `score > 0` (funding alto, longs
  amontonados, lectura bajista) → posición **corta**. `score < 0` → posición
  **larga**. Una posición abierta por activo a la vez — no pirámide.
- **Salida:** exactamente a las **+4h** de la entrada. Es el mismo horizonte
  que ya mide `forward_returns.py` en `hyperliquid-monitor`, a propósito: los
  resultados de acá quedan directamente comparables con esa tabla, en vez de
  ser una medida paralela con otra vara.
- **Tamaño:** notional fijo por posición (`HLPT_NOTIONAL_USD`, default $100).
  Es contabilidad de simulación para poder medir PnL relativo, no una
  decisión de riesgo real — eso es de la fase de ejecución real, si alguna
  vez se hace.

### Limitaciones de esta v1

- No tiene stop-loss ni ajusta tamaño por volatilidad. Una posición corre
  hasta las +4h pase lo que pase entremedio.
- No modela comisiones, slippage ni funding pagado/cobrado durante las 4h de
  la posición — el PnL simulado es optimista respecto de lo que daría un
  trade real.
- Una sola regla de salida (tiempo fijo). No se probó si salir antes o
  después da mejor resultado — probarlo ahora sería calibrar sin haber
  validado primero, el mismo error que este proyecto evita en todos lados.
- Hereda **todas** las limitaciones del *divergence score* documentadas en
  `hyperliquid-monitor/README.md` (proxy sin calibrar, compara el activo
  contra sí mismo no contra el mercado, no distingue causa, etc.) — este
  servicio no las resuelve, sólo mide qué tan bien o mal funcionan en la
  práctica.

---

## v2: filtros y medición honesta

### Los dos problemas que tenía la v1

Midiendo sobre 109 ciclos reales (~4.5 días, 1225 entradas):

**1. El 79% de los trades eran ruido de activos ilíquidos.** Entraban desde
monedas de $24k/día hasta BTC, con scores igual de extremos (0.7-0.9) en todos.
Retorno a +4h por bucket, contra la tasa base:

| bucket vol/día | trades | estrategia | always-long | t |
|---|---|---|---|---|
| <$1M | 509 | −0.065% | +0.191% | −0.67 |
| $1-10M | 420 | −0.068% | +0.125% | −0.47 |
| $10-100M | 208 | −0.511% | +0.631% | −1.74 |
| >$100M | 37 | +0.888% | −0.788% | +1.62 |

**2. Y el resultado estaba confundido con la dirección del mercado.** La columna
`always-long` es casi el espejo exacto de la estrategia: el 82% de las entradas
en activos líquidos fueron short y el mercado bajó en esa ventana. El "+0.888%"
del bucket grande era *"estuvimos short y el mercado cayó"*, no evidencia de que
el score eligiera nada.

Además, con mediana de **14 entradas por ciclo**, esos 1225 "trades" eran
muchísimas menos observaciones independientes de lo que sugiere el número.

### Filtros: mecanismo, no ajuste

Ninguno de los dos umbrales se eligió mirando qué maximiza el PnL — eso sería
ajustar a ruido. Cada uno ataca una patología estructural:

| Filtro | Por qué | Efecto medido |
|---|---|---|
| **Volumen ≥ $10M/día** | En un libro fino el funding no está arbitrado: su z-score mide ruido, no posicionamiento | 135 → 30 activos; entradas por ciclo de mediana 14 → 3 (máx 30 → 7) |
| **Desviación de funding ≥ 10% anualizado** | Guard contra el denominador ~0 del z-score | Recorta sólo un 5% más, pero ataca justo lo que el volumen no ve |

El segundo hace falta porque **el piso de volumen NO alcanza**: XRP tiene 0.05%
de desvío anualizado en su funding, DOGE 0.57%, ETH 0.60% — los más líquidos son
los peores. Con un denominador así, cualquier movimiento trivial da z-score
enorme (limitación #4 del README de `hyperliquid-monitor`). El filtro exige que
el funding esté *económicamente* caro, no sólo estadísticamente raro.

El clustering se arregla solo con el piso de volumen, así que **no** se agregó un
tope de entradas por ciclo: sería una perilla de más sin efecto real.

### Medición: retorno relativo al mercado + test de permutación

- **`market_relative.py`** — retorno de la posición menos la **mediana
  transversal** del universo líquido en la misma ventana. Aísla el movimiento
  propio del activo del drift general. Va en columnas aparte, sin pisar el PnL
  crudo: el crudo es lo que habría pasado en la cuenta, el relativo es lo que
  dice si la señal aportó algo. Son dos preguntas distintas.
- **`significance.py`** — test de permutación que **baraja los scores entre los
  activos DE CADA CICLO**. Eso preserva exactamente la deriva del mercado y la
  correlación transversal, así que lo único a prueba es si el score eligió bien
  qué activo y en qué dirección. Un shuffle global no controlaría el confound.
  La unidad de independencia que reporta es el **ciclo, no el trade**.

`test_significance.py` valida las tres propiedades del test: calibración (con
ruido puro da ~5% de falsos positivos, medido), potencia (detecta una señal
plantada) y **control del confound** (con todo short + deriva fuerte, el retorno
observado sale muy positivo pero el test correctamente NO lo llama
significativo). Sin esa tercera prueba no habría forma de saber que el test hace
lo que dice.

### Hallazgo del primer barrido — leer con cuidado

Corriendo `/api/backtest` sobre la historia guardada (12 combinaciones de
umbral × volumen × horizonte), **las 12 dieron retorno negativo**, y varias
sobrevivieron la corrección de Bonferroni (p = 0.002 contra un umbral exigido de
0.00417). Con el filtro de $10M el efecto se hace *más* fuerte, no más débil
(−0.663% a 4h vs −0.230% sin filtrar), lo cual valida que el filtro concentra
señal en vez de diluirla.

Interpretación literal: en esta ventana, la lectura **contraria** al score fue
sistemáticamente perdedora — los activos con funding anormalmente alto tendieron
a seguir subiendo, no a revertir. Sería momentum, no reversión a la media.

**Por qué NO se invirtió la estrategia:** son ~5 días y un solo régimen de
mercado. Dar vuelta la hipótesis central porque el backtest de una semana lo
sugiere es exactamente el error que este proyecto viene evitando; el filtro de
volumen se cambió por mecanismo, no por resultado, y el mismo criterio aplica
acá. Si el efecto persiste con más historia y a través de un cambio de régimen,
ahí sí hay algo que discutir.

### El barrido no elige parámetros

`/api/backtest` devuelve un ranking, y la tentación es tomar el de arriba. La
respuesta incluye siempre el umbral de Bonferroni y cuántos falsos positivos se
esperarían por azar: probando 12 combinaciones al 5%, se esperan ~0.6
"significativas" aunque no haya absolutamente nada. Es un **reporte para leer**,
no un optimizador — que no dé nada significativo es un resultado válido.

---

### Bug real ya pisado: `entry_ts` tiene que ser el del snapshot, no el reloj local

Primera versión de `engine.py` guardaba `entry_ts` con el reloj local del
propio servicio (`datetime.now()`) al abrir una posición. Resultado en
producción: **el 100% de las posiciones resueltas terminaron
`expired_missing_price`, cero cerraron con un precio real**, sin que
`hyperliquid-monitor` hubiera fallado ni una vez.

Causa: cada servicio corre su propio scheduler horario, anclado a cuándo
arrancó su contenedor — sus "en punto" quedan desfasados entre sí por un
corrimiento arbitrario (medido en producción: 26 minutos). El target de
salida (`entry_ts + 4h`) casi nunca cae dentro de los ±10 min de un snapshot
real de `hyperliquid-monitor`, que sí publica siempre en SU propio "en punto"
consistente. La solución: `entry_ts` toma el timestamp que ya viene en la
respuesta de `/api/snapshots` (`a["ts"]`), nunca el reloj de este proceso —
así queda anclado al mismo reloj que van a usar todas las lecturas futuras.

Toda la historia recolectada antes de este fix se borró: con esa causa, *cada
fila* estaba corrompida de la misma manera, no había nada que rescatar.

### El mismo problema, por otra puerta: la cadencia se movía en cada reinicio

Arreglado lo anterior, en producción volvieron a aparecer posiciones "sin
dato" (2026-09-08). Causa: los dos servicios usaban
`IntervalTrigger(minutes=60)`, que corre **cada hora desde que arrancó el
contenedor**, no en una hora fija del reloj. Un deploy del colector movió su
cadencia de `:14` a `:00`, y las 4 posiciones que estaban abiertas con el
horario viejo buscaron su salida a +4h en un minuto donde ya no había
snapshot: quedaron `expired_missing_price` sin que nada hubiera fallado.

Los dos servicios pasaron a `CronTrigger`: el colector en el minuto **:00**,
el paper trader en el **:05**. El desfase de 5 minutos no es cosmético —
el colector tarda ~35 s en completar su ciclo, y si ambos arrancaran juntos
este servicio leería el snapshot de la hora anterior y abriría posiciones
fechadas una hora atrás, con parte de su horizonte ya transcurrido.

Ahora la cadencia sobrevive cualquier reinicio. La lección general: **para dos
servicios que tienen que coordinarse por timestamp, el reloj de pared es el
único punto de referencia estable; "cada N minutos desde el arranque" no lo
es.**

---

## Reutilización explícita (no reinventar)

`hyperliquid-monitor/app/forward_returns.py` ya resuelve, con tests, el
problema de "encontrar el precio más cercano a un timestamp dentro de una
tolerancia" — incluyendo dos bugs reales ya pisados en ese proyecto:

1. Comparar timestamps ISO8601 contra el formato nativo de SQLite
   (`...T10:00:00+00:00` vs `... 10:00:00`) ordena mal como texto.
2. SQLite no admite referencias correlacionadas al query externo dentro del
   `ORDER BY` de un subquery.

Este servicio necesita exactamente esa misma operación para decidir el
precio de salida. Como son dos imágenes Docker independientes, no se importa
el código directo — se **porta el mismo algoritmo** en `app/pricing.py`, con
un comentario que apunta al original y a estas dos trampas, en vez de
reimplementarlo desde cero y arriesgarse a repetir los mismos bugs.

---

## Por qué `network_mode: host`

`hyperliquid-monitor` publica su puerto como `127.0.0.1:8088` **en el host**,
a propósito, para no exponerlo en la LAN (ver su README). Un contenedor en
una red bridge normal llegaría a ese puerto por la IP del gateway de Docker,
no por `127.0.0.1` — y ese bind específico rechaza cualquier conexión que no
venga literalmente de `127.0.0.1`.

La alternativa hubiera sido agregar una red de Docker compartida entre los
dos proyectos de Compose, pero eso implica editar `hyperliquid-monitor`, que
es exactamente lo que este proyecto evita (no se toca el colector, ni su
código ni su despliegue). Con `network_mode: host`, este contenedor comparte
la pila de red del host: `127.0.0.1:8088` acá adentro es el mismo
`127.0.0.1:8088` del host, sin cambiar un solo byte de la config del
colector.

Esto no afloja la seguridad de este servicio: no escucha en la red del host
de forma abierta — el propio proceso (`uvicorn`, ver `Dockerfile`) bindea
explícitamente a `127.0.0.1:8089`, nunca a `0.0.0.0`. Sigue sin tener
ninguna clave ni acceso a fondos.

---

## Estructura

```
hyperliquid-paper-trader/
├── docker-compose.yml    proyecto propio (name: hyperliquid-paper-trader), network_mode: host
├── Dockerfile            python:3.11-slim, usuario sin privilegios
├── requirements.txt
├── test_strategy.py      reglas de entrada/salida y match de precio, sin red ni DB
├── test_db.py            persistencia y agregados de summary()
└── app/
    ├── main.py            FastAPI + APScheduler
    ├── engine.py          el ciclo: cerrar lo vencido, abrir lo que corresponda
    ├── client.py          cliente HTTP delgado contra hyperliquid-monitor
    ├── strategy.py         reglas de entrada/salida v1
    ├── pricing.py          precio más cercano a un timestamp (portado, ver arriba)
    ├── db.py               esquema y consultas SQLite
    ├── config.py           variables de entorno
    └── static/index.html   dashboard (Chart.js por CDN, sin build)
```

---

## Deploy

```bash
cd ~/hyperliquid-paper-trader
docker compose up -d --build
docker compose logs -f
```

Requiere que `hyperliquid-monitor` ya esté corriendo en la misma VM (este
servicio sólo lee de ahí). Primer ciclo: arranca solo al levantar
(`HLPT_RUN_ON_START=1`). Para forzar uno:

```bash
curl -X POST http://127.0.0.1:8089/api/run
```

### Variables

| Variable | Default | Para qué |
|---|---|---|
| `HLPT_HLM_URL` | `http://127.0.0.1:8088` | Dónde está `hyperliquid-monitor` |
| `HLPT_NOTIONAL_USD` | `100` | Tamaño simulado fijo por posición |
| `HLPT_MIN_VOLUME_USD` | `10000000` | Piso de volumen 24h para entrar |
| `HLPT_MIN_FUNDING_DEV_ANN` | `10` | Desviación mínima de funding, % anualizado |
| `HLPT_POLL_MINUTES` | `60` | Frecuencia del ciclo |
| `HLPT_RUN_ON_START` | `1` | Ciclo al arrancar |

### Acceso remoto

Mismo patrón que `hyperliquid-monitor`: túnel SSH (`ssh -L
8089:127.0.0.1:8089 ubuntu@172.29.28.8`) o Tailscale si se instala. El
dashboard queda en `127.0.0.1:8089`, nunca expuesto en la LAN.

### Dónde se ve

Además del dashboard propio (`127.0.0.1:8089`), un resumen vive en
**Liquidation Terminal → `Quant & Validación`**
(`http://172.29.28.8/quant/`), en la misma página que la tabla de retorno
forward — nginx proxea `/api/hlpaper/*` a este servicio. El dashboard propio
sigue existiendo en paralelo por si el terminal está caído o se rehace el
front.

---

## API

| Endpoint | Qué devuelve |
|---|---|
| `GET /` | Dashboard |
| `GET /api/health` | Última corrida, conteo de posiciones por estado, config vigente |
| `GET /api/positions` | Posiciones, más recientes primero. Filtros: `status`, `limit` |
| `GET /api/summary` | Agregado: abiertas, cerradas, PnL total y promedio, retorno vs mercado, win rate |
| `GET /api/significance` | Test de permutación sobre las cerradas: ¿el resultado se explica por el score o por la deriva? |
| `POST /api/backtest` | Barrido sobre la historia guardada. Filtros: `thresholds`, `volumes`, `horizons`, `n_permutations` |
| `GET /api/runs` | Bitácora de corridas |
| `POST /api/run` | Dispara un ciclo a mano |

---

## Base de datos

SQLite en el volumen nombrado `hlpt-data`.

| Tabla | Contenido |
|---|---|
| `positions` | Una fila por posición simulada, con su entrada, su salida (si ya cerró) y su PnL |
| `runs` | Bitácora: ok/error, cuántas se abrieron/cerraron por ciclo |

`entry_confidence` guarda si el score era `provisional` (24-120 ciclos de
historia) u `ok` (≥120) al momento de entrar, para poder separar el análisis
después — una entrada tomada con historia todavía corta no debería pesar
igual que una tomada con la referencia ya estable.

`summary()` sólo promedia posiciones `closed`: `expired_missing_price` no es
un resultado real de la estrategia (fue un hueco del colector, no una
operación que terminó), y mezclarlo ensuciaría el número.

---

## Pruebas

```bash
docker cp test_strategy.py test_db.py hyperliquid-paper-trader:/srv/
docker exec -w /srv hyperliquid-paper-trader python3 test_strategy.py
docker exec -w /srv hyperliquid-paper-trader python3 test_db.py
```

---

## Qué hace falta para pasar a ejecución real

**Nada de esto está implementado acá.** Se enumera para que quede escrito en
un solo lugar qué falta y por qué no se hizo ahora:

1. **Que la validación contra la tasa base dé positivo** (la tarea pendiente
   de `hyperliquid-monitor`, fase 2, punto 1) — sin esto, automatizar
   ejecución sería apostar plata real a un proxy sin evidencia de que
   funcione.
2. **Semanas de resultados de este simulador** que confirmen (o no) lo que
   diga la validación anterior en un escenario más parecido a operar de
   verdad.
3. **Sub-cuenta o API-wallet de Hyperliquid aislada** del resto de los
   fondos — nunca la clave de la cuenta principal. Hyperliquid soporta
   wallets delegadas con permisos acotados exactamente para este caso.
4. **Límites duros de riesgo**: tamaño máximo de posición, pérdida diaria
   máxima, y un mecanismo de parada de emergencia que no dependa de que el
   proceso esté sano (ej. un límite que la propia cuenta de Hyperliquid
   pueda hacer cumplir, no sólo el código de este servicio).
5. Decidir si las primeras operaciones reales llevan **confirmación humana**
   antes de ejecutarse, y durante cuánto tiempo.

Ninguno de estos puntos se resuelve solo con más código de trading — son
decisiones de riesgo que hay que tomar explícitamente, no una extensión
natural de este simulador.
