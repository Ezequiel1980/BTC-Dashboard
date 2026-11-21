# Changelog

Rama `mejoras-terminal`. Fechas en hora de Argentina.

---

## LIQ-Bot Fase 4 — Ejecución en demo (2026-10-15)

Aprobada **sólo en demo**. El código de mainnet está implementado y testeado;
su portón no se abre sin evidencia.

### Paquete `execution/`

| Módulo | Qué |
|---|---|
| `modos.py` | OFF/PAPER/LIVE por setup, portón del scorecard, degradación automática |
| `kill_switch.py` | siete condiciones de freno; no se levanta solo |
| `pausas.py` | pausas por % del capital; se levantan solas |
| `ordenes.py` | el único módulo que le manda algo al exchange |
| `seguimiento.py` | cerrar trades, calcular R, liberar lugares |
| `avisos.py` | Telegram: señales, cierres, alarmas, resumen |
| `resumen.py` | resumen diario y alerta de sesgo direccional |
| `ciclo.py` | una pasada: verificar → generar → colocar |
| `cli.py` | acciones manuales (reanudar, cambiar modo, saldo) |

Más `signals/capital.py` y `signals/volatilidad.py`.

### Sizing por margen (reemplaza el riesgo fijo)

```
capital del bot  = totalEquity × 50%     (se consulta en CADA entrada)
margen del trade = capital del bot × 5%
nocional         = margen × 3x
cantidad         = nocional / entrada, redondeada HACIA ABAJO
riesgo (1R)      = nocional × distancia al stop
```

El modelo anterior fijaba el riesgo en 2 USD y derivaba el tamaño; este fija
el margen y deriva el riesgo. **La consecuencia es que cada trade tiene su
propio valor de 1R en USD**: en la corrida de verificación, con el mismo 5%
de margen, 1R fue 96 USD en RUNEUSDT (stop a 0,7%) y 753 USD en DOGEUSDT
(stop a 5,4%) — 7,8 veces más.

Medir en R sigue siendo correcto para juzgar el setup, pero la suma de R ya no
se traduce linealmente al P&L de la cuenta. Por eso cada trade registra
`riesgo_usd` y `riesgo_pct_capital`, y por eso las pausas existen en
porcentaje además de en R: los topes en R miden el setup, los de porcentaje
miden el daño a la cuenta, y dejaron de ser lo mismo.

Si la consulta del equity falla, la señal se rechaza. El fallback obvio —usar
el último capital conocido— abriría posiciones calculadas contra un equity que
ya no existe.

### Pausas por porcentaje, que se levantan solas

Diaria ≥ 2%, semanal ≥ 5%, drawdown ≥ 10% desde el máximo de capital.

Una pausa impide abrir y se levanta sola cuando la condición deja de
cumplirse. El kill switch no se levanta solo nunca. La asimetría es
deliberada: las condiciones del kill switch dicen que el bot dejó de saber lo
que hace; una pérdida del 2% dice que el bot funcionó y el día salió mal.
Exigir intervención manual para eso entrenaría a levantar frenos sin leer.

Durante una pausa las señales se generan y se registran igual, sólo no se
colocan: si no se registraran, una semana de drawdown dejaría un hueco en los
datos justo en el período más informativo.

### El agujero que cerró

El motor de la Fase 3 llamaba a las reglas de exposición con
`posiciones: List[Dict] = []` y un comentario diciendo que lo iba a llenar la
Fase 4. Los límites de posiciones simultáneas, correlacionadas y margen total
sólo veían las señales de la misma corrida: el bot podía abrir una tercera
posición correlacionada porque las dos anteriores eran de hace una hora. Ahora
`ciclo.py` le pasa las abiertas de verdad, incluidas las de PAPER — una
posición simulada ocupa un lugar igual que una real, o el paper mediría una
estrategia distinta de la que se piensa operar.

### Tres bugs del mismo tipo

