# Liquidation Logic — Explicación Línea por Línea

Cómo `collector.py` pasa de "Open Interest crudo de Binance" a "acá hay 460 BTC
de longs x10 esperando ser liquidados en $56.875".

---

## 🎯 La idea de fondo

Un **pool de liquidación** es un precio donde, si el mercado llega, se va a
ejecutar una cascada de cierres forzados. No es un dato que Binance publique:
hay que **inferirlo**. La cadena de inferencia es:

```
ΔOpen Interest  →  ¿cuántas posiciones se abrieron?
precio de la vela  →  ¿a qué precio entraron?
funding rate  →  ¿eran longs o shorts?
apalancamiento  →  ¿a qué distancia las liquidan?
tiempo + precio posterior  →  ¿siguen vivas?
```

Cada eslabón es una aproximación. El resultado es un mapa de probabilidad,
no una foto de las posiciones reales — nadie fuera de Binance tiene eso.

---

## 1️⃣ Fetch: el campo que casi todos escriben mal

```python
url = f"{BINANCE_API}/futures/data/openInterestHist"
params = {"symbol": SYMBOL, "period": PERIOD, "limit": limit}
...
df["open_interest"] = df["sumOpenInterest"].astype(float)
```

El endpoint devuelve **`sumOpenInterest`**, no `openInterest`. Ese otro nombre
pertenece a `/fapi/v1/openInterest`, que da sólo el valor actual. Lo mismo con
funding: el campo es **`fundingTime`**, no `fundTime`. Usar el nombre
equivocado no falla al escribirlo — falla con `KeyError` recién en runtime.

Límites de la API: 30 días de histórico máximo, `limit` hasta 500. Con velas
de 4h, 180 velas ≈ 30 días, que es todo lo que se puede pedir.

---

## 2️⃣ ΔOI: el error conceptual más común

```python
df["oi_delta"] = df["open_interest"].diff()
opened = df[df["oi_delta"] > 0].copy()
```

**Esto es lo más importante del archivo.**

Un OI *total* alto NO significa "se abrieron posiciones a este precio".
Significa "hay posiciones abiertas, quién sabe desde cuándo y a qué precio".
Si el OI viene en 100.000 BTC hace tres semanas y hoy sigue en 100.000, no se
abrió nada hoy — y sin embargo el nivel de OI es altísimo.

Las posiciones **nuevas** son el *incremento*: `OI(t) - OI(t-1)`. Sólo cuando
el OI sube entró dinero nuevo, y sólo ese dinero nuevo entró al precio de esa
vela. Por eso filtramos `oi_delta > 0`.

> Cuando el OI **baja**, se cerraron posiciones — pero no sabemos *cuáles*
> (¿las viejas? ¿las nuevas?), así que no se resta de ningún pool específico.
> De eso se encarga el decay y la limpieza por cruce, más abajo.

Después, el filtro de significancia que pide el spec:

```python
threshold = opened["oi_delta"].quantile(OI_PERCENTILE / 100)   # percentil 70
significant = opened[opened["oi_delta"] >= threshold]
```

Nos quedamos con el 30% de velas donde de verdad entró tamaño. Las aperturas
chicas dispersan el mapa sin aportar niveles accionables.

---

## 3️⃣ Precio de entrada

```python
df["hlc3"] = (df["high"] + df["low"] + df["close"]) / 3
entry_price = float(row["hlc3"])
```

Todas las posiciones abiertas durante una vela de 4h no entraron al mismo
precio, obviamente. `hlc3` (precio típico) es el proxy estándar del precio
medio de operación del período. Es una simplificación deliberada: asumir que
la cohorte entera entró al precio típico.

---

## 4️⃣ Long o short: dato real, no inferido

```python
def fetch_long_short_ratio() -> Optional[float]:
    url = f"{BINANCE_API}/futures/data/topLongShortPositionRatio"
    data = fetch_with_retry(url, {"symbol": SYMBOL, "period": PERIOD, "limit": 1})
    return float(data[-1]["longAccount"]) if data else None
```

