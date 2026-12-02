# Plan de investigación: de los papers a los bots

Escrito el **2026-10-31**. Es un plan de trabajo, no un resumen de resultados:
lo que está medido vive en [VALIDACION_LIQUIDEZ.md](VALIDACION_LIQUIDEZ.md) y
en los commits de `iman_test.py`, `carrera_test.py` y `rango_test.py`.

---

## 0. Lo primero, porque cambia el plan

**El curso de Oxford no es un cuerpo de estudios comprobados.** Es el *Oxford
Algorithmic Trading Programme* de la Saïd Business School, dictado por
GetSmarter: **seis semanas, no técnico**, dirigido por Nir Vulkan. El temario
es introducción a finanzas clásicas y conductuales, trading sistemático,
análisis técnico, diseño de sistemas y **criterios de evaluación de modelos
sistemáticos**.

Vale la pena decirlo claro porque cambia qué esperar de él:

- **No** trae estrategias con edge demostrado que podamos copiar.
- La investigación propia de Vulkan es de **diseño de mercados, subastas y
  e-commerce**, no de estrategias de cripto.
- Lo que **sí** aporta es el módulo 5, los criterios de evaluación. Y eso es
  exactamente lo que este proyecto necesita y ya viene construyendo a mano.

**Conclusión operativa:** el curso es opcional y su valor es ordenar
vocabulario y criterios de evaluación. **Las estrategias tienen que salir de
los papers, y la validación de la metodología de López de Prado** (sección 3).
No conviene esperar al curso para empezar.

---

## 1. De dónde partimos (no re-derivar esto)

Ya medimos sobre 28 días y 12 símbolos. Está cerrado:

| Hallazgo | Estado |
|---|---|
| A igual distancia, los pools grandes se tocan más (60/60 celdas, dosis-respuesta) | **positivo y sólido** |
| Ese efecto sobrevive a la carrera contra el stop: +0,2 a +0,4R | **positivo, regime-neutral** |
| Pero la expectativa absoluta neta de comisiones da ≈ 0 | **negativo** |
| El score del imán está contaminado por la dirección reciente | **inservible como señal direccional** |
| El fade del rango acierta 58% pero con R:R 1,1 no paga comisiones | **negativo** |
| Barridos de pools: 44,2% contra tasa base 47,4%, p=0,726 | **sin evidencia** |
| Fibonacci, score de Hyperliquid, setups C y S | **nulos** |

**La lectura que ordena todo lo que sigue:** el mapa funciona como **filtro de
nivel**, no como señal direccional. Vale +0,2 a +0,4R elegir el pool grande,
pero no te dice para dónde va el precio. La dirección tiene que venir de otro
lado, y ahí es donde los papers pueden aportar algo que nosotros no tenemos.

---

## 2. Los papers que importan, y por qué

No es una bibliografía: es una lista de lectura con un motivo cada una y un
entregable. Ordenada por lo que más puede cambiar el bot.

### 2.1 Order flow a 4–12 horas — leído completo el 2026-10-31

**"The Quarter-Hour Effect"** (Kim & Hansen, arXiv 2607.09426, 76 páginas).

Lo que dice de verdad: el desbalance de órdenes medido en los **primeros 10
segundos de cada cuarto de hora** predice retornos acumulados a 4–12 horas;
significativo al 95% en 4 de 6 contratos en cada horizonte de ese rango, con
pico entre 8 y 12 horas. Muestra enero 2021–octubre 2024, seis perpetuos de
Binance.

**Lo que NO dice, y la primera versión de este plan pasó por alto:**

- **No hay una sola mención de costos de transacción ni de Sharpe** (cero
  apariciones en 76 páginas). No se sabe si es operable.
- Los coeficientes son pendientes de regresión; el propio paper aclara que no
  deben leerse como impacto causal. El R² de 3,4% y el AUC de 0,60 que reporta
  son del retorno de apertura de 10 segundos, **no** del horizonte de 4–12h.
- **Necesita datos de operación a nivel de segundos.** Nuestras velas de 5m
  agregan todo el tramo y no permiten aislar los 10 segundos. No lo podemos
  replicar con lo que tenemos.

> **Corrección a un error mío:** el plan decía que si nuestro mapa rinde a
> 4–12h entonces "el bot opera en la banda equivocada" según este paper. Es una
> conflación: el paper mide desbalance de órdenes, no distancia a un pool.
> Nuestro barrido de horizontes (Fase 2) no confirma ni refuta nada de este
> paper.

### 2.2 Los de cascadas de liquidación — nuestro terreno

- **"Anatomy of a Crypto Cascade: Minute-Level Evidence from the October 2025
  Crash"** (Boon Chuan Lim, SSRN 6579278)
- **"Where does the criticality live? Early-warning signals are
  event-heterogeneous across seven crypto-perpetual liquidation cascades"**
  (arXiv 2607.27070)
- **"Two-Regime Liquidity Recovery After a Perpetual Futures Liquidation
  Cascade"** (SSRN 6636998)

Son la literatura más cercana a los datos que ya tenemos. El segundo estudia
**siete cascadas con datos de apalancamiento y flujo a 5 minutos** — la misma
granularidad que nuestro modelo por eventos.

Lo que buscamos específicamente: **señales de alerta temprana**. Si existen y
son replicables, es una señal direccional que hoy nos falta.

> **Reparo que ya trae el propio paper:** dice que las señales son
> *event-heterogeneous*, o sea que no se repiten igual entre eventos. Hay que
> leerlo esperando un resultado matizado, no una receta.

> **Entregable:** una lista de variables de alerta temprana que podamos
> calcular con lo que ya bajamos (OI, funding, basis, flujo), y un test de
> cada una contra su tasa base.

### 2.3 El canónico — qué está demostrado a horizonte largo

- **Liu & Tsyvinski (2021), "Risks and Returns of Cryptocurrency"**, *Review of
  Financial Studies* 34(6):2689-2727.
- **Liu, Tsyvinski & Wu (2022), "Common Risk Factors in Cryptocurrency"**,
  *Journal of Finance*.

Establecen momentum de series de tiempo, atención del inversor (Google Trends)
y un modelo de tres factores (mercado, tamaño, momentum).

**El reparo es grande y hay que tenerlo presente:** esos resultados son a
horizonte **semanal**, y el bot opera intradía. No son directamente
trasladables. Sirven para dos cosas concretas:

1. **Un filtro direccional de fondo.** Momentum semanal como sesgo, en vez de
   —o además de— la media de 50 barras de 4h que usamos hoy.
2. **Saber qué NO buscar intradía**, porque lo demostrado vive en otra escala.

### 2.4 Microestructura de alta frecuencia

**"High-frequency dynamics of Bitcoin futures: An examination of market
microstructure"** (ScienceDirect, BTC y ETH perpetuos en Binance, 2020–2024).

Mismo mercado, mismo instrumento, mismos años que operamos. Es el que
calibra expectativas realistas de costos, spread y profundidad.

---

## 3. La metodología de validación — la parte no negociable

Acá es donde el proyecto ya tiene disciplina y lo que falta es formalizarla.
La referencia es **Bailey & López de Prado**.

### 3.1 Por qué hace falta más que "el backtest dio positivo"

Ya nos pasó dos veces en esta misma semana:

- Los cortos de ETH daban **+0,71R**. Era la tendencia de octubre, no el mapa.
  Lo delató que los pools **chicos** también daban +0,54R.
- El fade del rango acertaba **58,5%** contra un nulo del 25%. Con R:R 1,11,
  las comisiones se comían exactamente la ventaja.

Un backtest positivo no es evidencia. Lo que convierte un backtest en evidencia
es **contra qué se lo compara** y **cuántas cosas probaste antes**.

### 3.2 Las cuatro puertas que cada bot tiene que pasar

**Puerta 1 — El nulo correcto, declarado ANTES de medir.**

No "¿gana plata?" sino "¿gana más que la alternativa trivial?". Y el nulo no
siempre es el obvio: comparar un pool contra un nivel vacío a la misma
distancia es **degenerado**, porque el precio toca a los dos a la vez. Hay que
escribir el nulo antes de ver el resultado.

**Puerta 2 — Deflated Sharpe Ratio y número de intentos.**

Bailey & López de Prado (2014), *Journal of Portfolio Management* 40(5):94-107.
El Sharpe hay que descontarlo por **cuántas configuraciones probaste**, más la
asimetría y curtosis de los retornos. Implica llevar un **registro de intentos**:
cada variante de parámetros que se prueba cuenta, aunque se descarte.

> **Entregable:** `intentos.jsonl` — una línea por configuración probada, con
> fecha, parámetros y resultado. Sin ese registro el DSR no se puede calcular y
> cualquier Sharpe que reportemos está inflado.

**Puerta 3 — Probability of Backtest Overfitting (PBO) y largo mínimo.**

Validación cruzada combinatoria: partir la serie, optimizar en unas particiones
y medir en las otras. El PBO estima la probabilidad de que la configuración
elegida rinda por debajo de la mediana fuera de muestra.

También: **minimum backtest length**. Con pocos datos, un Sharpe alto es lo
esperable por azar. Hoy tenemos **28 días de pools** — hay que calcular si eso
alcanza antes de seguir midiendo sobre esa ventana.

**Puerta 4 — Stress test.**

Lo que el backtest promedio no ve:

| Escenario | Qué prueba |
|---|---|
| Las siete cascadas del paper arXiv 2607.27070 | Comportamiento en el peor caso real |
| Comisiones ×2 y ×3 | Cuánta holgura tiene el edge (hoy: ninguna) |
| Slippage adverso en cada entrada | El stop perfecto no existe |
| Latencia: entrada una vela más tarde | Qué pasa si el cron se atrasa |
| Feed caído 15–60 min | Posiciones huérfanas |
| Régimen invertido (ventana alcista) | Si el edge era tendencia disfrazada |

El último es el más importante **y hoy no lo podemos correr**: los 28 días de
pools son todos bajistas. **Es el cuello de botella de todo el proyecto.**

### 3.3 El cuello de botella — y por qué no tiene la salida que yo creía

Casi todas las preguntas abiertas terminan en lo mismo: **sólo tenemos 28 días
de datos de pools, de un solo régimen.**

**La primera versión de este plan decía que se podía replayar el modelo sobre
ventanas anteriores. Es falso, y conviene dejar escrito por qué.**

`openInterestHist` con `period=5m` **retiene 29 días**. Está medido contra la
API el 2026-10-16 y verificado el 2026-10-31: un `startTime` de 29 días atrás
responde 200 y uno de 30 devuelve 400 con código -1130. El modelo es
determinístico, sí, pero su insumo no existe más allá de ese borde. **El pasado
no se puede reconstruir: se perdió.**

Y `liq_pools_eventos.py` baja 28 días de OI cada cinco minutos y los descarta.
Nada se persiste. Lo que cae por el borde de la ventana no vuelve nunca.

> **Lo único que se puede hacer es dejar de perder lo nuevo**, y cada día sin
> hacerlo es un día perdido. De ahí `oi_archivo.py`: guarda OI y long/short en
> `oi_historico_<SYMBOL>.jsonl`, incremental, en su propio espacio de nombres.
> Las velas no hacen falta: Binance las retiene para siempre y
> `historia_velas.py` ya las guarda.

**Consecuencia para el calendario:** la ventana crece **un día por día**. Para
tener un régimen alcista con el que comparar hay que esperar a que ocurra y
tenerlo archivado. No hay atajo, y ninguna cantidad de análisis sobre los
mismos 28 días lo reemplaza.

---

## 4. El plan, por fases

Cada fase termina en algo medible. No se pasa a la siguiente sin eso.

### Fase 1 — Dejar de perder datos (hecha, y es lo único que destraba el resto)

1. `oi_archivo.py` guardando OI y long/short por símbolo. **Hecho.**
2. Relleno inicial de los 28 días disponibles. **Hecho para los 12 símbolos.**
   Los primeros 7 arrancan el 03/10 y los últimos 5 el 04/10: un día de OI de
   esos 5 se perdió por la demora y no se recupera.
3. Cron diario a las 04:50 UTC. **Instalado el 2026-10-31.** Espera su turno
   hasta 12 minutos si el ciclo del mapa está usando la cuota.
4. **Puerta:** no hay puerta que cruzar; es esperar. La ventana crece un día
   por día y recién sirve para comparar regímenes cuando haya un tramo alcista
   adentro.

> **Cuidado medido el 2026-10-31:** el relleno inicial de dos símbolos consumió
> cuota suficiente para que el ciclo del mapa se quedara en **4/12 símbolos
> durante cuatro corridas** (23:02 a 23:17). Se recuperó solo en la siguiente.
> Por eso `oi_archivo.py` ahora cede al 40% del peso, muy por debajo del freno
> del cliente (70%), y por eso el relleno de los diez restantes va de a poco y
> mirando el log del mapa.

### Fase 2 — El horizonte (hecha)

Rehecha la carrera a 4, 8, 12, 24, 48, 72 y 120 horas.

**Para el mapa, no hay pico en 4–12h:** la expectativa **crece
monótonamente con el horizonte** y hace plateau en **48–72h**. (Esto es sobre
nuestro mapa de pools. No es una prueba del paper de Kim & Hansen, que mide
otra cosa; ver 2.1.)

Restando grandes − chicos dentro de cada dirección, que cancela el régimen:

    horizonte     4h     8h    12h    24h    48h    72h   120h
    media      +0.07  +0.17  +0.21  +0.25  +0.29  +0.31  +0.34

**Lo que esto dice del bot:** opera a 5m–4h, que es **la banda donde el mapa
casi no aporta** (+0,07R a 4h contra +0,31R a 72h). Un bot basado en el mapa
debería ser de varios días, no intradía.

> **Reparo:** a 120h las observaciones se solapan mucho dentro de una ventana
> de 28 días, así que ese n está inflado. El plateau defendible es 48–72h.

### Fase 3 — Lectura dirigida (hecha el 2026-10-31)

Se leyeron los textos completos de tres papers, extraídos localmente de los
PDF. **No se usaron resúmenes de herramientas**: ver el recuadro de abajo.

**Resultado, paper por paper:**

| Paper | Lo que dice | Qué se hizo con nuestros datos | Veredicto |
|---|---|---|---|
| *Where does the criticality live?* (Garcia Seuma, 7 cascadas) | **Ninguna variable es invariante entre eventos.** Única regularidad: la varianza del flujo de takers *baja* antes de las seis cascadas con datos, pasa un placebo de 300 ventanas, pero es "precursor poblacional, no alarma por evento". | — | **No usable como alarma.** |
| *Short-horizon mean reversion* (Kitron & Wengrowicz) | A 15 min hay reversión direccional en 90% de 183 pares. **Edge bruto máximo 1,3 pb contra 5 pb de costo: "demasiado chico para cubrir los costos".** | Replicado: BTC 52,03% y ETH 52,88% de acierto apostando contra la vela previa (IC95 sobre 50%), pero **+0,30 y +0,35 pb brutos**. Neto de 5 pb: −4,7 pb. Neto de 11 pb (taker Bybit): −10,7 pb. | **Real y no operable.** |
| *Quarter-Hour Effect* (Kim & Hansen) | Ver 2.1: sin costos, sin Sharpe, necesita datos de segundos. | No replicable con velas de 5m. | **Sin evidencia de que sea operable.** |

**Detalles de la replicación de reversión a 15 minutos** (13 meses de velas):
- **Se está apagando:** de agosto a octubre de 2026 el acierto de BTC es
  50,7–50,9% y el edge ≈ 0. Son meses sueltos con n chico, pero van todos en la
  misma dirección.
- **El condicionamiento por flujo agresivo replica sólo a medias:** en BTC sube
  de 51,2% a 54,5%; en ETH el edge bruto *baja* (0,15 contra 0,41 pb).

**Momentum semanal** (Liu & Tsyvinski, 2021, muestra original 2014–2018),
probado **fuera de su muestra** con 480 semanas de BTC y ETH (2017–2026), 8
lookbacks de 1 a 8 semanas. *Este párrafo se corrigió en la Fase 4: la primera
versión decía que "ninguna sobrevive a corregir por 16 pruebas", usando
Bonferroni, que es demasiado conservador cuando los 8 lookbacks están muy
correlacionados. Con el test de permutación el cuadro es otro:*

- El signo es consistente: el spread entre semanas tras señal positiva y tras
  negativa es positivo en las 16 combinaciones, de +0,5% a +2,6% por semana.
- **Muestra completa:** p de permutación del mejor de 8 ≈ 0,02 en BTC y en ETH.
- **Pero todo viene de 2017–2018.** Fuera de la muestra del paper (2019+, 408
  semanas): **p = 0,052 en BTC y 0,078 en ETH**, y el Sharpe queda **por debajo
  de comprar y mantener** (0,89 contra 0,95 en BTC; 0,79 contra 0,86 en ETH).
- Conclusión: es un sesgo débil que no se distingue del azar fuera de la
  muestra donde se publicó, y no mejora a no hacer nada.

> **Lección de método, medida hoy:** una herramienta de resumen web devolvió
> para el paper de reversión "horizonte de 1 a 5 segundos, edge de 1–5 pb que
> *supera* los costos". El paper dice 15 minutos y 1,3 pb contra 5 pb de costo,
> *demasiado chico para cubrir los costos*. Es la conclusión opuesta. Otra
> descarga devolvió texto inventado ("likely test…") en vez de reconocer que
> no podía leer el PDF. Cualquier cifra de un paper tiene que salir del texto
> completo.

**Puerta (Fase 3):** ninguna de las variables candidatas pasó a un setup. Es un
resultado, no un fracaso: siete cosas medidas dieron nulo antes de esto, y la
literatura recorrida es consistente con que el edge intradía en cripto es
menor que el costo.

### Fase 4 — Infraestructura de validación (hecha el 2026-10-31)

Todo en [validacion.py](../validacion.py), con 36 tests sobre series sintéticas
donde la respuesta correcta se conoce de antemano.

| Pieza | Qué hace | Archivo |
|---|---|---|
| Registro de intentos | Cuenta cuántas configuraciones se probaron, incluidas las descartadas. Idempotente: volver a correr un script no suma. | `investigacion/intentos.jsonl` |
| Deflated Sharpe, PSR, MinTRL, MinBTL | El Sharpe descontado por intentos, asimetría y curtosis | `validacion.dsr` |
| PBO por CSCV | Probabilidad de que la mejor adentro quede bajo la mediana afuera, **con su referencia de ruido** | `validacion.pbo_con_nulo` |
| Permutación | Sharpe de la mejor contra la misma búsqueda con el orden barajado | `validacion.permutacion_max_sharpe` |
| Stress | Costos x1/x2/x3, sin los mejores, peor ventana, remuestreo por bloques, corte por régimen | `validacion.estres` |

**El registro está sembrado con lo ya probado**, marcado como reconstruido y,
cuando el conteo no es exacto, como aproximado y redondeado hacia arriba:
237 configuraciones en 6 familias (la mayor, `mapa/carrera`, con ~200). No se
anotó Fibonacci porque no hay forma de saber cuántas variantes se probaron.

**Tres cosas que el propio módulo enseñó al probarlo, y que cambian cómo se lee:**

1. **Un PBO suelto es ilegible.** Sobre ruido puro (20 configuraciones, 1.600
   períodos) promedia 0,55 pero con desvío de 0,18: va de 0,23 a 0,89 según el
   dataset. Un 0,69 sobre ruido es normal. Por eso el veredicto lo compara
   siempre con el PBO de ruido de la misma forma y no con un corte fijo.
2. **El PBO no detecta un edge que vive en un solo tramo** (los bloques de ese
   tramo caen a ambos lados de la partición; sólo el 3,8% de las combinaciones
   los deja todos adentro). Ese caso —el de "era la tendencia de octubre"— lo
   atrapa el corte por régimen del stress, no el PBO.
3. **El DSR asume que sin habilidad el Sharpe es cero**, y eso es falso para
   una estrategia long/short sobre un activo con deriva. Por eso existe la
   permutación. Hay un test que fija el caso: retornos iid con deriva y cero
   predictibilidad dan PSR > 0,99 y p de permutación > 0,10.

**Primera aplicación real: momentum semanal** (`validar_momentum.py`, 16
intentos). Las tres puertas dicen cosas distintas, y esa es la razón de tenerlas:

    BTC · DSR 0,971 → "pasa"
          permutación 2019+ p=0,052 → no pasa
          PBO 0,364 con ruido p5 0,19 / p95 0,90 → dentro del ruido
    ETH · DSR 0,966 → "pasa"
          permutación 2019+ p=0,078 → no pasa
          PBO 0,720 → dentro del ruido

**Sólo el DSR habría dicho que pasa.** Además el stress muestra que sin el 5% de
mejores semanas el edge se vuelve negativo (−0,33% por semana en BTC, −0,55% en
ETH) y que la probabilidad de tocar −20% acumulado ronda el 60%.

**Puerta:** cumplida para setups que se expresan como una serie de retornos por
período. **NO está aplicada todavía a los setups del mapa**, por una razón que
conviene no esconder: las operaciones de `carrera_test` se solapan mucho en el
tiempo (cada pool es una operación y nacen miles al día), así que remuestrearlas
como independientes daría un stress optimista. Hace falta un bot del mapa de
varios días, con pocas operaciones por semana, para que esto se pueda aplicar
sin trampa. Eso es exactamente lo que la Fase 2 ya apuntaba.

### Fase 5 — El filtro de tamaño del mapa, con UNA hipótesis preescrita

**Escrita el 2026-11-01, antes de tener un solo dato nuevo.** Lo que sigue no se
cambia después de ver resultados; si hay que cambiarlo, se anota como un
intento nuevo en `investigacion/intentos.jsonl`.

**Por qué no se valida un bot sino un filtro.** Un bot del mapa tiene dos
preguntas independientes: (A) ¿el filtro de tamaño elige mejores niveles? y
(B) ¿de dónde sale la dirección? La Fase 5 prueba sólo (A). La (B) son los
candidatos de la Fase 6.

Y no se puede probar (A) con las operaciones de un bot. Muestra mínima para
distinguir la expectativa de cero al 95%, R:R 3 y costo 0,19R
(`investigacion/potencia.py`):

    exp. neta real    operaciones    a 2 por semana
         +0,20R            234          117 semanas
         +0,10R            936          468 semanas

Y la familia `mapa/carrera` lleva ~200 intentos: harían falta unos 10 años de
historia para que un Sharpe de 1,0 no sea esperable por azar. **El
descubrimiento ya gastó esa cuenta.** La salida legítima es **datos nuevos y
una sola hipótesis**: sobre datos que no se usaron para elegir, N vuelve a ser 1.

**Lo que la medición diaria corrige de lo ya dicho.** Las "60 de 60 celdas" y
las "16 de 16" contaban observaciones de un mismo día como independientes, y no
lo son. La unidad honesta es el día (`investigacion/potencia_spread.py`, 20
días, R:R 3, 72 h):

    BTC  +0,170R · t = 3,1 · autocorrelación +0,61 (t efectivo ≈ 1,5) · 13/20 días positivos
    ETH  +0,103R · t = 1,9 · autocorrelación −0,23                    · 13/20 días positivos

Positivo en 13 de 20 días no es significativo. El efecto es probablemente real
en dirección, pero **con la evidencia a nivel día es débil**, y el valor
observado está inflado por haberse elegido entre ~200 variantes.

**Una duda de método que la prueba nueva elimina.** El notional de un pool es
`norm × escala_actual / escala_al_nacer` y la escala baja con cada cierre de OI
*posterior* al nacimiento: el descubrimiento evaluó pools desde su nacimiento
con un notional que incluye futuro. La normalización por la mediana del día lo
absorbe en primer orden (la escala es común a los pools que nacen juntos), pero
no se confía en eso: `snapshot_pools.py` guarda los pools con el notional que
**existe al decidir**, que no se puede reconstruir después.

#### Preregistro (inmutable desde acá)

**H1, la única.** En BTC y ETH, en cada instante de decisión, entre los pools
vivos de un mismo lado a 1,2%–4,5% del precio, los de notional por encima de la
mediana de ese grupo alcanzan su precio antes que un stop a distancia/3 dentro
de 72 h con una expectativa mayor que los de notional por debajo.

| Elemento | Definición fija |
|---|---|
| Datos | `snapshots_pools/<SYM>/` (instantáneas con el notional vigente) y velas de 5m |
| Muestra fuera de muestra | instantáneas con hora de dato ≥ **2026-11-02 00:00 UTC**. Todo lo anterior es descubrimiento y no cuenta |
| Entrada | apertura de la primera vela de 5m posterior a la hora del dato |
| Objetivo / stop | el precio del pool / distancia ÷ 3 (R:R 3). Horizonte 72 h |
| Resultados | gana +R, pierde −1R; **un empate dentro de la misma vela cuenta como pérdida**; sin resolver = 0 |
| Grande / chico | notional > / ≤ la mediana de (símbolo, instantánea, lado) |
| Valor del día | promedio de (grandes − chicos) sobre las instantáneas del día, luego sobre los dos lados, luego sobre BTC y ETH |
| Estadístico | media de esos valores diarios |
| Inferencia | permutación de signos por **bloques de 5 días** (respeta la autocorrelación observada), 10.000 repeticiones, unilateral |
| Costos | no entran: se cancelan en la diferencia |

**Regla de decisión, fija.** Se evalúa **una sola vez, a los 120 días de datos
fuera de muestra**. Éxito si la media ≥ **+0,05R** y p < 0,05. A los 60 días se
revisa únicamente la integridad de los datos (huecos, días presentes) y **no se
decide nada**: mirar antes y parar si sale bien es la forma de fabricarse un
resultado. Si faltan más del 15% de los días, se extiende hasta completar 120.

| Resultado | Qué se hace |
|---|---|
| Éxito | El filtro entra como componente de cualquier bot del mapa. Ese bot todavía necesita una fuente de dirección (Fase 6) y pasa las puertas de la Fase 4 por su cuenta |
| Fracaso | La línea "tamaño del pool" se da por descartada. **No se prueban variantes** para rescatarla |
| Intermedio (media > 0 y p entre 0,05 y 0,20) | Se extiende **una vez** a 240 días y se decide ahí, sin más prórrogas |

**Potencia.** Con la desviación diaria y la autocorrelación medidas, detectar
+0,10R con 80% de potencia pide ~49 días (ETH) a ~105 (BTC), y +0,05R pide
~180. Con 120 días se detecta un efecto de +0,09R o más. **Un efecto real de
+0,05R no se detectaría con 120 días**: el piso de +0,05R de la regla es una
condición necesaria, no una promesa de poder verlo.

**Qué NO prueba.** No dice que haya un bot rentable: el filtro mejora el nivel,
no da la dirección, y la expectativa absoluta neta de comisiones sigue sin
demostrarse.

**Estado:** `snapshot_pools.py` escrito y probado (8 tests); la corrida manual
del 2026-11-01 guardó 24.835 pools de BTC y 18.986 de ETH (~530 KB). **Falta el
cron** (4 por día: 00, 06, 12 y 18 UTC), que requiere aprobación. Cada día sin
él es un día de los 120 que no corre; la fecha de arranque del preregistro
(2026-11-02) se mueve en consecuencia y se anota acá.

#### Pipeline por bot (sigue valiendo para cualquier bot nuevo)

```
nulo declarado por escrito
        ↓
backtest con la ventana larga disponible
        ↓
DSR descontado por intentos  +  permutación fuera de muestra  +  PBO vs su ruido
        ↓
stress test completo (incluye corte por régimen)
        ↓
paper trading con scorecard propio
        ↓
portón de LIVE: n efectivo ≥ 50, edge_probable, IC95 sin cruzar cero
```

El portón de LIVE ya existe en `modos.puede_ir_live` y no se toca.

**Regla:** un bot nuevo arranca en OFF, no en PAPER. Para un setup recién
escrito, simular resultados ya es demasiado cuando todavía no se sabe si
dispara cuando tiene que disparar.

### Fase 6 — Otras estrategias, desde papers (planificada, nada leído todavía)

**Lo que se pidió:** investigar estrategias distintas basadas en papers, porque
hay quien opera con muchas.

**El principio detrás de operar con muchas** (Grinold, *ley fundamental de la
gestión activa*): el ratio de información crece con la **raíz del número de
apuestas independientes**. N estrategias con edge y poca correlación entre sí
rinden más ajustadas por riesgo que una sola. Dos reparos propios de este
mercado:

- En cripto casi todo comparte un factor común (el mercado). Dos estrategias
  direccionales largas no son dos apuestas independientes. Las que sí aportan
  son las **neutrales al mercado** (carry, pares).
- Cada estrategia agregada trae su propia carga de validación. **Cada una va en
  su propia familia de `intentos.jsonl`**, y el portafolio se arma *antes*, con
  datos fuera de muestra: elegir las que mejor salieron de entre muchas es una
  selección más, y el DSR la tiene que descontar.

**Candidatos.** *La columna de literatura sale de memoria o de las búsquedas de
esta sesión y NO está verificada: ninguno de estos papers se leyó. El primer paso
de cada candidato es leerlo completo, con la regla de siempre (texto del PDF, no
resúmenes de herramientas).*

| # | Estrategia | Literatura a leer | Datos | ¿Los tenemos? | Por qué es distinta de lo probado |
|---|---|---|---|---|---|
| 1 | **Carry / captura de funding** (largo spot, corto perpetuo) | *Fundamentals of Perpetual Futures* (He, Manela, Ross, von Wachter): **leído completo**. *Crypto Carry* (Schmeling, Schrimpf, Todorov, BIS 1087): **NO leído**, el sitio del BIS bloqueó la descarga automática | funding de Binance | Sí | Neutral al mercado. **MEDIDO el 2026-11-01: el funding se comprimió a ~5% anual fuera de la muestra del paper y ~2-3% en 2026; neto de costo de capital queda en cero** (ver abajo) |
| 2 | **Tendencia con volatilidad objetivo** | Moskowitz, Ooi, Pedersen (2012); Liu & Tsyvinski | cierres diarios desde 2017 | Sí | Reusa `validar_momentum.py`. El momentum a secas dio sesgo débil; el escalado por volatilidad no se probó |
| 3 | **Pares BTC–ETH y alt contra BTC** | Gatev, Goetzmann, Rouwenhorst (2006), en acciones; buscar versiones cripto | cierres diarios y de 4h | Sí | Neutral al mercado; el edge, si hay, es de reversión del spread, no de dirección |
| 4 | **Funding como señal direccional** (aglomeración o tendencia) | Búsqueda del 2026-11-01: **ningún paper encontrado prueba el funding como predictor de retornos** | funding y velas diarias | Sí, desde 2019 | **MEDIDO el 2026-11-01: FRACASO.** Spearman −0,019, p = 0,46 (abajo) |
| 5 | **Factores transversales** (tamaño, momentum) | Liu, Tsyvinski & Wu (2022) | historia de muchas monedas | Parcial, con **sesgo de supervivencia** (las deslistadas no están) | Cross-section en vez de series de tiempo |
| 6 | **Rebote tras cascada** | los tres de cascadas ya leídos dicen que las señales son heterogéneas | caídas de OI en el archivo | Muestra muy chica | Poca muestra: sólo observación hasta que el archivo crezca |
| 7 | **Estacionalidad** (fin de semana, hora) | por buscar | velas | Sí | Máximo riesgo de minería de datos: **sólo con preregistro**, y última |

**Orden propuesto (revisado el 2026-11-01, tras medir 1 y 4):** 2, 3. El 4 se midió y fracasó. El carry era el primero
por una razón que resultó cierta pero insuficiente: sí tiene rotación baja (el
costo deja de ser el problema), pero **el edge mismo ya no está**. Cada
candidato repite el ciclo: leer el paper completo → preregistrar el nulo →
probarlo con `validacion.py` sobre historia larga → recién entonces paper
trading. El 4 (funding como señal de aglomeración) pasa a ser barato de
probar: ya existe la serie de funding y el cliente para bajarla.

#### Resultado del candidato 1: carry de funding (medido el 2026-11-01)

**Lo que dice el paper de perpetuos, leído completo** (109 páginas):

- Su estrategia **no es el carry a secas**: es una convergencia perpetuo/spot
  que abre cuando la desviación del precio teórico supera el costo y cierra
  cuando vuelve a cero, con posiciones abiertas **~5 horas en promedio**. Es de
  rotación alta. *La primera versión de este plan decía lo contrario.*
- Sharpe 3,35 en BTC con costos altos de minorista; 11,65 sin costos. Sample
  2020-07 a ~2024-03.
