# LIQ-Bot

Motor de señales y ejecución sobre el Liquidation Terminal. Opera en **Bybit**
(linear, margen aislado), y hasta nueva orden **sólo en testnet o paper**.

---

## Estado

| Fase | Qué | Estado |
|---|---|---|
| 0 | Inventario y limpieza | hecha |
| 1 | Versionado del modelo | hecha |
| 2 | Motor de señales | hecha |
| 3 | Scorecard unificado | pendiente |
| 4 | Ejecución en Bybit | pendiente — requiere aprobación explícita para mainnet |
| 5 | Observabilidad | pendiente |

---

## Cómo se arma una señal

```
niveles_del_dia_<SYM>.json   (pools medidos, del mapa — datos de Binance)
            │
            ├─ basis Binance↔Bybit en vivo  ──►  precios convertidos y
            │                                     redondeados al tickSize
            │
            ├─ gatillo confirmado con velas de BYBIT (15m)
            │
            ├─ reglas duras  ──►  rechazo con motivo
            │
            └─ confluencias  ──►  respaldo, no filtro
                        │
                        ▼
                 bot_signals.json
```

### Por qué el gatillo se confirma en Bybit

Los niveles se calculan con interés abierto y velas de **Binance**, que es de
donde salen los datos del mapa. Pero la orden va a **Bybit**. Un nivel puede
barrerse en un exchange y no en el otro; operar sobre el barrido del exchange
equivocado es operar sobre algo que no pasó.

Por eso: los niveles salen de Binance, el **gatillo** se confirma con velas de
Bybit, y todos los precios se convierten con el basis en vivo antes de emitir
la señal.

### El basis

Medido el 2026-10-15:

| símbolo | Binance | Bybit mainnet | basis |
|---|---|---|---|
| BTCUSDT | 82.152,40 | 82.154,00 | **+0,0019%** |
| ETHUSDT | 2.438,92 | 2.438,82 | −0,0041% |
| SOLUSDT | 105,41 | 105,39 | −0,0190% |
| NEARUSDT | 5,306 | 5,305 | −0,0188% |

El máximo tolerado es **0,1%**. Por encima, la señal se descarta: con un stop
de 0,8%, un basis de 0,1% ya es el 12% del riesgo, y el nivel calculado en un
exchange deja de corresponder a un nivel real en el otro.

### Datos de mercado siempre de mainnet

**El testnet de Bybit tiene su propio libro y no sigue al mercado real.**
Medido el mismo día:

| símbolo | Binance | Bybit **testnet** | basis |
|---|---|---|---|
| BTCUSDT | 82.152,40 | 81.014,70 | **−1,385%** |
| ETHUSDT | 2.438,93 | 2.388,82 | **−2,055%** |

Eso es más de diez veces el máximo tolerado: con testnet como fuente de
precios, **toda** señal se rechaza por basis y el motor no se puede probar.

Entonces: **precios y velas siempre de mainnet; sólo las órdenes van a
testnet** (`BOT_MERCADO_MAINNET=1`, el default). Además de permitir probar,
es lo correcto — una señal calculada sobre un libro ficticio no se parece a la
que se va a operar en vivo, y el scorecard mediría otra cosa.

> **Consecuencia a tener presente en testnet:** las órdenes se colocan a
> precios de mainnet sobre un libro que cotiza 1-2% distinto, así que muchas
> no se van a ejecutar nunca. Testnet sirve para validar que la orden se
> *acepta* (formato, tickSize, SL/TP adjuntos), no para medir resultados. Los
> resultados se miden en PAPER contra precios reales.

---

## Los tres entornos de Bybit

No son dos. La diferencia entre demo y testnet decide si el bot se puede
probar en serio.

| entorno | REST | libro | fondos |
|---|---|---|---|
| **mainnet** | `api.bybit.com` | real | reales |
| **demo** | `api-demo.bybit.com` | **el real de mainnet** | ficticios |
| testnet | `api-testnet.bybit.com` | propio y ficticio | ficticios |

**Testnet no sirve para probar este bot.** Su libro cotiza 1-2% distinto del
mercado (medido: BTCUSDT −1,385%, ETHUSDT −2,055%), o sea más de diez veces el
basis máximo: toda señal se rechazaría por basis y el motor nunca emitiría
una.

**Demo sí**, porque comparte el libro de mainnet: los precios son los
verdaderos y el basis es el real. Es el entorno configurado
(`BYBIT_ENV=demo`).

En los tres casos los datos públicos (velas, instrumentos, tickers) se piden a
**mainnet**: así el comportamiento no depende del entorno y no se gasta el
rate limit de la cuenta demo en velas.

### Qué soporta demo

Lo verifica `verificar_bybit.py`, que corre **antes** de escribir código de
ejecución y prueba cada capacidad que el bot necesita:

1. saldo de la Unified Trading Account;
2. fondos ficticios (`POST /v5/account/demo-apply-money`, sólo existe en demo);
3. modo de margen, apalancamiento por símbolo y tradeMode (aislado o cruzado);
4. consulta de posiciones y órdenes — la base de la reconciliación;
5. **SL y TP adjuntos en la orden de entrada**, verificando por API que
   quedaron asociados;
6. cancelación.

La orden de prueba se manda a un 30% por debajo del mercado (imposible de
ejecutar) y se cancela en el acto. En mainnet el verificador se niega a
mandarla.

Resultado del 2026-10-15, con la key cargada:

| capacidad | estado |
|---|---|
| `wallet-balance` (UNIFIED) | **sí** — 50.000 USDT, equity 184.533 USD |
| fondos ficticios (`demo-apply-money`) | no hizo falta: la cuenta viene financiada |
| consultar posiciones y órdenes | **sí** — base de la reconciliación |
| **SL y TP adjuntos en la entrada** | **sí**, y verificados por API tras crear la orden |
| cancelar orden | **sí** |
| `instruments-info` (tickSize, qtyStep) | **sí** (desde mainnet) |

La cuenta demo viene con saldo de arranque en cuatro monedas: 50.000 USDT,
50.000 USDC, 1 BTC y 1 ETH.

### Margen: el modo es a nivel CUENTA

`/v5/account/info` devuelve **`marginMode: ISOLATED_MARGIN`**, que es la
fuente válida en Unified Trading Account. **Ya está como el plan pide.**

En una primera lectura tomé el `tradeMode: 0` de la posición como "cruzado" y
reporté que había que cambiarlo. Estaba mal: en UTA ese campo está deprecado
y devuelve 0 siempre, sin significar nada. No hay nada que cambiar acá.

### Apalancamiento: fijado en 3x

`reconciliacion.configurar_apalancamiento()` lo setea por símbolo con
`POST /v5/position/set-leverage`, **sólo donde no hay posición abierta** —
cambiarlo con una posición corriendo recalcula su margen y mueve su precio de
liquidación.

Aplicado el 2026-10-15 a BTCUSDT, ETHUSDT y SOLUSDT: 3x. El código trata el
`retCode 110043` ("leverage not modified") como éxito: significa que ya
estaba en ese valor.

---

## Tamaño: independiente del saldo de la cuenta

El tamaño se calcula **siempre** con estos dos valores, nunca con el equity:

