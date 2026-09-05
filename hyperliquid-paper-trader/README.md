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
| `GET /api/summary` | Agregado: abiertas, cerradas, PnL total, PnL promedio, win rate |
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
