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

### Dos cosas a ajustar antes de operar

**1. El margen está en CRUZADO, no aislado.** La cuenta reporta
`marginMode: ISOLATED_MARGIN` a nivel cuenta, pero BTCUSDT tiene
`tradeMode: 0`, que es cruzado. El plan pide **aislado**, así que hay que
fijarlo por símbolo con `POST /v5/position/switch-isolated` antes de la
primera orden. Con cruzado, una posición que se va en contra puede consumir
el margen de las demás.

**2. El apalancamiento está en 20x.** El plan pide **2–3x**. Se fija con
`POST /v5/position/set-leverage` por símbolo. Con 20x y el mismo tamaño
nominal, el margen comprometido es diez veces menor — pero la distancia a
liquidación también, y un stop de 0,7% queda peligrosamente cerca de ella.

Ninguna de las dos se cambió todavía: cambiar el modo de margen o el
apalancamiento afecta a las posiciones existentes, y eso es configuración de
ejecución, no verificación. Van en la Fase 4, con sus tests.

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