| variable | valor | qué es |
|---|---|---|
| `BOT_CAPITAL_USD` | 200 | capital de referencia |
| `BOT_RIESGO_POR_TRADE_USD` | 2 | 1R |
| `BOT_APALANCAMIENTO` | 3 | define la distancia a liquidación |

La cuenta demo tiene 184.533 USD de equity. Dimensionar con eso daría
posiciones cien veces más grandes que las reales, y el paper estaría midiendo
una estrategia que nadie va a ejecutar. Vale al revés también: el día que la
cuenta real crezca, el tamaño sube cuando se decide que suba, no porque el
saldo creció solo.

### El mínimo del exchange puede rechazar la señal

El notional sale de `riesgo / distancia_al_stop`, y después hay que redondear
a `qtyStep` **hacia abajo** — redondear hacia arriba arriesgaría más de lo
decidido. Si al redondear la cantidad cae por debajo de `minOrderQty`, la
señal **se rechaza con el motivo**, no se resuelve recortando el stop ni
aceptando el riesgo extra:

```
stop 0,7%  ->  0.003 BTC · notional 246,00 · riesgo real 1,72 USD   OK
stop 1,5%  ->  0.001 BTC · notional  82,00 · riesgo real 1,23 USD   OK
stop 3,0%  ->  RECHAZADA: el mínimo (0.001 BTC) arriesga 2,46 USD
               y el plan permite 2,00
```

## Liquidación: la segunda red

Antes de cada orden se estima el precio de liquidación y se exige que esté al
menos **3 veces más lejos que el stop**. Un stop no sirve si la liquidación
llega antes, y una liquidación cuesta la posición entera, no 1R.

Con 3x, la liquidación cae a ~32,9% del precio:

```
stop  0,7%  ->  múltiplo 47,0x   OK
stop  5,0%  ->  múltiplo  6,6x   OK
stop 12,0%  ->  múltiplo  2,7x   RECHAZA
```

Es una estimación: el margen de mantenimiento real depende del tier de
notional y el exchange lo informa recién al abrir. Para decidir si un stop
entra cómodo alcanza — la diferencia entre 0,4% y 0,5% de MMR mueve la
liquidación mucho menos que el apalancamiento.

---

## Reconciliación

Corre al arrancar y tras cada reconexión, **antes** de operar. Compara lo que
el bot cree tener contra lo que Bybit dice que hay, y busca cuatro
desacuerdos:

| tipo | qué es |
|---|---|
| `huerfana` | posición en el exchange que el bot no conoce |
| `fantasma` | posición que el bot cree abierta y no existe |
| `desajustada` | existe en los dos lados con tamaño o lado distinto |
| **`sin_proteger`** | **posición abierta sin stop loss** |

El más peligroso no es el que parece: una huérfana es incómoda pero visible.
`sin_proteger` es el que arruina una cuenta — una posición sin stop que nadie
está mirando porque el bot no la tiene en su estado. Por eso se revisa
siempre, la conozca el bot o no.

**No corrige nada por su cuenta: reporta y pausa.** Cerrar una posición que
el bot no entiende puede realizar una pérdida que iba a recuperarse, o
cancelar la cobertura de algo que estaba bien. Si no se pudo consultar el
exchange, tampoco opera: no saber qué hay abierto es razón suficiente.

### Sobre el nombre de la key

La key se llama `liq-bot-testnet` pero funciona contra `api-demo.bybit.com`,
o sea que es de **demo trading**. El nombre no determina el entorno; si
alguna vez da 10003 contra demo, probar con `BYBIT_ENV=testnet` antes de
asumir que la key está mal.

---

## Reglas duras

Lo que no las pasa, no se opera. Están todas en `signals/reglas.py`.

| Regla | Umbral | Variable |
|---|---|---|
| R:R mínimo al T1 | 3,0 | `BOT_MIN_RR` |
| Entrada colocable | límite o stop a precio fijo | — |
| Basis máximo | 0,1% | — |
| Nivel medido | sólo ΔOI real, nunca estimado | — |
| BTC no en contra (alts) | sesgo 4h | — |
| Sin entradas nuevas | 17:00–21:00 ART | `BOT_VETO_DESDE/HASTA` |
| Máx. correlacionadas | 2 por grupo y dirección | `BOT_MAX_CORRELACIONADAS` |

Se evalúan **todas**, no se corta en la primera que falla: el log tiene que
poder decir "falló por tres motivos", no sólo por el primero. Si no, cada
arreglo destapa un rechazo nuevo.

### Confluencias ≠ filtros

Pared del libro, consenso de ballenas y divergence score **no bloquean**:
suman respaldo y se guardan para medir después si sirvieron. Convertir una
confluencia en filtro recorta la muestra sin evidencia de que mejore nada, y
con n efectivo de 13 recortar la muestra es lo último que conviene.

---

## Liquidaciones: las tres fuentes

| fuente | entrega | detalle |
|---|---|---|
| **OKX** `liquidation-orders` | sí | canal agregado de todos los SWAP; se filtra por símbolo |
| **Bybit** `allLiquidation.<SYM>` | sí | un topic por símbolo; **requiere ping cada 20 s** |
| Binance `@forceOrder` | no | 0 eventos, también en el agregado del mercado entero |

### Bybit: cómo se llegó acá

Dos pruebas iniciales de 65 y 90 segundos dieron **cero eventos**, y la
conclusión fue que el stream estaba mudo. **Estaba mal.** Con 10 minutos
llegaron 14 eventos (9 BTCUSDT, 4 ETHUSDT, 1 SOLUSDT): aproximadamente uno por
minuto en BTC, así que una ventana de un minuto podía caer perfectamente en un
hueco.

Payload y respuesta, documentados porque costó llegar:

```
->  {"op":"subscribe","args":["allLiquidation.BTCUSDT", ...]}
<-  {"success":true,"ret_msg":"","conn_id":"db293t3h7csfeki7llu0-32hq9","op":"subscribe"}
<-  {"T":1792087834746,"s":"BTCUSDT","S":"Buy","v":"0.056","p":"81935.70"}
```

`S` es la dirección de la **posición liquidada**, no la de la orden: `Buy`
significa que se liquidó un largo. Verificado con los datos: los eventos
llegaron con el precio cayendo (81.935 → 81.921) y todos marcados `Buy`, que
es lo que pasa cuando una caída barre longs.

Sin el ping cada 20 segundos el servidor corta la conexión y el stream queda
mudo sin avisar — probablemente la otra mitad de por qué las pruebas cortas
daban cero.

---

## Resiliencia: la IP es dinámica

La VM sale por una IP **residencial de Telecentro** (186.22.17.13 al
2026-10-15, Buenos Aires). Bybit exige whitelist de IP por API key, así que un
reinicio del router puede dejar las credenciales vivas y la IP rechazada. El
síntoma es un 401 que parece problema de credenciales.

`signals/salud.py` revisa cada 60 segundos:

1. IP pública actual contra `BYBIT_IP_WHITELIST`;
2. auth real contra Bybit (`GET /v5/account/wallet-balance` firmado);
3. latencia;
4. frescura de los feeds que alimentan las señales.