Un `.get()` con el nombre equivocado devuelve `None` sin avisar. Aparecieron
tres, los tres encontrados por tests o por un campo vacío donde tenía que
haber un número:

| Esperaba | Era | Consecuencia |
|---|---|---|
| `qty`, `riesgo_real_usd` | `cantidad`, `riesgo_usd` | el trade se guardaba sin tamaño ni riesgo |
| `equity`, `total` | `equity_total` | la condición de capital quedaba muda |
| `liq_state.json` para el feed | `liq_listener_status.json` | el freno disparaba cada dos ciclos |

El tercero no era un nombre de clave sino de archivo, con el mismo efecto:
`liq_state.json` lo escribe el collector cada 15 minutos, y medirlo contra un
tope de 5 hacía que el kill switch disparara en dos de cada tres ciclos sin
que nada estuviera mal. El heartbeat del listener se reescribe cada pocos
segundos, así que su edad sí mide si el proceso está vivo — y "ninguna fuente
entregando" quedó como aviso, no como freno: un mercado tranquilo no produce
liquidaciones.

Ahora un chequeo que no se pudo correr queda anotado en `sin_verificar` en vez
de pasar en silencio: un freno apagado sin que nadie lo sepa es peor que uno
que falla, porque el resumen diario diría "todo bien".

### Seguimiento de trades

Sin esto el bot abría dos posiciones y se detenía para siempre: el límite de
exposición cuenta las abiertas, nada las cerraba, y todas las señales
posteriores se rechazaban con "ya hay 2 posiciones abiertas". No fallaba —
dejaba de operar, en silencio, con el log normal. Se detectó en la primera
corrida con ejecución real, cuando dos paper trades de una prueba anterior
bloquearon las 21 señales siguientes.

El empate dentro de una vela cuenta como stop: no hay forma de saber cuál se
tocó primero, y el sesgo va hacia abajo a propósito. Una orden que no se llenó
tiene `r_multiple = None` en vez de 0R, porque no fue una operación.

### Confluencias que no suman

`contexto.py` devuelve cada confluencia con su estado de validación y un campo
`suma`, que es `True` sólo si tiene evidencia de servir. Hoy las tres están en
`False`: el divergence score está medido y NO supera la tasa base (+1h −1,2
pts, +4h +1,8 pts, +24h −13,7 pts); el consenso de ballenas y la pared del
libro nunca se midieron. Se registran para poder medirlas; dejarlas sumar
sería darles un peso que no se ganaron.

### Stop mínimo por ATR

`volatilidad.py`: ATR(14) de 15m. Si el stop natural queda más cerca que
1 ATR, se aleja hasta ese mínimo — y eso **empeora el R:R**, porque el riesgo
crece sin que el objetivo se mueva. Por eso se recalcula y se vuelve a exigir
R:R ≥ 3: un stop honesto puede convertir una señal linda en una que no vale
la pena, y es mejor saberlo antes de entrar.

En la corrida de verificación ningún stop hizo falta ajustar (1,49 a 17,9
ATR). El de DOGEUSDT a 17,9 ATR no es un stop ajustado sino un nivel muy
lejano, y quedó rechazado por R:R 1,14.

### Correlación medida, no supuesta

La lista fija de grupos (`majors`, `l1`, `defi`) se reemplazó por correlación
de Pearson sobre retornos diarios de 30 días contra BTC. Por debajo de 0,5 un
activo sale del bloque. Ante la imposibilidad de medir se asume correlacionado:
equivocarse hacia el lado conservador cuesta una operación que no se tomó, y al
revés cuesta tres posiciones que resultan ser la misma.

XAUTUSDT dio 0,356 — el único independiente del universo, lo cual tiene
sentido para un token respaldado en oro.

### Observabilidad

