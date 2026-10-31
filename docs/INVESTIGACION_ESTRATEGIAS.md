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

### 2.1 El que más nos pega — horizonte de predictibilidad

**"The Quarter-Hour Effect: Periodic Algorithmic Trading and Return
Predictability in Cryptocurrency Futures"** (arXiv 2607.09426) y la literatura
de *order flow imbalance* en cripto.

El hallazgo central: **el desbalance de flujo predice retornos a 4–12 horas, y
mucho más débilmente en frecuencias más finas.**

Por qué importa tanto: **nuestro bot opera a 5m–4h.** Medimos expectativa ≈ 0 y
asumimos que era un problema de la estrategia. Puede ser un problema de
**horizonte**: estaríamos operando justo en la banda donde la literatura dice
que la señal es más débil.

> **Entregable:** rehacer `carrera_test.py` con horizontes de 4h, 8h y 12h
> además de 24h, y ver si la expectativa cambia de signo. Es barato —los datos
> ya están— y puede reordenar todo el proyecto.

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
2. Relleno inicial de los 28 días disponibles. **Hecho para BTC y ETH**, los
   otros diez pendientes.
3. Cron diario. **Pendiente de aprobación** — instalar crontab requiere permiso
   explícito.
4. **Puerta:** no hay puerta que cruzar; es esperar. La ventana crece un día
   por día y recién sirve para comparar regímenes cuando haya un tramo alcista
   adentro.

> **Cuidado medido el 2026-10-31:** el relleno inicial de dos símbolos consumió
> cuota suficiente para que el ciclo del mapa se quedara en **4/12 símbolos
> durante cuatro corridas** (23:02 a 23:17). Se recuperó solo en la siguiente.
> Por eso `oi_archivo.py` ahora cede al 40% del peso, muy por debajo del freno
> del cliente (70%), y por eso el relleno de los diez restantes va de a poco y
> mirando el log del mapa.

### Fase 2 — El horizonte (hecha, y reordenó el diagnóstico)

Rehecha la carrera a 4, 8, 12, 24, 48, 72 y 120 horas.

**La hipótesis del *Quarter-Hour Effect* quedó descartada:** no hay pico en
4–12h. La expectativa **crece monótonamente con el horizonte** y hace plateau
en **48–72h**.

Restando grandes − chicos dentro de cada dirección, que cancela el régimen:

    horizonte     4h     8h    12h    24h    48h    72h   120h
    media      +0.07  +0.17  +0.21  +0.25  +0.29  +0.31  +0.34

**Lo que esto dice del bot:** opera a 5m–4h, que es **la banda donde el mapa
casi no aporta** (+0,07R a 4h contra +0,31R a 72h). Un bot basado en el mapa
debería ser de varios días, no intradía.

> **Reparo:** a 120h las observaciones se solapan mucho dentro de una ventana
> de 28 días, así que ese n está inflado. El plateau defendible es 48–72h.

### Fase 3 — Lectura dirigida

1. Los tres papers de cascadas (2.2) → lista de variables de alerta temprana.
2. Liu & Tsyvinski → implementar momentum semanal como sesgo direccional
   alternativo al actual.
3. Microestructura HF → calibrar costos reales.
4. **Puerta:** cada variable nueva se mide contra su tasa base antes de entrar
   a ningún setup.

### Fase 4 — Infraestructura de validación

1. `intentos.jsonl` y cálculo de DSR.
2. PBO por validación cruzada combinatoria.
3. Batería de stress de la tabla de 3.2.
4. **Puerta:** las tres corren solas sobre cualquier setup.

### Fase 5 — Bots nuevos, uno por vez

Para cada candidato, en este orden y sin saltear:

```
nulo declarado por escrito
        ↓
backtest con la ventana larga de la Fase 1
        ↓
DSR descontado por intentos  +  PBO
        ↓
stress test completo
        ↓
paper trading con scorecard propio
        ↓
portón de LIVE: n efectivo ≥ 50, edge_probable, IC95 sin cruzar cero
```

El portón de LIVE ya existe en `modos.puede_ir_live` y no se toca.

**Regla:** un bot nuevo arranca en OFF, no en PAPER. Para un setup recién
escrito, simular resultados ya es demasiado cuando todavía no se sabe si
dispara cuando tiene que disparar.

---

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
- [Bailey & López de Prado, *The Deflated Sharpe Ratio* (SSRN 2460551)](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2460551)