**Si algo falla, se pausan las entradas nuevas y se avisa con la IP nueva.**
Las posiciones abiertas **no se tocan**: tienen SL y TP nativos en el
exchange, así que siguen protegidas sin que el bot intervenga. Cerrarlas
porque se cayó un feed sería convertir un problema de conectividad en una
pérdida realizada.

Bybit devuelve `retCode 10010` cuando la IP no está permitida, y el health
check lo traduce a texto en vez de mostrar el código.

---

## Migrar a una VPS con IP fija

**Esto hay que decidirlo antes del live.** Con IP dinámica, cada cambio del
router pausa el bot hasta que alguien actualice la whitelist a mano — algo que
puede pasar a las tres de la mañana con posiciones abiertas.

### Qué se mueve

Sólo el bot. El terminal (nginx, collectors, journal) puede quedarse en la VM:
no necesita IP fija porque no autentica contra ningún exchange.

```
VPS (IP fija)                        openclaw-vm2 (sigue igual)
├── signals/                         ├── collector.py
├── execution/        (Fase 4)       ├── liq_heatmap.py
├── bot_signals.py                   ├── niveles_del_dia.py
└── .env (credenciales)              └── nginx + páginas
         │                                    │
         └──── lee /api/niveles-del-dia ──────┘
```

El bot consume los niveles por HTTP desde el terminal, que es como ya los
consume el front. No hace falta mover ningún collector.

### Pasos

1. **VPS**: cualquiera con IP fija (Hetzner, DigitalOcean, Vultr). 2 vCPU y
   2 GB sobran; el motor tarda 6 segundos por corrida.
2. **Instalar**: Python 3.11+, `requirements.txt`, y copiar `signals/`,
   `execution/` y `bot_signals.py`.
3. **Variables**: `LIQ_NIVELES_URL=http://<ip-vm>/api` para que lea los
   niveles por HTTP en vez de por disco, más las credenciales de Bybit.
4. **Whitelist**: cargar la IP fija de la VPS en la API key.
5. **Firewall en la VM**: permitir sólo la IP de la VPS en el puerto 80, o
   exponer los `/api/niveles-del-dia-*` con un token.
6. **Cron en la VPS**: `*/15` para el motor, `* * * * *` para el health check.
7. **Apagar el cron del bot en la VM** para que no corran los dos.

### Lo que queda pendiente de decidir

- Si la VPS también corre los collectors (más independiente, pero duplica el
  consumo de las APIs y puede chocar con rate limits).
- Si el terminal se expone a internet o la VPS entra por VPN/túnel.

---

## Archivos

| Qué | Dónde |
|---|---|
| Contrato de señal | `signals/modelo.py` |
| Bybit: precios, velas, ticks, basis | `signals/bybit.py` |
| Setups A y B | `signals/setups.py` |
| Reglas duras | `signals/reglas.py` |
| Régimen y confluencias | `signals/contexto.py` |
| Health check | `signals/salud.py` |
| Orquestación | `signals/motor.py` |
| Punto de entrada | `bot_signals.py` |

### Salidas

| Archivo | Qué |
|---|---|
| `bot_signals.json` | señales válidas y rechazadas de la última corrida |
| `bot_decisiones.jsonl` | log histórico de decisiones, con motivos |
| `bot_salud.json` | último health check |

---

## Correr a mano

```bash
cd ~/liq-collector
./venv/bin/python3 bot_signals.py                      # universo completo
./venv/bin/python3 bot_signals.py --symbols BTCUSDT    # uno solo
./venv/bin/python3 bot_signals.py --saltear-horario    # fuera de la ventana
```

---

## La sombra: los otros diez símbolos, sin dinero (Fase 9)

El bot real opera BTC y ETH. Para medir sobre una muestra más grande qué habría
pasado con los otros diez símbolos del mapa existe una **instancia de sombra**
(`correr_sombra.sh`, directorio `~/liq-sombra`):

| | |
|---|---|
| Qué hace | el mismo motor de señales y la misma variante V1, y archiva cada señal en `sombra_archivo.jsonl` |
| Qué NO puede hacer | operar: no carga `~/liq-bot/.env` (sin credenciales de Bybit) y no corre nada de `execution/` |
| Qué no toca | `bot_trades.json`, `bot_signals.json`, el kill switch ni la versión de config del bot real |
| Qué lee | el mapa del bot real, por enlaces simbólicos de sólo lectura |
| Cron | señales a los minutos 3, 18, 33 y 48; muestra del libro cada minuto; archivo diario del log de decisiones del bot real en `~/liq-archivo` |

Símbolos: AAVE, ARB, BNB, HYPE, NEAR, RUNE, SOL, XAUT, XRP, ZEC.

Se evalúa **una sola vez** con `sombra_evaluar.py --evaluar`, con ≥ 100 **eventos llenados** (máximo 15 por moneda), ≥ 45
días distintos y a partir del 2027-01-15 (preregistro y **Enmienda 1 del 2026-11-16** en
`docs/INVESTIGACION_ESTRATEGIAS.md`, Fase 9). Un evento junta las re-emisiones de la misma oportunidad (el motor corre cada 15 min); si la
entrada no se llena en 4 h el evento termina, y si se llena ocupa 76 h. Antes de eso `sombra_evaluar.py` sin
argumentos sólo muestra conteos, tasas de llenado y spreads. Las diez monedas (**las otras diez de la lista del mapa, elegida a mano el 24/10; no son "las más volátiles"**: XAUT es la de menor volatilidad) entran con costo por señal (su spread más deslizamiento en los stops) y
con los stops anchos medidos en ATR.

Para **apagarla**: sacar las tres líneas de la Fase 9 del crontab. No deja nada
colgado en el bot real.

---

# Fase 4 — Ejecución

Todo lo de esta fase está aprobado **sólo en demo** (`BYBIT_ENV=demo`). El
código de mainnet existe y está testeado, pero su portón no se abre sin
evidencia.

## Modos, por setup

| Modo | Qué hace |
|---|---|
| `OFF` | no opera. Las señales se registran igual. |
| `PAPER` | simula la ejecución y la mide. No toca el exchange. |
| `LIVE` | manda órdenes de verdad al entorno configurado. |

```bash
./correr_bot.sh estado          # en qué modo está cada setup
./correr_bot.sh gating          # qué diría el portón en mainnet
./venv/bin/python3 -m execution.cli modo A PAPER
```

## El portón de LIVE

En **mainnet**, un setup sólo puede estar en `LIVE` si cumple las dos
condiciones:

1. veredicto del scorecard = `EDGE PROBABLE`
2. el IC 95% de la expectativa en R **no cruza el cero**

La segunda no es redundante. Son dos preguntas distintas: "¿acierta más que el
azar?" y "¿gana plata?". Un p-valor bajo con expectativa que cruza el cero
contesta la primera y no la segunda, y la que importa para operar es la
segunda.

Si un setup en `LIVE` pierde el veredicto, `revisar_degradacion()` lo baja a
`PAPER` **solo**, en el ciclo siguiente, y avisa por Telegram. No espera a que
alguien lo note.

En **demo** el portón no aplica: el objetivo ahí es juntar muestra con
ejecución real —slippage, rechazos, fills parciales—, que es exactamente lo
que el paper no puede medir.