- `/bot/` en la terminal: sólo lectura, sin botones para frenar ni reanudar.
- `/api/bot-status.json`: sin credenciales, sin el equity real, sin ids de orden.
- Resumen diario a las 8:05 de Argentina, con el veredicto del scorecard
  todos los días — sobre todo cuando dice SIN EVIDENCIA.
- Alerta si en 7 días todas las señales van para el mismo lado (mínimo 8). El
  barrido de long_share ya produjo 16 longs y 0 shorts por un filtro de
  percentil, y no se notó hasta que alguien fue a buscarlo.
- `mostrar_senales.py` para auditar una corrida a mano.

### Tests

57, sin red ni credenciales.

### Estado al cierre

| | |
|---|---|
| entorno | demo |
| setups | A y B en LIVE (ejecución real contra la demo de Bybit) |
| capital del bot | 92.383 USD (50% de 184.767 de equity demo) |
| margen / nocional por trade | 4.619 / 13.857 USD |
| gating de mainnet | bloqueado: A sin evidencia (n=29, p=0,136), B sin evidencia (n=6, p=0,69) |
| cron | ciclo cada 15 min en el minuto 1; resumen 11:05 UTC |
| apalancamiento | 3x fijado en los 21 símbolos del universo |

---

## Fase 5 — Integración con la rutina diaria (2026-10-15)

### 5.1 · Niveles del día

`niveles_del_dia.py`, cron cada 30 min, 22 símbolos en 17 segundos.

    /api/niveles-del-dia-<SYMBOL>.json
    /api/niveles-del-dia-index.json

Trae PDH/PDL de la sesión anterior, los pools vivos más cercanos arriba y
abajo con volumen y distancia, el contexto de BTC (sesgo 4h contra la media
de 50 velas) y el timestamp.

Sale del mapa denso y no de los pools del collector, por dos razones: los
pools existen sólo para BTCUSDT y en x3–x25, y el mapa cubre los 22 símbolos
en x10–x100, que son los apalancamientos cuyos niveles caen a 1–2% del precio.
Sólo informa niveles **sin barrer**: los que el precio ya cruzó se ejecutaron.

### 5.2 · Alertas de proximidad

`alertas_niveles.py`, cron `*/15` (cierre de vela), 08:00–17:00 ART.

Avisa cuando el precio entra a menos de 0,3% de un pool vivo con más de 100
BTC de volumen. Tres reglas de silencio, que importan tanto como las de
disparo:

- fuera del horario operativo no revisa;
- un nivel avisa **una vez por día** (si no, el precio oscilando alrededor
  manda diez mensajes);
- los pools chicos no son un nivel, son ruido.

El registro de lo avisado vive en disco: el cron arranca un proceso nuevo
cada quince minutos. En alts el mensaje incluye el sesgo de BTC, porque el
plan dice revisarlo antes de cualquier gatillo.

Probado en vivo: mandó 2 avisos reales (ADAUSDT x50 a 0,27%).

### 5.3 · Export a TradingView

`/api/niveles-del-dia-<SYMBOL>.csv` — una línea por nivel, con PDH y PDL
incluidos además de los pools. Columnas planas: lo importa cualquier cosa que
lea CSV, y se puede pegar en un `input.text_area` de Pine.

---

## Fase 4 — Marco de validación único (2026-10-15)

`signal_scorecard.py`: un solo módulo para evaluar cualquier señal. Tres cosas
que no deja hacer:

1. **Celebrar un acierto sin tasa base.** Lo único que importa es acierto
   menos tasa base.
2. **Contar eventos correlacionados como independientes.** El n efectivo
   agrupa por (día, dirección) y es el que manda.
3. **Afirmar con muestra chica.** Con n efectivo < 100 el veredicto es SIN
   EVIDENCIA, por lindo que se vea el acierto.

Test binomial exacto (no aproximación normal, que con n chico miente justo
cuando más importa), IC de Wilson para proporciones e IC 95% para la
expectativa en R.

