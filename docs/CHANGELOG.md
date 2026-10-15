# Changelog

Rama `mejoras-terminal`. Fechas en hora de Argentina.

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