**Desde el 2026-11-16 el portón se alimenta con el scorecard v3** (`scorecard_bot.py`, preregistro en `docs/INVESTIGACION_ESTRATEGIAS.md`): el simulador único del bot LIVE
(`bot_sim.py`: límite de 4 h, llena si el precio atraviesa el nivel, stop y objetivo del bot, **sin cierre por tiempo**, validado contra las 24 órdenes demo reales), con el **evento** como unidad,
sólo con los eventos posteriores al preregistro (los anteriores se muestran como "referencia, no decide"). Antes se alimentaba del paper A/B (`signal_tracker.py`), que es **otra estrategia** (entra a mercado, stop de 1 ATR de 4h,
cierre a las 48 h): sigue como histórico y se muestra al lado. `docs/SIMULADORES.md` dice cuál simulador mide qué. El portón no cambió y sigue bloqueando LIVE en mainnet.

La tabla de abajo es la del scorecard VIEJO (paper A/B), de esa fecha:

Estado al 2026-10-15: ningún setup pasa el portón.

| Setup | Veredicto | n efectivo | p | Expectativa |
|---|---|---|---|---|
| A | SIN EVIDENCIA | 29 | 0,136 | +0,026R IC95 [−0,48, +0,54] |
| B | SIN EVIDENCIA | 6 | 0,6875 | +0,944R IC95 [−1,44, +3,33] |

## Fase 16: sombra H72 (desde el 2026-11-17)

Una sombra hacia adelante, sin dinero, que **no toca el bot (config v8 congelada) ni la sombra de la Fase 9**: stop a 3,2 ATR 1h (percentil 80 del MAE de desarrollo), objetivo en el pool,
salida por tiempo a las 72 h, los 12 símbolos del mapa con tope de 22 eventos llenados por moneda. Cada evento llenado se compara con 200 entradas al azar en la misma moneda, lado y semana (semilla 20261116).
Sólo agrega a `~/liq-sombra/h72_sombra.jsonl` (entra al backup diario); `h72_sombra.py` por cron cada 30 min. Evaluación única (≥ 150 eventos llenados, ≥ 60 días, ≥ 40 por lado para un veredicto general, desde el
2027-02-01) y una mirada de futilidad a los 60 eventos. Preregistro, límites y potencia en `docs/INVESTIGACION_ESTRATEGIAS.md`. **Los 29 eventos de desarrollo son casi todos cortos en un mercado bajista: el 79% de llegadas al pool
no es una estimación de la tasa futura.** La pantalla muestra sólo su fecha de evaluación; ningún R.

## Regla de salida de los virtuales y el paper del bot (corte 2026-11-17)

Los trades VIRTUAL (señales que la variante activa rechazó) y PAPER se resolvían con un **cierre por tiempo a las 24 h**; el camino LIVE **no tiene cierre por tiempo**
(la posición vive hasta el stop o el objetivo que están en el exchange). Desde el **corte del 2026-11-17 00:00 UTC** se resuelven como LIVE: **sin cierre por tiempo**; una posición
abierta es pendiente y no cuenta (`seguimiento.CORTE_SIN_TIEMPO`). Rige según **cuándo se colocó la orden**: lo ya registrado no se reescribe y lo colocado antes del corte se resuelve con la regla de 24 h hasta el final;
cada resultado nuevo anota `regla_salida`. **No cambia lo que el bot opera** (los virtuales no ocupan lugar) **ni la config v8**. En el panel, lo anterior al corte va aparte como "regla de 24 h".
Validado contra `bot_sim` (`validar_resolutor_virtual.py`): 23 de 24 órdenes demo coinciden; la que no, es la vela de colocación (abajo y en `docs/SIMULADORES.md`). **Desde acá, no más cambios al bot, al motor ni a las sombras hasta el primer veredicto: sólo mantenimiento.**

## Latido externo

Al terminar cada ciclo (`execution/latido.py`) el bot hace un GET a la URL de la variable de entorno
`LIQ_HEARTBEAT_URL` (en `~/liq-bot/.env` de la VM, nunca en el repo ni en los logs: es un secreto, quien la conozca
puede tapar una caída con pings falsos). Un servicio fuera de la PC (healthchecks.io) alerta si dejan de llegar:
configurar allí período 15 min y margen 5 min (alerta a los 20 min). No reemplaza a la vigía, que corre en la misma
VM y se calla con ella cuando Windows suspende la PC. Si el ciclo falla o no corre, no hay ping.

## Vencimiento de entradas, fuera del ciclo (config v8)

Una orden límite de entrada que no se llena en 4 h (`BOT_HORAS_VALIDEZ_ENTRADA`) se cancela. Eso lo hacía sólo el
seguimiento del ciclo, así que si el ciclo cortaba (el freno del 13/11), se colgaba o no corría, la orden seguía viva
(47 h en Bybit). Ahora hay además una **tarea independiente**: `correr_bot.sh vencidas` (`execution.cli vencidas`,
cron cada 5 min) que sólo cancela lo que ya venció, sin mirar freno ni pausas ni generar señales.

* No cancela si hay una posición abierta en el símbolo (la orden pudo llenarse, total o parcialmente): eso lo
  resuelve el ciclo, que sabe repartir la posición. Marca "cancelado" sólo si Bybit confirmó la cancelación.
* Si actúa, avisa por Telegram: significa que el ciclo no llegó a vencer la orden.
* El ciclo y esta tarea comparten un candado del sistema (`execution/bloqueo.py`, `bot_trades.lock`) porque ambos
  reescriben `bot_trades.json`; corren de a uno y ninguno espera para siempre.

## Criterio del scorecard v2 (PREREGISTRADO el 2026-11-15, antes de recalcular)

**Por qué.** El veredicto comparaba el porcentaje de aciertos contra una tasa base de **0,5**. Con R:R 3 el
equilibrio está cerca del 29% y un setup puede ganar plata acertando 33%: la prueba medía "¿acierta más que una
moneda?", que no es la pregunta. Con A en 33,3% de aciertos daba `diferencia −16,7%` y `p=0,136` sobre un resultado
que en R neto es −0,06R. La pregunta correcta es si el **R neto esperado es mayor que cero**.

**Estado ANTES del cambio (congelado para poder compararlo).** Paper A/B al 2026-11-15, `paper_trades.json`:
A n=36, n efectivo 29, acierto 33,3%, expectativa −0,062R, p=0,136 (contra 0,5), `sin_evidencia`;
B n=29, n efectivo 20, expectativa +0,245R, `sin_evidencia`; todos n=65, n efectivo 47, expectativa +0,075R.

**Definición.**

1. Eventos: los trades cerrados del paper A/B con `r_multiple` neto (comisiones y deslizamiento ya descontados).
2. Hipótesis nula: E[R neto] ≤ 0. Alternativa (una cola): E[R neto] > 0.
3. Prueba: **bootstrap por clusters**. Cluster = (fecha de salida, dirección), el mismo que define el n efectivo: dos
   trades del mismo día y lado son un solo movimiento de mercado. Se resta la media a todos los R (se impone la nula),
   se remuestrean clusters con reposición 20.000 veces (semilla 20261115) y
   `p = (1 + #{media* ≥ media observada}) / (20.000 + 1)`.