- **Su propia descomposición muestra el decaimiento:** el retorno por
  convergencia de precio en BTC fue 55,9% (2022), 36,2% (2023) y **3,3%
  (2024)**; el de funding 4,1%, 5,5% y 18,2%. Los autores escriben que "los
  spreads se vuelven mucho más cercanos y anclados a 0... el mercado es cada vez
  más eficiente".

**Lo medido** (`carry_test.py`, funding de Binance, largo spot + corto
perpetuo, "estar siempre", sin parámetros, N = 2 en el registro):

| | Hasta 2024-03 (muestra del paper) | 2024-04 en adelante (fuera) | 2026 hasta hoy |
|---|---|---|---|
| BTC, funding anual | +14,9% | **+5,5%** | +3,1% |
| ETH, funding anual | +18,6% | **+5,4%** | +2,1% |
| BTC, pagos negativos | 13,1% | 16,3% | 25,0% |

Restando 0 / 3 / 5 puntos de costo de capital del colateral en spot, el carry
fuera de muestra queda en **+5,5% / +2,5% / +0,5%** en BTC. La racha más larga
de pagos negativos seguidos fue de 6 días.

**Cómo leer esto:**

- El carry puro **dejó de pagar por encima de una tasa libre de riesgo**. Cargar
  riesgo de contraparte, de ADL y de liquidación del lado corto por 0–2,5%
  anual no es un negocio.
- **Los "Sharpe" de 20 a 37 de la tabla son un artefacto.** El funding casi no
  tiene volatilidad, y la serie no incluye el marcado a mercado ni el margen de
  las dos patas. No se deben leer como Sharpe de una estrategia.
- No se midió el resultado de precio de las dos patas, ni Bybit (el dato es de
  Binance), ni el costo de capital real: se muestra el neto para tres valores
  en vez de suponer uno.
- La parte de convergencia de precio del paper ya valía 3,3% en 2024 según los
  propios autores, así que **no se replica**: lo que quedaba por medir lo
  midieron ellos.

**Corroboración independiente (leída completa):** el survey de Borri, Liu, Tsyvinski y Wu (*Cryptocurrency as an Investable Asset Class*, arXiv 2510.14435v4, feb. 2026) documenta lo mismo con la definición de Schmeling et al.: Sharpe del carry 6,45 en 2020-2025, **4,06 desde 2024 y negativo en 2025**, funding medio ~8% con volatilidad 0,8%, y advierte sobre los productos de rendimiento construidos sobre ese funding.

**Lo que NO se pudo hacer:** leer *Crypto Carry*. El BIS devolvió una página
HTML en lugar del PDF; reintentar con otro user-agent habría sido eludir una
protección del sitio y no se hizo. Para leerlo: bajarlo a mano del sitio del BIS
(documento 1087) y dejarlo en una carpeta local; no depende de nada más.

#### Candidato 4: funding como señal direccional — PREREGISTRO

**Escrito el 2026-11-01 ANTES de calcular ninguna relación entre funding y
retornos futuros.** Lo único que se vio de la serie de funding fue su nivel por
año (carry de arriba); no su relación con el precio.

**Por qué es bilateral.** No hay paper que fije el signo. Hay dos historias
opuestas: (a) *aglomeración*: funding muy alto = largos apalancados que se
liquidan después, retorno futuro menor; (b) *tendencia*: el funding sigue a los
retornos pasados (lo muestra el paper de perpetuos) y la tendencia continúa,
retorno futuro mayor. Elegir una después de ver los datos sería fabricarse el
resultado, así que se prueba **si hay relación** y el signo se reporta como
hallazgo, no como supuesto.

**H1, la única.** En BTC y ETH, el funding diario estandarizado tiene una
relación no nula con el retorno de los 3 días siguientes.

| Elemento | Definición fija |
|---|---|
| Datos | funding de Binance (`fundingRate`) y cierres diarios UTC de los perpetuos USDT-M, 2019-09 a 2026-11-01 |
| Señal del día t | suma de los 3 pagos de funding del día UTC t, estandarizada con la media y el desvío de los **90 días anteriores** (sin incluir t) |
| Retorno a predecir | logaritmo del cierre de t+3 sobre el cierre de t. El funding de las 16:00 UTC ya se conoce al cierre de t: no hay mirada al futuro |
| Estadístico | correlación de Spearman entre la señal y el retorno, promediada entre BTC y ETH |
| Inferencia | desplazamientos circulares de la señal respecto de los retornos (10.000, desplazamiento mínimo de 30 días), bilateral. Conserva la autocorrelación de las dos series, que es alta |
| Tamaños | un solo horizonte (3 días), una sola ventana de estandarización (90 días): **N = 1** en el registro |

**Criterio de éxito, fijo.** Los tres a la vez:
1. |Spearman promedio| ≥ **0,05** y p bilateral < **0,05** en la muestra completa.
2. **El mismo signo** en los dos tramos: 2019-09 a 2023-12 y 2024-01 en adelante.
3. El signo se reporta; no se usa para decidir.

**Descriptivo, NO decide nada:** media del retorno a 3 días cuando la señal es
mayor que +2 y menor que −2, contra la media incondicional, con la cantidad de
días en cada caso. Se declara de antemano como descriptivo para que no se pueda
convertir después en una regla elegida a posteriori.

| Resultado | Qué se hace |
|---|---|
| Éxito | Recién entonces se diseña una regla operable, que **cuenta como familia nueva** y pasa las puertas de la Fase 4 con sus propios intentos y costos |
| Fracaso | El funding como señal direccional se da por descartado. **No se prueban otras ventanas, horizontes ni umbrales** |

**Lo que no prueba aunque dé éxito:** que haya una estrategia rentable. Una
correlación de 0,05 no paga costos por sí sola; es sólo la condición para que
valga la pena intentar una regla.

#### Resultado del candidato 4: el funding no predice el retorno a 3 días (2026-11-01)

Corrido con `funding_senal_test.py`, que implementa el preregistro de arriba tal
cual (commit e94c7d3, anterior al código). 14 tests sobre datos sintéticos
verifican, entre otras cosas, que la señal no mire el futuro y que dos series
persistentes e independientes no den "significativo".

    muestra: 2.438 días comunes a BTC y ETH, 2020-02-26 a 2026-10-29

    Spearman     BTC −0,0244 · ETH −0,0140 · promedio −0,0192
    nula por desplazamientos (p5 / p95 del promedio): −0,0451 / +0,0425
    p bilateral = 0,464

    2019-09 a 2023-12   n=1.405   promedio −0,0315
    2024-01 en adelante n=1.033   promedio −0,0095

**Criterio preregistrado:** (1) |rho| ≥ 0,05 y p < 0,05 → **NO**; (2) mismo signo
en los dos tramos → sí (los dos negativos, y chicos). **FRACASO.** Según lo
fijado, el funding como señal direccional se descarta y **no se prueban otras
ventanas, horizontes ni umbrales**.

**Una cosa que hay que decir, porque es tentadora.** El descriptivo, declarado
de antemano como sin valor de decisión, muestra retornos a 3 días mayores tras
funding extremo alto:

    BTC  incondicional +0,27%  ·  z > +2: +1,57% (n=92)  ·  z < −2: +0,86% (n=71)
    ETH  incondicional +0,28%  ·  z > +2: +0,91% (n=90)  ·  z < −2: +0,21% (n=64)

**No se debe leer como una regla.** El funding es muy persistente, así que esos
92 días no son 92 observaciones independientes (no se midió en cuántos episodios
se agrupan); y los dos extremos quedan por encima del promedio incondicional, lo
que no encaja con una relación monótona. Elegirlo ahora sería exactamente la
selección a posteriori que el preregistro prohíbe. Para probarlo con honestidad
haría falta una hipótesis nueva, preescrita, sobre datos posteriores a hoy, y con
extremos que ocurren en ~4% de los días no habría muestra útil en años.

**Lo que se aprendió del método:** la prueba por desplazamientos circulares
exige el *mismo* corrimiento para BTC y ETH. Desplazarlos por separado rompe la
dependencia entre ellos y da una nula demasiado angosta (p-valores demasiado
chicos); hay un test que lo fija.

### Fase 7 — Modelo de factores combinados (PREREGISTRO, 2026-11-01)

**Pedido:** algo que dé resultado y tenga en cuenta todos los factores. Se
asume desde el principio que es buscar el santo grial, y este documento está
escrito para poder decir *no* con la misma claridad con la que dice *sí*.

**Escrito ANTES de bajar un solo dato del estudio.** Lo que sigue es inmutable;
cualquier cambio es un intento nuevo y se anota en `investigacion/intentos.jsonl`.

#### Qué entra y qué no

Entran sólo los factores con **historia larga y pública**. Eso deja afuera, a
propósito y por ahora:

| Factor | Por qué no entra |
|---|---|
| Interés abierto de 5 min | Binance lo retiene 29 días; el archivo propio tiene semanas |
| Pools del mapa y su tamaño | 28 días de historia y un preregistro propio en curso (Fase 5) |
| Ratio long/short de cuentas | Misma retención corta |

Entran seis, todos calculables al cierre de cada día UTC con datos de ese día o
anteriores:

| # | Factor | Definición fija |
|---|---|---|
| 1 | Momentum | log(cierre_t / cierre_{t−28}) |
| 2 | Reversión corta | log(cierre_t / cierre_{t−3}) |
| 3 | Régimen de volatilidad | log( desvío 30 d de retornos diarios / desvío 180 d ) |
| 4 | Funding | promedio de los últimos 7 días del funding diario (suma de los 3 pagos) |
| 5 | Flujo de takers | promedio de los últimos 7 días de (2·compra_taker/volumen − 1) |
| 6 | Basis | promedio de los últimos 7 días de (cierre perpetuo / cierre spot − 1) |

Cada uno se estandariza con la media y el desvío de los **180 días anteriores**
(sin incluir el día t), y exige al menos 90% de la ventana con datos.

**Contaminación declarada.** Dos de estos factores ya se miraron solos en este
trabajo: el momentum semanal (sesgo débil fuera de muestra) y el funding (sin
relación a 3 días, p = 0,46). No es un descubrimiento limpio de cada uno: el
modelo los hereda con el conocimiento de que, aislados, no daban nada. El
punto de la combinación es probar si **juntos** hacen algo que por separado no.

#### El modelo

| Elemento | Definición fija |
|---|---|
| Activos | BTCUSDT y ETHUSDT (perpetuos USDT-M), cada uno con su modelo; cartera 50/50 |
| Datos | velas diarias del perpetuo (cierre, volumen, compra de takers), cierre diario spot, funding de Binance; desde 2019-09 |
| A predecir | y_t = log(cierre_{t+5} / cierre_t), retorno de **5 días** |
| Regresión | **cresta** (ridge) sobre los 6 factores estandarizados, **alfa = 10**, sin tunearlo |
| Entrenamiento | ventana móvil de **540 días**, reajustada cada **30 días**. Sólo con pares (t) cuyo objetivo ya está realizado en la fecha de reajuste (t ≤ T − 5) |
| Predicción | X_t · β, con y centrado en la media de la ventana de entrenamiento y **sin intercepto**: el modelo no puede ganar sólo por la deriva |
| Posición | cada 5 días: +1 si la predicción es > 0, −1 si es ≤ 0, 0 si falta algún factor |
| Costo | 7 pb por unidad de cambio de posición (un giro de largo a corto cuesta 14 pb) |
| Retorno del período | posición × y_t − costo × |posición − posición anterior| |
| Muestra fuera de muestra | **todo lo posterior al primer reajuste**: no hay parte "de entrenamiento" separada, cada predicción se hace con un modelo que no vio ese tramo |

Primer reajuste esperado hacia mediados de 2022, lo que deja ~4,4 años de
predicciones: el segundo tramo del mercado bajista de 2022, 2023 lateral, el
alcista de 2024 y 2025-2026.

#### Cómo se juzga

**Estadístico:** Sharpe anualizado de los retornos de 5 días **netos de costo**
de la cartera 50/50, `media / desvío × √(365/5)`.

**Nulo:** barajar bloques de **20 días** de los retornos diarios (el **mismo**
orden de bloques para BTC y ETH, para conservar su dependencia), reconstruir los
precios y los tres factores que salen del precio, dejar el funding, el flujo y
el basis alineados al calendario, y **rehacer todo el procedimiento**
(estandarización, reajustes, posiciones). 500 repeticiones. Conserva la deriva
y la distribución de retornos y destruye cualquier relación predictiva. Como se
rehace el ajuste completo en cada barajada, no hace falta descontar la
selección por separado.

**Criterio de éxito, los tres a la vez:**

1. Sharpe neto anualizado ≥ **0,5**.
2. p unilateral del Sharpe por el nulo de arriba < **0,05**.
3. Media neta **positiva en las dos mitades** del período fuera de muestra
   (partido en la fecha central).

**Descriptivo, NO decide nada** (declarado de antemano para que no se pueda
convertir después en una regla elegida a posteriori): Sharpe de comprar y
mantener 50/50 en el mismo período y correlación con la estrategia, retorno por
año calendario, fracción del tiempo largo y corto, rotación, y el signo medio de
cada coeficiente. **No se leen coeficientes para quedarse con "los factores que
funcionan"**: eso sería elegir sobre la misma muestra.

| Resultado | Qué se hace |
|---|---|
| Éxito | Se aplican las puertas de la Fase 4 (costos ×2 y ×3, sin los mejores períodos, corte por régimen, PBO, DSR) **antes** de pensar en operar. Un éxito acá no es un bot |
| Fracaso | El modelo de factores diarios con estos seis se da por descartado. **No se prueban otros alfas, ventanas, horizontes ni factores** para rescatarlo |
| Éxito del 1 y 2 pero no del 3 | Se anota como "depende del régimen" y se trata como fracaso |

**Cómo entra el mapa después.** El filtro de tamaño de pools sigue su propio
preregistro (Fase 5, 120 días). Si confirma, se agrega como un séptimo factor en
un **estudio nuevo y preescrito**, con su propia familia en el registro. No se
agrega a éste.

**Intentos:** familia `factores/combinados`, **N = 1** (un modelo, una
configuración). Las familias de los factores que ya se probaron solos no se
reinician.

**Expectativa honesta, escrita antes de medir.** Probabilidad baja. Todos los
factores individuales dieron cero o casi cero; combinar sólo ayuda si hay señales
débiles pero *independientes*, y con seis factores diarios y horizonte de 5 días
cabe esperar que el modelo no se distinga del azar. Si es así, el resultado útil
es saberlo con esta claridad y no seguir gastando tiempo en predicción
direccional con datos de precio.

#### Resultado de la Fase 7: el modelo de factores fue anti-predictivo (2026-11-01)

Corrido con `factores_estudio.py`, que implementa el preregistro tal cual
(commit 36f7ee8, anterior a los datos). 23 tests sobre datos sintéticos: que
ningún factor ni reajuste mire el futuro, que sobre ruido no dé significativo y
que una señal plantada sí se detecte.

    datos: 2019-09-01 a 2026-11-01 · fuera de muestra: 2022-03-08 a 2026-10-28
    339 períodos de 5 días · cartera 50/50 BTC + ETH

    Sharpe neto anualizado:  −1,020
    nulo (500 barajadas, procedimiento completo): mediana −0,134 · p95 +0,585 · máx +1,240
    p unilateral = 0,980   (el observado queda en el 2% inferior del nulo)
    por mitades: −0,536% / −0,667% por período

**Criterio preregistrado, los tres:** Sharpe ≥ 0,5 → NO · p < 0,05 → NO · media
positiva en las dos mitades → NO. **FRACASO.** Según lo fijado, el modelo se
descarta y **no se prueban otros alfas, ventanas, horizontes ni factores**.

**Esto no es "cero", es al revés.** Descriptivo, sin valor de decisión:

| | acierto de dirección | bruto por período | costo | neto |
|---|---|---|---|---|
| BTC | 47,2% | −0,787% | 0,034% | −0,820% |
| ETH | 45,4% | −0,346% | 0,037% | −0,382% |

El costo explica el 6% de la pérdida. El Sharpe **sin costos** es −0,96. La
pérdida es de dirección, y está a 2,2 errores estándar de cero. Perdió en cada
año calendario del período.

**La tentación de invertirlo, y por qué no.** Con la señal al revés el Sharpe
bruto sería +0,96. No es un resultado utilizable: (1) se elegiría **después de
ver** que perdió, que es exactamente la selección que el preregistro prohíbe;
(2) lo que se mostró es que *este procedimiento de entrenamiento* aprende
relaciones que luego se invierten, no que "lo contrario" sea una señal estable;
(3) ya hubo un caso así en este proyecto, el score de Hyperliquid, y la lección
fue no invertir una estrategia por una muestra corta. Si el efecto fuera real
aparecería en datos posteriores a hoy.

**Tres cosas del código que el estudio enseñó, ninguna a favor del resultado:**

1. **Un recorte de datos "inocente" cambió el resultado preregistrado.** Para
   arreglar el nulo recorté los datos al primer día con perpetuo de *ambos*
   símbolos; eso le quitó a BTC 87 días de historia, corrió su primer reajuste
   de 2021-12 a 2022-03 y el Sharpe observado pasó de −1,020 a −0,982. El
   preregistro dice "desde 2019-09", así que el recorte era una desviación. Se
   revirtió y el nulo se arregló barajando sólo la ventana común, con un test que
   fija que el tramo previo de BTC no se toca.
2. **Los NaN del tramo previo contaminaban todo el precio reconstruido** en cada
   barajada, y la primera corrida devolvió 0 repeticiones válidas. Ahora el nulo
   se niega a seguir si descarta más del 5%, en vez de calcular un p-valor sobre
   un subconjunto sesgado.
3. **El mismo corrimiento de bloques para BTC y ETH** conserva su dependencia; por
   separado la nula queda demasiado angosta.

#### Balance de todo lo medido (Fases 2 a 7)

| Qué | Resultado | Estado |
|---|---|---|
| Filtro de tamaño de pools (descubrimiento) | probable en dirección; a nivel día débil (BTC t efectivo ≈ 1,5, ETH 1,9) y elegido entre ~200 variantes | **Fase 5 en curso**, evaluación a los 120 días de datos nuevos |
| Mapa con dirección propia (imán) | contaminado por la dirección reciente | descartado como señal |
| Barridos de pools | 44,2% contra tasa base 47,4% (p = 0,73) | sin evidencia |
| Fade del rango | acierta 58,5% con R:R 1,1; neto +0,05R en BTC | no operable |
| Reversión a 15 min | real (52,0% y 52,9%), +0,3 pb contra 5–11 pb de costo, y se apaga | no operable |
| Momentum semanal | fuera de muestra p = 0,052 y 0,078; no le gana a comprar y mantener | sesgo débil |
| Carry de funding | de ~15–19% anual a ~5,4% y ~2–3% en 2026; neto de capital ≈ 0 | comprimido |
| Funding como señal | Spearman −0,019, p = 0,46 | descartado |
| **Seis factores combinados** | **Sharpe −1,02, p = 0,98, anti-predictivo** | **descartado** |

**Lo que dice el conjunto.** Con precio, funding, flujo y basis a horizontes de
horas a una semana, en BTC y ETH, no apareció una fuente de dirección que supere
el costo. Cada candidato dio cero, algo menor que el costo, o al revés. Eso no
prueba que no exista; prueba que **no está en estas variables con estos métodos**,
y la literatura leída (cascadas, reversión, perpetuos, carry) apunta en la misma
dirección: lo publicado ya fue arbitrado.

**Lo que sigue en pie:** el filtro de tamaño del mapa, que es el único con
evidencia positiva —débil— y que ya tiene su prueba nueva corriendo. El resto de
la predicción direccional con datos públicos de precio se da por agotado.

### Fase 8 — Gestión de la salida del bot (PREREGISTRO, 2026-11-12)

**Pedido:** que el bot sea rentable y consistente. Se descartó agregar otro
filtro de tendencia: el bot ya opera sólo a favor del sesgo de 4H y del régimen
de BTC (todos sus trades de estas semanas fueron cortos con el mercado bajista).

**Escrito ANTES de reproducir una sola señal contra precios.** Cualquier cambio
es un intento nuevo y se anota en `investigacion/intentos.jsonl`.

#### Lo que se vio, y su valor

Sobre los 13 trades cerrados con entrada llenada (descriptivo, **no es una
prueba**): 9 perdieron, y de esos 9 **6 llegaron al objetivo después** de que los
sacaran por stop (entre 5 y 51 horas más tarde), y 5 habían llegado a 2–3R a
favor antes de volver al stop. El stop es de 0,28–0,43% del precio, del orden del
ruido de BTC. La dirección acertó y el trade perdió.

#### Pregunta y universo

¿Alguna regla de stop o de gestión mejora la expectativa neta frente a la
actual, sobre **las mismas señales**?

| | |
|---|---|
| Fuente | `bot_decisiones.jsonl` (17/10 a 12/11) |
| Señales | filas con la variante V1 aprobada y R:R ≥ 3, **primera fila de cada** (símbolo, lado, nivel objetivo); una fila nueva del mismo nivel tras 12 h sin aparecer es otra señal |
| Universo principal | BTCUSDT y ETHUSDT (lo único que opera el bot) |
| Robustez, no decide | los demás símbolos del archivo |
| Entrada | límite en `entry`; se llena si las velas de 5 min lo tocan en las 4 h siguientes; se llena al precio del límite |
| Velas con stop y objetivo a la vez | se cuenta el **stop primero** (conservador) |
| Horizonte | 72 h; si no tocó nada, se cierra a mercado al cierre de la vela 72 h |
| Costo | entrada maker 2 pb sobre todo el tamaño, más 5,5 pb (taker) sobre cada fracción que sale; en R, dividido por la distancia del stop |

#### Las seis reglas (fijas, no se agregan otras)

| Id | Regla |
|---|---|
| B0 | **Actual**: stop de la señal con el piso de 0,375%, objetivo de la señal, se exige R:R ≥ 3 después del piso |
| W75 | Stop a la mayor entre la distancia original y 0,75%; mismo objetivo; sin exigir R:R |
| W100 | Igual con 1,00% |
| M15 | Como B0; al llegar a +1,5R el stop pasa a la entrada |
| M20 | Como B0; al llegar a +2,0R el stop pasa a la entrada |
| P20 | Como B0; al llegar a +2,0R sale la mitad y el stop pasa a la entrada |

#### Cómo se juzga

Estadístico: **R neto medio por señal**, agrupando las señales por día UTC (las
señales del mismo día no son independientes). Contraste: la diferencia **pareada**
(regla − B0) por día, con 10.000 inversiones de signo.

**Una regla pasa sólo si cumple las cuatro:**

1. diferencia media (regla − B0) ≥ **+0,15R** por señal;
2. p unilateral < **0,01** (0,05 repartido entre las cinco alternativas);
3. R neto medio de la regla **> 0** (mejorar a B0 no alcanza si B0 pierde);
4. la diferencia tiene el mismo signo en las dos mitades del período.

Descriptivo, sin valor de decisión: acierto, R medio y máximo drawdown de cada
regla; cuántas señales llenan; cuánto del resultado viene de un solo día.

| Resultado | Qué se hace |
|---|---|
| Alguna pasa | **No se pone en el bot.** Se agrega como variante en sombra (registra lo que habría hecho) y se evalúa hacia adelante con datos nuevos |
| Ninguna pasa | El bot sigue como está. No se prueban otros umbrales ni reglas para rescatar una |

**Intentos:** familia `bot/gestion-salidas`, **N = 6**.

**Límites que se conocen de antemano.** ~26 días y **un solo régimen** (mayormente
bajista); unas pocas decenas de días con señales; con eso sólo se detectan
diferencias grandes. Un éxito acá es una hipótesis para la prueba en sombra, no una
conclusión. Y reducir pérdidas por salidas no crea una ventaja de dirección que la
estrategia no tenga: si B0 tiene expectativa negativa, mover el stop sólo cambia
la forma de perder.

**Expectativa honesta, escrita antes de medir.** Probabilidad baja-media de que
alguna pase. Es la hipótesis con mejor apoyo descriptivo de las últimas fases, pero
viene de 13 trades mirados después de que perdieron.

#### Resultado de la Fase 8: ninguna regla pasa (2026-11-12)

Corrido con `gestion_salidas_test.py` (20 tests), tal como quedó preregistrado.

    BTC+ETH: 173 señales en 23 días        R neto medio por señal (0 si no operó)
    regla  operadas  acierto   R medio   Δ vs B0      p     mitad 1  mitad 2
    B0         109     31%    +0,051
    W75        120     44%    +0,072    +0,021    0,404    +0,120   −0,027
    W100       120     52%    +0,065    +0,014    0,443    +0,103   −0,029
    M15        109     28%    +0,131    +0,081    0,081    +0,059   +0,092
    M20        109     29%    +0,100    +0,050    0,148    +0,123   +0,014
    P20        109     46%    +0,113    +0,063    0,191    +0,126   +0,031

Criterio: Δ ≥ +0,15R, p < 0,01, R medio > 0 y mismo signo en las dos mitades.
**Ninguna llega**: la mejor (M15) da +0,08R con p = 0,08. Según lo fijado, el bot
sigue como está y **no se prueban otros umbrales ni reglas**. El resto de los
símbolos (94 señales en 7 días, no decide) tampoco muestra una regla estable:
las que ayudan ahí empeoran en BTC y ETH, y al revés.

**Lo que dice, y lo que no.**

1. **Ensanchar el stop sube el acierto (de 31% a 44–52%) pero no el resultado.**
   Es lo que se esperaba de la aritmética: lo que se gana en acierto se pierde en
   R:R. Los 6 trades "que llegaron al objetivo después del stop" eran real, pero
   no se convierte en dinero moviendo el stop.
2. **El acierto de B0 es 31%, y es lo esperable.** Con R:R ≈ 3 el equilibrio está en
   ~30% de aciertos neto de costos. Los trades reales (2 ganadores de 10) son un
   resultado ordinario para ese acierto: con p = 0,31 y 10 trades, 2 o menos
   ganadores pasa ~36% de las veces. **Diez trades no distinguen un bot que
   funciona de uno que no.**
3. **B0 da +0,05R por señal, es decir casi nada, en 23 días de un solo régimen
   (mayormente bajista, con cortos a favor).** No se contrastó contra un nulo de
   deriva: positivo y chico no es evidencia de ventaja.
4. El reproductor es optimista en un punto: asume que tocar el límite es llenarse.
   En el exchange una parte de esos toques no se llena.

### Fase 9 — Sombra con activos más volátiles (PREREGISTRO, 2026-11-12)

**Para qué.** La Fase 8 dio un resultado inconcluyente por falta de muestra (173
señales, 23 días, un régimen). Con BTC y ETH solos, la muestra crece unos 5
trades por semana. Se agregan los otros diez símbolos del mapa **sin dinero y sin
tocar el bot real**, y se repite la comparación sobre datos **posteriores a hoy**.

**Los activos volátiles cambian tres cosas, y se tratan desde el diseño:**

| Qué cambia | Cómo se trata |
|---|---|
| El stop fijo en % no significa lo mismo (0,75% es 1,6 ATR en ETH y menos de 1 ATR en un alt) | Las reglas de stop ancho pasan a **múltiplos de ATR 1h**: WA16 = 1,6 ATR y WA21 = 2,1 ATR, que en BTC/ETH equivalen a las W75/W100 de la Fase 8 |
| El spread y el libro son peores: el 23/10 se achicó el universo por eso | El costo de cada señal usa **su** spread medido al generarla; las señales rechazadas por liquidez (volumen, spread, profundidad, muestras) **se excluyen y se cuentan** |
| Los stops a mercado se deslizan más cuando el activo se mueve | Se suma deslizamiento en las salidas por stop (o break-even) de **10% del ATR 1h** |

**Cómo se recolecta.** Instancia de sombra con su propio directorio
(`~/liq-sombra`): el mismo motor de señales y la misma variante V1, **sin
credenciales de Bybit y sin ejecutor**, así que no puede abrir una orden. Lee el
mapa del bot real por enlaces de sólo lectura. Cada corrida archiva sus señales
(el log de decisiones del bot está acotado a 5.000 filas). Símbolos: AAVE, ARB,
BNB, HYPE, NEAR, RUNE, SOL, XAUT, XRP y ZEC. BTC y ETH salen del bot real.

**Universo evaluado.** Señales **generadas desde 2026-11-13 00:00 UTC**, de BTC y
ETH (bot real) y de los diez de la sombra. Misma regla de extracción que la
Fase 8 (V1 aprobada, R:R ≥ 3 al emitirse, límite, setup A, primera fila de cada
(símbolo, lado, nivel) con hueco de 12 h), **más** el filtro de liquidez. Los
rechazos por tamaño y capital se ignoran: la sombra no tiene cuenta.

**Reglas (seis, fijas):** B0 (la actual, con piso 0,375% y R:R ≥ 3 tras el piso),
WA16, WA21, M15, M20, P20. Todo lo demás es como en la Fase 8 (entrada límite en 4
h, velas de 5 min, stop primero, break-even desde la vela siguiente, 72 h).

**Costo por señal (fijo).** Entrada maker 2 pb. Cada salida, 5,5 pb + spread de la
señal (en pb) sobre la fracción que sale. Las salidas por stop o break-even, además,
10% del ATR 1h. En R, dividido por la distancia del stop.

**Cuándo se evalúa: una sola vez**, con **≥ 250 señales** y **≥ 45 días distintos** y
no antes del **2027-01-15**. Antes sólo se miran conteos, tasas de llenado y
distribución de spreads: **ningún resultado**.

**Una regla pasa si cumple las cinco:**

1. diferencia media (regla − B0) por señal ≥ **+0,15R**;
2. p unilateral < **0,01** por inversión de signo de las sumas **diarias** (los
   símbolos de un mismo día se mueven juntos: el día es la unidad);
3. R neto medio de la regla **> 0**;
4. la diferencia es positiva en las **dos mitades** del período;
5. el R neto medio sigue **> 0 con el costo al doble**.

Descriptivo (no decide): resultado por símbolo, acierto, drawdown, señales
excluidas por liquidez, y cuánto aporta un solo día.

| Resultado | Qué se hace |
|---|---|
| Alguna pasa | Se pasa al bot **como variante en sombra dentro del bot real**, no como regla. Nunca directamente |
| Ninguna pasa | El bot sigue igual. No se prueban otras reglas sobre estos datos |

**Intentos:** se suman **2** a la familia `bot/gestion-salidas` (WA16 y WA21 son
variantes nuevas; las otras cuatro ya estaban contadas). Total: 8.

**Límites conocidos de antemano.** El régimen puede cambiar el sentido del
resultado: si el mercado es bajista todo el período, la muestra sigue siendo de
un solo régimen. Los símbolos no son independientes entre sí (por eso se agrupa
por día). La sombra asume que tocar el límite es llenarse, lo que en un activo
más ilíquido es más optimista que en BTC. Y una sombra sin ejecutor no mide la
fricción real de una orden.

**Expectativa honesta, escrita antes de medir.** Probabilidad baja. Lo único que
esto puede dar es una muestra más grande para decir con claridad que sí o que no.

#### Enmienda 1 a la Fase 9 (2026-11-16, ANTES de cualquier evaluación)

**Qué se miró antes de escribirla, y qué no.** Sólo conteos, instantes, moneda, lado, entrada, stop, objetivo y ATR de las filas archivadas.
**Ningún resultado en R, de ninguna regla.** La evaluación sigue cerrada (no antes del 2027-01-15).

**Por qué.** (1) El motor corre cada 15 minutos sin memoria: la misma oportunidad se emite una y otra vez, con entrada/stop/objetivo que derivan unos
centavos. La extracción de la Fase 8 sólo junta filas con el MISMO nivel objetivo exacto, y ese nivel se mueve cada ciclo del modelo: XAUT pasó por
37 niveles en 22 h (15/11 02:18 a 16/11 00:18) para una sola oportunidad (entrada ~3.830, stop ~3.845, objetivo ~3.754–3.761). Al 16/11 hay 70 señales de la
sombra que son 8 eventos si cada una ocupa 76 h, o 19 si basta un hueco de 12 h. (2) El bot real no apila: `regla_simbolo_repetido` impide una segunda entrada en el mismo símbolo y
lado mientras haya orden pendiente o posición, y hay tope de 2 posiciones y de correlación. La sombra corre el motor sin posiciones, así que ninguno se aplica. (3) El
nombre "monedas más volátiles" no describe cómo se eligió la lista (ver más abajo).

**1. La unidad de evaluación es el EVENTO, no la señal.** Por (moneda, lado), en orden de tiempo:

- La primera señal (de las que pasan la extracción de la Fase 8 y el filtro de liquidez) abre un evento en `t0`. **Sólo esa señal se evalúa**, con su entrada, stop y
  objetivo. Las que llegan después, mientras el evento está abierto, son re-emisiones: no cuentan (se registran y se cuentan aparte).
- **Si la entrada límite de esa señal NO se llena en las 4 h de validez** (misma regla del simulador: la primera vela de 5 min desde `t0`, dentro de las 4 h, cuyo rango toca el nivel),
  **el evento termina al vencer (t0 + 4 h)** y la moneda/lado queda libre: una señal posterior abre un evento nuevo. Es un evento **no llenado**.
- **Si se llena, el evento ocupa 76 h desde `t0`** (4 h de validez + 72 h de horizonte) y termina ahí, haya salido antes o no. Es un evento **llenado**. Después de `t0 + 76 h`
  una señal nueva abre otro evento.
- Todo esto se decide con precios y tiempos, nunca con el resultado en R.

**2. Umbral, contado en eventos LLENADOS.** Se evalúa una sola vez, con **≥ 100 eventos llenados** y **≥ 45 días UTC distintos con al menos un evento llenado**, y **no antes del
2027-01-15** (la condición de 250 señales queda reemplazada por ésta). Los eventos no llenados **se reportan aparte, con su tasa de llenado** (total y por moneda); no entran a las
medias ni al test.

**3. Tope por moneda.** Ninguna moneda aporta más de **15 eventos llenados** a lo que decide (15% del umbral de 100; se fija en absoluto para no depender del total, que sería circular). Si
una moneda tiene más, **se conservan los 15 más tempranos** por `t0` y el resto se excluye de las condiciones, pero se reporta. El umbral de 100 se cuenta **después** del tope, así que hacen
falta al menos 7 monedas contribuyendo.

**4. Las cinco condiciones no cambian**, ahora sobre eventos: (1) diferencia media (regla − B0) por evento ≥ +0,15R; (2) p unilateral < 0,01 por inversión de signo de las sumas **diarias**
(el día de `t0` es la unidad); (3) R neto medio de la regla > 0; (4) diferencia positiva en las dos mitades del período (cortado por la fecha mediana de los eventos); (5) R neto medio > 0 con el costo al
doble. B0 y las otras cinco reglas se simulan sobre la **misma** primera señal de cada evento.

**5. Nota de potencia, escrita antes de medir y SIN usar un solo resultado de esta muestra.** El error típico de la diferencia entre una regla y B0 por unidad se estima con la Fase 8 (otra muestra: BTC
y ETH, 173 señales, 23 días), despejando de cada (Δ, p) publicada: σ ≈ 0,63 a 1,28 R por unidad (mediana 0,95). Con p < 0,01 unilateral (z = 2,33) y potencia 80% (z = 0,84), la diferencia mínima detectable es
(z₀,₉₉ + z₀,₈₀)·σ/√N:

| σ por evento (R) | N = 100 | N = 150 | N = 200 |
|---|---|---|---|
| 0,8 | 0,25 R (potencia a +0,15R: 33%) | 0,21 R (49%) | 0,18 R (63%) |
| 1,0 | 0,32 R (20%) | 0,26 R (31%) | 0,22 R (42%) |
| 1,2 | 0,38 R (14%) | 0,31 R (21%) | 0,27 R (29%) |

**Lectura: con 100 eventos llenados sólo se detectan diferencias de ~0,3 R (entre 0,2 y 0,4 según σ). El umbral de aprobación (+0,15 R) está POR DEBAJO de lo que esta muestra puede ver:** una mejora verdadera de +0,15 R pasaría
el test de p < 0,01 sólo ~20% de las veces. Por eso un "no pasa" no descarta una mejora chica, y un "pasa" con diferencia cerca de +0,15 R sería suerte más probable que señal. Es una aproximación normal que
trata a los eventos como independientes dentro de cada día; el agrupamiento diario real puede dejar menos información efectiva.

**6. Lo que la sombra NO es.** **No replica el tope de 2 posiciones ni el de correlación** del bot real: mide señales (ahora eventos), **no una cartera**. Una sombra con diez monedas puede tener eventos simultáneos que el bot
real no habría tomado juntos. Los resultados no se leen como el retorno de operar el bot con más monedas.

**7. Sobre la lista de monedas.** Las diez de la sombra no son "las más volátiles": son las otras diez del mapa, cuya lista armó Ezequiel a mano el 2026-10-24 (commit 0b3ff08). XAUT (oro tokenizado) tiene un ATR 1h mediano de
0,13%, el más bajo de todas (BTC 0,47%). **La lista no cambia.** Lo que cambia es el nombre ("sombra de otras 10 monedas del mapa") y que XAUT se mira por separado en el descriptivo.

**8. Lo que no cambia.** Las seis reglas de salida, los costos, el filtro de liquidez, la extracción de la Fase 8 (incluido su hueco de 12 h), la ventana de 4 h y el horizonte de 72 h, las reglas de entrada y de stop del motor, la lista de
monedas y la fecha mínima. El JSONL crudo no se modifica: los eventos se calculan al evaluar, con una función determinista de (moneda, lado, `ts`, precios). **Intentos:** sin cambios (no se agregan reglas).

### Fase 10 — Wyckoff y estructura (PREREGISTRO, 2026-11-12)

**Pedido:** una capa de análisis de gráficos con Wyckoff y Smart Money, y poder
probarla como un bot más en paralelo. **Lo que ya se midió y no se repite:** los
Setups C (retroceso a FVG) y S (barrido de rango en la apertura de NY) y la batería
de `estrategias.py` (barridos de pools, spike de iniciación, continuación):
acierto alto con objetivos cercanos, expectativa neta ≤ 0 al resolver bien las
velas ambiguas. **Lo que nunca se probó:** rangos con spring/upthrust (Wyckoff) y la
estructura de mercado (BOS/CHoCH). Para eso hay **7 años** de velas de 1H y 4H.

**Escrito ANTES de detectar un solo evento.** Los parámetros son convenciones, no
se tunean.

#### Qué se detecta (todo con velas cerradas, sin mirar adelante)

| Evento | Definición fija |
|---|---|
| Pivote | máximo (mínimo) mayor que los 3 anteriores y los 3 posteriores; se conoce 3 velas después |
| BOS | cierre más allá del último pivote en el sentido de la tendencia |
| CHoCH | cierre más allá del último pivote contrario: la tendencia se da vuelta |
| Rango | las 40 velas previas con altura ≤ 6 ATR(14), al menos 2 toques (separados ≥ 3 velas) a cada extremo, a ≤ 15% de la altura |
| **Spring** | la vela perfora el mínimo del rango en ≥ 0,1 ATR y **cierra de vuelta adentro** |
| **Upthrust** | simétrico: perfora el máximo y cierra adentro |

La tendencia se inicializa con la primera ruptura de un pivote (esa no cuenta como
evento). Las fases completas de Wyckoff (clímax, test, SOS, LPS) **no se
automatizan**: son juicio visual y cualquier regla sería una elección sin
respaldo. Sólo se mide el subconjunto objetivo.

**Sin superposición:** entre dos eventos aceptados del mismo símbolo y timeframe
tienen que pasar ≥ 24 velas, para que los horizontes no se pisen.

#### Hipótesis principal (la única que decide)

**H1:** el retorno a **24 velas** después de un Spring es mayor que después de un
Upthrust. Estadístico: D = media(ret. bruto tras Spring) − media(ret. bruto tras
Upthrust), en log-retorno **sin firmar**: la deriva del mercado es común a los dos
y se cancela. BTC y ETH juntos, **cada timeframe por separado** (1H y 4H).

**Nulo:** se barajan las etiquetas Spring/Upthrust **dentro de cada (símbolo,
trimestre)**, 10.000 veces; p unilateral.

**H1 se cumple en un timeframe si pasa las cuatro:**

1. D > 0 con p < **0,025** (0,05 repartido entre los dos timeframes);
2. D ≥ **+0,30%** (el doble del costo de ida y vuelta de 0,15%: por debajo de eso
   no se puede operar aunque sea real);
3. D > 0 en BTC y en ETH **por separado**;
4. D > 0 en las dos mitades de los 7 años.

#### Secundario (se informa, no decide)

El mismo contraste para BOS_UP − BOS_DOWN y CHoCH_UP − CHoCH_DOWN, en cada
timeframe; retorno firmado contra entradas al azar de la misma dirección; y el
efecto del volumen (Wyckoff pide volumen bajo en el spring y alto en el upthrust).

| Resultado | Qué se hace |
|---|---|
| H1 se cumple en algún timeframe | Recién ahí se define un **bot aparte** con entrada, stop y objetivo, y se prueba con costos y R:R en un estudio nuevo y preregistrado |
| H1 no se cumple | La capa de análisis se hace igual, **marcada "sin ventaja medida"**; no hay bot Wyckoff |

**Intentos:** familia `wyckoff/eventos`, N = 6 (H1 y los dos secundarios, por
timeframe).

**Expectativa honesta, escrita antes de medir.** Probabilidad baja de que H1 se
cumpla: hay 7 años de datos y es un patrón popular y muy mirado, y lo popular suele
estar arbitrado. Aun así es la primera vez que se mide con una muestra grande, así
que el resultado va a valer en las dos direcciones.

#### Resultado de la Fase 10: H1 no se cumple, en ninguno de los dos timeframes (2026-11-12)

Corrido una sola vez con `wyckoff_estudio.py` (21 tests), con los parámetros
fijados de antemano. BTC y ETH, 2019-09 a 2026-11, retorno a 24 velas, eventos
espaciados por familia.

    1H   SPRING 334  UPTHRUST 313   D = −0,376%   p = 0,952   BTC +0,29% · ETH −1,07%
    4H   SPRING  71  UPTHRUST  79   D = −0,921%   p = 0,770   BTC −0,11% · ETH −1,77%
    (D = retorno tras Spring − retorno tras Upthrust; H1 pedía D > 0)

    secundarios (no deciden):
    1H   BOS_UP−BOS_DOWN −0,15% (p 0,95)    CHoCH_UP−CHoCH_DOWN −0,34% (p 0,97)
    4H   BOS_UP−BOS_DOWN −0,04% (p 0,90)    CHoCH_UP−CHoCH_DOWN −0,22% (p 0,14)

Las cuatro condiciones fallan en los dos timeframes. **No hay bot Wyckoff.** Según lo
fijado, la capa de análisis se hace igual, marcada "sin ventaja medida".

**Lo que no se hace con este resultado.** D es **negativo**: después de un
upthrust el precio subió más que después de un spring (en 1H, +0,29% contra
−0,09% de media). Es tentador invertir la señal. No: el signo se vio **después** de
medir, la hipótesis preregistrada era la otra, y es exactamente la selección que
el preregistro prohíbe. Además los tamaños son chicos (|D| < 1%), no sostienen
las dos mitades del período en todos los cortes y el ETH y el BTC no coinciden
en 1H. Si "un upthrust sigue de subida" fuera real, se anota como hipótesis nueva
y se prueba sobre datos que todavía no existen, igual que el resto.

**Lo que sí enseña.** Las mechas que perforan un extremo y cierran adentro no son,
en promedio, una señal de reversión: cuando el mercado perfora un nivel, tiende
más bien a seguir que a volver. Va en la misma dirección que el score de
Hyperliquid (momentum, no reversión) y que el momentum semanal: **en los datos
medidos, el precio sigue más de lo que vuelve.**

**Los detectores sí funcionan:** 334 y 313 eventos en 1H, 71 y 79 en 4H, sobre 7
años. El resultado negativo es sobre el patrón, no por falta de muestra.

### Fase 11 — Búsqueda con presupuesto, ronda 1: tendencia y pares (PREREGISTRO, 2026-11-12)

**Pedido:** seguir buscando estrategias y backtestear hasta encontrar una rentable y
consistente.

**Cómo se entiende, y por qué no es "hasta encontrar".** Si se prueban estrategias
hasta que una se ve bien, alguna se va a ver bien por azar: con 100 variantes, la
mejor suele tener un Sharpe alto sin ninguna ventaja. Por eso la búsqueda tiene
presupuesto: **lista cerrada por ronda, escrita antes de medir; un tramo de datos
reservado; corrección por cantidad de pruebas; y es un resultado posible que la
ronda termine sin ganadora.** Cada ronda siguiente tiene su propia lista y su
propio preregistro; no se reabren las anteriores.

**"Rentable y consistente", en números** (sin esto cualquier cosa califica):
Sharpe neto ≥ 0,7, drawdown máximo ≤ 45%, retorno neto positivo en al menos 4 de los
6 años de desarrollo, y que siga positiva en el tramo reservado.

**Lo leído.** Moskowitz, Ooi y Pedersen (2012), *Time Series Momentum* (JFE 104),
texto completo del PDF: signo del retorno de los últimos 12 meses, posición
proporcional a 1/σ con σ exponencial de centro de masa de 60 días, objetivo de 40%
anual. **Diferencia que importa:** sus resultados son de una cartera de **58
contratos de varias clases de activos**; la diversificación hace buena parte del
trabajo. Acá hay dos activos muy correlacionados, así que no se puede esperar su
Sharpe. Los parámetros de abajo son convenciones propias, no una réplica.

#### Datos, reserva y costos

| | |
|---|---|
| Activos | BTCUSDT y ETHUSDT, perpetuos de Binance, cierres diarios UTC desde 2019-09 |
| **Desarrollo** | 2019-09-09 a 2024-12-31 (todo lo que se mira para elegir) |
| **Reserva** | 2025-01-01 en adelante. **Se toca una sola vez**, sólo para el candidato que sobreviva el desarrollo |
| Contaminación declarada | En este proyecto ya se midió el comportamiento de estos precios hasta hoy (momentum, factores). La reserva **no es virgen**: por eso un sobreviviente además pasa por una sombra hacia adelante antes de cualquier dinero |
| Señal y posición | La señal se calcula al cierre del día t y se aplica al retorno del día t+1 |
| Costos | 10 pb por unidad de cambio de posición, más el **funding real** (un largo paga el funding, un corto lo cobra) |
| Cartera | 50/50 BTC y ETH, cada pata con su propia señal, rebalanceo diario |
| Volatilidad objetivo (cuando se usa) | apalancamiento = mín(2, 40% / σ̂), σ̂ exponencial con centro de masa 60 días, anualizada con √365 |

#### Candidatas (lista cerrada: 28 + 4)

| Familia | Regla | Configuraciones |
|---|---|---|
| **T1** Tendencia de series de tiempo | signo del retorno de los últimos k días; k = 20, 50, 100, 200; largo/neutral (LF) o largo/corto (LS); con y sin volatilidad objetivo | 4 × 2 × 2 = **16** |
| **T2** Ruptura de canal (Donchian) | entra al superar el máximo de N cierres, sale al perder el mínimo de N/2; N = 20, 55, 100; LF y LS; con volatilidad objetivo | 3 × 2 = **6** |
| **T3** Cruce de medias | (20, 100) y (50, 200); LF y LS; con volatilidad objetivo | 2 × 2 = **4** |
| **T4** Comprar y mantener con volatilidad objetivo | objetivo 40% y 60% | **2** |
| **P1** Pares ETH/BTC (neutral al mercado) | z del spread log(ETH/BTC) sobre w = 20 o 60 días; entra con |z| > θ (1,5 o 2,0), sale con |z| < 0,5 | 2 × 2 = **4** (familia aparte) |

**Intentos:** la familia `tendencia/diaria` entra con N = 28. Para el DSR se cuentan
además los 16 del `momentum/semanal` (misma idea): **N efectivo = 44**. Pares: N = 4.

#### Qué tiene que cumplir una candidata de tendencia

Sobre el **desarrollo**, en este orden:

1. Sharpe neto anualizado ≥ **0,7**.
2. Drawdown máximo ≤ **45%**.
3. Retorno neto positivo en ≥ **4 de los 6** años (2019 desde septiembre, 2020 a 2024).
4. Con costos ×3 y funding ×2, el Sharpe sigue siendo > 0.

De las que pasan 1 a 4, **gana la de mayor Sharpe** (una sola). A ella se le exige:

5. **DSR con N = 44 ≥ 0,95.**
6. **Permutación:** el Sharpe del máximo de la búsqueda tiene que superar al de la
   misma búsqueda sobre las series con los días **barajados en bloques de 20** (el
   mismo orden para BTC y ETH, 300 repeticiones), p < 0,05. Conserva la deriva y
   destruye el timing: si gana igual barajada, lo que gana es la deriva.

Y recién entonces se abre la **reserva**, una vez:

7. Sharpe neto > 0 y ≥ 50% del Sharpe de desarrollo, y drawdown ≤ 45%.

Descriptivo, sin valor de decisión: la comparación con comprar y mantener, el
resultado por activo, por año y la exposición media.

#### Qué tiene que cumplir un par (P1)

Sharpe neto ≥ 0,5 en desarrollo; DSR (N = 4) ≥ 0,95; permutación p < 0,05; positivo
en ≥ 4 de 6 años; |correlación diaria con BTC| < 0,3; con costos ×3 sigue > 0; y
positivo en la reserva.

| Resultado | Qué se hace |
|---|---|
| Sobrevive la ronda | **No va a dinero.** Se agrega a la **sombra** (sin ejecutor) por **al menos 90 días** hacia adelante y se reevalúa con datos que hoy no existen |
| Ninguna sobrevive | Se anota y se pasa a la ronda 2. **No se agregan variantes, parámetros ni activos** a esta ronda para rescatar una |

**Rondas siguientes (nombres, sin probar):** R2, factores transversales entre varias
monedas (con el sesgo de supervivencia declarado) y carry cruzado; R3,
estacionalidad, la última por ser la de mayor riesgo de minería de datos.

**Expectativa honesta, escrita antes de medir.** Probabilidad **media** de que alguna
candidata de tendencia sobreviva el desarrollo: BTC tuvo tendencias muy largas
(2020-21, 2023-24), y una regla de salida largo/neutral recorta bien el drawdown de
2022. Probabilidad **baja** de que además pase la permutación y la reserva: eso
exige que el timing aporte algo por encima de la deriva, y en el momentum semanal
no aportó fuera de muestra. Aun si todo se cumple, el resultado sería "menos riesgo
que comprar y mantener", no "más retorno": comprar y mantener rindió ~12× en este
período.

#### Resultado de la ronda 1: ninguna sobrevive, y lo que enseña (2026-11-12)

Corrido una sola vez con `tendencia_estudio.py` (22 tests). Desarrollo: 1.861 días
(2019-09 a 2024-12). **La reserva de 680 días no se abrió**, por código: sólo se
calcula si hay un sobreviviente.

    comprar y mantener 50/50 (descriptivo)     Sharpe 1,18   drawdown 76%

    las mejores de tendencia (todas largo/neutral con vol. objetivo, netas de costo y funding)
    Donchian 20 días        Sharpe 1,19   DD 29%   4 de 6 años+   con costos x3: 0,85
    Donchian 55 días        Sharpe 1,16   DD 25%   4 de 6 años+   con costos x3: 0,86
    TSMOM 50 días           Sharpe 1,13   DD 30%   4 de 6 años+   con costos x3: 0,78
    Donchian 100 días       Sharpe 1,10   DD 23%   4 de 6 años+   con costos x3: 0,82
    cruce 50/200            Sharpe 1,00   DD 31%   4 de 6 años+   con costos x3: 0,75

Pasan las condiciones 1 a 4 de desarrollo 11 de las 28. Gana **Donchian 20 días**
(Sharpe 1,19). Y ahí se cae:

    DSR con N = 44:          0,910     (se pedía ≥ 0,95)
    permutación del máximo:  p = 0,126  (se pedía < 0,05)

Según lo fijado: sin sobreviviente, la reserva no se abre y **no se agregan
variantes ni se relajan umbrales para rescatar una**.

**Pares ETH/BTC (P1): fracaso claro.** Sharpe entre −0,15 y −0,81 en las cuatro
configuraciones, con costos x3 peor todavía. El spread ETH/BTC no revierte de
forma operable a este horizonte.

**Lo que dicen los números, sin forzarlos.**

1. **La tendencia con volatilidad objetivo iguala el Sharpe de comprar y mantener
   (≈1,1-1,2) con un tercio del drawdown (23-31% contra 76%).** Es el resultado de la
   literatura y se reproduce, neto de costos y funding, y aguanta costos x3. Es una
   forma de **tomar menos riesgo por el mismo retorno ajustado**, no de ganar más.
2. **No se puede decir que sea habilidad de timing.** Con sólo 5 años de un
   mercado con deriva enorme, el máximo de la búsqueda no se distingue de lo que
   sale al barajar los días (p = 0,13) y el DSR queda en 0,91. Es compatible con que
   una regla simple de "estar largo cuando sube" capture la deriva con menos riesgo.
3. **Los cortos pierden.** Las versiones largo/corto rinden bastante menos (Sharpe
   0,3-0,8) que las largo/neutral: en este período vender en tendencia bajista
   costó más de lo que ganó.
4. **No es dinero fácil.** Comprar y mantener 50/50 rindió ~12x en el período, con
   caídas de 76%. La tendencia da una serie más llevadera, no un retorno mayor.

**Qué no se hace.** No se baja el umbral del DSR a 0,90 ni se mira la reserva "sólo
para confirmar": serían exactamente las decisiones que el preregistro existe para
impedir. **Sí queda una vía limpia:** las mejores configuraciones largo/neutral son
ahora una *hipótesis* (elegida después de ver el desarrollo) que se puede probar con
datos que todavía no existen, sin dinero. Eso es una sombra hacia adelante de ≥ 180
días con criterio propio, no una excepción a esta ronda.

### Fase 11b — Sombra de tendencia hacia adelante (PREREGISTRO, 2026-11-12)

**Qué es.** Las tres mejores configuraciones de tendencia de la ronda 1, corridas
**sin dinero** sobre datos que todavía no existen. **Es una hipótesis elegida
después de ver el desarrollo**, y por eso no hay nada que concluir de los números
anteriores: lo único que vale es lo que pase de acá en adelante.

| Config | Regla (la de la ronda 1, sin cambios) |
|---|---|
| T2_N20_LF_vt | Donchian 20 días (sale a 10), largo/neutral, volatilidad objetivo 40% |
| T2_N55_LF_vt | Donchian 55 días (sale a 27), largo/neutral, volatilidad objetivo 40% |
| T1_k50_LF_vt | signo del retorno de 50 días, largo/neutral, volatilidad objetivo 40% |

Referencia: comprar y mantener 50/50 BTC y ETH, sin volatilidad objetivo.

**Cómo se registra.** Una vez por día (00:12 UTC) se calcula la posición que decide
el cierre del día anterior y se **agrega** a `tendencia_posiciones.jsonl`. Sólo se
agrega: lo ya escrito no se reescribe, así que un cambio posterior de código no puede
cambiar el pasado. Las posiciones se calculan con velas diarias desde **2025-01-01**
(un ancla fija: la máquina de estados de Donchian depende de la historia, y con un
ancla distinta cada corrida podría dar otra posición). Los retornos son los de
BTC y ETH reales de Binance a partir del **2026-11-13**, con costo de 10 pb por
unidad de cambio de posición y el funding real.

**Qué se puede y qué no se puede concluir en 180 días.** Con ~180 retornos diarios
el error del Sharpe es del orden de ±1,4: **no alcanza para confirmar un Sharpe de
1,1 ni para rechazarlo.** Lo que sí se puede ver es si la regla se comporta como
dice el desarrollo en lo que importa para su propósito (recortar el riesgo) y si no
pierde dinero.

**Evaluación: a los 180 días (no antes de 2027-05-12), y de nuevo a los 365.** Una
config "sostiene el perfil" si:

1. drawdown máximo ≤ **35%**;
2. Sharpe neto > **0**;
3. si comprar y mantener tuvo un drawdown ≥ 25% en el período: el de la config es ≤
   **60%** del de la referencia. Si no lo tuvo, la condición **no aplica** y se
   informa que no hubo una prueba de estrés.

| Resultado | Qué se hace |
|---|---|
| Sostiene a los 180 y a los 365 días | Candidata a discusión de **tamaño chico y real**, nunca automática |
| Falla en cualquiera | Se descarta; la ronda 1 queda cerrada sin sobreviviente |
| 180 días sin prueba de estrés (el mercado no cayó) | Se sigue hasta que la haya; no cuenta como éxito |

`tendencia_sombra.py evaluar` se niega a dar veredicto antes de 180 días: sólo
muestra el avance.

### Fase 12 — Búsqueda con presupuesto, ronda 2: factores entre monedas (PREREGISTRO, 2026-11-12)

**Qué se prueba.** Estrategias **neutrales al mercado** (largo en unas monedas y corto
en otras, con el mismo capital de cada lado): no dependen de si el mercado sube, que
fue lo que hizo trabajar a la tendencia de la ronda 1. Es el tipo de apuesta que
agrega algo distinto a lo que ya tenemos (Grinold: apuestas poco correlacionadas).

**Lo que la lista de datos dice antes de empezar** (conteo, no resultado): de los 522
perpetuos USDT que hoy operan en Binance, **3 existían antes de 2020, 56 antes de
2021, 89 antes de 2022 y 171 antes de 2024.** Un corte transversal serio necesita
al menos una docena de monedas líquidas a la vez, y eso recién existe desde
**2021**. El desarrollo son por lo tanto **4 años (~200 semanas)**: con esa muestra
el error del Sharpe anual ronda ±0,5, y sólo se pueden detectar efectos grandes.

**Sesgo de supervivencia, declarado.** Sólo están las monedas que **todavía** cotizan;
las que se deslistaron no. Para una apuesta que **compra perdedoras** (reversión)
eso infla el resultado: las perdedoras que murieron faltan. Para una que **vende
perdedoras** (momentum) lo resta. Por eso: **si la ganadora es de reversión, se le
exige un Sharpe ≥ 1,0 en vez de 0,7.**

#### Datos, reserva y costos

| | |
|---|---|
| Universo | perpetuos USDT de Binance dados de alta hasta 2024-10; **en cada semana** entran las 20 de mayor volumen medio de los 30 días previos, con ≥ 91 días de historia y precio no atado (desvío diario de 90 días ≥ 0,5%). Si hay menos de 12 elegibles, esa semana no se opera |
| Rebalanceo | cada lunes 00:00 UTC con los cierres del domingo; se mantiene 7 días |
| Cartera | quintil superior (largo) e inferior (corto) de la señal, mínimo 3 por lado, pesos iguales; **neutral en dólares**, bruto 1 (0,5 por lado) |
| **Desarrollo** | semanas que terminan hasta 2024-12-31 (desde 2021-01-04) |
| **Reserva** | desde 2025-01-06. **Se abre una sola vez**, sólo si hay un sobreviviente. La semana que cruza el año no se usa |
| Costos | **15 pb** por unidad de cambio de posición (las monedas menores son más caras de operar que BTC) y el **funding real** de cada pata (un largo paga el funding, un corto lo cobra) |

#### Candidatas (12, lista cerrada)

| Familia | Señal (puntaje; se va largo en el más alto) | Configuraciones |
|---|---|---|
| **M** momentum | retorno de los últimos L días, L = 7, 30, 90 | 3 |
| **R** reversión | el mismo puntaje con el signo cambiado | 3 |
| **C** carry cruzado | −(funding medio de los últimos L días), L = 7, 30: largo en las de funding bajo, corto en las de funding alto | 2 |
| **V** baja volatilidad | −(desvío de los retornos diarios de los últimos L días), L = 30, 90 | 2 |
| **HV** alta volatilidad | el signo contrario de V | 2 |

**Intentos:** familia `transversal/semanal` N = 12. Para el DSR cuenta **todo lo
probado en este programa de búsqueda**: 12 + 28 (tendencia) + 16 (momentum semanal)
= **N efectivo 56**.

#### Qué tiene que cumplir una candidata

Sobre el **desarrollo**:

1. Sharpe neto anualizado (√52) ≥ **0,7** (≥ **1,0** si es de reversión).
2. Drawdown máximo ≤ **35%**.
3. Retorno neto positivo en ≥ **3 de los 4** años (2021 a 2024).
4. Con costos ×3 y funding ×2 el Sharpe sigue > 0.

De las que pasan, **gana la de mayor Sharpe.** A ella:

5. **DSR con N = 56 ≥ 0,95.**
6. **Permutación:** el máximo Sharpe de la búsqueda contra el de la misma búsqueda
   cuando, **en cada semana, el puntaje de cada configuración se reparte al azar
   entre las monedas** (destruye la relación señal-futuro y conserva la
   distribución de retornos y la estructura de cada corte), 300 repeticiones,
   p < 0,05.

Y recién entonces la **reserva**, una vez:

7. Sharpe > 0 y ≥ 50% del de desarrollo, drawdown ≤ 35%.

| Resultado | Qué se hace |
|---|---|
| Sobrevive | A la sombra hacia adelante ≥ 180 días; nunca directo a dinero |
| Ninguna sobrevive | Se anota y se pasa a la ronda 3 (estacionalidad). Sin variantes nuevas |

**Expectativa honesta, escrita antes de medir.** Probabilidad **baja**. La muestra
es corta, hay costos altos (rotación semanal de monedas menores) y los factores
cripto publicados ya fueron arbitrados en buena parte. El resultado más probable es
que la ronda termine sin ganadora, y es un resultado válido.

#### Resultado de la ronda 2: ninguna sobrevive; el carry cruzado se queda cerca (2026-11-12)

Corrido una sola vez con `transversal_estudio.py` (20 tests): 221 perpetuos, 2.621
días, **208 semanas de desarrollo** (todas operables, 20 monedas elegibles por
semana). **La reserva no se abrió.**

    config   Sharpe   DD    años+   Sharpe con costos x3 y funding x2
    C30       1,22    42%    3/4          1,35        (carry cruzado, 30 días)
    C7        1,21    40%    3/4          1,23        (carry cruzado, 7 días)
    M30       0,50    31%    2/4          0,33        (momentum)
    M7        0,43    40%    3/4         −0,11
    M90       0,17    47%    3/4          0,07
    V30       0,30    55%    2/4          0,02        (baja volatilidad)
    V90       0,10    66%    3/4         −0,06
    HV90     −0,19    78%    1/4         −0,19
    R90      −0,38    80%    1/4         −0,68        (reversión)
    HV30     −0,47    82%    1/4         −0,52
    R30      −0,80    89%    0/4         −1,23
    R7       −1,07    89%    0/4         −1,77

Las dos de carry pasan 3 de las 4 condiciones y **fallan la del drawdown** (42% y
40% contra el 35% fijado). Según lo preregistrado: sin sobreviviente, reserva
cerrada, **no se mueven los umbrales**.

**Un defecto del preregistro que apareció acá, y que no cambia el resultado.** El
estrés "costos ×3 y funding ×2" supone que el funding es un costo. Para el carry es
el **ingreso**: duplicarlo lo mejora, y por eso C30 "rinde más" en el estrés (1,35
contra 1,22). La condición 4 no era una prueba para esa familia. El estrés adverso
correcto es funding **×0,5**. No cambia nada acá (el corte fue el drawdown), pero las
próximas rondas deben fijar el estrés en la dirección adversa de cada estrategia.

**Exploratorio, sin valor de decisión** (se calculó después de ver el resultado, sólo
para saber qué es lo que se está mirando; los umbrales no se tocan):

    permutación del máximo (puntajes repartidos al azar entre monedas):  p = 0,013
    DSR con N = 56:                                                      0,15
    C30 con costos x3 y funding x0,5:  Sharpe 0,85    (C7: 0,60)
    C30 por año:  2021 +258%   2022 −26%   2023 +39%   2024 +65%
    peor drawdown de C30: 42%, de 2021-07-19 a 2022-11-14

**Cómo leerlo, sin forzarlo.**

1. **La reversión pierde fuerte y de forma consistente** (Sharpe −0,4 a −1,1). Es una
   medición más, distinta de las anteriores, que dice lo mismo: en cripto, lo que
   sube tiende a seguir y lo que baja tiende a seguir. Además la reversión es la
   que favorece el sesgo de supervivencia, y aun así perdió.
2. **El carry cruzado es la primera señal que se ve distinta del azar** (p = 0,013
   contra puntajes al azar) y sobrevive a un estrés adverso razonable (Sharpe 0,85).
   Vender monedas con funding alto y comprar las de funding bajo captura el costo de
   mantener posiciones largas aglomeradas.
3. **Pero no es sólida.** El DSR es 0,15; **2021 aporta +258%** y los demás años
   aportan poco (−26%, +39%, +65%): el Sharpe de 1,2 es en buena parte de un solo
   año, con funding extremo de la temporada de altcoins. Y el drawdown de 42% tardó
   16 meses en llegar a su piso.