Binance publica el reparto long/short real de los traders top, **por tamaño
de posición** (no por cantidad de cuentas — nos interesa el volumen, y un
trader con 50 BTC pesa lo que pesa). `longAccount` ya viene como fracción
0..1, lista para usar directo como `long_share`.

Esto reemplazó a la versión anterior, que *inferìa* el sesgo desde el funding
rate:

```python
def long_share_from_funding(funding_rate):
    skew = np.clip(funding_rate / FUNDING_SCALE, -1.0, 1.0) * MAX_SKEW
    return float(0.5 + skew)
```

El funding rate sigue siendo una señal real (ancla el perpetuo al spot: más
longs apalancados → el perpetuo cotiza arriba del spot → los longs le pagan a
los shorts → funding positivo), pero es **indirecta**. El día que se comparó
contra el dato real la diferencia fue grande: funding daba long_share ≈ 54%,
el ratio real de posiciones daba 67%. El collector ahora usa el dato real
como fuente principal y el funding sólo como **fallback** si ese endpoint
falla:

```python
ls_df = fetch_long_short_history()      # SERIE, una fila por vela de 4h
long_share = ls_df["long_share"].iloc[-1] if ls_df is not None \
             else long_share_from_funding(funding_rate)
```

`metadata.long_share_source` en el output dice cuál se usó (`"position_ratio"`
o `"funding_fallback"`) — nunca es ambiguo de dónde salió el número.

**Se pide la serie completa, no sólo el valor actual.** Cada cohorte se
reparte long/short con el sentimiento de *su* vela. Aplicar el `long_share`
de hoy a 30 días de historia es reescribir el pasado, y además hacía que el
heatmap (reconstruido del histórico completo en cada corrida) contara una
historia distinta de la de los pools (cuyas cohortes congelaron el valor del
día en que nacieron). El escalar de arriba queda sólo para mostrar en el
dashboard y como fallback cuando la serie no está.

**Esto importa muchísimo**: una versión más vieja de este collector asumía
`is_long=True` para todo. Resultado: cero pools por encima del precio, y todas
las barras "above current" del dashboard en 0. Un mapa de liquidaciones sin el
lado short es la mitad del mapa.

---

## 5️⃣ Reparto por apalancamiento

```python
LEVERAGE_WEIGHTS = {3: 0.15, 5: 0.25, 10: 0.35, 25: 0.25}
```

El ΔOI de una vela no es todo del mismo apalancamiento. Estos pesos modelan
que el retail se concentra en apalancamiento medio-alto y que x3 es
minoritario. **Son una heurística, no un dato** — es la suposición más débil
del modelo y el primer parámetro a calibrar si tenés datos mejores.

---

## 6️⃣ El precio de liquidación

```python
def calculate_liquidation_price(entry_price, leverage, is_long):
    if is_long:
        return entry_price * (1 - 1 / leverage + SAFETY_MARGIN)
    return entry_price * (1 + 1 / leverage - SAFETY_MARGIN)
```

Con apalancamiento L, tu margen es 1/L del tamaño de la posición. Perdés todo
el margen cuando el precio se mueve 1/L en contra. Por eso:

- **Long**: liquida **abajo**, a `entry × (1 − 1/L + margen)`
- **Short**: liquida **arriba**, a `entry × (1 + 1/L − margen)`

Con entrada en $78.000:

| L | mueve | long liq | short liq |
|---|---|---|---|
| x3 | 32,8% | $52.390 | $103.610 |
| x5 | 19,5% | $62.790 | $93.210 |
| x10 | 9,5% | $70.590 | $85.410 |
| x25 | 3,5% | $75.270 | $80.730 |

El `SAFETY_MARGIN` de 0,5% aproxima el *maintenance margin* + fees: Binance no
te liquida cuando llegás a cero, te liquida un poco antes. Por eso el long
liquida un poco **más arriba** que el 1/L teórico (menos caída necesaria).

