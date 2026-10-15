# Validación del modelo de liquidez

Medido el **2026-10-15** contra el histórico real de Binance y el estado en
vivo del collector. Todas las tablas salen de correr el código, no de estimar.

---

## Resumen para decidir rápido

1. **El scorecard de barridos no demuestra que la señal sea mala.** Demuestra
   que todavía no se sabe. Los 89 eventos ocurrieron en **11 días**: n efectivo
   13, p = 0,267. El "24% contra 40% de tasa base" no es significativo.

2. **El reparto long/short sí mete sesgo, y sólo por una vía inesperada:** el
   filtro de percentil. Con el modo actual (`top`, 65% largo) los eventos
   salen **16 long / 0 short**. Con `neutral`, 10/2.

3. **Recomendación: pasar el reparto a `neutral` (50/50).** No porque dé mejor
   acierto —la muestra no alcanza para afirmarlo— sino porque es el único modo
   que no impone la dirección antes de mirar el mercado.

---

## 1. El reparto long/short (tarea 3.1)

### Qué se comparó

Tres fuentes para repartir el ΔOI de cada vela entre longs y shorts:

| modo | fuente | qué mide |
|---|---|---|
| `top` | `topLongShortPositionRatio` | posiciones de las cuentas top — **el que usa hoy el collector** |
| `global` | `globalLongShortAccountRatio` | todas las cuentas, contando cuentas y no tamaño |
| `neutral` | — | 50/50 fijo |

Los tres corren sobre el **mismo** histórico descargado una sola vez, para que
la diferencia no pueda venir de haber bajado los datos en momentos distintos.

### Resultados

Con el filtro de nivel mayor en P50 (`backtest.py --comparar-modos --major-percentile 50`):

| modo | share medio | cohortes | eventos | acierto | tasa base | ventaja | reparto |
|---|---|---|---|---|---|---|---|
| **top** | 65,0% | 176 | 16 | 43,8% | 52,3% | **−8,6%** | **16L / 0S** |
| global | 55,7% | 176 | 13 | 53,8% | 50,7% | +3,2% | 12L / 1S |
| neutral | 50,0% | 176 | 12 | 50,0% | 48,7% | +1,3% | 10L / 2S |

Con P80 (el umbral de producción) quedan 2 a 4 eventos: nada que analizar.

Con **P0** (sin filtro) los tres modos dan **exactamente lo mismo**: 18 eventos,
38,9% de acierto, −11,0% de ventaja.

### Qué significa

Ese último resultado es el hallazgo importante. Si al desactivar el filtro los
tres modos coinciden, entonces **el reparto long/short no cambia qué niveles
existen: cambia cuáles pasan el filtro de percentil**.

El mecanismo: con 65% de sesgo largo, cada vela deja más volumen en el pool de
longs que en el de shorts. Los pools de longs quedan sistemáticamente más
pesados, superan el percentil, y los de shorts no. De ahí sale **16 long / 0
short**, que no es una lectura del mercado sino una consecuencia aritmética del
reparto.

La hipótesis original era que el sesgo largo empujaba la presión hacia abajo.
El mecanismo real es otro —el filtro, no la presión— pero la conclusión es la
misma: **la dirección la está poniendo el modelo**.

### Lo que estos números NO dicen

Con 12 a 16 eventos, la diferencia entre −8,6% y +3,2% **no es afirmable**. No
hay base para decir que `global` o `neutral` acierten más. Lo único que sí se
sostiene es el argumento estructural: `neutral` no fabrica una dirección antes
de empezar.

---

## 2. El scorecard en vivo (tarea 3.2)

Evaluado con `signal_scorecard.py` sobre el estado real del collector:

| | todos los cruces | sólo mayores (P80+) |
|---|---|---|
| n | 89 | 10 |
| **n efectivo** | **13** | **6** |
| acierto | 23,6% | 40,0% |
| IC 95% del acierto | [16,0% – 33,4%] | — |
| tasa base | 39,9% | 40,8% |
| diferencia | −16,3% | −0,8% |
| **p-valor** | **0,267** | **1,000** |
| reparto | 60 short / 29 long | 6 long / 4 short |
| **veredicto** | **SIN EVIDENCIA** | **SIN EVIDENCIA** |

### El n efectivo es el dato

Los 89 eventos se concentran en **11 días distintos**. Cinco barridos del mismo
nivel en la misma tarde no son cinco pruebas independientes: comparten el mismo
movimiento de mercado. Agrupando por (día, dirección) quedan 13 observaciones.

Con 13 observaciones, un acierto del 23,6% contra una base del 39,9% da
**p = 0,267**: perfectamente compatible con el azar.

**Esto corrige el diagnóstico de partida.** "El scorecard da 24% contra 40%,
hoy es peor que no mirar el mapa" sobreinterpreta los datos. Lo correcto es:
todavía no hay con qué afirmar nada, ni a favor ni en contra.

---

## 3. Cambios al modelo (tareas 3.4 y 3.5)

### Bucket por porcentaje, no por dólares

| | antes | ahora |
|---|---|---|
| criterio | ATR × 0,6, redondeado | 0,15% del precio |
| valor en BTC a 83k | $600 | **$125** |
| en una alt de $0,19 | $600 (sin sentido) | $0,000285 |

El bucket absoluto no sobrevivía a cambiar de símbolo, y lo que define si dos
niveles son "el mismo nivel" para operar es la distancia **relativa**.
Configurable con `LIQ_BUCKET_PCT`.

### Apalancamientos

Se agregan **x50 y x100**, que son los relevantes para scalping: sus niveles
caen a 1–2% del precio, la distancia a la que se opera. Corrida real:

```
x3:   41 niveles,   849,6 BTC      <- ocultos por defecto
x5:   41 niveles, 1.486,9 BTC      <- ocultos por defecto
x10:  41 niveles, 2.757,5 BTC
x25:  19 niveles, 1.387,7 BTC
x50:  12 niveles,   408,8 BTC
x100:  4 niveles,    99,4 BTC
```

x3 y x5 se siguen calculando pero no se muestran: sus niveles están a más del
10% del precio, fuera de cualquier operación intradiaria.

Los pesos del reparto por apalancamiento se recalibraron para que sumen 1
conservando la forma (la masa en 10–25x). **Son una suposición, no un dato**:
nadie publica el reparto real de apalancamiento por posición.

### Simulador de cascadas (tarea 3.6)

Pasa a estar detrás de un toggle marcado **experimental**. Su modelo de impacto
no se validó contra nada y hoy reporta "profundidad 1 nivel, alcance 0,02%" de
forma casi constante — eso no es una lectura, es un número. Mostrarlo al lado
del scorecard le daba una autoridad que no se ganó.

---

## 4. Recomendación

**Pasar el reparto a `neutral` (50/50).**

El argumento no es que acierte más —no hay evidencia de eso— sino que es el
único modo que no decide la dirección antes de mirar el precio. Con `top`, el
100% de los eventos salió de un solo lado por construcción.

Si se quiere conservar información de posicionamiento, `global` es preferible a
`top`: su sesgo es menor (55,7% contra 65,0%) y reparte los eventos de los dos
lados.

**Lo que hace falta para decidir con evidencia:** n efectivo ≥ 100, o sea
alrededor de 100 días distintos con señales. A 11 días acumulados en lo que va,
son varios meses de recolección. No hay atajo: Binance sólo da 30 días de
interés abierto, así que el histórico no se puede ampliar hacia atrás.

---

## Cómo reproducir

```bash
python backtest.py --comparar-modos --major-percentile 50
python backtest.py --long-share-mode neutral
```

El scorecard en vivo se evalúa con `signal_scorecard.evaluar()` sobre
`liq_state.json`.