4. **Con sólo 4 años no se puede separar "un efecto real que dura" de "el año 2021".**
   Es la misma situación de la tendencia en la ronda 1: una hipótesis razonable que
   sólo datos nuevos pueden confirmar.

### Fase 12b — Sombra del carry cruzado hacia adelante (PREREGISTRO, 2026-11-12)

**Qué es.** C7 y C30 de la ronda 2 (largo en las 4 monedas de funding más bajo, corto en las 4 de
funding más alto, de las 20 de mayor volumen; pesos iguales, bruto 1, neutral), corridas **sin dinero**
sobre datos que todavía no existen. Es una hipótesis elegida **después** de ver el desarrollo (Sharpe 1,2,
drawdown 42%, casi todo 2021): los números anteriores no prueban nada, sólo cuenta lo que pase desde ahora.

**Reglas, las de la ronda 2 sin cambios:** universo = 20 perpetuos USDT de mayor volumen medio de los 30
días previos, con 91 días de historia completa y precio no atado (desvío diario de 90 días ≥ 0,5%); puntaje
= −(funding medio de los últimos L días), L = 7 y 30; rebalanceo semanal al cierre del domingo UTC; costo
0,15% por unidad de cambio de posición; funding real pagado/cobrado.

**Única diferencia con el desarrollo, declarada:** el universo hacia adelante NO excluye las monedas dadas
de alta después de 2024-10 (esa exclusión existía para el sesgo de supervivencia del pasado; hacia adelante
no hay sesgo que evitar y el universo real del que se elegiría es el de hoy).

**Preselección operativa (no cambia la regla):** para no descargar ~500 perpetuos cada semana, se bajan sólo los 80 de mayor volumen de 24h; el universo de 20 sigue eligiéndose por volumen de 30 días entre ellos.

**Cómo se registra.** Cada lunes 00:17 UTC se agregan a `carry_posiciones.jsonl` los pesos del domingo
anterior (símbolo, peso, cierre). Sólo se agrega. Un domingo que no se registró dentro de los 3 días no se
registra después (no hubo decisión ese día). Primera posición: **2026-11-15**; primer retorno cerrado:
2026-11-22.

**Evaluación: a las 26 semanas (no antes de 2027-05-16) y de nuevo a las 52.** Una config "sostiene" si:

1. drawdown máximo ≤ **35%**;
2. Sharpe neto > **0**;
3. con el estrés adverso para el carry, **costos ×3 y funding ×0,5**, Sharpe > **0**
   (el corregido en la ronda 2: duplicar el funding mejora el carry y no prueba nada).

| Resultado | Qué se hace |
|---|---|
| Sostiene a las 26 y a las 52 semanas | Candidata a discusión de **tamaño chico y real**, nunca automática |
| Falla en cualquiera | Se descarta; la ronda 2 queda cerrada sin sobreviviente |

**Qué NO se puede concluir en 26 semanas:** con 26 retornos semanales el error del Sharpe es del orden de
±2: no confirma un 1,2 ni lo rechaza. Sirve para ver si pierde plata y si el drawdown es el que dice el
desarrollo. Además, 26 semanas son un solo régimen de mercado: si el funding está plano, el carry cruzado
no tiene sobre qué rendir y no se sabe si es defecto de la señal o del período.

### Fase 13 — ¿Qué R:R conviene? Aciertos, ganancia y consistencia (PREREGISTRO, 2026-11-12)

**Pregunta (aclarada por el pedido):** con un R:R menor al 3 que usa el bot, ¿hay
**más aciertos**, y a qué costo en ganancia y en consistencia? No se pregunta si
alguna combinación "gana más" a priori: se mide el intercambio.

**Lo que dice la aritmética antes de medir.** El costo del bot es ~0,18R por
operación, igual para cualquier objetivo. El acierto de equilibrio con un objetivo de
k veces el riesgo es **(1 + costo) / (1 + k)**; el que da un paseo aleatorio sin
ventaja es **1 / (1 + k)**. La diferencia, lo que hay que acertar **por encima del
azar** para no perder dinero, es **costo / (1 + k)**: 9 puntos con k = 1, 6 con
k = 2, 4,5 con k = 3. **Un objetivo más cerca da más aciertos, pero exige más
destreza relativa.** Sin ventaja de dirección, ningún R:R es rentable.

#### Datos y diseño

| | |
|---|---|
| Señales | `bot_decisiones.jsonl` (17/10 a 12/11), BTC y ETH, variante V1 aprobada, **R:R de emisión ≥ 1** (335 señales); misma extracción que la Fase 8 (primera fila de cada nivel, hueco de 12 h) |
| Robustez (no decide) | los otros símbolos del archivo, 183 señales, 7 días |
| Entrada, stop, costos, velas | exactamente los de la Fase 8: límite en 4 h, piso de stop 0,375%, stop primero en la misma vela, 72 h, costo 7,5 pb sobre el stop |
| **Familia A**: el objetivo es el pool, se mueve la **puerta** de R:R | se opera si el R:R tras el piso es ≥ K, K = 1, 1,5, 2, 2,5 y **3 (la actual: la referencia)** |
| **Familia B**: se fija el **objetivo** en k veces el riesgo, sobre todas las señales | k = 1, 1,5, 2, 2,5, 3, 4, 5 |

Total: **12 configuraciones**, 11 alternativas a la referencia (A3).

#### Qué se informa por cada una (descriptivo)

Operaciones, **acierto**, acierto que daría el azar (1/(1+k) en B; el promedio de
1/(1+R:R) en A), diferencia contra el azar, R neto medio por operación, **racha
máxima de pérdidas seguidas**, **drawdown máximo en R** y R total.

#### Qué decide

Un R:R alternativo se recomienda sólo si, sobre **el R por señal de las 335** (0 si no
se opera), cumple las cuatro:

1. diferencia contra la referencia ≥ **+0,10R** por señal;
2. p unilateral < **0,005** (0,05 repartido entre 11 alternativas), por inversión de
   signo de las sumas **diarias**;
3. R neto medio de la configuración **> 0**;
4. diferencia positiva en las dos mitades del período.

| Resultado | Qué se hace |
|---|---|
| Alguna cumple | Se propone como variante **en sombra**; nunca se cambia el bot directo |
| Ninguna cumple | **El R:R no se cambia por ganancia.** Se informa el intercambio medido; elegir un R:R menor por consistencia es una **preferencia** con un precio en R por operación que queda escrito |

**Intentos:** familia `bot/rr`, N = 12.

**Validación del simulador.** Un test con paseos aleatorios sintéticos exige que el
acierto medido se acerque a 1/(1+k): si el simulador no reproduce eso, sus números
no sirven.

**Límites.** 26 días y un régimen mayormente bajista. Con ~300 señales (muchas del
mismo día) el error del acierto es de ±5 a 7 puntos y el del R medio de ±0,3R:
sólo se detectan diferencias grandes. El objetivo de la familia B es un objetivo
parcial, sin gestión adicional.

**Expectativa honesta, escrita antes de medir.** El acierto **va a subir** al achicar el
R:R, eso no se discute. Probabilidad **baja** de que alguna alternativa gane más que
la actual con evidencia: sin ventaja de dirección, menos R:R sólo cambia la forma de
no perder.

### Fase 13b — ¿Serviría un bot scalper? La aritmética por temporalidad (PREREGISTRO, 2026-11-12)

**Pregunta:** repetir el análisis de R:R en varias temporalidades para saber si un
scalper tendría sentido. El bot actual no sirve de muestra: sus señales viven en
4 h y sus trades duran horas. Así que esto **no busca una señal**: mide el terreno
en el que cualquier scalper tendría que operar, con **entradas al azar**.

**Lo que se mide por temporalidad** (1 min, 5 min, 15 min, 1 h, 4 h):

1. **El stop natural**: 1 ATR de esa temporalidad, y el **costo en R** que implica.
   El costo del bot es ~7,5 pb por operación (entrada límite 2 pb + salida a
   mercado 5,5 pb); en R es 7,5 pb dividido por el stop en %. Cuanto más corto el
   stop, más R se come el costo.
2. **Si el precio se comporta como un paseo aleatorio a esa escala**: el acierto de
   entradas al azar con objetivo en k veces el stop (k = 0,5, 1, 1,5, 2, 3) tiene
   que acercarse a 1/(1+k). **Es también la validación del simulador.** Si en
   alguna escala el acierto al azar se aparta del teórico, ahí hay estructura de
   microprecio, y es el único lugar donde un scalper podría encontrar algo gratis.
3. **El acierto por encima del azar que haría falta** para no perder dinero:
   costo en R / (1 + k).
4. **El resultado neto** con dos estructuras de costo: la del bot (7,5 pb) y una
   optimista (objetivo también como orden límite: 4 pb al ganar, 7,5 pb al
   perder).

#### Diseño

| | |
|---|---|
| Datos | velas de **1 min** de BTCUSDT y ETHUSDT de Binance, últimos 90 días; las demás temporalidades se arman de ellas |
| Entradas | 6.000 por temporalidad y activo, en instantes al azar, **mitad largos y mitad cortos** (la deriva se cancela), a mercado en la apertura de la vela de 1 min |
| ATR | 14 velas **cerradas** de la temporalidad, hasta el instante de entrada (nada de futuro) |
| Resolución | camino de 1 min; si una vela toca el stop y el objetivo a la vez cuenta como stop; horizonte de 50 velas de la temporalidad (si no toca nada, sale a mercado) |
| Limitación | **1 min es la resolución más fina**: en la temporalidad de 1 min el stop (1 ATR de 1 min) es del tamaño de la propia vela y el orden dentro de la vela no se puede resolver. Esa fila se informa **sólo por su aritmética de costos** y no por su acierto |

**Qué decide (nada se "aprueba")**: este estudio no recomienda una estrategia.
Responde dos cosas: (a) cuánto edge necesita cada temporalidad para cubrir el
costo y (b) si en alguna escala el azar ya acierta de forma distinta a la teoría.
Un bot scalper sólo tendría sentido en una escala donde exista una **señal con un
acierto sobre el azar mayor al exigido**, y esa señal se probaría con su propio
preregistro. Se compara con lo ya medido: la reversión a 15 min acertó 52,0% y
52,9% pero ganó +0,3 pb por operación contra 5 a 11 pb de costo.

**Intentos:** familia `scalper/aritmetica`, N = 25 celdas (5 temporalidades × 5
valores de k), descriptivas.

**Expectativa honesta, escrita antes de medir.** Con el costo del bot, el costo en R
va a ser enorme en 1 y 5 minutos (stops de 0,03% a 0,15%) y razonable sólo desde 1
hora. El acierto al azar va a estar cerca del teórico. La conclusión más probable es
que **un scalper con las comisiones de este bot no tiene margen**, salvo que exista
una señal de mucho acierto.

#### Resultado de las Fases 13 y 13b: R:R y scalping (2026-11-12)

**Fase 13 — R:R sobre las señales del bot** (`rr_estudio.py`, 11 tests; 335 señales de
BTC y ETH en 26 días; el simulador reproduce el acierto de un paseo aleatorio):

    cfg    ops  acierto  azar   sobre azar  R/oper  R total  racha  DD(R)
    A3      86    29%    22%     +7,0 p     +0,155   +13,3     14    28,3   (la actual)
    A2,5   141    28%    24%     +4,6 p     +0,045    +6,3     21    43,7
    A2     172    29%    25%     +4,0 p     +0,020    +3,4     25    52,9
    A1,5   186    27%    26%     +1,5 p     −0,048    −8,8     29    67,0
    B1     186    60%    50%    +10,2 p     +0,046    +8,6      7    16,4
    B1,5   186    48%    40%     +7,8 p     +0,038    +7,1     14    21,9
    B2     186    39%    33%     +5,4 p     +0,003    +0,6     20    37,4
    B3     186    28%    25%     +3,5 p     −0,014    −2,5     34    61,1
    B4     186    20%    20%     +0,4 p     −0,149   −27,7     63   103,8
    B5     186    20%    17%     +3,2 p     +0,009    +1,7     90   105,8
    (A = el objetivo es el pool y se mueve la puerta de R:R; B = objetivo fijo en k veces
    el riesgo. A1 y A1,5 dan lo mismo.)

**Criterio preregistrado: ninguna alternativa a la actual cumple** (diferencia por
señal de −0,01R a −0,12R, p entre 0,58 y 0,88). El R:R **no se cambia por ganancia.**

**Lo que sí se midió, que es lo que se preguntaba:**

1. **Achicar el objetivo da muchísimos más aciertos.** Con un objetivo de 1R el
   acierto es **60%** (contra 29% con el pool), y con 1,5R es 48%.
2. **También da una curva mucho más llevadera:** racha máxima de 7 pérdidas seguidas
   con 1R (14 con la actual, 34 con 3R fijo) y drawdown de 16R (28R con la actual).
3. **El precio en ganancia es indistinguible de cero con esta muestra:** R neto por
   operación de +0,05R con 1R y +0,04R con 1,5R, contra +0,155R de la actual (que
   opera menos señales: 86 contra 186). Por señal la diferencia es de −0,014R.
4. **Bajar la puerta de R:R del pool sí empeora:** las señales con R:R chico, tomadas
   hasta el pool, rinden peor (−0,05R por operación con la puerta en 1,5): son las
   de menos ventaja.
5. **Acertar más no es ganar más.** Ninguna combinación gana con evidencia; con
   ~300 señales de un solo régimen el error del R medio es de ±0,3R.

**Fase 13b — la aritmética del scalping por temporalidad** (`scalper_estudio.py`,
13 tests; 90 días de velas de 1 min de BTC y ETH; 12.000 entradas al azar por
temporalidad, mitad largos y mitad cortos, stop de 1 ATR; con el costo del bot):

    temporalidad   stop (1 ATR)   costo en R   acierto que hace falta   R neto con entradas al azar (k=1)
    1 min             0,054%        1,40R        +128 p (imposible)           −2,56
    5 min             0,144%        0,52R        +34,5 p                      −0,68
    15 min            0,269%        0,28R        +17,5 p                      −0,36
    1 hora            0,600%        0,12R         +7,8 p                      −0,16
    4 horas           1,277%        0,06R         +3,3 p                      −0,08

(Con un objetivo también como orden límite, el neto mejora entre 0,04R y 0,2R según la
escala: en 5 min sigue en −0,52R.)

**El simulador se valida solo:** el acierto de las entradas al azar coincide con el
1/(1+k) teórico en todas las escalas (5 min: 50,4% contra 50,0% con k = 1; 1 hora:
49,9%; 4 horas: 49,5%). **A escalas de 5 minutos a 4 horas el precio de BTC y ETH se
comporta como un paseo aleatorio: no hay estructura de microprecio gratis.** (La
fila de 4 h con k = 3 se aparta —20,3% contra 25%— pero 90 días dan pocas ventanas
independientes de 4 h: es ruido de muestra.)

**Qué dice sobre el scalper.**

- **1 y 5 minutos no son viables con estas comisiones.** El costo se come 1,4R y
  0,52R por operación: haría falta acertar 85% de los trades con objetivo de 1R en
  5 minutos. Ningún acierto realista lo cubre.
- **15 minutos exige +17,5 puntos sobre el azar.** Lo medido a esa escala fue la
  reversión de la Fase 6: 52-53% de acierto, +0,3 pb por operación contra 5 a 11 pb
  de costo.
- **Desde 1 hora el costo ya es tratable** (0,12R, +7,8 puntos): coincide con que el
  bot, cuyos stops son del orden de 0,3% a 0,8%, muestra +7 a +10 puntos sobre el azar
  y apenas cubre el costo (+0,05R con objetivo de 1R).
- **La conclusión práctica: un bot scalper de 1 a 15 minutos no tiene margen con este
  esquema de comisiones**, aunque encontrara una señal real, salvo que tuviera un
  acierto muy superior al azar. Donde sí hay terreno es de 1 hora en adelante, que
  es donde ya opera el bot.

#### Extensión de la Fase 13b: monedas volátiles y comisiones a mercado (2026-11-12)

**Corrección a lo anterior.** La conclusión "un scalper de 1 a 15 minutos no tiene
margen" salió sólo de BTC y ETH, que se mueven poco por minuto. Se repitió con las
comisiones de las operaciones de Ezequiel (límite 0,016%, mercado 0,05%, leídas de sus
capturas) sobre **cinco monedas, cinco temporalidades y dos estructuras de comisión**
(`scalper_estudio.py --matriz`; 90 días de velas de 1 min; 6.000 entradas al azar por
celda). El comando y las tasas se fijaron antes de correrlo.

Las operaciones de ejemplo, con sus números: ZEC largo, 1.888 USDT de nocional,
margen 94 USDT con 20x; el precio se movió **0,41%**, que sobre el margen es 8,2%; las
comisiones fueron **10 pb del nocional** (entrada y salida a mercado) = 2,0% del margen
= **24% de la ganancia bruta**; neto +6,1% de ROI. ZEC corto de 40 s: perdió 0,22% de
precio, las comisiones (1,6 pb de entrada límite + 5,0 pb de salida a mercado) agregaron
**30% a la pérdida**. El apalancamiento multiplica por igual ganancia, pérdida y
comisión: lo que decide es la comisión en % del **nocional** contra el movimiento.

    Costo por operación en R (comisión % / stop %) y acierto sobre el azar que hace falta (k = 1)
    ENTRADA Y SALIDA A MERCADO (10 pb)       5 min                15 min               1 hora
    BTC                                  0,82R  +55,0 p       0,43R  +27,3 p       0,19R  +12,1 p
    ETH                                  0,60R  +37,1 p       0,32R  +19,3 p       0,14R   +8,7 p
    SOL                                  0,45R  +25,4 p       0,25R  +13,9 p       0,11R   +6,5 p
    HYPE                                 0,36R  +19,5 p       0,20R  +10,7 p       0,10R   +5,0 p
    ZEC                                  0,22R  +12,1 p       0,12R   +6,7 p       0,06R   +3,2 p

    ENTRADA LÍMITE + SALIDA A MERCADO (6,6 pb)
    BTC                                  0,54R  +36,3 p       0,29R  +18,0 p       0,13R   +8,0 p
    ETH                                  0,39R  +24,5 p       0,21R  +12,7 p       0,09R   +5,7 p
    SOL                                  0,30R  +16,8 p       0,16R   +9,2 p       0,08R   +4,3 p
    HYPE                                 0,24R  +12,9 p       0,13R   +7,1 p       0,06R   +3,3 p
    ZEC                                  0,14R   +8,0 p       0,08R   +4,4 p       0,04R   +2,1 p

    (1 min, con comisiones a mercado: BTC 2,22R, ETH 1,57R, SOL 1,14R, HYPE 0,93R, ZEC 0,54R.
    Con objetivo 3R el acierto extra necesario es la mitad que con 1R.)

**Qué dice.**

1. **El costo depende mucho de la moneda**, porque el stop natural (1 ATR) es 3 a 4
   veces más ancho en ZEC que en BTC. A 5 minutos con comisiones a mercado: 0,22R en
   ZEC contra 0,82R en BTC.
2. **Un scalper en monedas volátiles de 5 a 15 minutos deja de ser inviable por costo.**
   En ZEC a 15 minutos hace falta +3 a +7 puntos sobre el azar, del mismo orden que lo
   que muestra el bot a su escala. En BTC y ETH a 1-5 minutos sigue siendo imposible.
3. **1 minuto sigue siendo inviable en todas** (0,5R a 2,2R de costo con comisiones a mercado).
4. **El costo no es lo único: el edge no está probado.** Las entradas al azar pierden
   justo el costo (en ZEC a 5 min con comisiones a mercado: −0,24R) y su acierto
   coincide con el teórico en las cinco monedas y todas las escalas: **no hay estructura
   de precio gratis.** Que el costo sea manejable no crea la ventaja.
5. **Lo que este análisis no incluye:** el deslizamiento y el spread (en una moneda
   volátil un stop a mercado se desliza más), el funding y los topes de liquidez. Con
   el costo en comisiones sólo, es una cota optimista.
6. **Dos operaciones manuales (una ganó, otra perdió) no son muestra** para decir que
   hay o no hay edge.

---

### Fase 14 — ¿Los rescates de USDC anticipan caídas de BTC? (PREREGISTRO, 2026-11-15)

**Pregunta.** Las semanas con rescates de USDC inusualmente altos, ¿son seguidas por retornos de BTC más bajos? Es una
hipótesis de dos pasos: que los rescates reflejan dinero que sale del sistema antes de que se note en el precio, y que ese
dinero era demanda de BTC. Ninguno de los dos pasos está medido. **No se mide una estrategia** (no hay entradas ni costos):
se mide si la señal contiene información sobre el precio. Si no la contiene, no hay estrategia que construir encima.

**Datos congelados** (`investigacion/rescates_snapshot.json`, SHA-256 `0e8e04e1f252ce8994746ff7b57827311845d6975040ff56bf08ed1477d835fb`): rescates diarios de USDC (quemas de las
direcciones de Circle en Ethereum, sin los puentes), circulante diario de USDC (DefiLlama) y cierre diario de BTC (Binance),
2018-09-01 a 2026-11-15. El script se niega a correr si el archivo no coincide con esa huella.

**Construcción de la señal (todo con información disponible al cierre del domingo; nada del futuro).**

- Semana = lunes a domingo UTC; se usa el domingo como identificador. Sólo semanas completas.
- `tasa_t` = rescates de la semana / circulante de USDC del domingo ANTERIOR. Normaliza por tamaño: los rescates crecen con la
  moneda (USDC pasó de $0,5 B a $70 B) y sin esto la señal sería el tiempo.
- `z_t` = (`tasa_t` − media de las 52 semanas anteriores) / desvío de esas 52 semanas. Pide 52 semanas previas completas. La
  ventana de 52 se fija ahora y no se toca.
- `r_t` = ln(cierre del domingo t / cierre del domingo t−1) (el retorno de la misma semana).
- `R1_t` = ln(cierre t+1 / cierre t) y `R4_t` = ln(cierre t+4 / cierre t): lo que PASA después de conocer la señal.

**Muestras.** Desarrollo: domingos del 2020-01-05 al 2023-12-31 (~208 semanas). Reserva: del 2024-01-07 en adelante hasta la
última semana con retorno conocido (~150 semanas). **La reserva se abre por código y sólo si hay un sobreviviente del
desarrollo.** Antes de 2020 el circulante de USDC es menor a $1 B y la señal es ruido.

**Tres pruebas, fijadas de antemano (no hay más).**

| | Señal | Contra | Qué responde |
|---|---|---|---|
| A (principal) | `z_t` | `R1_t` | ¿rescates inusuales anticipan el retorno de la semana siguiente? |
| B (control) | `e_t`, el residuo de `z_t` sobre `r_t` | `R1_t` | lo mismo, pero quitando la parte de los rescates que ya se explica por el precio de esa misma semana (los rescates suben DURANTE las caídas; sin este control la prueba A podría medir sólo que las caídas se siguen de caídas) |
| C (secundaria) | `z_t` | `R4_t` | ¿y a 4 semanas? (ventanas que se solapan: por eso el nulo de abajo) |

**Estadístico y nulo.** Correlación de Spearman entre señal y retorno. Nulo: desplazamientos circulares de la serie de la
señal entre 8 y n−8 semanas (conserva su autocorrelación, rompe su relación con el precio); `p` unilateral = (1 + cuántos
desplazamientos dan ρ ≤ el observado) / (1 + cantidad de desplazamientos). La hipótesis es **negativa** (rescates altos →
retornos bajos).

**Criterio de supervivencia (tres pruebas → Bonferroni):** `p ≤ 0,05 / 3 = 0,0167` con ρ negativo en el desarrollo. Una
prueba que sobrevive se evalúa en la reserva con el mismo método: éxito si ρ < 0 y `p ≤ 0,05`.

**Lo que se calcula pero NO decide nada** (descriptivo): la correlación contemporánea de `z_t` con `r_t` y el retorno medio de
la semana siguiente por quintil de `z_t`.

**Potencia, dicha antes de mirar.** Con ~208 semanas el error de una correlación es ~0,07: para que una prueba unilateral dé
`p ≤ 0,0167` hace falta un ρ de alrededor de −0,17 o más fuerte. **Un vínculo más débil que eso no se puede ver con esta
muestra, y no verlo no prueba que no exista.** Es una limitación de datos, no un hallazgo.

**Qué se hace con cada resultado.**

| Resultado | Acción |
|---|---|
| Ninguna prueba sobrevive en el desarrollo | Se cierra. La reserva no se abre. Se informa como "sin evidencia con esta muestra" |
| Alguna sobrevive y se sostiene en la reserva | Hipótesis fuerte: se discute una sombra hacia adelante, nunca una estrategia directa |
| Sobrevive en el desarrollo y falla en la reserva | Se descarta: era un ajuste al período |
| ρ significativamente POSITIVO (rescates altos → retornos altos) | Se informa. **No se invierte la señal** ni se prueba "lo contrario" |

**No se hace:** cambiar la ventana de 52 semanas, otro horizonte, otra normalización, otra definición de rescate, otro corte
de muestras, ni agregar pruebas después de ver números.

#### Resultado de la Fase 14: sin evidencia con esta muestra (2026-11-15)

Corrido una sola vez con `rescates_estudio.py` (11 tests: señal sembrada, señal nula, sin mirar el futuro, reserva cerrada sin
sobrevivientes). 209 semanas de desarrollo. **La reserva no se abrió.**

    prueba                                       rho      p unilateral   p del lado opuesto
    A  z vs retorno de la semana siguiente     −0,037       0,313          0,692
    B  residuo de z (control por precio)       −0,044       0,297          0,708
    C  z vs retorno a 4 semanas                −0,085       0,221          0,785

Umbral: p ≤ 0,0167 con rho negativo. **Ninguna prueba sobrevive.** Según lo preregistrado, la reserva queda cerrada y la
pregunta se cierra como "sin evidencia con esta muestra".

**Cómo leerlo, sin forzarlo.**

1. Los tres coeficientes tienen el signo de la hipótesis (negativos), pero son muy chicos (−0,04 a −0,09) y están a la altura
   del azar: con 209 semanas, un coeficiente de ese tamaño sale por casualidad 2 de cada 10 veces o más.
2. **Lo que sí se puede decir:** con este error (~0,14 a 95%), un vínculo fuerte entre los rescates de USDC y el retorno de BTC
   queda descartado; uno de −0,17 o peor sería visible y no apareció. **Lo que no se puede decir:** que no exista un efecto
   débil. Esta muestra no lo ve, y no verlo no prueba que no esté. Es una limitación de datos.
3. El control B responde a la sospecha de que los rescates suben durante las caídas: quitando la parte explicada por el precio
   de la misma semana, el resultado casi no cambia (−0,044 contra −0,037). La relación contemporánea (descriptiva, sin valor
   de decisión) ni siquiera es negativa: ρ = +0,11. A escala semanal los rescates de USDC no son un fenómeno de pánico.
4. El descriptivo por quintil de z (retorno medio de la semana siguiente: 0,0%, +2,9%, +1,1%, −0,4%, +0,7%) no es monótono: es
   lo que se espera de ruido.

**Qué NO se hace:** no se invierte la señal (el lado opuesto tampoco es significativo: p = 0,69), no se prueba otra ventana,
otro horizonte, otra normalización ni los rescates diarios, y no se abre la reserva (2024-01-07 en adelante), que queda virgen
por si en el futuro se plantea otra hipótesis sobre estos datos. La serie sigue en el panel como contexto, sin afirmar que anticipe
nada.

### Fase 15 — ¿La emisión neta de USDT anticipa los retornos de BTC? (PREREGISTRO, 2026-11-15)

**Por qué existe.** La Fase 14 midió sólo los rescates de USDC, que tiene ~40% de la capitalización de USDT. USDT es la
moneda con la que se opera casi todo. Pero los rescates de clientes de USDT NO son observables (sólo los lotes de la
tesorería de Tether: 572 eventos en 8 años, pocos para una prueba semanal). Lo que sí tiene años de historia es su
**emisión neta**: cuánto crece o encoge el circulante por semana (DefiLlama, todas las cadenas). Es otra variable (neta, no
bruta) y otra hipótesis, y se trata como tal: nueva, con sus propios criterios y su propia reserva.

**Hipótesis (positiva).** Las semanas con emisión neta inusualmente ALTA de USDT son seguidas por retornos de BTC más ALTOS
(entra poder de compra al sistema), y las de emisión baja o negativa por retornos más bajos. Al revés que la Fase 14, la
dirección esperada es POSITIVA.

**Cuenta honesta de pruebas.** Esta pregunta ("¿el flujo de stablecoins anticipa a BTC?") ya tuvo 3 pruebas en la Fase 14 y
ninguna sobrevivió. Para no regalar significancia por mirar la misma pregunta con otra moneda, el umbral cuenta las 6:
**α = 0,05 / 6 = 0,0083.**

**Datos congelados** (`investigacion/usdt_snapshot.json`, SHA-256 `9f564901df7441804bf3e1be4b909536dff51d786d452ce75443ca2895d633d0`): circulante diario de USDT (DefiLlama, USD,
todas las cadenas) y cierre diario de BTC (Binance), 2017-11-29 a 2026-11-15. El script se niega a correr si no coincide.

**Calidad del dato (decidida mirando SÓLO el circulante, nunca los retornos).** Antes de 2021 la fuente tiene saltos de
cobertura que no son emisión: +27.280% en una semana de enero de 2018, 14 semanas con variaciones de más del 10% en 2019 y 3
en 2020, y circulante de $0,03 B a fines de 2018 cuando USDT ya valía miles de millones. Desde 2021 la serie es coherente
(máximo semanal 12%, después menos de 9%). Por eso el desarrollo empieza en 2022 (la ventana de 52 semanas de la señal usa
2021, ya limpio).

**Construcción de la señal** (todo con información disponible al cierre del domingo).

- Semana = lunes a domingo UTC; identificador = el domingo.
- `tasa_t` = circulante del domingo `t` / circulante del domingo anterior − 1 (emisión neta como fracción del tamaño).
- `z_t` = (`tasa_t` − media de las 52 semanas anteriores) / desvío de esas 52 semanas. Ventana fija en 52.
- `r_t`, `R1_t`, `R4_t`: retorno logarítmico de BTC de la misma semana, de la siguiente y de las 4 siguientes (domingo a domingo).

**Muestras.** Desarrollo: domingos del 2022-01-02 al 2024-12-29 (~156 semanas). Reserva: del 2025-01-05 en adelante (~97
semanas). **La reserva se abre por código y sólo con un sobreviviente.**

**Las mismas tres pruebas que la Fase 14, con el signo cambiado:** A = `z_t` contra `R1_t`; B = el residuo de `z_t` sobre `r_t`
(quita lo que explica el precio de la misma semana: la emisión suele SEGUIR al precio, porque la demanda de dólares sube con
las subas) contra `R1_t`; C = `z_t` contra `R4_t`. Correlación de Spearman; nulo por desplazamientos circulares de la señal
(entre 8 y n−8 semanas); `p` unilateral para ρ **positivo**.

**Supervivencia:** `p ≤ 0,0083` con ρ positivo en el desarrollo. En la reserva, éxito si ρ > 0 y `p ≤ 0,05`.

**Potencia, dicha antes de mirar.** Con ~156 semanas el error de una correlación es ~0,08. Para `p ≤ 0,0083` hace falta un
ρ de alrededor de +0,20 o más fuerte: **menos potencia que la Fase 14**, y un resultado nulo sólo descartará vínculos
fuertes, no efectos débiles.

**Se calcula pero no decide:** ρ contemporáneo de `z_t` con `r_t` y retorno medio de la semana siguiente por quintil.

**No se hace:** otra ventana, otro horizonte, otra normalización, otro corte de muestras, agregar el circulante de otras
monedas o de USDC, invertir la señal si da negativa, ni más pruebas después de ver números.

#### Resultado de la Fase 15: sin evidencia con esta muestra (2026-11-15)

Corrido una sola vez con `emision_usdt_estudio.py` (8 tests). 157 semanas de desarrollo (2022-2024). **La reserva no se abrió.**

    prueba                                       rho      p (lado positivo)   p del lado opuesto
    A  z vs retorno de la semana siguiente     −0,029          0,608               0,399
    B  residuo de z (control por precio)       −0,106          0,909               0,098
    C  z vs retorno a 4 semanas                +0,015          0,427               0,580

Umbral: p ≤ 0,0083 con rho positivo. **Ninguna prueba sobrevive.** Reserva cerrada; la pregunta se cierra como "sin evidencia con
esta muestra".

**Cómo leerlo, sin forzarlo.**