> **Bug histórico de este repo:** el filtro de relevancia era `±20%` del precio
> actual. Un long x3 liquida a −33% — *nunca* entra en ±20%. El pool x3 estaba
> matemáticamente garantizado a salir vacío siempre. Ahora `PRICE_RANGE = 0.40`.

---

## 7️⃣ Decay exponencial

```python
def decay_weight(opened_at, now):
    age_days = (now - opened_at).total_seconds() / 86400
    return float(0.5 ** (age_days / DECAY_HALF_LIFE_DAYS))
```

Una cohorte de hace 3 semanas no sigue intacta: la gente cierra, toma
ganancias, agrega margen (lo que mueve su liq price), o el exchange ya la
liquidó sin que lo hayamos visto. El pool se **disuelve** con el tiempo.

Con media vida de 7 días: a los 7 días pesa 50%, a los 14 días 25%, a los 21
días 12,5%. Por debajo de `MIN_DECAY_WEIGHT` (1%, ≈46 días) la cohorte se
descarta del estado.

El decay se aplica **al agregar**, no mutando el volumen guardado. Así el
estado conserva el volumen original y el peso se recalcula en cada corrida
según la fecha — no hay pérdida acumulativa por redondeo.

---

## 8️⃣ Limpieza cuando el precio cruza

Éste es el mecanismo que hace que el mapa sea *un mapa* y no una acumulación
infinita de niveles.

```python
is_crossed = (
    (c["side"] == "long" and c["low_since"] <= c["liq_price"]) or
    (c["side"] == "short" and c["high_since"] >= c["liq_price"])
)
```

Si el precio ya bajó hasta el nivel de liquidación de un long, esos longs
**ya fueron liquidados**. El pool se consumió. Dibujarlo sería mentir.

Para eso cada cohorte guarda `low_since` / `high_since`: el mínimo y máximo
que vio el precio **desde que la cohorte se abrió**. Se inicializan al crearla
con un cummin/cummax hacia atrás:

```python
df["low_since"]  = df["low"][::-1].cummin()[::-1]
df["high_since"] = df["high"][::-1].cummax()[::-1]
```

> **Por qué hacia atrás:** el mínimo relevante para una cohorte abierta en la
> vela *i* es el de las velas *i..final*, no el de todo el histórico. Si se
> usara el mínimo global, una cohorte abierta ayer se marcaría como liquidada
> por una caída que ocurrió tres semanas **antes de que existiera**.

Y en cada corrida siguiente se actualizan con las velas nuevas
(`update_extremes`).

> **El watermark tiene que quedarse en la última vela CERRADA.** Este fue un
> bug real y silencioso: se guardaba el timestamp de la última vela que
> devolvía la API, que está *siempre* en formación. La corrida siguiente la
> excluía con `>`, y cuando esa vela por fin cerraba, el watermark ya había
> saltado a la próxima. Resultado: cada vela se leía **una sola vez, a los
> minutos de abrir**. Medido contra velas de 15m: el collector veía el 25%
> del rango real de cada vela de 4h. Los cruces se detectaban tarde o nunca,
> y quedaban pools fantasma en el mapa. Lo más engañoso es que cuanto más
> puntual corría el cron, peor era — saltearse una vela entera la leía
> completa. El fix son dos cosas juntas: watermark en la última vela cerrada,
> y comparación `>=` para volver a leer esa vela (es un min y un max, así que
> releerla es idempotente).

### Las lápidas

```python
retired.add(cohort_key(c))
```

Sutil pero crítico: Binance sigue sirviendo esas mismas velas de 4h en el
histórico de OI durante 30 días. Si simplemente borráramos la cohorte
liquidada, la corrida siguiente la volvería a derivar del mismo histórico y
**el pool resucitaría**, inflando el volumen en cada ciclo.

Por eso las cruzadas se anotan en `state["retired"]` y se filtran al
incorporar cohortes nuevas. Las lápidas se descartan a los 35 días, cuando
Binance ya no sirve esa vela.

---

## 9️⃣ Estado acumulado entre corridas

El collector corre cada 15 minutos, pero las velas son de 4h. Sin dedup, la
misma vela se contaría 16 veces por día.