Aplicado en los tres lugares que pedía el plan:

- **`/`** — el scorecard muestra el badge con n efectivo y p-valor.
- **paper A/B** — cada setup y cada dirección por separado (`veredictos` en
  paper_trades.json). Resultado: el **Setup A salió short 36 de 36 veces**, con
  expectativa +0,026R e IC [−0,48, +0,54]. Indistinguible de cero.
- **`/quant`** — la página decía textualmente "no compara contra la tasa base".
  Ahora lo hace, con `web/src/lib/signalScorecard.js` (gemelo en JS del módulo
  Python, mismos umbrales). Medido: **+1h −1,2 pts, +4h +1,8 pts, +24h −13,7
  pts** contra la tasa base. Los tres sin evidencia: n efectivo 11-12 sobre
  159-195 observaciones crudas.

**Resultados por régimen**: cada evento graba el sesgo de BTC en 4h al momento
de dispararse, no al de resolverse. Los eventos ya pendientes no lo tienen; los
nuevos sí.

---

## Fase 3 — Corrección del modelo de liquidez (2026-10-15)

Ver `docs/VALIDACION_LIQUIDEZ.md` para las tablas completas.

- **Reparto long/short a `neutral`.** Con `position_ratio` los eventos salían
  16 long / 0 short por aritmética del filtro de percentil, no por el mercado.
- **Bucket por porcentaje** (0,15% del precio, $125 en BTC) en vez de ATR en
  dólares ($600): el absoluto no servía para alts.
- **x50 y x100 al cálculo**; x3 y x5 se calculan pero quedan ocultos (sus
  niveles están a más del 10% del precio).
- **Filtro de plan en el paper trading**: sólo abre con R:R ≥ 3.
- **Validación por dirección** (3.2): Setup A, A-short, B, B-long y B-short
  evaluados por separado. Ninguno supera el azar con la muestra actual.
- **Simulador de cascadas detrás de un toggle "experimental"**: su modelo de
  impacto no se validó nunca.

---

## Fase 2 — Bugs y datos rotos (2026-10-15)

- **2.1** El informe quedaba degradado por un bug de orden: su cron corría en
  punto, igual que btc_cycle, y leía el `data.json` segundos antes de que se
  actualizara. Ahora corre a los :10 y tiene respaldo propio de precio y
  funding desde Binance.
- **2.2** El stream de liquidaciones está **mudo, no roto**: ni
  `btcusdt@forceOrder` ni `!forceOrder@arr` entregaron un mensaje en 70
  segundos. El panel ahora lo dice.
- **2.3** El paper engine **no está caído**: corrió hoy. La última señal es
  del 08/10 — siete días sin setups. Se agregó heartbeat.
- **2.4** Los cinco endpoints de `/quant` responden 200: ese error también fue
  el bloqueo por la VPN.
- **2.5** Quedó **un solo** control de apalancamiento.
- **2.6** El header arranca con el último precio conocido en lugar de "$—".
- **2.8** Línea punteada donde termina la estimación por volumen.

- **2.7** Skeleton en el Whale Tracker: un "cargando…" centrado durante varios
  segundos no dice si la página funciona o está colgada. El esqueleto muestra
  la forma de lo que viene y evita el salto de layout.

---

## Fase 1 — Journal como control de riesgo (2026-10-15)

### 1.1 · Zona horaria y parámetros del plan

El calendario y los cortes por hora usaban `Europe/Madrid`: una operación de las
22:00 de Buenos Aires caía en el día siguiente. Ahora es
`America/Argentina/Buenos_Aires`, configurable por entorno.

Quedan además configurables los parámetros contra los que se mide la disciplina:
valor de 1R (200 USDT), pérdida máxima (1,2R), R:R mínimo (3) y duración máxima
(2 h).

### 1.2 · El plan en el modelo de datos