1. Los coeficientes son chicos y de signos mezclados (−0,03, −0,11, +0,02): ruido. El del control B es el más negativo, pero ni
   siquiera del lado opuesto es significativo (p = 0,098 contra un umbral de 0,0083), y por regla no se invierte la señal.
2. **Lo único que aparece con claridad es descriptivo y era la sospecha que dejó escrita el preregistro:** la correlación de
   la emisión de la semana con el retorno de BTC de ESA MISMA semana es +0,37. La emisión de USDT SIGUE al precio (cuando
   BTC sube, entra más dólar a las plataformas), no lo anticipa.
3. **Potencia:** con ~157 semanas sólo se ve un vínculo de alrededor de +0,20 o más fuerte. Un efecto débil o a otro plazo
   no se puede descartar; esta muestra no lo ve. La limitación vino del dato (la fuente sólo es confiable desde 2021).
4. Sumadas la Fase 14 y la 15 (6 pruebas sobre "¿el flujo de stablecoins anticipa a BTC a 1-4 semanas?"), ninguna sobrevive y no
   hay una sola que se acerque al umbral.

**Qué NO se hace:** no se invierte, no se agrega USDC ni el circulante total, no se cambia la ventana, el horizonte o las muestras.
La reserva (2025-01-05 en adelante) queda virgen. Esta pregunta queda cerrada; si se reabre, que sea con datos nuevos recolectados
hacia adelante o con una variable distinta (por ejemplo flujos de ETF), preregistrada.

### Fase 16 — Alinear el setup con el horizonte validado (SOLO INVESTIGACIÓN; registro del 2026-11-16, ANTES de medir)

**Por qué.** El único efecto validado es que la liquidez atrae al precio, y crece con el horizonte (hasta 72 h). El bot lo opera con un stop de piso 0,375% y una
entrada que vence a las 4 h: un stop así queda dentro del ruido normal de BTC en ese plazo. Esta fase **mide** cuánto se mueve el precio EN CONTRA de las señales
antes de llegar al pool, y qué costa mantener 72 h. **No toca el bot ni las sombras, no abre la reserva y no arranca ninguna sombra.** La parte C es una *propuesta* de preregistro
que espera aprobación.

**Intento:** se registra **1** (familia `bot/horizonte-72h`, descriptivo) antes de medir. La propuesta de la parte C sumará los suyos cuando se preregistre.

**Datos y reserva.** Señales históricas = filas de decisiones archivadas (bot real y sombra; 17 símbolos, 2026-10-17 a hoy), extracción de la Fase 8 (V1 aprobada, R:R ≥ 3 al emitirse, límite,
setup A, primera fila de cada (símbolo, lado, nivel) con hueco de 12 h), agrupadas en **eventos** con la Enmienda 1 de la Fase 9 (la primera señal abre el evento; si no se llena en 4 h termina; si se llena, 76 h).
**Desarrollo: señales con `ts` anterior al 2026-11-13 00:00 UTC. Reserva: del 2026-11-13 en adelante: no se mide, sólo se cuenta.** Contaminación declarada: son los mismos datos de las Fases 8 y 9
y del costo medido; son ~4 semanas de un solo régimen (casi todo cortos, mercado bajista). Nada de lo que salga de acá es evidencia de ventaja: es descripción para diseñar.

**A. Señales no llenadas (se registran en paralelo, sin tocar el paper).** Por cada señal de las del paper A/B y del bot cuya entrada límite no se llenó en 4 h, se anota (`investigacion/no_llenadas.jsonl`, sólo se agrega):
setup, moneda, lado, `ts`, entrada/stop/objetivo, y un **resultado hipotético** = qué habría pasado entrando A MERCADO en la apertura de la vela siguiente a la señal, con el mismo stop y objetivo (en niveles) y la
salida por stop primero / objetivo / 72 h, con los costos de la Fase 9. Es la forma de ver el sesgo de llenado: la orden límite se llena cuando el precio viene en contra y no se llena cuando la señal funciona de una.
Se reporta la **tasa de llenado por setup**.

**B. Excursión adversa máxima (MAE).** Sólo desarrollo, sobre el primer evento llenado de cada (moneda, lado). Desde el llenado (primera vela de 5 min que toca la entrada, dentro de las 4 h) hasta lo primero entre
*(a)* la vela cuyo extremo toca el pool objetivo y *(b)* las 72 h: MAE = el mayor movimiento EN CONTRA de la posición, con el extremo de cada vela, **en % de la entrada y en múltiplos del ATR 1h de la señal**.
Se reporta por percentiles (50/75/80/90/95, con n) **separando las que llegaron al pool de las que no**, y para las que llegaron, cuánto MAE hubo antes del toque. Descriptivo extra: qué fracción de las que llegaron habría sido
sacada por un stop puesto en cada percentil (convención del simulador: stop primero dentro de una misma vela). **No se calcula el R de ninguna regla.**
**Costo en R con funding a 72 h:** comisiones de la Fase 9 (7,5 pb entre entrada y salida) más el **funding real de Binance** (`/fapi/v1/fundingRate`) acumulado durante las 72 h desde el llenado (con el signo de la posición: el corto cobra
si es positivo), en pb del nocional y convertido a R con la distancia de stop de cada percentil de MAE.

**Qué NO se hace.** No se simulan variantes ni se optimiza nada; no se mira la reserva; no se agrega ninguna moneda ni se cambia ninguna regla de entrada; no se arranca una sombra. Con n chico los percentiles altos (90/95) son frágiles y se informan con su n.

### Fase 16 — Setup H72 en sombra (PREREGISTRO, 2026-11-16, ANTES de registrar la primera señal)

**Aprobado por Ezequiel el 2026-11-16, con cuatro agregados (control emparejado, mínimo por lado, 12 símbolos con tope, declaración de los datos de desarrollo).** Es una sombra hacia adelante
sin dinero. **La reserva de la Fase 16 (señales desde el 2026-11-13) NO se abre.** No toca el bot (la configuración v8 queda congelada), ni la sombra de la Fase 9, ni el paper. Sólo agrega a su propio
archivo `~/liq-sombra/h72_sombra.jsonl`, que entra al backup diario. **Las señales cuentan desde el 2026-11-17 00:00 UTC.**

**Lo que NO es evidencia, escrito antes de empezar.** Los 29 eventos llenados de desarrollo (251 señales históricas: 248 cortas y 3 largas) son **casi todos cortos, en un mercado bajista de ~4 semanas y un solo régimen**. **El 79% de
llegadas al pool (23 de 29) y los percentiles de MAE salen de ahí y NO son una estimación de la tasa futura ni de la excursión futura**: en un mercado que cae, un corto llega al pool de abajo casi siempre. K (abajo) se fijó
con ese material; con n = 23 el percentil 80 es frágil. Todo lo que se mida hacia adelante es lo que decide; el desarrollo sólo sirvió para elegir un K y no se vuelve a tocar.

**El setup (todo fijo, nada se tunea).**

| Pieza | Regla |
|---|---|
| Señales | Las del motor del bot: Setup A, variante V1 aprobada, entrada límite, con la extracción de la Fase 8 (R:R ≥ 3 **con el stop original de la señal**, primera fila de cada (símbolo, lado, nivel) con hueco de 12 h) y el filtro de liquidez de la Fase 9. H72 **no** exige R:R ≥ 3 con su propio stop (será ≈ 1) |
| Universo | Los **12 símbolos del mapa**: BTC, ETH, SOL, BNB, XRP, NEAR, HYPE, AAVE, ARB, XAUT, ZEC y RUNE. Tope de **22 eventos llenados por moneda** (15% del umbral de 150; se fija en absoluto, como en la Enmienda 1, para no depender del total) |
| Unidad | El **evento llenado** de la Enmienda 1 de la Fase 9: la primera señal abre el evento; sin llenado en 4 h termina y la moneda/lado queda libre; con llenado ocupa 76 h. Sólo la primera señal se evalúa |
| Entrada | Límite en el nivel de la señal; se llena si el rango de una vela de 5 min lo toca dentro de las 4 h |
| Stop | Entrada ± **K × ATR 1h de la señal, K = 3,2** (percentil 80 del MAE, en ATR, de las que llegaron al pool en desarrollo), con piso de 0,375% del precio. **K es único: es 1 intento** |
| Objetivo | El pool de la señal (su nivel objetivo) |
| Salida por tiempo | Al cierre de la vela de 5 min que cumple 72 h desde el llenado |
| Orden dentro de una vela | Stop primero, luego objetivo (convención del simulador) |
| Tamaño | Riesgo fijo en USD (referencia 55 USD) ÷ distancia del stop, con el margen y el apalancamiento 3x del bot como tope. En la sombra el resultado se mide en R, así que el tamaño no lo cambia |
| Costos | Entrada maker 2 pb; cada salida 5,5 pb + el spread de la señal; las salidas por stop, además, 10% del ATR 1h (Fase 9); **más el funding real de Binance** (`/fapi/v1/fundingRate`) durante la tenencia, con el signo de la posición. En R, dividido por la distancia del stop |

**Control emparejado (agregado 1).** Por cada evento llenado, **N = 200 entradas al azar en la misma moneda, el mismo lado y la misma semana UTC** (lunes 00:00 a domingo 24:00 que contiene la señal), con **igual
distancia de stop (la del evento, en %), igual distancia al objetivo (en %) y salida a las 72 h**. La entrada es la apertura de una vela de 5 min elegida al azar de esa semana entre las que tienen 72 h completas; mismos costos que el
evento (incluido el funding real de su tenencia). **Semilla fija: `SEMILLA = 20261116`**; el generador de cada evento se siembra con `"{SEMILLA}|{id del evento}"`, donde el id es `símbolo|lado|t0` (determinista y reproducible). El R del control de un evento
es el promedio de sus 200 entradas.

**Evaluación: una sola vez**, con `h72_sombra.py --evaluar`, que se niega a correr antes de **≥ 150 eventos llenados (después del tope), ≥ 60 días UTC distintos con eventos llenados y el 2027-02-01**. Pasa si cumple las seis:

1. R neto medio por evento ≥ **+0,15 R** y p unilateral < **0,01** contra cero, por inversión de signo de las sumas **diarias** (el día UTC de la señal es la unidad);
2. **supera al control emparejado**: la diferencia media (evento − control) > 0 con p < **0,01**, con las mismas sumas diarias (agregado 1);
3. el R neto medio y la diferencia con el control son positivos en **las dos mitades** del período (cortado por la fecha mediana de los eventos);
4. el R neto medio sigue > 0 con el **costo al doble** (comisiones, spread, deslizamiento y funding cuando es un costo; el funding que se cobra no se duplica);
5. **mínimo por lado (agregado 2): ≥ 40 eventos llenados largos y ≥ 40 cortos para un veredicto general.** Si falta un lado, el veredicto **se limita al otro y se dice**, con las condiciones 1 a 4 calculadas sólo sobre ese lado;
6. ninguna moneda aporta más de 22 eventos (el tope se aplica antes de calcular).

**Futilidad (una sola mirada, a los 60 eventos llenados).** Se cierra la sombra si el límite superior del IC 95% del R neto medio queda por debajo de **+0,05 R**, o si el límite superior del IC 95% de la tasa de llegada al pool queda por debajo
del equilibrio, (1 + c) / (1 + k), con k y c medidos en esos mismos eventos. Después de esa mirada no se vuelve a mirar hasta el umbral. No se ajusta K, ni nada, si la sombra se cierra por futilidad.

**Potencia, antes de medir.** Con unidad = evento y salidas casi binarias (σ ≈ 1 R), 150 eventos detectan sólo ~0,26 R con potencia 80% y p < 0,01; una mejora verdadera de +0,15 R pasa la condición 1 ~31% de las veces. El control suma ruido (su
promedio tiene su propia varianza, aunque con 200 entradas es chica). Un "no pasa" no descarta una mejora chica.

**Límites que se conocen de antemano.** (a) El régimen: si todo el período es bajista, los cortos llegan al pool por el régimen y no por el setup; el control emparejado (misma semana, mismo lado) existe justamente para descontar eso, y aun así un solo
régimen no es una prueba. (b) La sombra no replica el tope de 2 posiciones ni el de correlación del bot real: mide eventos, **no una cartera**. (c) Asume que tocar el límite es llenarse. (d) No mide la fricción real de una orden.
(e) Los largos son raros en este mercado: es probable que el mínimo de 40 largos no se alcance y el veredicto quede limitado a cortos.

**Qué se muestra en pantalla.** Sólo la fecha de evaluación en el calendario y conteos; ningún R ni promedio, a propósito. **Intentos:** +1 (familia `bot/horizonte-72h`, K = 3,2; el control no suma).

### Scorecard v3 — el gating mide al bot LIVE (PREREGISTRO, 2026-11-16, ANTES de recalcular)

**Por qué.** El scorecard que decide si un setup puede pasar a LIVE salía de `paper_trades.json`, el seguidor `signal_tracker.py`. Ese "paper A" es **otra estrategia** y no el Setup A del bot: otra selección de señales
(imán y desbalance ≥ 0,35), entrada **a mercado** (no límite), stop de 1 ATR de 4h (mín. 0,8%), objetivo en el pool menos 0,3% y cierre por tiempo a las 48 h. Su n efectivo de 29 (A) y 20 (B) no dice nada sobre los
trades demo del bot, que además no entran al scorecard. Desde hoy el gating se alimenta con un **simulador único de lo que hace el bot LIVE** (`bot_sim.py`; ver `docs/SIMULADORES.md`). El paper A/B queda como histórico, rotulado "otra estrategia".

**El simulador (reglas del bot LIVE config v8, no de una estrategia hipotética).** Entrada límite válida 4 h; **se llena sólo si el precio ATRAVIESA el nivel** (corto: máximo mayor que la entrada; largo: mínimo menor), contando la vela en la que se colocó la orden;
salida por el stop o el objetivo puestos en el exchange (tocar alcanza), **stop primero** dentro de una vela; **sin cierre por tiempo** (como el camino LIVE hoy); una posición abierta es **pendiente y no cuenta**; R neto con la definición única del bot (`signals/costos_r.py`).
Velas de **1 minuto** de Bybit (con 5 min la vela de colocación era ambigua).
**Validación previa (hecha antes de este preregistro, sobre las 24 órdenes demo reales de `bot_trades.json`):** los 6 cancelados se simulan como no llenados; los 18 cerrados coinciden en llenado y en qué salió (stop u objetivo); las 2 pendientes que el simulador llenaba
se cerraron a los pocos minutos con R −1,199 y −1,242 (simulador −1,196 y −1,164); diferencia media de R real − simulado de 0,000 (máxima 0,19: una salida por objetivo con 1,8 USD de mejora de precio).
Con velas de 5 min había discrepancias en el llenado (la vela de colocación); por eso se pasó a 1 min.

**Universo y unidad.** BTC y ETH (lo que opera el bot), Setup A (el B está apagado: no genera señales, así que no tiene evidencia). Señales = extracción de la Fase 8 (V1 aprobada, R:R ≥ 3 con el stop de la señal, límite, primera fila de cada
(símbolo, lado, nivel) con hueco de 12 h) más el filtro de liquidez de la Fase 9, sobre el log de decisiones del bot. **La unidad es el evento de la Enmienda 1** de la Fase 9 con **una diferencia obligada por el bot**: un evento llenado no ocupa 76 h sino
**hasta que la simulación lo cierre** (el bot no tiene cierre por tiempo, y no apila). Sin llenado en 4 h el evento termina y la moneda/lado queda libre.

**Prueba.** La del scorecard v2 (preregistrada el 2026-11-15): **¿el R neto esperado por evento es mayor que cero?**, bootstrap por clusters (día y dirección), 20.000 repeticiones, semilla 20261115; `edge_probable` con p < 0,05, media > 0 y n efectivo ≥ 100; el
gating de `modos.puede_ir_live` (muestra mínima, `edge_probable` y límite inferior del IC95 > 0) **no cambia y sigue bloqueando LIVE en mainnet**. Sólo cambia de dónde salen los eventos.

**Qué cuenta y qué no.** **El gating cuenta SÓLO los eventos con `t0` posterior al instante del commit de este preregistro** (`git log` de `docs/INVESTIGACION_ESTRATEGIAS.md`; el valor exacto queda en `scorecard_bot.CORTE`). Los eventos anteriores (desde el 2026-10-17) se muestran aparte como
**"referencia, no decide"**. Pasar la referencia al gating, o cambiar el corte, requiere otro preregistro.

**Lado a lado.** El panel y el resumen muestran el veredicto viejo (paper A/B, "otra estrategia, histórico") junto al nuevo. Al preregistrar, el viejo dice: A n = 36, n efectivo 29, R neto medio −0,06 (IC95 −0,58 a +0,45), `sin evidencia`; B n = 29, n efectivo 20, +0,25 (IC95 −0,69 a +1,18), `sin evidencia`.

**Potencia, antes de medir.** Con R:R ≈ 3 y ~30% de aciertos la dispersión por evento ronda 1,9 R: 100 eventos detectan sólo ~0,6 R con p < 0,05 y potencia 80%. Con el ritmo del bot (BTC y ETH, ~0,5 eventos llenados por día) ese tamaño tarda meses. Un "sin evidencia" va a ser lo normal durante mucho tiempo, y no es una
mala noticia sobre la estrategia sino una limitación del tamaño de muestra.

**No cambia.** El bot (config v8 congelada), sus reglas de entrada, stop y objetivo, el gating (sigue bloqueando LIVE en mainnet), la sombra de la Fase 9 y la H72. `G.simular` (72 h, llena al tocar) sigue siendo el simulador de las Fases 8 y 9 porque sus preregistros lo fijan; `docs/SIMULADORES.md` dice cuál mide qué.

### Fase 17 — Gatillos de smart money y Wyckoff que faltaban (PREREGISTRO, 2026-11-16, ANTES de detectar un solo evento)

**Pedido:** "hacé backtesting de esos gatillos" (barrido de liquidez, absorción por interés abierto, order block, clímax de volumen). **Es un estudio de eventos aparte: no toca el bot, el motor ni las sombras** (el congelamiento del 16/11 no lo alcanza). Si algo pasa, **no se implementa**: se abre un estudio nuevo y preregistrado de bot, y recién después del primer veredicto.

**Lo ya medido y no se repite:** Fase 10 (spring/upthrust sobre rango, BOS, CHoCH), Setups C (FVG) y S (barrido de rango en NY). Este estudio usa las mismas velas (BTC y ETH perpetuos de Binance, 1H y 4H, desde 2019-09), el mismo horizonte (24 velas), el mismo nulo y el mismo criterio de cuatro condiciones.

#### Qué NO se prueba, y por qué (dicho antes de mirar)

- **Barrido + confluencia con el mapa de liquidación:** el mapa por eventos sólo existe archivado desde 2026-11-01 (`snapshot_pools.py`): ~2 semanas de un solo régimen. No hay muestra.
- **Absorción por interés abierto:** el OI de 5 min sólo está archivado desde 2026-10-03 (~44 días) y Binance no deja reconstruir más atrás (retiene 29 días). Con una definición razonable salen menos de 10 eventos: no decide nada.
- Ambos quedan **diferidos**: se reabren cuando el archivo tenga ≥ 12 meses (no antes de 2027-10-03), con preregistro nuevo.

#### Los tres gatillos (definiciones fijas, velas cerradas, sin mirar adelante, sin tunear)

Todo con ATR(14) y pivotes de 3 velas a cada lado (se conocen 3 velas después), como en `wyckoff_smc.py`.

| Familia | Evento "alcista" / "bajista" | Definición |
|---|---|---|
| **BARRIDO** (máximos/mínimos iguales) | `SWEEP_LOW` / `SWEEP_HIGH` | Dos pivotes bajos (altos) ya confirmados, a ≤ 0,1 ATR entre sí, separados entre 5 y 60 velas, definen un nivel (el menor/mayor de los dos). Vigente hasta ser barrido o cumplir 100 velas. Evento: una vela perfora el nivel en ≥ 0,1 ATR y **cierra de vuelta del lado de adentro**. |
| **OB** (order block con mitigación) | `OB_BULL` / `OB_BEAR` | Vela de desplazamiento: cuerpo ≥ 2 ATR(previo) y cierra más allá del extremo de las 10 velas anteriores. OB = la última vela de color contrario en las 5 anteriores; zona = [mínimo, máximo] de esa vela. Evento: la primera vela posterior (dentro de 100) que entra en la zona **sin cerrar más allá de su borde lejano** (si cierra más allá, el OB se invalida y no hay evento). |
| **CLIMAX** (clímax de volumen) | `SC` / `BC` | Vela con volumen ≥ 3× el promedio de las 40 anteriores y rango ≥ 2 ATR(previo), que marca el mínimo (máximo) de las últimas 40 velas. `SC` (clímax de venta): bajista. `BC` (clímax de compra): alcista. |

**Sin superposición:** entre dos eventos aceptados de la misma familia, símbolo y timeframe, ≥ 24 velas.

#### Hipótesis (una por familia y timeframe; las seis deciden)

**H:** el retorno a **24 velas** tras el evento alcista (`SWEEP_LOW`, `OB_BULL`, `SC`) es mayor que tras el bajista (`SWEEP_HIGH`, `OB_BEAR`, `BC`). D = media(ret. bruto tras el alcista) − media(ret. bruto tras el bajista), log-retorno **sin firmar** (la deriva es común y se cancela). BTC y ETH juntos, cada timeframe por separado.

**Nulo:** las etiquetas se barajan dentro de cada (símbolo, trimestre), 10.000 veces, p unilateral, semilla 20261116.

**Una hipótesis se cumple si pasa las cuatro:**

1. D > 0 con p < **0,0083** (0,05 repartido entre las seis, Bonferroni);
2. D ≥ **+0,30%** (el doble del costo de ida y vuelta de 0,15%);
3. D > 0 en BTC y en ETH por separado;
4. D > 0 en las dos mitades de los 7 años.

**Muestra mínima:** si algún lado tiene menos de 30 eventos, esa hipótesis se informa como **"sin potencia"** y no cuenta ni como cumplida ni como refutada.

**Intentos:** familia `smc/gatillos`, N = 6.

#### Qué se hace con el resultado

| Resultado | Acción |
|---|---|
| Alguna se cumple | Estudio nuevo y preregistrado de un bot (entrada, stop, objetivo, costos, R:R). **Nada en producción**; no antes del primer veredicto. |
| Ninguna se cumple | Se anota como las otras fases. La capa visual, si se hace, va marcada "sin ventaja medida". **No se invierte la señal** por un signo negativo (sería una hipótesis nueva sobre datos ya vistos). |

**Se informa, no decide:** retorno medio por lado, por símbolo y por mitad, y el efecto de volumen relativo.

**Expectativa honesta, escrita antes de medir:** probabilidad baja. Los tres son variantes de "un extremo fue rechazado", la misma idea que Fase 10 midió sin ventaja, y son populares. Los resultados de TradingView/blogs no cuentan como evidencia: no hay nulo ni costos. Aun así es la primera medición con muestra grande de estos tres, así que vale en las dos direcciones.

#### Resultado de la Fase 17: ninguno de los tres gatillos se cumple (2026-11-16)

Corrido una sola vez con `smc_gatillos_estudio.py` (11 tests de detectores, incluido el de no-mirar-adelante), con los parámetros y el alfa (0,05/6 = 0,0083) del preregistro. Semilla 20261116, 10.000 permutaciones.

    1H   BARRIDO  SWEEP_LOW 150 / SWEEP_HIGH 142   D = +0,13%   p = 0,38   BTC +0,46% · ETH −0,07%
         OB       OB_BULL 536 / OB_BEAR 494         D = −0,33%   p = 0,99
         CLIMAX   SC 829 / BC 779                   D = −0,43%   p = 0,97
    4H   BARRIDO  29 / 38  → SIN POTENCIA (menos de 30 de un lado)
         OB       OB_BULL 137 / OB_BEAR 133         D = +0,71%   p = 0,29   BTC −0,45% · ETH +2,09%
         CLIMAX   SC 166 / BC 133                   D = −2,81%   p = 0,99

Cumplen 0 de 5 hipótesis evaluables (la sexta, sin potencia, no cuenta). La que más se acerca, el order block en 4H, pasa la condición de tamaño y la de las dos mitades, pero no la de p (0,29) ni la de BTC y ETH por separado (BTC −0,45%).

**Lo que se ve y su valor.** Después de un clímax, el retorno medio a 24 velas fue **mayor tras el de compra que tras el de venta** (4H: BC +1,93% contra SC −0,88%): el precio siguió en el sentido del clímax en vez de revertir. Es lo mismo que Fase 10 y la nota de que "el precio sigue más de lo que vuelve". **No se invierte la señal:** el signo negativo se vio post hoc y probar "seguir el clímax" sería una hipótesis nueva sobre datos ya vistos; si se quisiera, va con preregistro propio.

**Qué queda diferido** (sin cambios): barrido con confluencia de mapa y absorción por interés abierto, hasta ≥ 12 meses de archivo (no antes de 2027-10-03).

### Fase 18 — Gatillo "Modelo 2022 + mapa de liquidación" (PREREGISTRO, 2026-11-16, ANTES de bajar un dato ni detectar una señal)

**Pedido:** probar la regla de siete pasos que pasó Ezequiel (sesgo 4h, zona 1h del pool, CHoCH de 15m con imbalance dentro del pool, confirmación en 5m, entrada límite en el imbalance, stop en el extremo que originó el CHoCH, objetivo en el siguiente pool con mínimo 3R). **Estudio aparte: no toca el bot, el motor ni las sombras.** Si algo pasa, no se implementa; se abre un estudio de bot nuevo después del primer veredicto.

**Decisiones acordadas antes de escribir esto:** (1) el sesgo de 4h es "dirección del último BOS/CHoCH de 4h"; (2) se prueba en **dos fases**: la A decide, la B es descriptiva.

#### Qué se puede y qué no se puede probar (dicho antes de medir)

- **Fase A (decide):** la mecánica completa (pasos 1 a 7) sobre **7 años** de BTC y ETH perpetuos de Binance, con el **pool aproximado** por pivotes de 1H sin barrer (estructura de precio), porque el mapa de liquidación real sólo está archivado desde 2026-11-01 (~2 semanas, un régimen). **Esto prueba el esquema de entrada y salida, no el mapa.** Un resultado positivo o negativo de la Fase A no dice nada sobre si el mapa real agrega algo.
- **Fase B (no decide):** con el mapa real, sobre las operaciones de la Fase A que caigan dentro del archivo de snapshots. Con menos de 30 operaciones se informa "sin potencia". Se hace después, aparte.

#### Datos y reglas comunes (fijas, sin tunear)

Velas de 5 min de Binance (`fapi`), desde 2019-09 (BTC) y desde el listado (ETH). **15m, 1H y 4H se arman agregando las de 5m** alineadas a UTC; una vela de timeframe mayor sólo es visible desde su cierre. ATR(14). Pivote = máximo (mínimo) mayor que los 3 anteriores y los 3 posteriores, conocido 3 velas después. Una operación a la vez por símbolo: mientras hay una orden pendiente o una posición abierta, se ignoran las señales nuevas.

#### La regla, en lado largo (el corto es el espejo exacto)

| Paso | Definición fija |
|---|---|
| 1. Sesgo 4h | El último evento BOS/CHoCH de la estructura de 4h fue hacia arriba. |
| 2. Pool (zona 1H) | Pivote bajo de 1H confirmado, **no barrido** (ninguna vela de 1H posterior lo perforó) y de ≤ 300 velas de antigüedad. **Zona del pool = nivel ± 0,5 ATR(1H).** |
| 3. Gatillo 15m | `CHOCH_UP` de 15m **y** un imbalance alcista que la propia vela de cierre del CHoCH deja: `low[t] > high[t-2]`, de tamaño ≥ 0,1 ATR(15m); zona del imbalance = [`high[t-2]`, `low[t]`]. **Filtro:** la zona del imbalance se **cruza** con la zona de algún pool bajo vigente. Si no, no hay operación. |
| 4. Confirmación 5m | En las 12 velas de 5m siguientes al cierre del CHoCH, la primera vela de 5m que cierre con un `BOS_UP`/`CHOCH_UP` de 5m **o** con un imbalance alcista de 5m (`low[u] > high[u-2]`). La orden se coloca en el cierre de esa vela. Si no aparece, no hay operación. |
| 5. Entrada | Límite en el **punto medio** del imbalance de 15m (una sola variante; "parte alta" no se prueba). Debe quedar por debajo del cierre de la vela de confirmación. Vigencia: 48 velas de 5m (4 h). Se cancela si antes de llenarse el precio toca el objetivo. |
| 6. Stop | Mínimo más bajo entre el pivote alto roto por el CHoCH y la vela del CHoCH, **menos 0,1 ATR(15m)**. Si queda por encima de la entrada, no hay operación. |
| 7. Objetivo | El pivote alto de 1H sin barrer **más cercano por encima de la entrada** (el "siguiente pool"). Si (objetivo − entrada)/(entrada − stop) < 3, no hay operación. |

**Resolución (velas de 5m):** se llena si el mínimo toca la entrada; en la vela de llenado y en las siguientes, si toca stop y objetivo en la misma vela, **gana el stop**. Sin cierre por tiempo (como el bot LIVE); lo que siga abierto al final de los datos se excluye. **Costo:** 0,15% de ida y vuelta, convertido a R con el riesgo de cada operación. R neto = R bruto − costo en R.

#### Hipótesis única que decide (Fase A)

**H:** el R neto medio de las operaciones es mayor que el de operaciones de control con **el mismo diseño de salida y entrada en momentos al azar**.

**Control:** para cada operación real se arma una operación espejo en un momento al azar de 5m del mismo (símbolo, trimestre), misma dirección, y con la entrada, el stop y el objetivo a las **mismas distancias relativas** (% del precio de cierre al colocar la orden) y la misma vigencia y regla de llenado. Esto aísla si el *momento* que eligen el sesgo, el pool y la estructura aporta algo, y no la geometría ni el sesgo de llenado de una orden límite. Se repite 1.000 veces; p unilateral; semilla 20261116.

**H se cumple si pasa las cuatro:**

1. R neto medio > 0 y p < **0,05** contra el control (una sola hipótesis);
2. R neto medio ≥ **+0,10 R**;
3. R neto medio > 0 en BTC y en ETH por separado;
4. R neto medio > 0 en las dos mitades de los 7 años.

**Muestra mínima:** menos de **100 operaciones** en total → **"sin potencia"** (no cuenta ni como cumplida ni como refutada). Se informa siempre el porcentaje de aciertos **contra el del control** (la tasa base).

**Secundario (se informa, no decide):** (a) sin el filtro del pool (el imbalance puede estar en cualquier lado); (b) sin el sesgo de 4h (cualquier CHoCH). Sirven para ver cuánto aporta cada paso. **Intentos:** familia `smc/modelo2022`, N = 3 (1 principal + 2 secundarios).

#### Qué se hace con el resultado

| Resultado | Acción |
|---|---|
| H se cumple | Estudio nuevo y preregistrado de bot (parámetros, riesgo, R:R, fase B con el mapa real). **Nada en producción**; no antes del primer veredicto. |
| H no se cumple | Se anota. No se invierte ni se ajustan umbrales para "rescatar" la regla. Los IFBG/BPR y CISD que mencionó Ezequiel son estudios aparte, cada uno con su preregistro. |
| Sin potencia | Se informa la cantidad y los secundarios, sin concluir. |

**Expectativa honesta, escrita antes de medir:** probabilidad baja y riesgo alto de terminar "sin potencia": entre el sesgo, el cruce con el pool, la confirmación de 5m y el mínimo de 3R, salen pocas operaciones por año. Un objetivo a ≥ 3R implica acertar poco (menos de ~25%), y el costo de 0,15% pesa mucho cuando el stop está cerca. El mismo patrón "el precio sigue más de lo que vuelve" de las Fases 10 y 17 juega en contra de toda regla de reversión.

#### Resultado de la Fase 18 (fase A): la regla completa casi no dispara y no se puede concluir; sin el pool, no supera al azar (2026-11-16)