```python
seen = {cohort_key(c) for c in state["cohorts"]} | set(state.get("retired", []))
added = [c for c in new_cohorts if cohort_key(c) not in seen]
```

La identidad de una cohorte es `opened_at|leverage|side`. El orden en `main()`
importa:

1. `update_extremes` — actualiza las cohortes **existentes** con velas nuevas
2. agregar cohortes nuevas — que ya vienen con su rango correcto desde su apertura
3. `prune_cohorts` — limpiar cruzadas y evaporadas

Si se invirtieran 1 y 2, las cohortes recién creadas recibirían el rango de
precio de toda la ventana y se marcarían como liquidadas de entrada.

El estado vive en `liq_state.json` y se escribe de forma **atómica**
(`.tmp` + `os.replace`), para que el frontend nunca lea un JSON a medio
escribir.

---

## 🔟 Agregación final

```python
agg = df.groupby(["bucket", "side"], as_index=False)["volume"].sum()
agg["price"] = agg["bucket"] * price_bucket + price_bucket / 2
```

Los niveles se agrupan en buckets y el precio reportado es el **centro del
bucket**, no un valor arbitrario de los que cayeron adentro. Se agrupa por
`(bucket, side)` para no fusionar longs y shorts que casualmente liquidan al
mismo precio — son pools distintos con significado opuesto.

`price_bucket` ya no es una constante fija — sale del ATR de la corrida. Ver
la sección siguiente.

---

## 🔟.5 Buckets y rango adaptativos por volatilidad

```python
def compute_atr(klines_df, period=14):
    prev_close = klines_df["close"].shift(1)
    tr = pd.concat([
        klines_df["high"] - klines_df["low"],
        (klines_df["high"] - prev_close).abs(),
        (klines_df["low"] - prev_close).abs(),
    ], axis=1).max(axis=1)
    return float(tr.tail(period).mean())

def adaptive_bucket_and_range(atr, current_price):
    bucket = round(atr * BUCKET_ATR_MULT / 25) * 25          # ≈ 60% del ATR
    range_frac = (atr / current_price) * RANGE_ATR_MULT       # ver tabla abajo
    return clamp(bucket, 50, 2000), clamp(range_frac, 0.15, 0.60)
```

Un bucket de $250 y un rango de ±40% eran razonables el día que se eligieron
esos números — pero no significan lo mismo con un ATR(14, 4h) de $400 que con
uno de $2.000. Fijos, sobre-agrupan en mercados calmos (varios niveles reales
se funden en un bucket gigante) y sub-agrupan en volátiles (ruido de precio
fragmenta lo que en la práctica es el mismo nivel).

**True Range**, no sólo rango intra-vela: `max(high-low, |high-close_prev|,
|low-close_prev|)`. Importa en cripto — el mercado no cierra nunca, así que
puede haber salto entre el cierre de una vela de 4h y la apertura de la
siguiente, y el rango intra-vela solo no lo captura.

Ejemplo real (2026-08-22, mercado en tendencia fuerte):

```
ATR(14,4h) = $1.735,4   ·   precio = $76.993,6

bucket = round(1735,4 × 0,6 / 25) × 25 = $1.050   (vs. $250 fijo)
range  = clip((1735,4/76993,6) × 45, 0.15, 0.60) = 0,60   (tope, vs. 0,40 fijo)
```

El rango pegó en el techo de 0,60 porque el ATR relativo (2,3% por vela) es
alto — el mercado venía de subir 20% en cinco días. Eso es *correcto*: en un
mercado así conviene ver pools más lejos, no menos. Los clamps (`50-2000` en
bucket, `0.15-0.60` en rango) existen para que un ATR patológico (un dato
corrupto, un flash crash de una vela) no mande estos números a valores
absurdos — no para impedir que se adapten de verdad.

`metadata.atr_4h`, `metadata.price_bucket` y `metadata.price_range` en el
output dicen exactamente qué se usó en cada corrida.

---

## 🔟.7 El score de imán