4. Veredicto (los umbrales no cambian): `sin_evidencia` si n efectivo < 100; `edge_probable` si p < 0,05 **y** la
   media > 0; `sin_edge` en el resto. El gating (`modos.puede_ir_live`: muestra mínima, veredicto `edge_probable` y límite
   inferior del IC95 de la expectativa > 0) **no se toca y sigue bloqueando LIVE en mainnet**.
5. Acierto de equilibrio por setup: `(1 + c) / (1 + k)`, con `k` = múltiplo medio del objetivo
   (|objetivo − entrada| ÷ |entrada − stop|) y `c` = costo medio en R (comisiones + deslizamiento) de los trades del setup.
   Se muestra junto al acierto observado, como información: no decide el veredicto.
6. El acierto contra 0,5 y su p se conservan en el JSON como `p_acierto_vs_050` (informativo, sin efecto).

**No se hace:** cambiar el n mínimo, el alfa, la definición de R, ni mirar subconjuntos para buscar uno que dé.

## Kill switch

Desde la **config v8 (2026-11-15)** el kill switch ya no frena por pérdidas: la pérdida diaria (3R) y la
semanal (8R) son **pausas** (ver más abajo) que impiden entradas nuevas y se rearman solas. El 13/11 tres stops
seguidos (−3,48R) frenaron el bot y alguien tuvo que reanudarlo a mano dos días después, por algo que el bot
había hecho tal como se le pidió. El freno queda para cuando el bot **dejó de saber lo que está haciendo**:

| # | Condición | Tope |
|---|---|---|
| 1 | piso de la etapa micro | < 30 USD (ver nota) |
| 2 | heartbeat del listener | > 5 min |
| 3 | errores de ejecución seguidos | 3 |
| 4 | posición que el bot no abrió | cualquiera |
| 5 | posición abierta sin stop | cualquiera |
| 6 | no se pudo consultar las posiciones del exchange (reconciliación) | cualquiera |

Pausas en R (config v8): pérdida diaria ≥ 3R se rearma al cambiar el día operativo (`modos.inicio_del_dia`,
medianoche de Argentina = 03:00 UTC, el mismo corte que la veda y la pausa del 2%); la semanal ≥ 8R se rearma el
lunes (`modos.inicio_de_semana`, semana de calendario, no 7 días móviles). Sólo cuentan los trades del bot
(no los VIRTUAL).

El piso de la etapa micro quedó como respaldo de una cuenta chica. Con el sizing por
porcentaje, el daño a la cuenta lo controlan las pausas de más abajo, que
funcionan igual con cualquier tamaño de capital — un piso en USD absolutos no
puede hacer eso.

**No se levanta solo.** Ni cuando el feed vuelve, ni cuando cambia el día.
Reanudar es manual:

```bash
./correr_bot.sh reanudar "revisé qué lo disparó"
```

Se paga con molestia: el switch se va a disparar por cosas que después
resultan menores. Es el precio correcto — la alternativa, un reinicio
automático, es la que convierte un problema chico en una cuenta vacía mientras
nadie mira.

### Dos cosas que NO disparan el freno

- **Salud** (IP, latencia, feeds de 15 min) **pausa** las entradas nuevas. Una
  latencia alta pasajera no tiene que exigir reanudación manual.
- **Ninguna fuente entregando liquidaciones** se registra pero no frena: un
  mercado tranquilo no produce liquidaciones, y eso no es una falla.

## Sizing: el margen manda, el riesgo es consecuencia

```
capital del bot  = totalEquity × 50%          (se consulta en CADA entrada)
margen del trade = capital del bot × 5%
nocional         = margen × 3x
cantidad         = nocional / entrada, redondeada HACIA ABAJO a qtyStep
riesgo (1R)      = nocional × distancia al stop
```

| Variable | Default |
|---|---|
| `BOT_CAPITAL_PCT` | `0.50` |
| `BOT_MARGEN_POR_TRADE_PCT` | `0.05` |
| `BOT_APALANCAMIENTO` | `3` |

`totalEquity` es de la cuenta UNIFIED e incluye todo lo que hay adentro
—USDT, USDC, BTC, ETH— valuado en USD.

### Qué cambió, y qué implica

El modelo anterior fijaba el riesgo (2 USD) y derivaba el tamaño. Toda
operación perdedora costaba lo mismo, y sumar R equivalía a sumar plata.

Este fija el margen y deriva el riesgo, así que **cada trade tiene su propio
valor de 1R en USD**. Con el mismo 5% de margen, un stop a 5,4% arriesga 753
USD y uno a 0,7% arriesga 96 USD: 7,8 veces más. Medir en R sigue siendo
correcto para juzgar el setup —normaliza cada operación contra lo que se
arriesgó en ella— pero la suma de R **ya no se traduce linealmente al P&L de
la cuenta**.

Por eso cada trade registra `riesgo_usd` y `riesgo_pct_capital`: con esos dos
campos la conversión queda disponible, en vez de tener que reconstruirla
después de los precios.

Es también el motivo por el que las pausas de abajo existen en porcentaje
además de en R: los topes en R miden el desempeño del setup, los de porcentaje
miden el daño a la cuenta, y con margen fijo dejaron de ser lo mismo.

### El tope de riesgo (2026-10-31)

Con margen fijo, 1R valía entre $38 y $109 según la distancia al stop (2,9
veces), y un +3R en BTC (~$190) y un −1R en ETH (~$110) no eran comparables en
dólares. Ahora el nocional es el **menor** entre el del margen y
`BOT_RIESGO_MAX_USD / distancia al stop`:

```
nocional = min( margen × 3x ,  55 USD / distancia_al_stop% )
```

Un stop ancho achica la posición; uno corto la deja igual. **Nunca la agranda:**
el 5% sigue siendo techo duro, así que con stops por debajo de ~0,4% manda el
margen y el 1R queda por debajo del tope.

| Variable | Default |
|---|---|
| `BOT_RIESGO_MAX_USD` | `55` (0 lo desactiva) |

No toca señales, R ni scorecard: sólo cuánto dinero pesa cada R. Se registra en
`riesgo_objetivo_usd` y `tope_riesgo_aplicado`.

### Sin equity no se opera

Si la consulta del equity falla, la señal se **rechaza**. El fallback obvio
—usar el último capital conocido— abriría posiciones calculadas contra un
equity que ya no existe, que es justo lo que no se quiere cuando la API del
exchange está rara.

El cache de 60 segundos existe sólo para que evaluar 21 símbolos en una
corrida no haga 21 llamadas idénticas.

### El redondeo va hacia abajo

El margen real queda por debajo del 5% objetivo, nunca por encima. Pasarse
del 5% para "aprovechar" el `qtyStep` sería operar más grande de lo decidido.

## Otros bots en el panel (2026-11-12)

El panel del LIQ-Bot tiene una sección **Otros bots** (enlace "ver otros bots ↓" arriba). La arma `otros_bots.py`
(cron cada 30 min, minutos 24 y 54) y la publica nginx en `/api/otros-bots.json`. Ninguno opera en el exchange
y todos miden **R neto**, igual que los trades reales:

| Bot | Qué es | Qué muestra |
|---|---|---|
| **Paper A/B** | el seguidor original de los setups A y B (`signal_tracker.py`, `paper_state.json`) | trades, acierto, R neto total y medio, drawdown, por setup, últimos 7 días, curva de R, abiertos y las últimas 25 operaciones |
| **Tendencia diaria (sombra)** | las 3 mejores configuraciones de la Fase 11, BTC y ETH (`tendencia_sombra.py`) | posición de hoy de cada una; desde el 13/11, retorno, caída máxima y comparación con comprar y mantener; las operaciones (cambios de posición) |
| **Sombra de otras 10 monedas del mapa** | el motor de señales sobre las 10 monedas que el bot real no opera (lista elegida a mano el 24/10), sin credenciales (Fase 9). Mide señales, **no una cartera**: no replica el tope de 2 posiciones ni el de correlación | eventos (llenados, no llenados, en curso y tasa de llenado) y cuántos deciden de 100, además de las señales, por moneda, y las últimas señales con el motivo por el que no pasaron |

**La sombra de otras 10 monedas no muestra promedios, a propósito:** su preregistro pide evaluarla una sola vez (≥ 100
eventos llenados, ≥ 45 días, desde el 15/01/2027). Un R acumulado en pantalla sería mirar el resultado todos los días. Hay un test
que impide que se publique cualquier campo de rendimiento. Las variantes V1–V4 siguen en su tabla propia más arriba.
El Hyperliquid paper trader del repositorio no está corriendo en la VM, así que no aparece.

## El capital incluye BTC y ETH, y eso no es resultado del bot (2026-11-12)

**Decisión posterior (v6, 2026-11-12): el capital se calcula sobre el saldo en USDT.** `BOT_BASE_CAPITAL=usdt`:
capital del bot = saldo en USDT de la billetera (walletBalance, sin el PnL no realizado de lo abierto) × 100%, y el
margen por trade = **10% de ese capital** (antes 5% del 50% del equity total). Con 49.585 USDT: margen 4.958 USD y,
a 3x, nocional 14.876 USD (antes ~4.360 y ~13.090). El BTC, el ETH y el USDC de la billetera ya no entran en el
tamaño de las posiciones, así que una caída del BTC no achica al bot. **El tope de riesgo de 55 USD por trade no cambia**
y sigue mandando cuando el stop es ancho (> ~0,37%). Si el saldo en USDT no se puede leer, el bot no opera (no
inventa un capital). `BOT_BASE_CAPITAL=equity_total` vuelve al esquema anterior. Los topes de pausa en % (2% diaria,
5% semanal, 10% de drawdown) ahora son sobre ~49.600 USD y no sobre ~87.000: más estrictos en dólares.


**Qué pasó.** El panel mostraba el capital del bot bajando de ~89.900 a ~87.250 USD sin que el bot
operara. La billetera demo no es sólo USDT: hay **1 BTC, 1 ETH, 50.000 USDC y ~49.600 USDT**.
El capital del bot es el 50% del equity **total**, así que sube y baja con el precio del BTC y el ETH
(43% de la billetera) aunque no se abra ni una operación. Entre el 3/11 y el 12/11 el equity bajó
5.270 USD y **todo** fue precio (BTC −4.900, ETH −250): el bot no tomó ningún trade en ese período.

**Lo que se corrigió:**

| | Antes | Ahora |
|---|---|---|
| Qué hay en la billetera | no se mostraba | tabla por moneda, con el aviso de cuánto cambia el capital si BTC y ETH se mueven 10% |
| Pausa por drawdown (10%) | sobre el **capital total**: una caída del BTC la hubiera disparado (a ~66.500) **sin pérdidas reales**, justo cuando un bot de cortos opera | sobre el **saldo en USDT** del bot, en % del capital. El drawdown del capital total queda como dato informativo |
| P&L en USD del panel | sumaba trades virtuales (R × riesgo teórico): −74 USD cuando los reales perdieron −230 | sólo trades reales; los virtuales aparte |
| Estadísticas del panel | 14 trades con 28,6% de acierto (reales + virtuales) | 10 trades reales, 20% de acierto; los virtuales en una línea aparte |
| Cambio de un día al otro | no se explicaba | historial horario (`bot_equity_historial.jsonl`) y, con 24 h de datos, "por el bot / por precio" |

El **tamaño de las posiciones** sigue calculándose sobre el 50% del equity total (no se tocó).
La pérdida diaria y semanal ya medían trades reales en USD y no cambian.

## Una sola definición de R (2026-11-12)

**Qué estaba mal.** Había dos R distintos en el mismo scorecard:

| | Cómo se medía | Un stop daba |
|---|---|---|
| Trades **reales** | PnL realizado del exchange ÷ riesgo planeado (cantidad × distancia al stop) | −1,2R |
| Trades **simulados** (virtual, paper, y el paper A/B) | distancia de precios ÷ distancia al stop | −1,000R |

Medido sobre los 10 trades reales cerrados: las comisiones cuestan **entre 0,10R y 0,27R
por operación (0,18R en promedio)** y los stops se ejecutan a **−1,03R de precio** de
media (0,03R de deslizamiento). Los simulados ignoraban todo eso. Cada expectativa
calculada con ellos estaba inflada ~0,18R por operación, y esa expectativa es la que
alimenta el veredicto que decide si un setup pasa a LIVE.

**La regla ahora** (`signals/costos_r.py`, igual en todos los seguidores):

```
R neto = R de precios − comisiones en R − deslizamiento en R

comisiones en R = 0,075% del nocional ÷ distancia al stop en %
deslizamiento   = 0,03R sobre la fracción que sale por stop (un objetivo no desliza)
```

El R de precios se conserva en `r_bruto`; `r_multiple` es el neto; `costo_comisiones_r` y
`costo_deslizamiento_r` dicen de dónde sale la diferencia; `r_definicion: "neto"` marca
que ya está convertido.

**Contrastada contra los trades reales.** El modelo de comisiones da, en los 8 stops
reales, un error medio de 0,001R: cinco coinciden al milésimo, uno cobró 0,045R de más
(la entrada se ejecutó como taker) y dos ~0,02R de menos. Es el costo **medio**, no el de
cada trade.

**Qué se convirtió.** `recalcular_r.py` convirtió los trades simulados ya cerrados (con
backup y sin poder aplicarse dos veces): los virtuales pasaron de +1,143R a +0,917R de
media (4 trades) y el paper A/B de +0,341R a +0,241R (57 trades). Los trades reales no se
tocaron: ya eran netos. `LOGICA_VERSION` pasa a 5: no cambia qué se opera sino cómo se mide.

**Lo que NO cambia con esto, y conviene tener presente.** Un R:R de 3 no es 3 a 1: con
0,18R de costo un acierto vale +2,82R y un stop cuesta −1,18R, es decir **2,4 a 1 neto**.
El acierto de equilibrio no es 25% sino ~29,5% (con el costo vigente de 0,16R: 29,0%). El tope diario de −3R del kill switch usa
R neto: dos stops suman −2,4R y el tercero lo dispara (−3,6R), como pasó el 3/11.

## El costo de operar, medido (2026-11-01)

> **Costo esperado vigente: 0,16 R por operación** (0,159 R medido con el piso de stop de 0,375% activo, sobre
> 1.758 señales históricas). Los 0,18 R de más abajo son el promedio de ANTES del piso (10 trades reales y las mismas
> señales sin piso 0,181 R). 7,5 pb ÷ 0,375% = 0,20 R es el techo (un stop justo en el piso), no el promedio: el costo
> en R es inversamente proporcional a la distancia del stop, y casi todos los stops son más anchos que el piso.