Corrido una sola vez con `smc_modelo2022_estudio.py` (12 tests), sobre 756.347 velas de 5m de BTC (2019-09-08 a 2026-11-16) y 733.432 de ETH (desde 2019-11-27), sin huecos ni duplicados. Semilla 20261116, 1.000 repeticiones del control.

    PRINCIPAL   órdenes 22, resueltas 10 (2 ganan, 8 pierden; 9 sin llenar, 3 canceladas)   → SIN POTENCIA (mínimo 100)
                R neto medio −0,76 · aciertos 20% (control 15%) · p = 0,56 — sólo descriptivo
    SIN_POOL    órdenes 560, resueltas 307 (48 ganan, 259 pierden)
                R neto medio −0,61 · aciertos 15,6% (control 16,9%) · R del control −0,56 · p = 0,62 · RR medio 5,9
                BTC −0,46 · ETH −0,80 · mitades −0,52 / −0,69   → no se cumple (0 de 4 condiciones)
    SIN_SESGO   órdenes 36, resueltas 19                                                  → SIN POTENCIA
                R neto medio +0,10 · aciertos 26% (control 14%) · p = 0,15 (BTC −0,52 · ETH +0,96)

**Lectura.**
- **La regla completa (con sesgo + pool + 5m + 3R) dio 22 órdenes en 7 años y 10 operaciones resueltas.** Es mucho menos que lo que preveía el preregistro ("pocas por año"): el cruce del imbalance con un pool vigente por sí solo descarta el 96% de lo que pasa el resto de los filtros (560 → 22). Con 10 operaciones no hay nada que decir, ni a favor ni en contra.
- **Lo único con muestra (SIN_POOL, 307 operaciones): el esquema de entrada y salida no le gana a entrar al azar con la misma salida.** Acierta 15,6% contra 16,9% del control, y el R neto medio es −0,61 contra −0,56 del control. Con objetivos a ~6R el punto de equilibrio bruto ronda el 14%; el costo de 0,15% sobre stops cortos hace el resto. Es decir: el momento que eligen el CHoCH y el imbalance no aporta información medible.
- **El 40% de las órdenes del esquema no se llena** (9 de 22 y 148 de 560 sin llenar, más las canceladas por tocar antes el objetivo): la entrada en el punto medio del imbalance se pierde cuando el precio se va sin retroceder.
- **Qué NO dice este estudio:** no dice nada sobre el mapa de liquidación real. El "pool" fue una aproximación por pivotes de 1H. La Fase B (con el mapa real, sobre las operaciones que caigan en el archivo de snapshots) **no se corre**: con 22 órdenes en total, las que caen en 2 semanas serían ninguna o casi.
- **SIN_SESGO (+0,10 R, ETH +0,96, mitades −1,28 / +1,35):** 19 operaciones, resultado dominado por una mitad y un símbolo. No es evidencia.

**Qué se hace.** No se ajustan umbrales ni se relaja el filtro del pool para "hacer dispararse" la regla: eso sería buscar sobre los mismos datos. Si Ezequiel quiere probar una versión con más disparos (por ejemplo, el imbalance tocando el pool a ≤ 1 ATR en vez de cruzándolo, o sin el mínimo de 3R), va como **estudio nuevo con su propio preregistro** y con el N de intentos sumado. Los IFBG/BPR y CISD siguen disponibles como estudios aparte. Nada de esto toca el bot, el motor ni las sombras.

### Fase 19 — Sombra "Turtle 4h" hacia adelante (PREREGISTRO, 2026-11-18, ANTES de bajar un dato ni correr el replay)

**Pedido:** implementar la estrategia "Turtle 4h" de Ezequiel como **sombra en papel** (sin órdenes reales, sin credenciales) sobre BTCUSDT y ETHUSDT perpetuos. **Proyecto aparte: no toca el bot en vivo, el motor congelado (v8) ni las sombras de las Fases 9 y 16.** Las reglas vienen de Ezequiel, están congeladas y no se optimizan: no es una búsqueda, es una hipótesis externa con resultados de referencia propios (≈ +0,70 R neto medio, ≈ 31% de aciertos, desde 2017).

#### Reglas (congeladas)

Velas de 4h, sólo cerradas. ATR20; Max55/Min55 = máximo de los *high* / mínimo de los *low* de las 55 velas ANTERIORES (la actual no entra); Max20/Min20 igual con 20.

1. **Entrada** LONG si el cierre > Max55; SHORT si el cierre < Min55. A mercado, en la **apertura de la vela siguiente**.
2. **Stop fijo** calculado en la señal y que no se mueve: LONG = cierre − 2·ATR20; SHORT = cierre + 2·ATR20. Si al abrir el precio ya está más allá del stop, no se opera.
3. **Salida por señal:** LONG sale si una vela cierra < Min20; SHORT si cierra > Max20; se ejecuta en la apertura de la vela siguiente.
4. Sin objetivo, sin límite de tiempo, sin trailing, **sin reentrada con posición abierta** en ese activo. Si el stop y otra condición coinciden en la misma vela gana el stop; si la apertura gapea más allá del stop, la salida es en la apertura.
5. **Riesgo:** 1% del capital por operación (tamaño = 1% / distancia al stop en %, medida desde la entrada real). Capital simulado de 10.000 USD por activo.
6. **Costos:** comisión 0,07% por lado a mercado + funding real acumulado mientras la posición está abierta (liquidaciones de las 00/08/16 UTC que caen entre la entrada y la salida). **R neto = (retorno bruto − comisiones − funding) / distancia al stop %.** Se registra también el resultado a **costos x2** (comisión y funding duplicados).

#### Decisiones de detalle tomadas ANTES de medir (el enunciado no las fija)

- **ATR20 = suavizado de Wilder** (ATR_t = (19·ATR_{t−1} + TR_t) / 20, sembrado con el promedio simple de los primeros 20 TR), el N original de las Tortugas. El TR usa el cierre anterior. La señal usa el ATR de la vela de la señal (incluida).
- Una vela que cierra con la señal de salida de una posición y, en el mismo cierre, la señal de entrada contraria: se sale y se entra en la misma apertura (no hay solapamiento: una sola posición por activo).
- Una posición que se abre en la apertura de una vela puede tocar el stop en esa misma vela (gana el stop).
- El estado vivo se actualiza vela a vela con **la misma función** que el replay; así lo que corre en vivo es, por construcción, lo que se probó.

#### Prueba de aceptación ANTES de activar (no es una prueba de la hipótesis)

**Replay** sobre BTC, 4h, 2017-08 → hoy (spot de Binance, el único con historia desde 2017; funding real de los perpetuos desde 2019-09, cero antes) con las reglas de arriba. **Se activa sólo si el R neto medio a costos x1 queda a ±0,05 R de +0,70 y los aciertos son coherentes con ≈ 31%.** Si difiere más, **no se activa** y se avisa a Ezequiel con la diferencia; no se retoca ninguna regla para acercarse a la referencia. Se informa además el replay sobre los perpetuos de 4h desde 2019-09 (BTC y ETH) como lectura secundaria. Tests unitarios obligatorios: sin lookahead (el Max55 excluye la vela actual), un gap atraviesa el stop, salida por Min20/Max20, una sola posición por activo.

#### Criterio de lectura (preregistrado)

- **Veredicto** recién con **30 operaciones cerradas por activo o 6 meses desde el arranque, lo que ocurra ÚLTIMO.** No se mira antes (el estado se puede ver, el veredicto no).
- **Falla** si el R neto medio < 0 con ≥ 30 operaciones, a costos x1. Si no falla, no es "aprobada": se informa el R medio con su intervalo, los aciertos y el resultado a costos x2.
- **Esperado, no es falla:** muchas pérdidas seguidas (hasta 9). Con ~31% de aciertos es lo normal de la estrategia.
- **Potencia, dicho antes:** una estrategia de seguimiento de tendencia con 31% de aciertos y +0,7 R tiene un desvío por operación de ~2-3 R; con 30 operaciones el error estándar del R medio es ~0,4-0,5 R. El criterio puede detectar un fracaso grande, **no** distinguir +0,7 de +0,2. Y con la frecuencia de esta estrategia, 30 operaciones por activo pueden llevar años: el "último" casi seguro es el de las 30 operaciones.
- Nunca pasa a dinero automáticamente; pasar a dinero sería un estudio de bot aparte, después del primer veredicto de los otros bots.

**Intentos:** familia `tendencia/turtle4h`, N = 1 (una hipótesis, sin parámetros que ajustar).

#### Resultado del replay de aceptación (2026-11-18): queda a 0,054 R de la referencia, fuera de la tolerancia; NO se activa

Corrido con `turtle4h_replay.py` (la misma `simular` que usará la sombra; 20 tests propios), una vez, sin retocar ninguna regla.

    BTC spot 4h, 2017-08-17 → 2026-11-18 (16 velas faltantes del exchange)   278 operaciones · 30 por año
        R neto medio +0,646 (EE ±0,25) · bruto +0,741 · costos x2 +0,540 · aciertos 31,3% · racha perdedora máxima 9
        referencia +0,70 / ≈31%  → diferencia −0,054 (tolerancia ±0,05)  → NO ACTIVAR, avisar
    Secundarias: ETH spot 2017: +0,374 (295 op., 29,5%) · BTC perpetuo 2019-09: +0,543 (216 op., 30,6%) · ETH perpetuo 2019-11: +0,245 (222 op., 28,8%)

**Lectura.** Los aciertos (31,3%) y la racha perdedora máxima (9) coinciden con lo que dijo Ezequiel; el R neto medio queda 0,004 R fuera del borde de la tolerancia. Con un error estándar de ±0,25 R, una diferencia de 0,054 R no es distinguible de ruido: sale de definiciones que el enunciado no fija (ATR de Wilder vs. promedio simple, cómo se tratan el funding y las 16 velas faltantes, si la referencia es bruta o neta de comisiones: el bruto da +0,741). **Por regla preregistrada no se activa y no se prueba otra definición para "acercarse"**: se le pregunta a Ezequiel cómo calculó su referencia (ATR y costos) o si acepta la diferencia. Por año el R neto es muy desparejo (2020 +2,52, 2023 +1,53, 2021 −0,15, 2025 −0,32): la estrategia vive de pocos años buenos, y en ETH, con la misma regla, el R es la mitad.

### Fase 19b — ¿Breakeven mejora el Turtle 4h? (PREREGISTRO, 2026-11-18, ANTES de correr una sola variante)

**Pedido:** Ezequiel pregunta si mover el stop a breakeven tras una ganancia ajusta mejor las ganancias. En el bot, la Fase 8 (BE a 1,5R y 2R, parcial a 2R) no mejoró. Acá se mide en el Turtle 4h, **sólo como estudio sobre el histórico: no cambia la sombra ni sus reglas congeladas.**

**Variante (una sola decide): BE a 2R.** Cuando una vela toca `entrada ± 2·(distancia inicial al stop)` a favor, el stop pasa a la entrada **desde la vela siguiente** (no se sabe el orden dentro de la vela: conservador). Todo lo demás idéntico (misma entrada, salida por Min20/Max20, costos). El R se mide siempre contra el riesgo inicial. **Descriptivas, no deciden:** BE a 1R y a 3R. **Intentos:** familia `tendencia/turtle4h-be`, N = 3.

**Datos:** BTC y ETH spot 4h desde 2017-08 (los mismos del replay de aceptación), costos x1.

**La hipótesis se cumple si pasan las tres:**
1. R neto medio ≥ el del Turtle base **+ 0,05 R** en BTC **y** en ETH por separado;
2. R total acumulado (suma de R netos) no menor que el base en BTC y en ETH;
3. R total anual mayor que el base en **al menos 6 de los 8 años completos** (2018-2025).

**Qué se hace con el resultado:** si se cumple, se anota como candidata y se pide un estudio de sombra aparte (no se cambia la sombra viva). Si no, se anota y no se prueban otros niveles de BE, ni parciales, ni trailing "para rescatarlo".

#### Resultado de la Fase 19b: el breakeven no mejora el Turtle 4h de forma medible (2026-11-18)

Corrido una vez con `turtle4h_be_estudio.py` (BTC y ETH spot 4h desde 2017-08, costos x1).

    BTC   base +0,646 R (n 278, 31,3%)   BE 2R +0,665 (30,1%)   BE 1R +0,642 (26,8%)   BE 3R +0,658
    ETH   base +0,374 R (n 295, 29,5%)   BE 2R +0,393 (27,3%)   BE 1R +0,314 (22,4%)   BE 3R +0,364
    Años (2018-2025) en que BE 2R supera al base: 6 de 8  → condición 3 sí; condición 2 (R total) sí
    Condición 1 (≥ +0,05 R de mejora del R medio) NO: +0,019 en BTC y +0,019 en ETH   → no se cumple

**Lectura.** El breakeven a 2R suma ~0,02 R por operación, muy por debajo del margen preregistrado y dentro del error (±0,25 R). Baja los aciertos (31% → 30%, 29,5% → 27%) porque corta como "empate" operaciones que después seguían. BE a 1R empeora ETH (−0,06) y alarga la racha perdedora (9 → 12 en BTC, 13 → 15 en ETH). Coherente con la Fase 8 del bot: mover a breakeven no crea ventaja. No se prueban otros niveles ni parciales ni trailing.

### Fase 20 — Break-even con costos tras 4 cierres de 15m en ganancia (PREREGISTRO, 2026-11-19, ANTES de simular una sola señal con la regla)

**Pedido (Ezequiel, 2026-11-19):** "las entradas son buenas pero hay mucho stop loss sin sentido". Misma estrategia (Setup A, V1, R:R ≥ 3, como hoy), pero **cuando
la orden se ejecuta, después de 4 velas a favor se pone el stop a break-even con las comisiones pagas**. El bot **no se toca**: esto es un reproductor sobre las
mismas señales, igual que la Fase 8. Ver el resultado de la Fase 8 (ninguna de sus 6 reglas pasó; la mejor, M15 = break-even a 1,5R, dio +0,08R con p = 0,08).

#### Lo que hay que decir antes de correr

1. **La regla es POST-HOC.** Nace de mirar los mismos trades que ya se miraron (Fase 8: de 9 stops, 5 habían llegado a 2–3R a favor antes de volver al stop).
   Una idea que sale de mirar un período no se puede validar en ese mismo período: lo que salga acá **no prueba** que la regla funcione, sólo dice si es
   compatible con lo que ya pasó. Un resultado positivo de esta fase **nunca** pasa directo al bot (ver "Qué se hace").
2. **Es el intento Nº 9 de la familia `bot/gestion-salidas`** (6 de la Fase 8 + 2 de la Fase 9). La Fase 8 y la 9 dejaron escrito que no se agregan reglas sobre esos
   datos; esta se agrega a pedido y **se cuenta**: cuanto más se mira el mismo período, más fácil es que algo salga bien por azar.
3. **La parte "stop mal puesto" ya está medida.** La Fase 8 mostró que ensanchar el stop sube el acierto y baja el R:R, neto ≈ 0. Esta regla ataca otro lado:
   no mueve el stop inicial, protege la ganancia ya abierta. Su costo es cortar ganadores que habrían vuelto a tocar la entrada.

#### La regla V4 (fija, una sola)

Todo igual que B0 salvo esto. **Velas de 15 minutos** (las del bot), armadas agrupando las de 5 min por reloj UTC (:00, :15, :30, :45).

| Paso | Definición |
|---|---|
| Qué cuenta | Una vela de 15m **completa** cuya apertura es **posterior** a la vela de 5m donde se llenó la orden. La vela donde se llena no cuenta. |
| "A favor" | Su **cierre** queda del lado ganador de la entrada: en long, cierre > precio de entrada; en short, cierre < precio de entrada. |
| Racha | **4 consecutivas.** Un cierre que no esté en ganancia pone la cuenta en cero. |
| Nivel del stop nuevo | **entrada + costo de ida y vuelta**: en long `entrada × (1 + 0,00075)`, en short `entrada × (1 − 0,00075)`. 0,00075 = 2 pb (entrada maker) + 5,5 pb (salida taker), redondeado a 7,5 pb: si salta, el neto es ≈ 0R. |
| Condición extra de seguridad | El stop sólo se arma si el **cierre** de la vela que completa la racha está ya más allá de ese nivel (en long, cierre ≥ nivel). Un stop colocado del lado equivocado del precio saltaría de inmediato y el reproductor lo ejecutaría al precio del stop, que es optimista. Si no se cumple, la racha sigue contando y se arma en la primera vela posterior que la cumpla. |
| Cuándo rige | Desde la vela de 5m **siguiente** al cierre de la vela de 15m que lo armó (misma regla que la Fase 8: no se sabe el orden dentro de la vela). |
| Una vez armado | No se vuelve a mover. El objetivo no cambia. |

Sin parciales, sin trailing, sin otra variante, **sin explorar 3 ó 5 velas ni otros umbrales**.

#### Universo y mecánica (idénticos a la Fase 8, salvo donde se diga)

| | |
|---|---|
| Fuente | `bot_decisiones.jsonl` del bot real **más sus archivos diarios** `~/liq-archivo/bot_decisiones_*.jsonl.gz` (el log está acotado a 5.000 filas; se unen y se quitan duplicados) |
| Señales | las de la Fase 8: V1 aprobada, R:R ≥ 3 al emitirse, entrada límite, Setup A, primera fila de cada (símbolo, lado, nivel); hueco de 12 h = señal nueva |
| Universo que decide | **BTCUSDT y ETHUSDT** (lo único que opera el bot) |
| Robustez (no decide) | el resto de símbolos del archivo |
| Corte por antigüedad (nuevo) | sólo señales con **al menos 76 h** de velas posteriores (72 h de horizonte + 4 h de ventana de entrada). Las más recientes quedarían truncadas y cerradas "a mercado" a la última vela, que no es una salida real |
| Entrada | límite en `entry`, se llena si las velas de 5m lo tocan en las 4 h siguientes, al precio del límite (optimista: tocar no es siempre llenarse) |
| Stop y objetivo en la misma vela | cuenta el **stop primero** |
| Horizonte | 72 h; si no tocó nada, se cierra a mercado al cierre |
| Costo | entrada maker 2 pb sobre todo el tamaño + 5,5 pb (taker) sobre cada fracción que sale; en R, dividido por la distancia del stop. La salida por el stop de break-even también paga 5,5 pb |
| Línea de base | **B0** (la actual: stop de la señal con piso 0,375 %, objetivo de la señal, R:R ≥ 3 tras el piso) |

#### Una regla pasa si cumple las cinco (las de la Fase 8 y la 9)

1. diferencia media (V4 − B0) por señal ≥ **+0,15R**;
2. p unilateral < **0,01** por inversión de signo de las sumas **diarias** (las señales de un día se mueven juntas: el día es la unidad), 10.000 permutaciones, semilla 20261119;
3. R neto medio de V4 **> 0**;
4. la diferencia es positiva en **las dos mitades** del período;
5. el R neto medio de V4 sigue **> 0 con el costo al doble**.

**Potencia, dicha de antemano:** con unas 200 señales y un R por señal de desvío ≈ 1R, el error estándar de la diferencia media es del orden de 0,05–0,07R. Un umbral de
+0,15R con p < 0,01 es **exigente a propósito**: protege de aprobar un azar, y a cambio **no detecta mejoras reales de +0,05R a +0,10R**. "No pasa" quiere decir
"sin evidencia suficiente", no "la regla no sirve".

#### Descriptivo (no decide, pero se publica entero, también lo feo)

- Cuántos stops de B0 pasan a salir a ≈ 0R con V4 (los "stops sin sentido" que se salvan) y cuántos **ganadores de B0 se cortan** en break-even por la regla (su costo).
- R medio por tipo de salida (objetivo, stop, break-even, horizonte) y por símbolo.
- Cuántas señales armaron el break-even y qué pasó después con cada una.
- La misma tabla restringida a **las operaciones reales del bot** (para verificar que el reproductor se parece a lo que pasó de verdad).
- Distribución de R por mes/semana y cuánto aporta un solo día.

#### Qué se hace con el resultado

| Resultado | Qué se hace |
|---|---|
| Pasa las cinco | **No se cambia el bot.** Se propone a Ezequiel como **variante en sombra** (sin dinero, datos posteriores a hoy), que es lo que fijaron las fases anteriores. Pasa a LIVE sólo con evidencia hacia adelante |
| No pasa | El bot sigue igual. No se prueban otros números (3 ó 5 velas, otro nivel) sobre estos datos; cualquiera sería otro intento y se cuenta |
| Pasa 1–4 de 5 | Cuenta como "no pasa", y se dice cuáles falló y por cuánto |

**Intentos:** se suma **1** a la familia `bot/gestion-salidas` (total: 9).

**Límites conocidos de antemano.** Un solo régimen (mercado mayormente bajista, con cortos a favor). Regla post-hoc. El reproductor asume que tocar el límite es llenarse. La
muestra de BTC y ETH crece ~5 trades por semana, y los trades reales (decenas) no alcanzan para distinguir esta regla del azar por sí solos.

#### Resultado de la Fase 20: no pasa (2026-11-19)

Corrido **una sola vez** con `gestion_salidas_v4.py` (15 tests, 6 mutaciones atrapadas; B0 reproduce exactamente al de la Fase 8), tal como quedó preregistrado.

    BTC+ETH: 199 señales en 28 días (17/10 a 16/11)     R neto medio por señal (0 si no operó)
    B0  (actual)                  +0,086
    V4  (4 cierres de 15m)        +0,102    diferencia +0,016R    p = 0,43
    V4 con costo al doble         −0,006
    mitad 1: +0,086   mitad 2: −0,046

| Condición | Resultado |
|---|---|
| 1. diferencia ≥ +0,15R | **no** (+0,016R) |
| 2. p < 0,01 | **no** (0,43) |
| 3. R medio de V4 > 0 | sí (+0,102R) |
| 4. positiva en las dos mitades | **no** (−0,046R en la segunda) |
| 5. R medio > 0 con costo al doble | **no** (−0,006R) |

Falla 4 de 5. **El bot sigue como está** y, según lo fijado, no se prueban otros números (3 ó 5 velas, otro nivel) sobre estos datos.

**Lo que explica el resultado (descriptivo, publicado entero):**

| | B0 (actual) | V4 |
|---|---|---|
| Stops | 90 (−1,17R c/u) | 53 (−1,16R c/u) |
| Break-even | — | 50 (≈ 0,00R) |
| Objetivos | 36 (+3,36R c/u) | 24 (+3,41R c/u) |

- V4 **salva 37 stops** (+1,18R cada uno: de −1,17R a ≈ 0): esos son los "stops sin sentido" que se perciben, y existen (37 de 90, el 41 %).
- Pero **corta 12 ganadores** que habrían llegado al objetivo (−3,26R cada uno), y 1 caso más (−1,26R). Neto: 37 × 1,18 − 12 × 3,26 − 1,26 ≈ +3,3R sobre 199 señales = +0,016R por señal.
- La cuenta de equilibrio es simple: la regla conviene si por cada ganador que corta salva **más de 2,8 stops** (3,26 ÷ 1,18). Observado: 37 a 12 = **3,1 a 1**. Está en el borde, y con estas muestras no se distingue de 2,8 ni de 3,5.
- **El efecto cuelga de un solo día:** la diferencia total es +3,2R; sin el mejor día (30/10, +6,8R) es **−3,6R**. Por semana el signo cambia (−0,81, −0,04, +0,31, −0,32, +0,10, +0,00 R por señal). Días a favor/en contra/sin cambio: 9 / 6 / 13.
- Por símbolo: BTC B0 +0,29 → V4 +0,33; ETH B0 −0,08 → V4 −0,09 (n = 89 y 110).
- **Operaciones reales** (23 reproducibles): R real +0,276 contra B0 reproducido +0,292, y el signo coincide en 23 de 23 → el reproductor se parece a lo que pasó. En esas mismas operaciones V4 da **+0,208**, es decir −0,07R contra lo real. Armó break-even en 16 de 23.
- Robustez (no decide, 94 señales de otros símbolos en 7 días, un solo mercado): V4 −0,19R contra B0.

**Lo que dice, y lo que no.** Dice que la regla **no mejora al bot con estos datos**, y que el trade-off es casi exacto: lo que se gana protegiendo stops se pierde cortando ganadores, igual que con M15 en la Fase 8. **No dice** que la regla no sirva: con ~200 señales este test sólo detecta mejoras de +0,15R o más. Tampoco dice que los stops sean "sin sentido": con R:R 3 el bot **pierde por diseño 7 de cada 10 trades** (equilibrio ≈ 30 % de aciertos); 90 stops en 127 operadas es 71 %, lo esperable.

**Camino abierto, sin tocar el bot:** repetir este mismo reproductor sobre las señales **posteriores a hoy**, una sola vez y con el mismo criterio, cuando haya ≥ 250 señales y ≥ 45 días nuevos. No requiere ningún cambio al bot ni a las sombras. Hay que preregistrarlo antes (suma 1 intento más a la familia).

#### Fase 20b — La misma regla con velas de 5 minutos (PREREGISTRO, 2026-11-19, ANTES de correrla)

**Pedido (Ezequiel):** "backtestea la regla pero en velas de 5 minutos: 15 minutos es mucho tiempo y las entradas son buenas en esa temporalidad."

**Lo que hay que decir antes de correr**

1. **Es más post-hoc todavía.** Se pide **después de ver** que la de 15 minutos no pasó. Es el **intento Nº 10** de la familia `bot/gestion-salidas` (6 + 2 + 1 + 1). Probar la
   misma idea con otro reloj sobre los mismos datos es justo la forma en que algo sale bien por azar.
2. **Mi expectativa, escrita ahora:** la de 5 minutos confirma en 20 minutos en lugar de en una hora, así que arma **antes y más veces**. Espero **más stops salvados y más
   ganadores cortados**, con el neto en torno a cero, y **no espero que pase**. Si pasa, desconfiar del resultado antes que celebrarlo.
3. Con 20 minutos el break-even se arma con una excursión mínima: el precio sólo tiene que cerrar 4 veces del lado ganador de la entrada, que en BTC es ruido de pocos puntos básicos.

**La regla `V4_5m` (fija, una sola)**

Idéntica a `V4` salvo la vela que se cuenta: **velas de 5 minutos** (las del reproductor, sin agrupar). Cuenta una vela de 5m completa posterior a la del llenado, que **cierre** del lado
ganador de la entrada; **4 seguidas** (un cierre que no lo esté reinicia la cuenta); el stop pasa a **entrada ± 7,5 pb** sólo si ese cuarto cierre ya está más allá del nivel (si
no, la racha sigue y arma en el primer cierre posterior que lo cumpla); rige desde la vela de 5m siguiente. Sin parciales, sin trailing, **sin probar 3 ó 6 velas** ni otro nivel.

**Universo y mecánica: exactamente los de la Fase 20**, incluida la **misma lista de 199 señales** (BTC+ETH, 17/10 a 16/11): se fija el corte en la última señal ya usada
(`--corte`) para que la comparación con la de 15m sea sobre los mismos casos y no entren señales nuevas.

**Las cinco condiciones, las mismas:** diferencia media ≥ +0,15R; p < 0,01 (inversión de signo de sumas diarias, semilla 20261119); R medio > 0; positiva en las dos mitades;
R medio > 0 con costo al doble. Mismo descriptivo (qué se salva, qué se corta, operaciones reales, semanas, mejor día).

**Qué se hace con el resultado:** igual que la Fase 20: si pasa las cinco, **no se toca el bot**; se propone como variante en sombra. Si no pasa, el bot sigue igual y **no se prueban más
velas ni niveles** sobre estos datos. Las dos reglas (15m y 5m) se leen juntas: pasar una de dos con 10 intentos en la familia se descuenta.

**Intentos:** se suma **1** a `bot/gestion-salidas` (total: 10).

#### Resultado de la Fase 20b: no pasa, y es peor que no hacer nada (2026-11-19)

Corrida **una sola vez** con `gestion_salidas_v4.py --regla V4_5m --corte <última señal usada>`, sobre **las mismas 199 señales** de la Fase 20.

    BTC+ETH: 199 señales (17/10 a 16/11)        R neto medio por señal (0 si no operó)
    B0   (actual)                  +0,086
    V4_5m (4 cierres de 5m)        −0,060    diferencia −0,146R    p = 0,86
    V4_5m con costo al doble       −0,168
    mitad 1: −0,021   mitad 2: −0,257

Falla las cinco condiciones. Comparación con la de 15 minutos: V4 (15m) dio +0,016R; V4_5m (5m) da **−0,146R**.

| | B0 | V4 (15m) | V4_5m (5m) |
|---|---|---|---|
| Stops | 90 | 53 | 46 |
| Break-even | — | 50 | **68** |
| Objetivos | 36 | 24 | **13** |
| Stops salvados (+1,18R c/u) | — | 37 | 44 |
| Ganadores cortados | — | 12 (−3,26R c/u) | **23 (−3,46R c/u)** |
| Salvados por ganador cortado | — | 3,1 | **1,9** (equilibrio: 2,9) |

- **Con 5 minutos se cortan 23 de los 36 ganadores (64 %)**: la confirmación de 20 minutos es tan corta que el precio todavía vuelve a la entrada antes de ir al objetivo. Por eso arma más (81 señales) y salva sólo 7 stops más que la de 15m, pero corta casi el doble de ganadores.
- BTC: B0 +0,29 → V4_5m **−0,01**; ETH: −0,08 → −0,10. Por semana, 4 de 5 negativas (−0,81, −0,19, +0,20, −0,33, −0,23). Días a favor/en contra/sin cambio: 8 / 9 / 11; la diferencia total es **−29R** y sin el mejor día sigue en −36R: no es un efecto de un día, es sistemático.
- **Operaciones reales** (23 reproducibles): real +0,276, B0 reproducido +0,292, **V4_5m +0,083** (−0,19R contra lo que pasó de verdad).
- Robustez (no decide): −0,20R contra B0.

**Lo que dice.** Para este bot, **confirmar más rápido empeora el resultado**: los trades son lentos (de 1 a 37 h) y la mayoría de los ganadores retrocede hasta la entrada antes de ir al objetivo, así que un break-even temprano los saca. La intuición de que "15 minutos es mucho tiempo" va al revés con estos datos. Esto es consistente con la Fase 8 (break-even a 1,5R: +0,08R sin pasar). **No dice** que ninguna forma de break-even sirva: sólo que las de tiempo corto cortan demasiados ganadores. No se prueban más velas ni niveles sobre estos datos (la familia queda en 10 intentos).

#### Fase 20c — ¿Cuándo se podría poner el break-even sin cortar ganadores? (PREREGISTRO EXPLORATORIO, 2026-11-19, ANTES de calcularlo)

**Pedido (Ezequiel):** "¿cómo se podría ajustar para que no corte las entradas ganadoras? Hacé el cálculo de cuándo se podría poner un breakeven con los datos del backtesting."

**Lo que hay que decir antes de calcular**

1. **Esto es un mapa, no una prueba.** Buscar el mejor umbral en los mismos datos en que se mira siempre da algo que parece bueno: el máximo de una curva sobre el pasado es optimista por construcción. Lo que salga **no se puede adoptar** sin confirmarlo con señales posteriores a hoy.
2. **Se cuentan todos los umbrales mirados:** 8 (K = 0,5; 0,75; 1; 1,25; 1,5; 1,75; 2; 2,5 R). Suman **8 intentos** a `bot/gestion-salidas` (total: **18**). La Fase 8 ya probó break-even a 1,5R y 2R con el stop *en la entrada*; acá el stop va a *entrada + 7,5 pb* (neto ≈ 0R), así que son configuraciones distintas pero no independientes de aquellas.
3. El break-even **por tiempo** (4 cierres de 15m o de 5m) ya se midió y **corta ganadores** (Fases 20 y 20b). Acá se mide el disparo por **excursión a favor**, que es lo que la Fase 8 sugería como mejor camino.

**La regla `K<k>` (una por umbral; sin otras)**

Todo igual que B0 salvo: cuando el precio alcanza **+k R** a favor (con el máximo o mínimo de la vela de 5m; R = distancia del stop con piso 0,375 %) **y** una vela de 5m **cierra** ya más allá de `entrada ± 7,5 pb`, el stop pasa a ese nivel, rige desde la vela de 5m siguiente. Si el precio llegó a k pero ningún cierre está más allá del nivel, se espera al primero que lo esté. Sin parciales, sin trailing, el objetivo no cambia.

**Universo y mecánica: los de las Fases 20 y 20b**, la **misma lista de 199 señales** (BTC+ETH, 17/10 a 16/11, `--corte` fijo), mismos costos (entrada maker 2 pb + 5,5 pb por salida), stop primero en la misma vela, horizonte 72 h.

**Qué se publica entero (descriptivo)**

- Cuánto llegó a favor cada operación antes de salir (excursión máxima, en R): de los **stops**, qué fracción había alcanzado cada umbral; de los **ganadores**, qué fracción vuelve a la entrada **después** de haber alcanzado cada umbral (esos son los que el break-even corta).
- Para cada k: R medio, diferencia con B0, stops salvados, ganadores cortados, salvados por ganador cortado (equilibrio ≈ 2,9), p (inversión de signo de sumas diarias, semilla 20261119), resultado en cada mitad y con el costo al doble.
- Horas que tarda cada tipo de salida (stops contra objetivos).