```python
def magnet_score(pools, current_price, d0=0.02):
    pull_up = pull_down = 0.0
    for levels in pools.values():
        for lvl in levels:
            d = abs(lvl["price"] - current_price) / current_price
            w = lvl["volume"] / (1 + d / d0) ** 2
            if lvl["price"] > current_price:
                pull_up += w
            else:
                pull_down += w
    total = pull_up + pull_down
    return (pull_up - pull_down) / total if total else 0.0
```

El desbalance simple (`Σ volumen arriba` vs `Σ volumen abajo`, que ya se
mostraba como "Presión" en el dashboard) trata igual un pool enorme a 2% de
distancia que uno igual de grande a 25%. No es lo mismo: el de 2% el precio
lo puede alcanzar en horas, el de 25% quizás nunca.

El score de imán pondera cada nivel por volumen **y** por cercanía con un
modelo de gravedad — el mismo peso `1/(1+d/d₀)²` que usan los modelos de
atracción física, aplicado a distancia relativa de precio. `d₀ = 2%` es la
distancia de referencia: un pool exactamente ahí pesa 1/4 de uno pegado al
precio (`d=0`); uno a 4× esa distancia pesa ~1/25.

Con los números de arriba: `pull_up = 62,28`, `pull_down = 137,90`, score =
`(62,28 − 137,90) / 200,18 = −0,3777`. La "Presión" simple del mismo momento
daba −70,2% — mucho más extrema, porque un pool P80 gigante y lejano (cerca
de $61-62k) domina la suma sin descuento por distancia. El imán lo descuenta
y da una lectura más realista de qué tira del precio *ahora*.

`metadata.magnet` en el output trae `score`, `pull_up` y `pull_down` — las
magnitudes brutas, no sólo la diferencia normalizada.

---

## 🔟.8 Simulador de cascadas (y por qué no hay confluencia con order book)

La idea original era comparar los pools proyectados contra el order book real
de Binance — si un pool coincide con un muro de bids/asks de verdad, es más
creíble. Se descartó **después de medir, no antes de intentarlo**: el
endpoint de profundidad de Binance sólo cubre ±0,37% alrededor del precio con
el máximo de 1000 niveles por lado. Los pools mayores viven a 1,5%–60% de
distancia. Construir la confluencia hubiera dado "sin datos" siempre —peor
que no tenerla, porque parece una señal que simplemente nunca dispara.

En su lugar: si no hay order book profundo real, el estándar es un **modelo
de impacto de raíz cuadrada** (Kyle / Almgren-Chriss) — estima cuánto se
mueve el precio al volcar un volumen dado, a partir de la volatilidad y el
volumen diario del mercado, sin necesitar ver el libro.

```python
def compute_sigma_daily_and_adv(klines_df):
    log_ret = np.diff(np.log(klines_df["close"].to_numpy()))
    sigma_daily = np.std(log_ret) * np.sqrt(6)   # 6 velas de 4h -> escala a diario
    adv_btc = klines_df.tail(7*6)["volume"].sum() / 7   # BTC/día, ult. 7 días
    return sigma_daily, adv_btc

def simulate_cascade(pools, current_price, direction, sigma_daily, adv_btc):
    # ordena los pools por cercania, asume que el primero se barre (el
    # disparador dado), y desde ahi pregunta si el impacto acumulado
    # alcanza al siguiente -- y al siguiente, en cadena
    ...
    impacto = CASCADE_IMPACT_K * sigma_daily * sqrt(volumen_acumulado / adv_btc)
```

**Por qué el volumen se acumula, no se suma por separado:** una cadena de 3
niveles no empuja como 3 impactos individuales — empuja con TODO el volumen
junto, porque para cuando el segundo nivel cae, el primero ya está sumado al
flujo. El modelo recalcula el impacto con el acumulado en cada paso.