**Es fijo en puntos básicos del nocional y casi no se puede bajar.** Reconstruido
sobre los 7 trades reales con dólares (pnl de precio menos pnl registrado):

| | |
|---|---|
| Costo por trade | ~7,5 pb del nocional ($10 sobre $13.500) en 6 de 7; uno de 11,1 pb |
| Qué es | una pata **maker** de 0,02% (la entrada es `Limit` GTC) más una **taker** de 0,055% (el stop y el take profit se adjuntan a la orden y Bybit los ejecuta a mercado al dispararse) |
| En R | `7,5 pb ÷ distancia al stop`: 0,28% de stop cuesta 0,27R; 0,73% cuesta 0,10R |
| Correlación | −0,82 entre el costo en R y la distancia del stop |

Por eso el **−1R no es alcanzable**: un stop perfecto cuesta entre −1,10R y
−1,27R según su distancia. Y por eso el acierto de equilibrio sube: con R:R 3 y
0,19R de costo hace falta 29,8%, no 25%.

### Qué se puede recortar, medido sobre 1.758 señales históricas que pasan la regla de R:R

| Palanca | Efecto | Estado |
|---|---|---|
| **Piso del stop en % del precio** (`BOT_MIN_STOP_PCT`) | 0,375% saca el 6,5% de las señales y baja el costo medio de 0,181R a **0,159R** (−0,021R). Con 0,45%: −0,040R y se pierde el 26%. Con 0,60%: −0,069R y se pierde el 57% | **Activo en 0,375%** |
| Take profit como orden límite (maker) | ahorra 3,5 pb sólo en los ganadores, ~0,025R promedio | **No se hace**: un límite en el nivel se toca y a veces no se llena, y eso convierte ganadores en perdedores; el riesgo supera el ahorro |
| Stop como stop-limit | ahorra 3,5 pb en los perdedores | **No se hace**: si el mercado salta el límite la posición queda sin stop |
| Comisiones de la cuenta | la API de demo no soporta `/v5/account/fee-rate` (código 10001): no se pudo leer la tarifa real | sin medir |

**El techo de esta línea es bajo:** ~0,02R gratis, ~0,07R a costa de más de la
mitad de las operaciones. Hay un piso estructural (maker + taker) que no se
mueve. Reducir el costo mejora el resultado exactamente lo que se ahorra; no
crea una ventaja que la estrategia no tenga.

El piso se aplica en `volatilidad.stop_minimo`, junto con el de 1 ATR y el del
nivel barrido, y gana el más lejano. Alejar el stop baja el R:R, que se
recalcula y se vuelve a exigir ≥ 3.

## Pausas por porcentaje del capital

| Condición | Tope |
|---|---|
| pérdida diaria | ≥ 2% del capital del bot |
| pérdida semanal | ≥ 5% |
| drawdown desde el máximo de capital | ≥ 10% |

**Una pausa no es un freno.** Impide abrir posiciones nuevas y **se levanta
sola** cuando la condición deja de cumplirse: la diaria al cambiar el día, la
semanal al salir de la ventana de 7 días, el drawdown cuando el capital
recupera. Nadie tiene que tocar nada.

El kill switch es lo contrario y no se levanta solo nunca. La asimetría es
deliberada: sus condiciones dicen que el bot **dejó de saber lo que está
haciendo** —una posición que no abrió, una sin stop, el feed caído— y eso hay
que mirarlo con los ojos. Una pérdida del 2% en un día dice algo distinto: el
bot funcionó como se le pidió y el día salió mal. Exigir intervención manual
para eso entrenaría a levantar frenos sin leer, que es lo que arruina al otro
mecanismo.

Durante una pausa las señales **se generan y se registran igual**, sólo no se
colocan. Si no se registraran, una semana de drawdown dejaría un hueco en los
datos justo en el período más informativo.

El máximo de capital se guarda en `bot_pausas.json` porque no se puede
reconstruir: depende del equity de la cuenta en cada momento, y el exchange no
da ese histórico.

## El ciclo

Cada 15 minutos, en el minuto 1 (el 0 lo usa el collector):

1. **Kill switch** — ¿frenado? se corta acá.
2. **Salud** — IP, auth, latencia, feeds. Si falla, pausa.
3. **Reconciliación** — ¿el exchange y el bot creen lo mismo?
4. **Pausas** — ¿pérdida diaria, semanal o drawdown por encima del tope?
5. **Degradación** — ¿algún setup en LIVE perdió el edge?
6. **Seguimiento** — cerrar lo que terminó y liberar lugares.
7. **Motor** — generar señales, con las posiciones abiertas de verdad.
8. **Colocar** — ejecutar las válidas según el modo de su setup.

El orden no es arbitrario. Las verificaciones van **antes** de generar señales:
es la diferencia entre "el bot no operó porque el feed estaba caído" y "el bot
operó con datos viejos y después nos enteramos".

El paso 6 va antes del 7 por la misma lógica: los lugares que libera tienen que
estar libres para **esta** corrida. Al final, el bot operaría siempre con la
foto de exposición del ciclo anterior.

El paso 4 no corta el ciclo aunque pause: el seguimiento tiene que correr igual
para cerrar lo que terminó. Lo único que una pausa impide es abrir algo nuevo.

El paso 7 recibe las posiciones reales. Ése era el agujero de la Fase 3:
`posiciones: List[Dict] = []` con un comentario diciendo que lo iba a llenar la
Fase 4. Sin eso, los límites de exposición sólo ven las señales de la misma
corrida.

## Seguimiento: cómo se cierra un trade

Sin esto el bot abre dos posiciones y **se detiene para siempre**: el límite de
exposición cuenta las abiertas, nada las cierra, y todas las señales
posteriores se rechazan con "ya hay 2 posiciones abiertas". No falla — deja de
operar, en silencio, con el log normal.

| Modo | Cómo se resuelve |
|---|---|
| PAPER | se reconstruye con las velas de 15m desde que se colocó |
| LIVE | se le pregunta al exchange (`/v5/position/closed-pnl`) |

El R de LIVE sale del PnL realizado contra el riesgo planeado, así que incluye
comisiones y slippage. Reconstruirlo desde los precios teóricos daría un número
más lindo y menos cierto.

**El empate dentro de una vela cuenta como stop.** Si una vela de 15m toca el
stop y el objetivo, no hay forma de saber cuál pasó primero. El sesgo va hacia
abajo a propósito: contar el objetivo inventaría ganancias que podrían no haber
existido, y de los dos errores posibles ése es el que lleva a operar algo que no
funciona.

**Una orden que no se llenó no es una operación**: su `r_multiple` es `None`, no
0R. Con 0R, cada señal no ejecutada empujaría la expectativa hacia cero y haría
falta el doble de operaciones reales para detectar cualquier edge.

## Idempotencia

Cada orden lleva un `orderLinkId` derivado de la señal (símbolo, setup, lado,
entrada) **más la vela de 15m**. Dos corridas del motor en el mismo ciclo —un
reinicio, un cron solapado— producen el mismo id, y la segunda se detecta como
duplicada antes de llamar al exchange. El exchange lleva la cuenta, no una
variable del proceso.