**Cómo se lee, fijado de antemano (para que no decida el máximo):**

- Un umbral sólo es **candidato** si cumple las cinco condiciones de la Fase 20 **y** además sus **dos vecinos** de la grilla tienen diferencia positiva (una meseta, no un pico) **y** el p, multiplicado por 8 (corrección de Bonferroni por los umbrales mirados), sigue por debajo de 0,05.
- **Aun así** un candidato sólo se propone como **variante en sombra con señales posteriores a hoy**; nunca al bot. Sin candidato: el bot sigue como está y no se mira otra grilla.
- Se advierte desde ya: con ~200 señales y 8 umbrales, que alguno cumpla las cinco condiciones **por azar** no es raro. Un candidato único y sin vecinos que lo acompañen se lee como azar.

**Intentos:** se suman **8** a `bot/gestion-salidas` (total: 18).

#### Resultado de la Fase 20c: ningún candidato, pero el mapa tiene forma (2026-11-19)

Corrido **una sola vez** con `gestion_salidas_k.py` sobre las mismas 199 señales (127 operadas: 90 stops y 36 ganadores). **Sin candidato** según el criterio fijado de antemano.

**Cómo son los trades (descriptivo):**
- **Los stops son rápidos y los ganadores lentos:** mediana de 1,5 h hasta el stop contra 8,2 h hasta el objetivo.
- **El stop típico se había movido bastante a favor antes de saltar:** excursión máxima mediana 0,88R; el 25 % de los stops llegó a +1,6R y el 10 % a +2,9R.

    k (R)  R medio  Δ vs B0     p    p×8   mit.1   mit.2   costo×2 | salvados cortados %gan.cort salv/cort | cond.
    0,5    +0,033   −0,053   0,66   1,00  +0,029  −0,126   −0,075 |    51      21      58 %      2,4   | 1/5
    0,75   +0,136   +0,050   0,31   1,00  +0,132  −0,023   +0,028 |    45      13      36 %      3,5   | 2/5
    1,0    +0,173   +0,087   0,14   1,00  +0,212  −0,025   +0,064 |    36       7      19 %      5,1   | 2/5
    1,25   +0,205   +0,119   0,03   0,23  +0,188  +0,057   +0,096 |    30       3       8 %     10,0   | 3/5
    1,5    +0,175   +0,089   0,06   0,45  +0,163  +0,024   +0,067 |    25       3       8 %      8,3   | 3/5
    1,75   +0,151   +0,065   0,10   0,81  +0,125  +0,012   +0,043 |    21       3       8 %      7,0   | 3/5
    2,0    +0,139   +0,053   0,12   0,93  +0,124  −0,010   +0,031 |    16       2       6 %      8,0   | 2/5
    2,5    +0,122   +0,036   0,20   1,00  +0,087  −0,010   +0,014 |    12       2       6 %      6,0   | 2/5

**Lectura.** (1) **Por debajo de +1R el break-even corta demasiados ganadores** (58 % a 0,5R, 36 % a 0,75R): confirma lo de las Fases 20 y 20b. (2) **Entre +1,25R y +1,75R sólo
corta 3 de 36 ganadores (8 %) y salva 21 a 30 stops**; es una **meseta** (diferencia entre +0,07R y +0,12R, positiva en las dos mitades y con el costo al doble desde 1,25R). (3) Pero
**ningún umbral llega a +0,15R ni a p < 0,01**, y con la corrección por los 8 umbrales el mejor (1,25R) queda en p = 0,23. (4) Con 8 umbrales y ~200 señales, ver una meseta así **por azar no es raro**.

**Lo que dice, y lo que no.** Dice que **si el break-even sirve, el lugar es alrededor de +1,5R** (la zona central de la meseta, y un número que ya estaba en la Fase 8, definido antes de mirar esta curva),
no un break-even por tiempo ni por pocas velas. **No dice** que sirva: la diferencia (+0,09R, p = 0,06 sin corregir) es del tamaño del error de medición. Es consistente con la Fase 8 (M15: +0,08R, p = 0,08),
pero **es la misma ventana de datos**: no cuenta como confirmación independiente.

**Camino sin nuevos intentos:** la **Fase 9 ya tiene preregistrada hacia adelante M15** (break-even a 1,5R con el stop en la entrada) y se evalúa **una sola vez desde 2027-01-15** con ≥ 250 señales, ≥ 45 días y 12 símbolos.
Es la prueba independiente de esta misma hipótesis; no hace falta abrir otra.

**Contaminación a descontar en enero (dicho por honestidad):** **23 de las 199 señales (12 %), las del 13 al 16 de noviembre, están dentro de la ventana de la Fase 9**, que dice "antes sólo se miran conteos: ningún resultado". Esas señales entraron
en los promedios de las Fases 20, 20b y 20c. No se miró M15 por separado sobre ellas, pero **el resultado de la Fase 9 sobre M15 debería reportarse también excluyendo esas 23 señales**.

### Fase 21 — Perfil de volumen (Villahermosa / Dalton): área de valor del día anterior (PREREGISTRO, 2026-11-22, ANTES de detectar un solo evento)

**Pedido:** probar "con pruebas sinceras" la operativa Wyckoff 2.0 (Villahermosa) empezando por lo más concreto y medible: el perfil de volumen. Después vendrán, cada una con su propio preregistro, la máquina de fases completa y la confirmación fractal entre temporalidades. **Es un estudio de eventos aparte: no toca el bot, el motor, las sombras ni el imán** (congelamiento del 16/11). Si algo pasa, **no se implementa**: se abre un estudio nuevo y preregistrado de reglas de operación (entrada, stop, objetivo, costos), y nada en producción antes del primer veredicto pendiente.

**Lo ya medido y no se repite:** Fase 10 (spring/upthrust sobre rango, BOS, CHoCH), Fase 17 (barrido, order block, clímax), Setups C/S. Este estudio usa niveles que nunca se midieron: **VAH, VAL y VPOC del perfil de volumen**.

#### Datos y perfil (fijo, sin tunear)

- BTC y ETH perpetuos de Binance, velas de 5 min desde 2019-09 (`investigacion/cache/*_5m_full.npy`, sin huecos). Las velas de 1h se arman sumando 12 de 5m.
- **Perfil del día anterior (UTC):** con las 288 velas de 5m del día D−1, el volumen de cada vela se reparte **uniforme** entre su mínimo y su máximo, en casilleros de ancho **0,05 % del cierre de D−1**. Aproximación conocida: sin datos tick a tick, el reparto dentro de la vela es supuesto.
- **VPOC** = casillero de mayor volumen. **Área de valor (70 %)**: desde el VPOC se agrega, de a un casillero, el vecino (arriba o abajo) con más volumen (empate: arriba) hasta juntar el 70 % del volumen del día. VAH/VAL = bordes superior/inferior del área.
- El perfil de D−1 se conoce al cerrar D−1: todo lo que se evalúa el día D usa sólo velas de 1h **cerradas** del día D.

#### Las tres hipótesis (velas de 1h del día D; a lo sumo un evento por familia, símbolo y día: el primero)

| Familia | Evento "alcista" / "bajista" | Definición |
|---|---|---|
| **R80** (regla del 80 %, Dalton) | `R80_UP` / `R80_DN` | El día **abre** (open de la primera vela de 1h) **debajo de VAL** (arriba de VAH) y después **dos velas de 1h consecutivas cierran dentro del área de valor**. Evento al cierre de la segunda. Principio: "si vuelve al valor, lo recorre hasta el borde opuesto" (alcista desde abajo, bajista desde arriba). Dalton usa dos períodos de 30 min; acá son dos de 1h. |
| **RECHAZO** (borde de valor como rango) | `REJ_VAL` / `REJ_VAH` | El día **abre dentro** del área de valor; una vela de 1h tiene el mínimo **debajo de VAL** (máximo arriba de VAH) y **cierra de vuelta dentro**. Evento al cierre. Principio: "los bordes del valor actúan como soporte/resistencia mientras se está en equilibrio". |
| **ACEPTA** (aceptación fuera del valor) | `ACC_UP` / `ACC_DN` | El día **abre dentro** del área de valor y después **dos velas de 1h consecutivas cierran arriba de VAH** (debajo de VAL). Evento al cierre de la segunda. Principio: "la aceptación fuera del valor busca el próximo nodo de volumen" (continuación). |

**H (por familia):** el log-retorno a **12 velas de 1h** tras el evento alcista es mayor que tras el bajista. D = media(alcista) − media(bajista), sin firmar (la deriva común se cancela). BTC y ETH juntos.

**Nulo:** etiquetas barajadas dentro de (símbolo, trimestre), 10.000 veces, p unilateral, semilla **20261122**.

**Una hipótesis se cumple si pasa las cuatro:**

1. D > 0 con p < **0,0167** (0,05 entre tres, Bonferroni);
2. D ≥ **+0,30 %** (el doble del costo de ida y vuelta);
3. D > 0 en BTC y en ETH por separado;
4. D > 0 en las dos mitades de la muestra.

**Muestra mínima:** con menos de 30 eventos de algún lado, "sin potencia" (no cuenta ni a favor ni en contra).

**Se informa, no decide:** para R80, la proporción de eventos que **toca el borde opuesto del área de valor** antes del fin del día UTC **comparada con la misma proporción en placebos** (por cada evento, 20 placebos: la misma hora del día en otros días al azar del mismo símbolo y trimestre, con un objetivo a la misma distancia porcentual y en la misma dirección; "toca" = alguna vela de 5m posterior del mismo día UTC llega al nivel): el "80 %" de los libros no dice nada sin esa tasa base. Retorno medio por lado, por símbolo y por mitad.

**Intentos:** familia `vp/perfil-volumen`, N = 3.

#### Qué se hace con el resultado

| Resultado | Acción |
|---|---|
| Alguna se cumple | Preregistro nuevo de reglas de operación (entrada, stop, objetivo en el borde opuesto o próximo nodo, costos de 7,5 pb, tres puertas de `validacion.py`) y, si pasa, sombra hacia adelante. Nada en producción. |
| Ninguna se cumple | Se anota. **No se invierte la señal** ni se prueban variantes de parámetros (70 %/ancho de casillero/horizonte) sobre estos datos. Sigue la Fase 22 (máquina de fases) con su propio preregistro. |

**Expectativa honesta, escrita antes de medir:** baja para RECHAZO (es la misma idea "un extremo fue rechazado" que ya falló en las Fases 10 y 17, sólo que con otro nivel). Algo mayor para ACEPTA, **pero con una advertencia:** las Fases 10 y 17 mostraron post hoc que "el precio sigue más de lo que vuelve", y ACEPTA es una continuación; esa intuición está contaminada por datos ya vistos, por eso pasa por el mismo umbral que las otras y no tiene trato especial. R80: sin opinión previa fuerte.

#### Resultado de la Fase 21: ninguna de las tres se cumple (2026-11-22)

Corrido una sola vez con `perfil_volumen_estudio.py` (10 tests de perfil y detectores, incluidos cortar/alterar el futuro y el control negativo), semilla 20261122, 10.000 permutaciones, alfa 0,0167.

    R80      R80_UP 585 / R80_DN 670       D = −0,07%   p = 0,58   BTC −0,01% · ETH −0,12%   mitades −0,19% / +0,05%
    RECHAZO  REJ_VAL 1427 / REJ_VAH 1282   D = −0,12%   p = 0,90   BTC −0,06% · ETH −0,18%   mitades −0,15% / −0,10%
    ACEPTA   ACC_UP 1349 / ACC_DN 1287     D = +0,20%   p = 0,048  BTC +0,15% · ETH +0,25%   mitades +0,24% / +0,16%

**0 de 3.** ACEPTA (continuación tras aceptación fuera del valor) es la única con el signo del libro: pasa "BTC y ETH" y "ambas mitades", pero **no el p corregido (0,048 > 0,0167) ni el tamaño (0,20 % < 0,30 %)**: aun si fuera real, no paga dos veces el costo. Es coherente con "el precio sigue más de lo que vuelve", que ya se sabía; no agrega una ventaja operable.

**La "regla del 80 %" es la tasa base.** Tras volver al valor, el precio tocó el borde opuesto en el día el **45 %** de las veces (UP 45,3 %, DN 44,9 %); los placebos a la misma hora y distancia lo tocan el **44–47 %**. El 80 % de los libros no aparece y lo que aparece es lo que da el azar.

RECHAZO de VAH/VAL, como el spring/upthrust (Fase 10) y el barrido (Fase 17), no predice reversión.

**Qué se hace:** según la tabla, se anota. No se invierte ninguna señal, no se prueban otros parámetros (70 %, casillero, horizonte, 30 min en vez de 1h) sobre estos datos. Sigue la Fase 22 (máquina de fases de Wyckoff) con su propio preregistro, si se decide.

### Fase 22 — Máquina de fases de Wyckoff con volumen y delta (PREREGISTRO, 2026-11-22, ANTES de bajar un dato ni detectar una estructura)

**Pedido:** "la máquina de fases, pero que también se evalúe con el volumen operado, no sólo por velas". Segunda de las tres pruebas de Wyckoff 2.0 (Fase 21 = perfil de volumen, 0/3). **No toca el bot, el motor, las sombras ni el imán.** Si algo pasa, no se implementa: preregistro nuevo de reglas de operación y sombra.

**Lo nuevo respecto de las Fases 10 y 17:** allí se midieron piezas sueltas (spring, upthrust, clímax). Acá se exige la **secuencia completa** SC → AR → ST → Spring → SOS → LPS (y su espejo de distribución), con **condiciones de volumen en cada fase** y, en una segunda hipótesis, además **delta** (volumen comprador agresivo menos vendedor agresivo).

#### Datos

- BTC y ETH perpetuos de Binance, velas de **1h y 4h desde 2019-09**, bajadas de `/fapi/v1/klines` con el campo *taker buy base volume*. Se guardan en `investigacion/cache/klines_taker_<SIM>_<tf>.json`.
- **Volumen relativo** `vr[i] = v[i] / media(v[i-40..i-1])` (sólo pasado). **Delta relativo** `dr[i] = (2·taker_buy[i] − v[i]) / v[i]` ∈ [−1, 1]. ATR(14) como en `wyckoff_smc.py`. Pivote = 3 velas a cada lado; se conoce 3 velas después.

#### La máquina de acumulación (velas cerradas; la distribución es el espejo exacto: precios invertidos y delta con signo cambiado)

| Paso | Condición (fija) | Si falla |
|---|---|---|
| **SC** clímax de venta | Vela bajista con el mínimo de las últimas 40, `c[i] < c[i-40]` (venía cayendo), rango ≥ 1,5 ATR(previo) y **vr ≥ 2,0** | — (se sigue buscando) |
| **AR** rebote automático | Primer pivote alto en las 20 velas siguientes con `máximo − mínimo_SC ≥ 2 ATR_SC`. R = ese máximo, H = R − mínimo_SC | Cierre < mínimo_SC − 0,5 ATR o 20 velas sin AR → se descarta |
| **ST** prueba secundaria | Pivote bajo en las 40 velas siguientes con mínimo en [mínimo_SC − 0,5 ATR, mínimo_SC + H/3] y **volumen ≤ 0,7 × volumen del SC**. S = min(mínimo_SC, mínimo_ST) | Cierre > R, cierre < S − 1 ATR o 40 velas → se descarta |
| **Spring** (fase C) | Vela con mínimo ≤ S − 0,1 ATR, **cierre > S** y **vr ≤ 1,0** (sin oferta); al menos 10 velas después del SC | Cierre > R, cierre < S − 1 ATR o 120 velas desde el SC → se descarta |
| **SOS** (fase D) | El **primer cierre > R** dentro de las 30 velas posteriores al spring, con **vr ≥ 1,5** y rango ≥ 1 ATR | Si ese primer cierre no cumple el volumen, cierre < mínimo del spring o 30 velas → se descarta |
| **LPS** (entrada) | Primer pivote bajo en las 20 velas posteriores al SOS con mínimo ≥ S + H/2 y **vr medio del retroceso (SOS+1..pivote) ≤ 1,0** | Si no cumple, o 20 velas → se descarta |

**ATR usado:** las invalidaciones ("− 0,5 ATR", "− 1 ATR") y la altura mínima del AR usan el ATR(previo) **del SC**, fijo para toda la estructura; la perforación del spring y el rango del SOS usan el ATR(previo) de **esa** vela. Pivote: la vela es el máximo (mínimo) de las 7 centradas en ella, empates incluidos.

**Evento:** `LPS` (alcista) / `LPSY` (bajista) al cierre de la vela que confirma el pivote. Sólo una estructura activa por lado; al terminar (evento o descarte) se vuelve a buscar SC desde la vela siguiente.

**Variante con delta (H2):** los mismos eventos, sólo los que además cumplen **dr del SOS > 0** (agresión compradora en la ruptura) **y suma de dr·v del retroceso > −(dr·v del SOS)** (el retroceso no deshace la compra del SOS). Espejo para distribución.

#### Hipótesis (cuatro: H1 y H2 en 1h y en 4h)

**H:** el log-retorno a **24 velas** tras `LPS` es mayor que tras `LPSY`. D = media(LPS) − media(LPSY), sin firmar. BTC y ETH juntos. **Nulo:** etiquetas barajadas dentro de (símbolo, trimestre), 10.000 veces, p unilateral, semilla **20261123**.

**Se cumple si pasa las cuatro:** D > 0 con p < **0,0125** (0,05 / 4); D ≥ **+0,30 %**; D > 0 en BTC y en ETH; D > 0 en las dos mitades. Con menos de **30** eventos de un lado: **"sin potencia"** (no cuenta). Es probable que pase en 4h y en H2: la secuencia completa es rara, y eso es una respuesta en sí (una operativa con dos señales por año no es una operativa).

**Se informa, no decide:** (1) el **embudo**: cuántas estructuras llegan a cada paso; (2) **la misma máquina sin ninguna condición de volumen** (para ver si el volumen agrega algo; no es una hipótesis); (3) retorno medio por lado, símbolo y mitad.

**Intentos:** familia `wyckoff/fases`, N = 4.

| Resultado | Acción |
|---|---|
| Alguna se cumple | Preregistro de reglas de operación (stop bajo el spring, objetivo por altura del rango, costos 7,5 pb, tres puertas) y sombra. Nada en producción. |
| Ninguna | Se anota. Sin variantes de umbrales sobre estos datos. Sigue la Fase 23 (confirmación fractal) si se decide. |

**Expectativa honesta, escrita antes de medir:** baja. Las piezas (clímax, spring) ya dieron lo contrario de lo que dice el libro (el precio siguió al clímax). Lo que puede cambiar el resultado es que el LPS es **una entrada en la dirección de la ruptura** (SOS), es decir, una continuación, y la continuación es lo único que mostró algo (Fase 21 ACEPTA: +0,20 %, sin pagar costos). Esa intuición viene de datos ya vistos: por eso no tiene trato especial.

#### Resultado de la Fase 22: sin potencia: la secuencia completa casi no existe (2026-11-22)

Corrido una vez con `wyckoff_fases_estudio.py` (7 tests: acumulación de libro, espejo, volumen y delta exigidos, y cortes en la vela de cada evento sin cambio). La primera corrida se cortó por un reset de conexión durante la descarga, antes de calcular nada; se agregaron reintentos a la descarga y se corrió de nuevo.

    Embudo 7 años, BTC + ETH, acumulación + distribución:
                  SC     AR     ST   Spring   SOS   LPS
    1h          3111   1529    501     101     14     3
    4h           691    304    125      22      5     0

    1h  H1 volumen     LPS 2 / LPSY 1   → SIN POTENCIA
        H2 vol+delta   LPS 0 / LPSY 1   → SIN POTENCIA
    4h  H1 y H2        0 / 0            → SIN POTENCIA
    Informativo (misma máquina sin volumen):  1h LPS 16 / LPSY 26, D = +1,52 %, p = 0,22 · 4h 3 / 5

**0 hipótesis evaluables.** La respuesta no es "no predice" sino algo más básico: **con las reglas del libro escritas de forma precisa, la estructura completa con volumen aparece 3 veces en 7 años y 2 símbolos** (~0,2 por año y símbolo). No es una operativa. El cuello de botella es **Spring → SOS** (101 → 14): después del spring el precio casi nunca rompe la resistencia del AR con volumen en las 30 velas siguientes.

**Lo que esto dice del método.** Los ejemplos de los libros salen de etiquetar a mano, con flexibilidad para decidir qué fue el AR, el ST o el spring **después** de ver el final. Al fijar las definiciones antes, la secuencia se deshace. El resultado sin volumen (+1,52 %, p = 0,22, n = 42) **no decide nada** y queda contaminado: ya fue visto.

**Qué se hace:** no se aflojan umbrales sobre BTC/ETH (sería ajustar a datos vistos). Una versión más permisiva sólo podría probarse **preregistrada y sobre símbolos que nunca se miraron con Wyckoff** (fuera de muestra).

### Fase 23 — Cascada de temporalidades de Wyckoff en BTC: semanal → diaria → 1h → 15m → 1m (PREREGISTRO, 2026-11-22, ANTES de correr una sola regla sobre los datos)

**Pedido:** "los análisis se hacen en muchas temporalidades: semanal, diaria, 1h, 15 minutos y 1 minuto para las entradas"; **sólo BTC**; contexto por **pivotes**; objetivo por **altura del rango**. **No toca el bot, el motor, las sombras ni el imán.**

**Diferencia con las Fases 21 y 22:** cada temporalidad tiene un papel distinto (no se exige el esquema completo en cada una), y lo que se mide es **la operación completa en R neto**, no la dirección.

#### Datos y división en el tiempo

- BTCUSDT perpetuo, velas de **1 minuto** con volumen y *taker buy* (`bajar_1m_vision.py`: Binance Vision + API), 2019-09-08 → 2026-11-22, un hueco de 2 min. Las de 15m, 1h, diaria y semanal (lunes 00:00 UTC) se arman sumando 1m; sólo cubos completos.
- **Desarrollo:** entradas antes de **2025-01-01**. **Reserva:** entradas desde 2025-01-01, **sin mirar**; se abre **una sola vez y sólo si el desarrollo pasa**. Si el desarrollo no pasa, la reserva queda cerrada para otra hipótesis.
- `vr` = volumen / media de las 40 velas previas de la misma temporalidad; `dr` = (2·taker − v) / v. ATR(14) como en `wyckoff_smc.py`.

#### La cascada (largos; los cortos son el espejo exacto: precios invertidos, delta con signo cambiado)

| Temporalidad | Papel | Regla fija |
|---|---|---|
| **Semanal** | Fondo | Pivotes de 2 velas a cada lado (confirmados 2 semanas después). Con los dos últimos pivotes altos y bajos confirmados: máximos y mínimos crecientes = **alcista**, decrecientes = **bajista**, lo demás = **rango**. Largos prohibidos si es bajista. |
| **Diaria** | Fase | Igual que el semanal. Largos sólo si el diario es **alcista**, o **rango con un spring** en los últimos 10 días (mínimo debajo del último pivote bajo confirmado y cierre por encima de él). |
| **1h** | SOS | Cierre por encima del máximo de las 48 velas previas, con **vr ≥ 1,5** y rango ≥ 1 ATR, y contexto que permita largos (con velas diarias y semanales **ya cerradas**). Rango de la estructura: techo = máximo de las 48 previas, piso = su mínimo, **H = techo − piso**. |
| **15m** | LPS | Primer pivote bajo de 15m (3 velas a cada lado) en las 48 velas de 15m después del SOS. Vale si su mínimo ≥ **techo − H/2**, el **vr medio** del retroceso ≤ 1,0, y la suma de dr·v del retroceso > −(dr·v de la vela del SOS): el retroceso no deshace la compra. Si no cumple, se descarta. |
| **1m** | Entrada | Dentro de las 4 h posteriores a la confirmación del LPS: **primer cierre de 1m por encima del máximo de la vela de 15m del LPS**. Si antes un cierre de 1m queda debajo del mínimo del LPS, se descarta. |

**Gestión (fija):** entrada al cierre de esa vela de 1m. **Stop** en el mínimo del LPS, con piso de distancia de **0,375 %**. **Objetivo = techo + H** (altura del rango proyectada desde la ruptura). Si el objetivo está a menos de 1R, no se opera. Salida en stop u objetivo con velas de 1m; si ambos tocan en la misma vela, cuenta el stop. Si no toca ninguno, se sale al cierre a las **48 h**. **Costo:** 7,5 pb ida y vuelta, en R = 0,00075·entrada / distancia al stop. Una operación a la vez por lado.

#### Hipótesis principal (una)

**H:** las operaciones del desarrollo tienen R neto medio positivo, **mejor que el azar**.

**Placebo:** por cada operación, 50 entradas en minutos al azar del **mismo día UTC**, misma dirección, mismo stop y mismo objetivo en %, misma salida a 48 h. p = proporción de 10.000 remuestreos (un placebo por operación) cuya media ≥ la media real. Semilla **20261124**.

**Se cumple si pasa todo:**

1. R neto medio ≥ **+0,10R**;
2. le gana al placebo con **p < 0,05**;
3. R neto medio > 0 en las **dos mitades** del desarrollo (por cantidad de operaciones);
4. con **costos x2** (`validacion.estres`) el R medio sigue > 0;
5. **n ≥ 30** operaciones. Con menos: **"sin potencia"**.

**PBO no aplica:** hay una sola configuración preregistrada, sin barrido.

**Si pasa, la reserva confirma si:** R neto medio > 0 **y** mayor que la media de su placebo, con n ≥ 15. Si confirma: preregistro de sombra hacia adelante. Nada en producción.

**Se informa, no decide (sólo desarrollo):** (i) sin contexto semanal/diario; (ii) sin condiciones de volumen ni delta; (iii) entrada al cierre de la confirmación del LPS en 15m en vez del gatillo de 1m; (iv) objetivo 2R en vez de la altura del rango; (v) distancia del stop (mediana, % con el piso de 0,375 % aplicado), acierto, embudo por paso, largos vs cortos.

**Intentos:** familia `wyckoff/cascada`, N = 5 (la principal + 4 variantes informativas, que también se miran).

**Expectativa honesta, escrita antes de medir:** incierta. A favor: es la primera vez que se combina contexto + ruptura con volumen + retroceso sin volumen, y la entrada sigue la dirección de la ruptura (lo único que mostró algo, Fases 17 y 21). En contra: BTC en 2019-2024 ya se miró en 1h/4h, y el stop de 1m va a quedar seguido en el piso de 0,375 %, donde el costo pesa ~0,2R.

#### Resultado de la Fase 23: no se cumple; la cascada pierde 0,54R por operación (2026-11-22)

Corrido una vez sobre el desarrollo con `wyckoff_cascada_estudio.py` (13 tests: agregación, pivotes, spring, salidas, espejo, placebo y alterar/cortar el futuro con la cascada completa). **La reserva (2025+) no se abrió.**

    Embudo 2019-09 → 2026-11 (largos / cortos):  SOS 369 / 225 → LPS válido 62 / 55 → gatillo 1m 51 / 42 → opera 48 / 40
    DESARROLLO (antes de 2025):  n = 68 (38 largos, 30 cortos)
        R neto medio  −0,54R   ·  total −36,5R  ·  acierto 12 %  ·  salidas: 59 stop, 5 objetivo, 4 tiempo
        stop mediano 0,65 %  ·  19 % con el piso de 0,375 %  ·  mitades −0,72R / −0,35R  ·  con costos x2 −0,66R
        Condiciones: 1 ✗  2 ✗  3 ✗  4 ✗

    Informativo (desarrollo):            n     R medio   acierto
        sin contexto semanal/diario      200   −0,31R    15 %
        sin volumen ni delta             280   −0,01R    24 %
        entrada en 15m (sin gatillo 1m)   86   −0,64R     9 %
        objetivo 2R (no altura)           72   −0,10R    35 %

**Lectura.** La cascada completa pierde más que cualquiera de sus versiones recortadas: **cada filtro de Wyckoff que se agrega empeora el resultado**. Sacar las condiciones de volumen y delta lo lleva a ~0 (el costo), y el gatillo de 1m no salva la entrada. El 87 % de las operaciones termina en el stop del mínimo del LPS: el "último punto de apoyo" no es apoyo.

**Una falla de diseño del placebo, dicha tal cual.** El placebo preregistrado (minutos al azar del **mismo día**) dio +0,69R. Control: en **días al azar** da −0,14R (largos) y −0,25R (cortos), así que el código está bien. La causa es que el placebo **toma minutos anteriores a la señal**, y esos días tienen una ruptura fuerte: mira el futuro. Con minutos posteriores a la entrada real da **−0,32R / −0,12R**. La vara quedó demasiado alta, **pero no cambia nada**: la estrategia falla las condiciones 1, 3 y 4 por sí sola. Lección para el próximo preregistro: el placebo sólo puede usar instantes posteriores a la señal. **No se saca ninguna conclusión de "momentum del día"**: era un artefacto.

**Qué se hace:** se anota. Ni la reserva ni variantes sobre estos datos. Con las Fases 10, 17, 21, 22 y 23, **Wyckoff en BTC queda medido en las piezas, el perfil de volumen, las fases completas y la cascada de cinco temporalidades, sin ventaja en ninguna**.

### Fase 24 — RSI + Spike de volumen ("RSI Sniper"): ¿las señales coinciden con el giro del precio? (PREREGISTRO, 2026-11-25, ANTES de detectar una sola señal)

**Pedido:** backtest del indicador "RSI + Spike de volumen" (creado en TakeProfit el 25/11 a partir del panel "WAR RADAR" de TradingView y del bot de FMZ) para que las señales coincidan con subidas y bajadas "lo más veraces posible y con el mínimo ruido". **Supuesto a confirmar:** "RSI Sniper" = ese indicador. No toca el bot, el motor ni las sombras. Si algo pasa, no se implementa: preregistro nuevo de reglas de operación.

**Definición de la señal (la del indicador, fija):** RSI de Wilder de 7 períodos sobre el cierre. `rank[i]` = (cantidad de las 99 velas previas con volumen ≤ v[i]) / 99 · 100 (la cuenta exacta del bot). **Spike** = `rank ≥ P`. Señal **L** (largo): RSI < 30 y spike. Señal **S** (corto): RSI > 70 y spike. Se evalúa al cierre de la vela. Enfriamiento de 12 velas por lado (el del bot; evita contar dos veces el mismo clúster). **Nota:** con ventana 100 y P = 99, el spike equivale a "volumen ≥ el de las 99 velas previas": el máximo de 100 velas.

**Datos:** BTC y ETH perpetuos, 1h y 4h, `investigacion/cache/`, desde 2019-11. **Desarrollo** hasta 2024-12-31; **reserva** desde 2025-01-01, que se abre **una sola vez** y sólo para la configuración elegida en la Parte B.

#### Parte A — el indicador tal cual (H1: reversión)

**H1:** el log-retorno a **12 velas** tras **L** es mayor que tras **S**. D = media(L) − media(S), sin firmar (la deriva se cancela). BTC y ETH juntos, 1h y 4h por separado. Nulo: etiquetas barajadas dentro de (símbolo, trimestre), 10.000 veces, p unilateral, semilla **20261125**. Config fija: RSI 7, 30/70, P = 99, enfriamiento 12.

**Se cumple si pasa las cuatro:** D > 0 con p < **0,0125** (0,05 / 4, ver Parte C); D ≥ **+0,30 %** (el doble del costo de ida y vuelta); D > 0 en BTC y en ETH; D > 0 en las dos mitades. Con menos de **30** señales de un lado: **"sin potencia"**.

**Se informa, no decide:** (1) **acierto contra tasa base**: % de L seguidas de subida y de S seguidas de baja, contra el % de velas que suben (bajan) a 12 velas en el mismo símbolo y trimestre; (2) **aporte del spike**: la misma señal sin exigir spike (sólo RSI extremo) y el spike sin RSI extremo; (3) retorno medio por lado, símbolo y mitad; (4) cantidad de señales por año (ruido = frecuencia × (1 − acierto sobre base)); (5) si D sale **negativo y significativo** (continuación): se anota y **no se invierte la señal** (sería una hipótesis nueva sobre datos vistos).

#### Parte B — reducir el ruido sin ajustarse a la historia

Grilla fija de **108** configuraciones por temporalidad: longitud RSI {7, 14} × niveles {30/70, 25/75, 20/80} × percentil de spike {90, 95, 99} × enfriamiento {0, 12} × filtro de tendencia {ninguno, a favor de EMA200, en contra de EMA200}. **Se elige sólo con el desarrollo:** la de mayor D con ≥ 30 señales por lado y D > 0 en BTC y en ETH. Se reporta el **p de permutación del máximo** (se baraja en cada una de las 108 y se toma el mayor D; las barajas son independientes entre configuraciones, lo que es conservador).

