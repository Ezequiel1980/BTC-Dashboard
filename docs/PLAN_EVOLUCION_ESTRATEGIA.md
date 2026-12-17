# Plan: evolucionar la estrategia con información propia (borrador para revisar)

Fecha: 2026-12-17. Estado: **solo plan, nada ejecutado**. Cada tarea necesita tu "sí" antes de empezar.

## 1. Objetivo

Poder responder con datos propios, en 2027, si el mapa de liquidez aporta algo más que la tendencia bajista, sin tocar el bot mientras tanto.

## 2. Qué mostró el estudio del 17/12 (base del plan)

| Hallazgo | Evidencia | Cómo se verificó |
|---|---|---|
| El bot lee el modelo de **cohortes** (`liq_heatmap_*.json`); tus dos mapas dibujan el modelo por **eventos** | `niveles_del_dia.py:142`, `LiquidationChart.jsx:390`, `MapaProPage.jsx:136` | lectura del código |
| Cambiar de modelo no es un cambio de configuración | con el camino del bot el mapa por eventos deja los 4 pools "más cercanos" a ±0,08 % | corrida sobre los archivos vivos |
| Rebote en pools: sin evidencia en ambos modelos | 12 celdas pre-registradas; principal −0,10R, p = 0,28; ninguna pasa las 3 puertas | `investigacion/rebote_pools.py` |
| Demo: 104 trades, +0,44R, todos cortos | un placebo de cortos en otros días da +0,59R; BTC −41 % en el período | simulación sobre velas de 5 m |
| El filtro de tendencia 4h es lo que elige el lado | 14.547 señales largas, 29 válidas | decisiones archivadas |

**Límite:** un solo régimen (bajista) y pocos días en común (~17). "No se detectó" no es "no existe".

## 3. Alcance

**Dentro:** archivar datos que hoy se pierden, medir contra un control, calendario de veredictos.
**Fuera (reglas vigentes):** no se toca el bot, el motor, las sombras ni sus datos; no se cambia de modelo de mapa; no se toca el mapa ni los tokens globales; no hay mensajes nuevos de Telegram; no hay binarios nuevos; no hay APIs de pago.

## 4. Tareas (en orden; cada una se puede rechazar sin rechazar la siguiente)

### Tarea 1 · Archivar el mapa de cohortes cada hora (solo lectura)
- **Por qué:** es el modelo del bot y hoy **no se archiva**. Sin eso no se puede estudiar su historia. El único registro es `nivel_objetivo` en las decisiones.
- **Archivos:** `vm/liq-collector/archivar_heatmap_cohortes.py` (nuevo, copia del patrón de `archivar_mapa_ciclo.py`) y `tests/test_archivar_heatmap_cohortes.py`.
- **Qué hace:** copia `liq_heatmap_BTCUSDT.json` y `liq_heatmap_ETHUSDT.json` a `~/liq-archivo/heatmap_cohortes/<SIM>/AAAAMMDDTHHMMZ.json.xz`. El nombre es el `generated_at` del archivo.
  - **Reglas:** escritura atómica, verificación por relectura, idempotente y sin sobrescribir.
  - **Archivo viejo:** si el mapa tiene más de 25 minutos de antigüedad, lo salta.
  - **Rotación:** la propone la decisión abierta A.
- **Cron:** una vez por hora, con `flock`, en un minuto libre (a elegir mirando el crontab real). Cae bajo el permiso permanente de archivado: backup del crontab, diff y aviso.
- **Interfaces:** consume `liq_heatmap_<SIM>.json` (escrito por `liq_heatmap.py`, que no se toca). Produce archivos que lee el estudio futuro `rebote_pools.py`.
- **Prueba primero:** (1) copia correcta y verificada; (2) mapa viejo se saltea; (3) segunda corrida no duplica; (4) JSON a medias no deja archivo roto; (5) la rotación no borra nada que no sea una foto.
- **Verificación:** `pytest tests/test_archivar_heatmap_cohortes.py`; en la VM, corrida manual y comprobar que el `.xz` reabre y su `generated_at` coincide.
- **Tamaño:** **a medir** (el JSON pesa ~1 MB; la compresión y el total diario no están medidos). El disco libre era de 15,5 GB el 17/12.