`stop_planeado`, `target_planeado`, `setup` y `checklist_btc`, editables desde el
modal de revisión. Migración idempotente: no toca lo ya cargado.

- `R_real = pnl_neto / 200`
- `R:R planeado` calculado con el precio de entrada **real** del exchange.

El R:R devuelve nulo si el stop y el target quedan del mismo lado de la entrada:
eso es un dato mal cargado, no un R:R malo.

### 1.3 · Alertas de disciplina

| Alerta | Condición | Se evalúa |
|---|---|---|
| STOP NO RESPETADO | pérdida > 1,2R | siempre (sale del P&L) |
| FUERA DE PLAN | R:R planeado < 3 | sólo con el plan cargado |
| AGUANTÓ DE MÁS | duración > 2 h | siempre |
| SIN CHEQUEAR BTC | checklist marcado en "no" | sólo si se marcó |

El cumplimiento tiene **tres** categorías, no dos: cumple, no cumple y **sin plan
cargado**. Sin stop y target no se puede afirmar que una operación incumplió,
sólo que no se sabe.

### 1.4 · Comisiones maker/taker

Dos hallazgos contra la API de Bitunix:

1. **`roleType` está invertido.** Sobre 100 fills de cinco símbolos, las órdenes
   MARKET vienen etiquetadas MAKER y pagan 0,05%; las LIMIT vienen TAKER y pagan
   0,016%. Las tasas son correctas; las etiquetas, no.
2. **`get_history_trades` ignora `skip` y `startTime`**: las tres páginas
   devuelven los mismos 25 registros.

Por eso el desglose no usa los fills: se **deduce** de la comisión total. Una
posición tiene dos patas y cada una fue maker o taker; son cuatro combinaciones
y se elige la que explica lo cobrado. Validado al centavo contra la pantalla del
exchange (13,66386824 taker + 4,37092902 maker = 18,03479726).

### 1.5 · Estadística con incertidumbre

Expectativa en R con IC 95%, curva de equity en R con drawdown, histograma de R
y comparación cumple/no cumple.

El criterio es el mismo que el repo aplica a las señales del mapa: si el
intervalo cruza el cero, se dice que todavía no se puede afirmar nada, en vez de
presentar el promedio como un hecho.

### 1.6 · Aviso por Telegram

Reusa el bot que ya tiene la VM. Un mensaje cuando una operación cierra con más
de 1,2R de pérdida, y nada más.

El registro de "ya avisada" vive en la base. Al conectar por primera vez, el
historial se marca como avisado **sin mandar nada**: si no, el primer ciclo
disparaba 50 mensajes de golpe.

---

## Fase 0 — Relevamiento (2026-10-15)

`docs/ARQUITECTURA.md` con lo verificado en vivo contra la VM, y snapshots de
todos los JSON en `docs/snapshots/` para comparar antes y después.

Tres hallazgos que afectan la Fase 2:

- `hyperliquid-paper-trader` responde 200 en el 8089 aunque `docker ps` no
  muestre puertos: el error de `/quant` no es que el servicio esté caído.
- `liq-listener` corre pero `liq_events.jsonl` **no existe**: el stream
  `@forceOrder` no entrega nada desde esta red.
- El 8/10 fue **una** operación de −11,26R aguantada 35,9 h, no dos.

---

## 2026-11-21 — Documentación y archivo

- README nuevo, corto, como puerta de entrada; el anterior (primera etapa) quedó en `archivo/docs-viejos/`.
- Retirado a `archivo/` (con `git mv`): `QUICK_START.md`, `REACT_INTEGRATION.md`, `DEPLOY_TO_VM.md`, `cron_setup.sh`, `hyperliquid-monitor/`,
  `hyperliquid-paper-trader/` y las páginas estáticas viejas. `LIQUIDATION_LOGIC_EXPLAINED.md` pasó a `docs/`.
- `docs/ARQUITECTURA.md`: sección de actualizaciones del 2026-11-21.