**Prueba en la reserva (una vez):** D > 0 con p < **0,05**, D ≥ **+0,30 %**, D > 0 en BTC y en ETH, y mejor que la Parte A en la misma reserva. Si la elegida no cumple, la Parte B termina; **no se prueba una segunda candidata**.

#### Parte C — versión scalper (enmienda del 2026-11-25, pedida por el usuario, ANTES de medir)

La configuración fija de la Parte A (RSI 7, 30/70, P = 99, enfriamiento 12) sobre **5m y 15m** (el 15m se arma agregando las 5m de `BTCUSDT_5m_full.npy` / `ETHUSDT_5m_full.npy`), horizonte **12 velas** (1 h y 3 h). Misma permutación, misma semilla, mismo desarrollo/reserva (no se elige nada: no hay búsqueda). **Se cumple si pasa las cuatro** de la Parte A con dos cambios: p < **0,0125** (0,05 / 4: ahora son 4 pruebas fijas, A y C) y D ≥ **+0,15 %** (el doble del costo del bot, 7,5 pb; el 0,30 % de 1h/4h sería injusto para el scalper, pero tampoco se acepta menos). Se informa además el **costo en R** con stop de 1 ATR (Fase 13b: 0,52R a 5m, 0,28R a 15m) y el **retorno neto por señal** tras 7,5 pb. Si D no supera el costo, el scalper queda descartado **aunque D sea significativo**: acertar sin cubrir comisiones no es operable.

Como la Parte A pasa de 2 a 4 pruebas, su umbral baja a p < **0,0125**.

**Intentos:** familia `rsi/sniper`, N = 2 (Parte A) + 2 (Parte C) + 216 (Parte B) = **220**.

| Resultado | Acción |
|---|---|
| A se cumple | Preregistro de reglas de operación (stop, objetivo, costos 7,5 pb, tres puertas de `validacion.py`) y sombra. Nada en producción. |
| Sólo B pasa en la reserva | Igual, pero marcado como hallazgo de búsqueda: exige sombra hacia adelante antes de cualquier regla. |
| Ninguna | Se anota. El indicador queda como visualización de contexto, no como señal. Sin variantes sobre estos datos. |

**Expectativa honesta, escrita antes de medir:** baja. Los giros extremos de RSI con volumen récord suelen coincidir con liquidaciones en cascada (el precio ya se movió), y las Fases 10, 17 y 21 mostraron que los patrones de clímax no anticipan reversión en BTC/ETH. Puede aparecer lo contrario (continuación), que sería un resultado en sí. Que el indicador "marque" bien en un gráfico es esperable por construcción (se ven los giros después); el backtest mide si se sabía **antes**.

#### Resultado de la Fase 24: ninguna parte pasa (2026-11-25)

Corrido con `rsi_sniper_estudio.py` (6 tests; semilla 20261125; registro `rsi/sniper`, N = 220). La primera corrida se cortó al imprimir una flecha en la consola de Windows (cp1252), después de calcular la reserva, y un p de desarrollo salía con 1 permutación; se corrigieron las dos cosas y se repitió completa. Es determinista, así que la reserva no cambió por repetirla, pero queda escrito que se calculó dos veces.

    Parte A/C (config fija, 12 velas, BTC+ETH, 2019-2026):   señales L / S    D (L−S)    p       acierto L vs azar   acierto S vs azar
      1h                                                      544 / 429      −0,86 %   1,00     49,4 % vs 52,5 %    40,8 % vs 46,8 %
      4h                                                      121 /  99      −2,35 %   0,99     45,5 % vs 52,9 %    38,4 % vs 43,6 %
      5m  (scalper)                                          6666 / 5932     −0,03 %   0,96     55,2 % vs 50,7 %    53,7 % vs 49,2 %
      15m (scalper)                                          2139 / 1707     −0,10 %   0,95     55,3 % vs 51,4 %    49,6 % vs 48,3 %

- **Parte A: 0/2. Parte C: 0/2.** D es **negativo** en las cuatro: tras el RSI extremo con volumen récord el precio **siguió en la misma dirección** (continuación). Por la regla preregistrada, **no se invierte la señal**: sería una hipótesis nueva sobre datos ya vistos.
- **En 1h y 4h acierta menos que el azar** (49 % contra 52 % en largos; 41 % contra 47 % en cortos). Es el mismo patrón de las Fases 10, 17 y 21: el clímax de volumen es la cascada, no su final.
- **En 5m y 15m acierta más veces que el azar (55 % contra 51 %), pero pierde en promedio:** cuando falla, falla grande (cascada), y esas pérdidas pesan más que las ganancias chicas. Neto de 7,5 pb: **−0,08 % (largo en L) y −0,11 % (corto en S) por señal en 5m**. Con costo de 0,52R a 5m (Fase 13b) el scalper queda descartado también por aritmética.
- **El spike no agrega nada útil:** sólo RSI extremo, sin spike, da D = −0,16 % en 1h y +0,013 % en 5m (p = 0,005, pero ~38.000 señales por lado y un efecto 6 veces menor que el costo: significativo e inoperable). El spike solo, sin RSI extremo, no es significativo en ninguna temporalidad.
- **Parte B (la búsqueda de "menos ruido"):** sólo 3 de 108 configuraciones en 1h (y 0 en 4h) tenían D > 0 en BTC y ETH en desarrollo. La mejor (RSI 7, 30/70, P99, sin enfriamiento, con tendencia): D = +0,72 %, **p = 0,70**, **p del máximo entre las 108 = 0,975**. En la reserva 2025+ quedó con **24 largos / 5 cortos: sin potencia**. No pasa y por la regla no se prueba otra candidata.
- **Ruido medido:** unas **130 señales por año en 1h** y 28-40 en 4h; en 5m, unas 1.800 por año. Ninguna de esas cifras se traduce en señales "más veraces": filtrar más reduce la cantidad hasta quedar sin potencia estadística (reserva con 29 señales), no mejora el acierto.

**Qué se hace:** el indicador queda como **visualización de contexto** (dónde hubo volumen récord con RSI extremo), no como señal de entrada. No se prueban más variantes de RSI ni de percentil sobre estos datos. Una versión distinta (otro indicador, otros símbolos nunca mirados) sólo se prueba preregistrada. Los resultados sin spike y con spike solo son informativos: ya fueron vistos.

### Fase 25 — Sniper scalp BTC: estructura en 15m, gatillo en 1m (PREREGISTRO, 2026-11-25, ANTES de detectar una señal)

**Pedido:** un indicador "tipo sniper" para scalp, **sólo BTC**, con la estructura en 5m/15m y el **gatillo de confirmación en 1m** ("señal de entrada o zona de reacción, cualquiera"), y que un agente busque y pruebe con backtesting. **Es un estudio aparte: no toca el bot, el motor, las sombras ni el mapa.** Si algo pasa, no se implementa: sombra hacia adelante con preregistro propio.

**Lo ya medido y NO se repite** (leído antes de elegir): reversión de clímax/barrido/order block (Fase 17: 0/5), Wyckoff completo y su cascada hasta 1m (Fases 10, 22, 23: −0,54R), perfil de volumen (21) y **RSI + spike (24: 0/4; el precio sigue, no revierte)**. Fase 13b: el scalper de 1-5 min es inviable **cuando el stop es del tamaño de la vela** (costo 1,4R/0,52R). Por eso acá el stop es **estructural con piso de 0,375 %** (costo ≈ 0,2R con 7,5 pb) y todas las familias **siguen la dirección del movimiento**, que es lo único que mostró algo en las fases previas.

#### Familias (5, elegidas por no haberse medido y por seguir la dirección) y fuentes

La búsqueda no encontró **ningún backtest publicado en BTC** de estos setups: sólo reglas de scripts de TradingView y blogs (sin nulo ni costos), que **no cuentan como evidencia** y sólo se usaron para fijar definiciones. Referencias: ORB con retest ([QuantInsti](https://www.quantinsti.com/articles/opening-range-breakout-strategy/); su +1.484 % depende de un solo día, y en cripto no hay apertura fija, hay que elegir sesiones UTC), pullback a VWAP/EMA con sesgo en 15m-1h ([TradeZella](https://www.tradezella.com/blog/vwap-trading-strategy)), compresión→expansión (script open-source de ancho de banda < percentil 20 de las 100 previas, 3 cierres, ruptura del rango de 10 velas, sin estadísticas publicadas), flujo agresivo taker ([arXiv 2602.00776](https://arxiv.org/html/2602.00776), [arXiv 2108.09750](https://arxiv.org/pdf/2108.09750): la dirección del flujo agresivo contiene información a corto plazo) y momentum intradía en BTC ([Shen, Urquhart y Wang 2022, *Financial Review*](https://centaur.reading.ac.uk/100181): la dirección del tramo inicial predice la del final).

Todo con **velas cerradas**. Contexto de 15m = la última vela de 15m **ya cerrada antes de abrir** la vela de 1m evaluada. Gatillo = **cierre** de una vela de 1m. Dirección d = +1 (largo) / −1 (corto), espejo exacto.

| Fam. | Contexto (15m) | Gatillo (1m) | Stop estructural (antes del piso) |
|---|---|---|---|
| **F1 pullback a tendencia** | Tendencia larga: EMA20 > EMA50 y cierre > EMA50. Referencia `ref` = EMA20 o EMA50 de 15m | El mínimo de 1m tocó `ref` en las últimas 15 velas y la vela cierra > `ref` y > máximo de las 3 velas previas | Mínimo de las últimas 15 velas de 1m |
| **F2 ruptura de sesión + retesteo** | Rango de la sesión (inicio S ∈ {07:00, 13:30} UTC, largo L ∈ {30, 60} min). Ruptura = **cierre de 15m** fuera del rango. Primera ruptura por sesión; se invalida si un cierre de 15m cruza el lado opuesto antes del retesteo; ventana hasta 4 h desde S | Tras la ruptura, el 1m toca el borde y luego **cierra de nuevo del lado de la ruptura** | Mínimo (máximo) de la vela que retesteó, desde la ruptura |
| **F3 compresión → expansión** | Ancho de Bollinger(20, 2σ) de 15m < percentil P de los 100 valores previos durante 3 cierres seguidos. Rango congelado = máx./mín. de las últimas 10 velas de 15m. Válido 4 h | Primer cierre de 1m **fuera** del rango (dirección = ruptura) | Punto medio del rango congelado |
| **F4 flujo taker + tendencia** | Tendencia como en F1 | Delta relativo de 15 velas de 1m, `(2·taker_buy − v)/v`, **cruza** hacia arriba el umbral T (o −T hacia abajo) y la vela cierra en el sentido (c > o) | Mínimo de las últimas 15 velas de 1m |
| **F5 continuación de vela de impulso** | Vela de 15m con rango ≥ 2 ATR(14) previo, cierre en el 20 % superior (inferior) de su rango y volumen ≥ V × media de las 40 previas. Válido 1 h tras su cierre | Primer cierre de 1m **más allá** del máximo (mínimo) de la vela de impulso | Punto medio de la vela de impulso |

#### Grilla CERRADA (24 configuraciones; N = 24, familia `sniper_scalp`)

F1: `ref` {EMA20, EMA50} × objetivo {1R, 2R} = 4 · F2: S {07:00, 13:30} × L {30, 60} × objetivo {1R, 2R} = 8 · F3: P {20, 10} × objetivo {1R, 2R} = 4 · F4: T {0,15, 0,30} × objetivo {1R, 2R} = 4 · F5: V {2, 3} × objetivo {1R, 2R} = 4. Fijos y no se tocan: ATR 14, EMA 20/50, ventana de 15 velas de 1m, 60 min de límite de tiempo.

#### Gestión fija y costos

Entrada **al cierre de la vela de 1m del gatillo**. Distancia de stop = máx(|entrada − stop estructural|, **0,375 %** de la entrada). Objetivo = entrada ± k·distancia (k = 1 o 2). Se recorren las 60 velas de 1m siguientes: si en una vela se tocan stop y objetivo, **cuenta el stop**; al cabo de 60 min se sale al cierre. **Una posición a la vez** por configuración. Costo **7,5 pb** del nocional en cada operación (el del bot), expresado en R = 0,00075·entrada / distancia; variante optimista de **4 pb** sólo informada. **R neto** = R bruto − costo en R.

#### Particiones

**Desarrollo:** entradas hasta 2024-12-31. **Reserva:** 2025-01-01 → 2026-11-22, **abierta una sola vez**, sólo para las configuraciones que salgan elegidas y pasen el desarrollo.

#### Selección y criterios

1. **Elegida de cada familia** = la de mayor R neto medio en desarrollo con n ≥ 100 operaciones.
2. **Puerta de desarrollo** (todas): (a) n ≥ 100; (b) R neto medio > 0; (c) **p del placebo < 0,05/5 = 0,01**; (d) R neto medio > 0 en las dos mitades del desarrollo (partido por fecha mediana); (e) **PBO contra ruido** (`validacion.pbo_con_nulo` sobre la matriz diaria de R neto de las 24 configuraciones): el PBO observado debe quedar por debajo del percentil 5 del ruido (si no, la selección entre configuraciones no se distingue de tirar una moneda y **ninguna** familia avanza); (f) **estrés** (`validacion.estres`, R bruto y costo en R medio): con costos ×2 el R medio sigue > 0 y sin el 5 % de mejores operaciones también.
3. **Reserva** (una vez, sólo las que pasaron): n ≥ 40, R neto medio > 0, p del placebo < 0,05/k (k = cuántas llegaron a reserva) y R neto medio > 0 con costos ×2. **Una configuración sólo "pasa" si cumple todo el desarrollo y la reserva.**

**Nulo (placebo pareado):** para cada operación real se arma una operación con **la misma dirección, el mismo stop en %, el mismo objetivo y las mismas reglas de salida**, pero con entrada en un **minuto al azar de otro día del mismo trimestre**, con el mismo minuto del día ±30 min (conserva sesión y régimen; **no usa minutos anteriores de la misma jornada**, que fue la falla de diseño del placebo de la Fase 23). 1.000 sorteos; el estadístico es el R neto medio; p unilateral. Semilla **20261125**. El placebo no aplica la regla de una posición a la vez (se aclara: es más permisivo con el azar).

**Intervalos:** R neto medio con IC del 95 % (t, y por remuestreo por bloques de `validacion.estres`).

**Se informa, no decide:** acierto, R medio bruto, operaciones por mes, resultado a 4 pb, resultado por mitad, la elegida contra las otras de su familia, y el embudo (contexto → gatillo → operación). **La reserva sólo se calcula para las configuraciones que pasaron el desarrollo**; no se mira para ninguna otra cosa.

**Reglas del usuario respetadas:** no se invierte una señal por un signo negativo (sería hipótesis nueva sobre datos ya vistos); no se agregan variantes después de ver resultados; los intentos se registran con `validacion.registrar_intento` (familia `sniper_scalp`, N = 24).

| Resultado | Acción |
|---|---|
| Alguna pasa desarrollo **y** reserva | Borrador local de indicador y **sombra hacia adelante** con preregistro propio. Nada en producción ni en TakeProfit. |
| Ninguna | Se anota; el scalp de BTC con estas familias queda sin ventaja medida. Sin variantes sobre estos datos. |

**Expectativa honesta, escrita antes de medir:** baja (≈10 % de que alguna llegue a la reserva y ≈3 % de que pase). A favor: las cinco siguen la dirección del movimiento y el stop estructural baja el costo a ≈0,2R. En contra: 24 configuraciones sobre 7 años, costos que se llevan 0,2R de un objetivo de 1R-2R (exige acertar ≈42 %-50 % sólo para cubrirlos), y que ningún setup de la lista tiene evidencia independiente en BTC. Cualquier resultado positivo en desarrollo se leerá primero como producto de la búsqueda.

#### Resultado de la Fase 25: ninguna familia llega a la reserva; las 24 configuraciones pierden (2026-11-25)

Corrido con `sniper_scalp_estudio.py` (12 tests: no mirar adelante en las cinco familias cortando los datos, alineación 15m/1m con velas cerradas, R neto con stop primero / objetivo / tiempo / piso, una posición a la vez y placebo en otro día). Antes de la corrida real hubo una de humo (sólo conteos sobre 2023-Q1, sin reserva). **La reserva (2025+) no se abrió**: ninguna configuración pasó el desarrollo. Registro `sniper_scalp`, N = 24.

    Desarrollo 2019-09 → 2024-12, BTC. La elegida de cada familia (mayor R neto con n ≥ 100):

    Fam.  Elegida            n       R bruto   costo   R neto   IC95 neto          4 pb     acierto  placebo medio / p
    F1    EMA50, 1R        10.620    −0,000    0,179   −0,179   [−0,194, −0,164]   −0,096   49,6 %   −0,179 / 0,54
    F2    07:00→13:30      1.230     +0,047    0,192   −0,145   [−0,210, −0,081]   −0,056   41,5 %   −0,185 / 0,11
    F3    P10, 1R          2.725     +0,013    0,158   −0,145   [−0,173, −0,117]   −0,071   48,0 %   −0,158 / 0,16
    F4    T0,15, 1R        25.164    +0,001    0,172   −0,171   [−0,181, −0,161]   −0,091   48,0 %   −0,172 / 0,43
    F5    V3, 1R           1.704     −0,031    0,124   −0,155   [−0,194, −0,116]   −0,097   46,7 %   −0,124 / 0,98
    (F2 elegida: sesión 13:30 UTC, rango 60 min, objetivo 2R.)

    Puertas de desarrollo: (a) n ≥ 100 ✓ en las 5; (b) R neto > 0 ✗ en las 5; (c) placebo p < 0,01 ✗ en las 5;
    (d) ambas mitades > 0 ✗ en las 5; (e) PBO contra ruido ✓ (ver nota); (f) estrés ✗ en las 5.
    0 de 24 configuraciones con R neto > 0 (la mejor: −0,145R). 9 de 24 con R bruto > 0, el máximo +0,047R.

- **La ventaja bruta es cero en las cinco familias.** El R bruto medio ronda 0 (de −0,03 a +0,05) y el costo se come 0,12-0,19R por operación: el resultado neto es, casi exactamente, **menos el costo**. El placebo (mismas salidas con entrada al azar en otro día del mismo trimestre) da lo mismo que la señal (p entre 0,11 y 0,98; **F5 incluso peor que el azar**). El contexto de 15m y el gatillo de 1m **no aportan nada medible** sobre entrar a cualquier hora con la misma dirección.
- **Con 4 pb (costo optimista) tampoco:** todas siguen negativas (−0,06 a −0,10R). Habría que llegar a costos de ~0 para empatar.
- **Nota sobre el PBO (puerta e).** Dio 0,001 y "por debajo del ruido", pero **no certifica nada acá**: las 24 configuraciones pierden (Sharpe fuera de muestra medio del elegido = −0,11; probabilidad de pérdida 1,0). El PBO sólo dice que el orden entre configuraciones es estable (pierde menos la de menor costo en R), no que haya ventaja. Es el caso que el módulo advierte: una puerta puede pasar sobre un resultado negativo; las demás puertas lo atrapan.
- **Operaciones/mes:** F1 ~164, F4 ~389 (con tanta frecuencia el costo domina), F2 ~19, F3 ~42, F5 ~27.

**Lectura.** Es lo mismo que mostraron las Fases 13b y 23, ahora para cinco setups que **siguen** la dirección del movimiento: con stop estructural de 0,375 % y 60 min, el scalp de BTC en 1m con estas reglas tiene expectativa bruta nula y pierde el costo. No hay "indicador sniper" con ventaja medida; lo que se podría dibujar (zonas de ruptura, rangos de sesión, compresiones) sería contexto visual, no señal de entrada.

**Qué se hace:** se anota. **Ni reserva ni variantes sobre estos datos** (no se afloja el piso, no se prueban otros horizontes ni otras sesiones). Si se quiere insistir en scalp, el único camino con lógica es el que la aritmética pide: **costo ~0** (comisión maker/rebate, no es el caso del bot) o una señal con ventaja bruta de al menos 0,25R; las dos cosas se verifican antes de dibujar nada. Los resultados por configuración están en `investigacion/sniper_scalp_resultado.json`.

### Fase 27 — ¿Qué niveles del perfil de volumen "sirven"? Toque y respeto contra niveles al azar (PREREGISTRO, 2026-12-02, ANTES de calcular un solo nivel)

**Pedido (Ezequiel, 2026-12-02):** "un backtesting de los que más sirven realmente" entre los niveles que dibuja el indicador de TakeProfit: PDH/PDL, POC/VAH/VAL del día anterior, POC/VAH/VAL de hoy y POC/VAH/VAL de la semana en curso. Es un **estudio de eventos descriptivo, no una estrategia**: no hay entradas ni costos. **No toca el bot, el motor, las sombras ni el imán** (congelamiento del 16/11). Sólo decide qué niveles conviene dejar encendidos en el indicador.

**Lo ya medido y no se repite:** Fase 21 midió si el *área de valor del día anterior* predice la **dirección** (0/3) y que "volver al valor lo recorre" es la tasa base. Esta fase pregunta otra cosa: si el precio **llega** al nivel más de lo que llegaría a un precio cualquiera a la misma distancia (imán) y si, al llegar, **reacciona** (rebota) más que en un precio cualquiera (respeto). El estudio del mapa ya mostró que "la liquidez atrae"; acá no se mezcla.

#### Datos y niveles (fijo, sin tunear)

- BTC y ETH perpetuos de Binance, velas de 5 min (`investigacion/cache/*_5m_full.npy`, 2019-09 a 2026-11-16). Decisión **cada vela de 1h cerrada**; sólo se usan velas de 5 min cerradas hasta ese instante.
- Perfil como el del indicador: volumen de cada vela repartido uniforme entre mínimo y máximo, casilleros de **0,15 %** del precio, área de valor **70 %**, día **UTC** (00:00 = 21:00 ART), semana desde el **lunes 00:00 UTC**.
- 11 niveles: `PDH`, `PDL`, `POCa`, `VAHa`, `VALa` (día D−1 completo); `POC`, `VAH`, `VAL` de **hoy en desarrollo** (sólo desde la hora 6 UTC: con menos de 72 velas el área es casi un punto); `POCW`, `VAHW`, `VALW` de la **semana en desarrollo** (sólo desde el martes 00:00 UTC). El nivel que se evalúa es el que existía en la decisión (congelado, como lo dibuja el indicador); lo que pase después con el perfil en desarrollo no se usa.
- Candidato: distancia al cierre entre **0,3 y 3 ATR** (ATR = media del rango verdadero de las últimas 24 velas de 1h, incluida la actual). Arriba del precio = resistencia, abajo = soporte.

#### Qué se mide (velas de 1h siguientes, ventana de 24)

1. **Toque:** alguna de las 24 velas siguientes llega al nivel (máximo ≥ nivel si está arriba; mínimo ≤ nivel si está abajo).
2. **Respeto** (sólo si tocó): en las 24 velas siguientes al toque, el precio se aleja **1 ATR** en sentido contrario al nivel **antes** de cruzarlo **1 ATR** (rompe). El rebote se empieza a mirar en la vela posterior a la del toque (no se sabe el orden dentro de la vela); si la vela del toque ya cruza 1 ATR, es "rompe". Misma vela con ambas = ambiguo, se descarta; sin resolver en 24 velas, no cuenta. Respeto = respeta / (respeta + rompe).

**Nulo (placebo):** por cada evento real, **20 precios al azar** a la misma hora: la distancia (en ATR, con signo) se toma de otro evento del **mismo nivel, símbolo y trimestre**. Se miden igual. Es lo que haría "cualquier precio" con la distribución de distancias de ese nivel.

**Estadístico:** Δ = tasa real − tasa de placebos, para toque y para respeto, nivel por nivel (22 hipótesis: 11 niveles × 2). Bootstrap por **día** (símbolo, día UTC; 10.000 remuestreos) para el p unilateral Δ > 0, semilla **20261202**.

**Un nivel "sirve" en una medida si pasa las cuatro:**

1. p < **0,0023** (0,05 entre 22, Bonferroni);
2. Δ ≥ **+3 puntos porcentuales**;
3. Δ > 0 en BTC y en ETH por separado;
4. Δ > 0 antes y después del 2023-04-01.

Muestra mínima: menos de **300** eventos reales en un nivel → "sin potencia". También se informa un Δ < 0 significativo (el precio *evita* el nivel).

**Se informa, no decide:** tasa cruda de toque dentro de 24 h para candidatos a ≤ 1 ATR (la "probabilidad" que se ve en pantalla), por nivel. Es descriptiva: **depende de qué tan cerca esté cada nivel**, no de que sea especial; por eso la decisión es Δ contra el placebo.

**Controles (tests antes de correr):** un nivel calculado con datos recortados en t es idéntico al calculado con todos los datos (nada del futuro); el placebo contra el placebo da Δ ≈ 0; la función de resultado sobre trayectorias sintéticas (toque, rebote, rompe, ambiguo, sin resolver).

**Intentos:** familia `niveles/perfil-toque-respeto`, N = 22.

#### Qué se hace con el resultado

| Resultado | Acción |
|---|---|
| Algún nivel sirve | Se lo deja en el indicador y se anota cuál y en qué medida. **No** es una señal de entrada: para eso haría falta otro preregistro con costos (7,5 pb) y las tres puertas de `validacion.py`. |
| Ninguno sirve | Se anota. No se prueban otros ATR, ventanas ni anchos de casillero sobre estos datos. Los niveles quedan como referencia visual, sin ranking. |

**Expectativa honesta, escrita antes de medir:** el toque de PDH/PDL probablemente supere al placebo (los extremos del día anterior ya fueron visitados y la liquidez los atrae), pero el respeto (rebote) probablemente **no**: las Fases 10, 17 y 21 no encontraron reversión en los bordes. POC/VAH/VAL en desarrollo tienen un sesgo mecánico (el precio de hoy genera el perfil de hoy, que queda "pegado" al precio), así que desconfío de cualquier ventaja ahí.

#### Resultado de la Fase 27: ningún nivel "sirve"; PDH y PDL rompen más que un precio cualquiera (2026-12-02)

Corrido una sola vez con `niveles_toque_estudio.py` (7 tests: sin futuro, función de resultado, placebo contra placebo, veredicto), semilla 20261202, 10.000 remuestreos por día, 20 placebos por evento, alfa 0,0023. BTC 63.028 y ETH 61.119 velas de 1h. Detalle en `investigacion/fase27_niveles_resultado.json`.

    nivel   eventos   toque real/placebo   Δtoque    respeto real/placebo   Δrespeto   toque ≤1 ATR
    PDH      65.908   58,4 % / 59,4 %      −1,1 pp   42,2 % / 46,4 %        −4,1 pp    82,5 %
    PDL      59.895   56,6 % / 57,6 %      −1,0 pp   42,8 % / 46,9 %        −4,1 pp    81,7 %
    POCa     76.181   65,4 % / 64,3 %      +1,1 pp   49,9 % / 48,0 %        +1,9 pp    83,9 %
    VAHa     77.698   63,2 % / 63,1 %      +0,1 pp   46,7 % / 47,4 %        −0,7 pp    82,8 %
    VALa     74.435   61,8 % / 62,0 %      −0,2 pp   49,2 % / 48,1 %        +1,1 pp    82,1 %
    POC      59.504   74,0 % / 73,0 %      +1,1 pp   50,8 % / 49,3 %        +1,5 pp    85,5 %
    VAH      72.294   71,4 % / 71,8 %      −0,4 pp   47,3 % / 48,4 %        −1,1 pp    83,5 %
    VAL      72.588   69,8 % / 70,4 %      −0,6 pp   48,2 % / 49,0 %        −0,8 pp    82,5 %
    POCW     52.819   66,0 % / 64,6 %      +1,4 pp   49,9 % / 48,6 %        +1,3 pp    84,7 %
    VAHW     51.721   59,5 % / 60,1 %      −0,6 pp   47,3 % / 47,8 %        −0,5 pp    82,1 %
    VALW     48.850   57,2 % / 58,8 %      −1,7 pp   48,6 % / 48,4 %        +0,2 pp    80,7 %

**0 de 22 "sirven".** Los controles dieron bien: placebo contra placebo ±0,3 pp como máximo.

- **PDH y PDL: el precio los rompe más que a un precio cualquiera.** El respeto es 4 pp menor (IC 95 % de −5,4 a −2,6 pp), con el mismo signo en BTC y ETH y en las dos mitades. Es el único efecto grande y firme de la fase, y va al revés de lo que sugiere el libro ("el máximo de ayer es resistencia"). Es coherente con las Fases 10, 17 y 21 ("el precio sigue más de lo que vuelve"). **No es una señal operable:** rompe el 58 % contra el 54 % del azar, y ese margen no paga el costo de 7,5 pb.
- **Ninguno atrae.** PDH/PDL se tocan 1 pp *menos* que un precio al azar. La expectativa escrita antes de medir ("el toque de PDH/PDL probablemente supere al placebo") **estaba equivocada**.
- **Los tres POC (ayer, hoy, semana) son los únicos con signo positivo estable:** +1,1 a +1,4 pp en toque y +1,3 a +1,9 pp en respeto, en BTC y ETH y en ambas mitades. Pasan el p (POC de hoy: 0,0004 en respeto) pero **no el tamaño de +3 pp**, y el POC en desarrollo tiene el sesgo mecánico que se anticipó. Es lo más cercano a "sirve", con una ventaja de ~1 a 2 puntos.
- **VAH y VAL, de cualquier período: igual o peor que el azar** (de −1,7 a +1,1 pp, ninguno distinto de cero de forma firme).
- **La "probabilidad" cruda (toque a ≤ 1 ATR) es 81-86 % para todos:** no discrimina. Lo que cambia entre niveles es la distancia, no el nivel.

**Qué se hace:** se anota. No se prueban otros ATR, ventanas ni anchos de casillero sobre estos datos. Los niveles quedan como referencia visual del indicador, sin ranking operable. El POC es el único que merece quedar encendido por defecto; PDH/PDL sirven como mapa de "dónde el precio suele seguir de largo", no de "dónde rebota".

## 5. Lo que este plan NO promete

- **No** promete que haya edge. Siete cosas medidas dieron nulo y una sola dio
  positivo, y esa no alcanza para pagar comisiones.
- **No** promete que los papers se trasladen. Liu & Tsyvinski es semanal,
  nosotros somos intradía. La literatura de cascadas dice que las señales son
  heterogéneas entre eventos.
- **No** hay atajo al cuello de botella de datos. Sin más ventana, más
  mediciones sobre los mismos 28 días sólo agregan intentos al denominador del
  DSR y hacen más difícil demostrar cualquier cosa.

---

## Fuentes

- [Oxford Algorithmic Trading Programme — Saïd Business School](https://www.sbs.ox.ac.uk/programmes/online-learning/oxford-algorithmic-trading-programme)
- [Nir Vulkan — Oxford Saïd Business School](https://www.sbs.ox.ac.uk/about-us/people/nir-vulkan)
- [Liu & Tsyvinski, *Risks and Returns of Cryptocurrency* (NBER w24877)](https://www.nber.org/papers/w24877)
- [Liu, Tsyvinski & Wu, *Common Risk Factors in Cryptocurrency* (Journal of Finance)](https://onlinelibrary.wiley.com/doi/abs/10.1111/jofi.13119)
- [Lim, *Anatomy of a Crypto Cascade* (SSRN 6579278)](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=6579278)
- [Lim, *Two-Regime Liquidity Recovery After a Perpetual Futures Liquidation Cascade* (SSRN 6636998)](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=6636998)
- [*Where does the criticality live?* (arXiv 2607.27070)](https://arxiv.org/pdf/2607.27070)
- [*The Quarter-Hour Effect* (arXiv 2607.09426)](https://arxiv.org/pdf/2607.09426)
- [*High-frequency dynamics of Bitcoin futures* (ScienceDirect)](https://www.sciencedirect.com/science/article/pii/S2214845025001188)
- [Borri, Liu, Tsyvinski & Wu, *Cryptocurrency as an Investable Asset Class* (arXiv 2510.14435)](https://arxiv.org/pdf/2510.14435)
- [He, Manela, Ross & von Wachter, *Fundamentals of Perpetual Futures* (arXiv 2212.06888)](https://arxiv.org/pdf/2212.06888)
- [Bailey & López de Prado, *The Deflated Sharpe Ratio* (SSRN 2460551)](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2460551)