### Tarea 2 · Control permanente: "corto con tendencia, sin pool"
- **Por qué:** para que cualquier resultado del bot se compare contra lo que habría dado la tendencia sola.
- **Archivos:** `investigacion/control_demo_placebo.py` (nuevo) y su test. Formaliza lo que hice a mano el 17/12.
- **Qué hace:** lee `bot_trades.json` y las velas de 5 m, simula los mismos trades con la misma geometría en días desplazados (±3 a 20 días) y compara el R medio del bot con el del placebo, con IC por bloques.
- **Sin cron ni bot nuevo:** se corre a mano cuando se quiera, por ejemplo una vez al mes.
- **Límite conocido:** el placebo controla la deriva del período, no el régimen siguiente. Un cambio de régimen es justamente lo que hay que esperar.
- **Prueba primero:** con velas sintéticas en tendencia, el placebo y el real dan lo mismo. Con una serie sin deriva, el R esperado es ≈ 0.
- **Verificación:** reproduce los números del 17/12 (+0,52R real simulado, +0,59R placebo) sobre los mismos datos.

### Tarea 3 · Comparar con la sombra de tendencia (Fase 11b) ya existente
- Es lectura y análisis sin cambios de ninguna sombra. Se compara su desempeño con el del demo en la ventana común (desde 2026-11-13).
- **A verificar antes de planificar el detalle:** qué archivos escribe esa sombra y si su geometría es comparable. Hoy solo sé que el cron existe.

### Tarea 4 · Registrar desbalance y volúmenes en las decisiones (**cambia el bot: decisión tuya**)
- **Por qué:** `bot_decisiones.jsonl` no guarda el desbalance ni los volúmenes de arriba y abajo, aunque la señal los calcula. Sin eso no se puede medir "cuánta fuerza tenía el pool" en cada decisión.
- **Alcance mínimo:** copiar tres campos al contexto, sin tocar ninguna regla (mismo criterio que el parche de registro del 12/12).
- **A verificar:** en qué punto de `motor.py` (alrededor de las líneas 360-380) se arma el registro y por qué hoy no llegan.
- **Prueba primero:** las señales antes y después son idénticas; solo difiere el registro.
- **Despliegue:** a mano, con backup `.bak`, `py_compile` y `mv` atómico.
- **Recomendación:** hacerlo después de las Tareas 1 y 2, y solo con tu sí explícito, porque el bot sigue congelado.

### Tarea 5 · Calendario de veredictos
- Fase 9 (sombra de volátiles): evaluar una vez desde 2027-01-15, con ≥250 señales y ≥45 días.
- Fase 11b (tendencia): veredicto desde 2027-05-12.
- Dos reglas para cualquier reevaluación del pool: mismo método pre-registrado y **no inventar variantes** después de ver resultados.
- **Cuándo reabrir el estudio:** con ≥20 operaciones del bot en 4h alcista o lateral, o con ≥6 meses de cohortes archivadas. Lo que ocurra primero.

## 5. Puntos de riesgo

| Riesgo | Cubierto por |
|---|---|
| El archivador llena el disco | medir el tamaño real en la primera semana y fijar la rotación (decisión A) |
| Leer el mapa mientras se reescribe | Tarea 1, prueba 4 (JSON a medias) |
| Mapa viejo guardado como si fuera actual | Tarea 1, prueba 2 |
| Cron duplicado o solapado | `flock` y prueba de idempotencia |
| Sacar conclusiones de un solo régimen | límite declarado y condición de reapertura (Tarea 5) |
| Sobreajustar después de ver resultados | pre-registro y reporte de todas las celdas |

## 6. Despliegue y vuelta atrás

- Archivos nuevos por `scp` a `.nuevo`, `py_compile` y `mv` atómico. Backup del crontab antes de agregar la línea.
- Se verifica el contenido: el `.xz` abre, su `generated_at` es reciente y el log no tiene errores.
- **Vuelta atrás:** quitar la línea del cron y borrar `~/liq-archivo/heatmap_cohortes/`. No hay nada más que revertir.

## 7. Decisiones abiertas

- **A. Retención del archivo de cohortes.** Recomiendo 90 días y revisar a la semana con el tamaño medido.
- **B. Frecuencia.** Recomiendo cada hora, igual que el mapa por eventos.
- **C. Tarea 4.** ¿Se descongela el registro, sí o no? Recomiendo decidir después de ver las Tareas 1 y 2.

## 8. Quién ayuda con qué

Hay agentes para planificar, revisar código Python, auditar seguridad y diseñar arquitectura. Ninguno tiene conocimiento especializado de trading ni datos propios. Se usarían para revisar los scripts nuevos (`python-reviewer`) y el plan (`planner`), no para decidir la estrategia.