**Verificado con datos reales (2026-08-22):** ATR alto, sigma_daily≈1,87%,
ADV≈208.000 BTC/día. Los pools individuales rondan 150-300 BTC — apenas
0,1-0,15% del volumen diario, así que el impacto de barrer uno solo es
mínimo (~0,03-0,04%) y no alcanza al siguiente nivel. **Profundidad 1 en
ambas direcciones no es una falla del modelo — es información real: hoy no
hay riesgo de cascada.** Se verificó también el caso donde SÍ se propaga,
con datos sintéticos calibrados a mano y comparados contra un cálculo
independiente paso a paso, antes de confiar en la lógica del loop.

`CASCADE_IMPACT_K = 0.5` es un coeficiente de la literatura, **no calibrado
contra este mercado específico** — igual que los pesos de apalancamiento, es
la parte más débil del modelo. `metadata.cascade.up/down` en el output trae
`depth`, `swept` (los niveles que caerían), `cumulative_volume` y `reach_pct`.

---

## 1️⃣1️⃣ El heatmap temporal

El spec pide eje X = tiempo. Eso requiere saber cómo se veía el mapa en cada
vela pasada, no sólo ahora.

```python
heatmap = build_heatmap(new_cohorts, klines_df, current_price)
```

Se calcula desde `new_cohorts` (derivadas del histórico completo) y **no**
desde el estado acumulado, justamente porque el estado ya podó las liquidadas.
Para el eje temporal queremos ver los pools **existir y después desaparecer**
cuando el precio los barrió — que es lo que hace que el gráfico cuente una
historia.

Para cada cohorte se camina hacia adelante con mínimo/máximo corrido:

```python
run_low, run_high = np.inf, -np.inf
for j in range(i, n):
    run_low = min(run_low, lows[j]); run_high = max(run_high, highs[j])
    if (is_long and run_low <= liq) or (not is_long and run_high >= liq):
        break                      # liquidada: no aporta más de acá en adelante
    grid[j] += c["volume"] * decay_weight(opened_at, times[j])
```

Se recorre el histórico completo y recién al final se recortan las últimas 30
columnas — si se recortara antes, las cohortes abiertas previo a la ventana no
aportarían nada y el borde izquierdo aparecería vacío.

Salida: `z_by_leverage[lev][fila_precio][columna_tiempo]`, lista para Plotly.

---

## 1️⃣1️⃣.5 Scorecard: ¿los barridos anticipan reversiones, de verdad?

Todo lo anterior es proyección. Esto es lo único que mide si la proyección
acierta contra lo que el precio hace después — la pregunta que separa "mapa
interesante" de "señal con la que operar".

El problema: el collector corre cada 15 min, no vela por vela. No puede
confirmar "cerró de vuelta en la siguiente vela" como hace `backtest.py`
(ver más abajo). Lo que sí puede hacer es un mecanismo de dos tiempos:

```python
# Cuando se detecta un barrido de CUALQUIER nivel (con su percentil de
# volumen como etiqueta; antes sólo P80+, pero con los niveles grandes lejos
# del precio eso acumulaba ~1-2 evaluaciones POR MES — se filtra al analizar,
# no al recolectar. Setup B sigue disparando sólo con mayores):
pending.append({
    "detected_at": now,
    "resolves_at": now + timedelta(hours=24),   # ~6 velas de 4h
    "side": c["side"], "reference_price": current_price,
})

# 24h después, en OTRA corrida: ¿llegó primero la reversión o el movimiento
# en contra? (collector.reversal_race)
hit = excursión_favorable_de_0.5%  llegó ANTES que  excursión_adversa_de_0.5%
```

**Por qué una carrera y no "¿tocó +0,5% alguna vez?"** — que es como estaba
antes. Ese criterio parece razonable y no mide nada: sobre 493 ventanas de
24h tomadas al azar, *sin ningún barrido de por medio*, BTC toca +0,5% el
79% de las veces y −0,5% el 74%. Un scorecard así habría marcado ~75% de
acierto para siempre, midiendo la volatilidad de BTC en vez del valor
predictivo del mapa. Exigir que la favorable llegue **antes** que la adversa
convierte esto en una pregunta que se puede perder.

Un empate (ambos umbrales tocados dentro de la misma vela de 4h) cuenta como
fallo: no hay forma de saber el orden con esa granularidad, y el pesimismo
es el único sesgo que no infla el resultado.