## Avisos

| Tipo | Cuándo |
|---|---|
| señal colocada | cada orden, con el modo bien visible |
| trade cerrado | con el R y el motivo |
| alarma | kill switch, degradación de setup |
| sesgo direccional | 7 días con todas las señales del mismo lado (mín. 8) |
| resumen | diario, 11:05 UTC (8:05 de Argentina) |

Las señales **rechazadas** no avisan. Son ~20 símbolos cada 15 minutos: serían
cientos de mensajes por día y en una semana nadie los leería, incluido el aviso
que importaba. Quedan en `bot_decisiones.jsonl` y agrupadas en el resumen.

Las credenciales de Telegram viven en `~/liq-collector/alertas.env`, separadas
de las de Bybit: filtrarse tiene consecuencias muy distintas, y tenerlas en un
solo archivo invita a tratarlas igual.

## Qué hace el bot mientras está frenado

Frenado = no genera ni coloca nada nuevo. Pero el ciclo NO corta: sigue (1) registrando lo que cerró o cambió de estado (`seguimiento.actualizar`), (2) cancelando las entradas límite pendientes (`seguimiento.cancelar_entradas_pendientes`; las posiciones abiertas conservan su stop y objetivo en el exchange) y (3) publicando `bot_status.json`, para que el panel diga FRENADO. Antes cortaba en el freno sin hacer nada de eso: el 13-15/11/2026 el panel mostró "operando" dos días y una orden límite de ETH vivió 47 h en Bybit (su vencimiento de 4 h lo hace el seguimiento). Las pausas de salud también publican el estado.

## La página /bot/

La página tiene tres pestañas (el hash permite linkearlas: `/bot/#otros`): **Operativa** (capital, P&L, posiciones, órdenes, calidad de ejecución, historial) y **Análisis** (curvas, por qué no entró, variantes, whitelist, evidencia). Paper A/B, las sombras (tendencia, volátiles, carry) y su calendario de veredictos viven en `/investigacion/` (antes eran una pestaña de `/bot/`; `/bot/#otros` redirige). Smart Money tiene cinco pestañas: libro de órdenes, ballenas, flujos on-chain, capitalización (stablecoins, BTC y ETH, con la rotación entre ellas; `capitalizaciones_colector.py`) y actividad. Los banners de freno/pausa, el botón de reanudar y la última corrida quedan siempre visibles. `smoke-test.mjs` monta cada pestaña por separado.

Sólo lectura, a propósito. No hay botón para frenar, reanudar ni cambiar de
modo: levantar el kill switch tiene que ser un acto consciente, con la terminal
abierta y mirando por qué se disparó. Un botón a un click invita a apretarlo
sin leer.

`/api/bot-status.json` no publica credenciales, el saldo real del exchange, los
ids de orden ni los precios de entrada de posiciones vivas. El archivo es
público para cualquiera que llegue al dashboard.

## Archivos

| Archivo | Qué |
|---|---|
| `execution/modos.py` | OFF/PAPER/LIVE por setup y el portón |
| `execution/kill_switch.py` | las condiciones del freno |
| `execution/pausas.py` | pausas por % del capital, que se levantan solas |
| `signals/capital.py` | capital del bot y margen por trade, contra el equity |
| `execution/ordenes.py` | el único módulo que le manda algo al exchange |
| `execution/seguimiento.py` | cerrar trades y liberar lugares |
| `execution/avisos.py` | Telegram |
| `execution/resumen.py` | el resumen diario |
| `execution/ciclo.py` | una pasada completa |
| `execution/cli.py` | las acciones manuales |
| `correr_bot.sh` | el runner que carga el entorno |
| `bot_cron.sh` | habilita/quita el cron (separado de deploy.sh) |

### Salidas

| Archivo | Qué |
|---|---|
| `bot_trades.json` | cada trade, con trazabilidad completa |
| `bot_modos.json` | modo de cada setup e historial de cambios |
| `bot_kill_switch.json` | estado del freno y por qué disparó |
| `bot_status.json` | lo que sirve `/api/bot-status.json` |
| `bot_pausas.json` | estado de las pausas y el máximo histórico de capital |
| `bot_resumen_diario.json` | el último resumen |

## Tests

```bash
./venv/bin/python3 -m pytest tests/test_bot.py -q    # 57 tests
```

Corren sin red y sin credenciales: lo que consulta el exchange se reemplaza por
valores fijos. Un test que necesita internet no se corre antes de cada deploy, y
uno que no se corre no sirve.

Cubren: el sizing por margen (incluido que el riesgo escale con el stop y que
el redondeo vaya hacia abajo), el stop por ATR, las condiciones del kill
switch, las tres pausas por porcentaje y que se levanten solas, cada regla
dura, el portón de LIVE (incluido el IC que cruza cero), la degradación
automática, la idempotencia de órdenes, el cierre de trades con su empate
dentro de la vela, y la alerta de sesgo direccional.

## Reanudar el bot desde el panel

Cuando el kill switch frena al bot, la página /bot/ muestra el banner rojo con el botón **Reanudar el bot…**.

- Pide tildar que se revisó la cuenta en Bybit y pegar el **token del panel**. Se lee en la VM con
  `ssh openclaw-vm2 cat ~/liq-bot/panel_token` (archivo con permisos 600, se crea una sola vez; nunca se imprime en los logs).
- No levanta el freno a ciegas: `execution/control.py` verifica en vivo que Bybit y el bot coincidan y que toda posición tenga su stop. Si algo no cuadra, devuelve la lista de problemas y el freno sigue puesto.
- Si todo está en orden, el próximo ciclo (cada 15 min) revalida las 7 condiciones; si la que lo disparó sigue presente, vuelve a frenar y avisa por Telegram.
- **Token:** desde la red propia (direcciones privadas) y con el bot en DEMO NO se pide (el servidor lo decide y el panel oculta el campo). Se sigue pidiendo desde una IP pública, con el bot en mainnet o si no se puede confirmar el entorno (falla cerrado). Apagable con `BOT_CONTROL_SIN_TOKEN_EN_RED_PROPIA=0`.
- Backend: `bot_control.py` (servicio systemd de usuario `bot-control`, sólo 127.0.0.1:8092, nginx lo expone en `/api/bot-control/`). 5 tokens incorrectos bloquean la IP 10 minutos. Cada intento queda en `bot_reanudaciones.jsonl`.
- La vía manual sigue: `correr_bot.sh reanudar` (o `reanudar-seguro` con chequeos).
- En la vista pública (`publico`) el botón no se muestra.

## Ver las señales de ahora

```bash
./venv/bin/python3 mostrar_senales.py                        # las de esta corrida
./venv/bin/python3 mostrar_senales.py --saltear-horario      # fuera de la ventana
./venv/bin/python3 mostrar_senales.py --incluir-rechazadas   # y por qué no entraron
```

Imprime el capital, el dimensionamiento completo, el ATR, la distancia a
liquidación y el estado del scorecard de cada señal. Existe aparte del motor
porque contesta otra pregunta: el motor decide y registra, esto explica una
decisión a una persona.