**El hit rate no se lee solo.** La carrera tiene *tres* resultados —
favorable primero, adversa primero, o ninguna dentro del horizonte — así que
su tasa base no es 50%, y además depende del régimen. El collector la mide
sobre el mismo histórico y la publica en `metadata.scorecard.base_rate`. Sólo
hay señal si el hit rate la supera.

**"Mayor" se define igual que en el backtest** (percentil 80 de volumen), pero
calculado sobre las cohortes tal como estaban *antes* de podar — después de
`prune_cohorts` las cruzadas ya salieron de `state["cohorts"]` y no habría
con qué compararlas.

Tres decisiones que evitan resultados falsos:

1. **Si el horizonte no venció, no se evalúa.** No hay forma de saber a las 2
   horas si algo que se juzga a las 24 revirtió — forzar un veredicto
   temprano sería inventar un dato.
2. **Si venció pero todavía no llegaron velas nuevas que cubran ese período,
   se deja pendiente una corrida más.** Mejor tarde que con un veredicto
   sobre datos que no existen.
3. **Rolling window de 50**: el scorecard olvida evaluaciones viejas, igual
   que el decay olvida cohortes viejas — la pregunta relevante es "¿cómo
   viene funcionando esto últimamente?", no un promedio histórico que se
   vuelve cada vez más difícil de mover.

`metadata.scorecard` en el output trae `n` (evaluaciones resueltas),
`hit_rate`, `base_rate` (contra qué compararlo), `base_rate_by_side`,
`criterion`, `target`, `horizon_hours` y `pending` (cuántas siguen en
observación). Con el collector recién actualizado, `n` empieza en 0 —
necesita que pase tiempo real para acumular veredictos. La carrera está
verificada con casos sintéticos que cubren los cuatro desenlaces (favorable
primero, adversa primero, empate en la misma vela, ninguna de las dos).

---

## 🔄 Ejemplo end-to-end

**Entrada** (una vela de 4h):

```
timestamp    2026-08-20T08:00:00Z
OI(t-1)      105.200 BTC
OI(t)        105.900 BTC     →  ΔOI = +700 BTC
high/low/close  78.400 / 77.600 / 78.000  →  hlc3 = 78.000
funding      +0,0087%        →  long_share = 0,5435
```

**Reparto x10** (peso 0,35):

```
volumen x10 total = 700 × 0,35             = 245,0 BTC
  longs  = 245,0 × 0,5435                  = 133,2 BTC  → liq $70.590
  shorts = 245,0 × 0,4565                  = 111,8 BTC  → liq $85.410
```

**Tres días después**, precio en $77.200:

```
decay = 0,5^(3/7)                          = 0,743
long  133,2 × 0,743 = 99,0 BTC   @ $70.590 → bucket 70.625, VIVO
short 111,8 × 0,743 = 83,1 BTC   @ $85.410 → bucket 85.375, VIVO
```

Si en esos 3 días el precio hubiera tocado $70.500, la cohorte long se marca
`crossed`, se anota en `retired`, y desaparece del mapa para siempre.

---

## 🔑 Puntos clave

1. **ΔOI, no OI total.** Las posiciones nuevas son el incremento.
2. **Los dos lados.** Longs liquidan abajo, shorts arriba. Sin el funding rate
   no se pueden separar.
3. **El rango debe cubrir el apalancamiento más bajo.** x3 liquida a −33%; un
   filtro de ±20% lo borra del mapa entero.
4. **Los pools se consumen.** Si el precio cruzó, el pool ya no existe.
5. **Las lápidas evitan zombies.** Sin ellas el histórico de 30 días de Binance
   resucita cada pool liquidado en cada corrida.
6. **Todo esto es inferencia.** Los pesos de apalancamiento y el mapeo de
   funding son heurísticas. Los números reales de posiciones sólo los tiene
   Binance. Lo que sí es real y verificable: las liquidaciones ejecutadas del
   WebSocket `forceOrder`, que llegan por `liq_listener.py`.
