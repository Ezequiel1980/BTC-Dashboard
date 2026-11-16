# Los simuladores: cuál mide qué

Hay cinco formas de simular lo que habría pasado con una señal. **No son intercambiables**: cada una responde otra pregunta y sus resultados no se pueden mezclar.
Esta tabla existe para que nadie compare un R de una con el R de otra (2026-11-16).

| Simulador | Dónde | Qué pregunta responde | Entrada | Salida | Cierre por tiempo | Costos |
|---|---|---|---|---|---|---|
| **`bot_sim.simular`** | `bot_sim.py` | **¿Qué hace el bot LIVE (config v8) con una señal?** Alimenta el gating (scorecard v3) | Límite, 4 h de validez, **se llena si el precio ATRAVIESA** el nivel; la vela de colocación cuenta; velas de 1 min | Stop o objetivo del bot (tocar alcanza), stop primero | **Ninguno** (como LIVE): una posición abierta es pendiente y no cuenta | Definición única del bot (`signals/costos_r.py`): 0,075% ÷ distancia del stop + 0,03 R en el stop |
| `G.simular` | `gestion_salidas_test.py` | ¿Qué reglas de SALIDA (B0, W75, M15, P20...) habrían dado mejor resultado? Fases 8 y 9 | Límite, 4 h, **se llena al TOCAR**, velas de 5 min | Stop/objetivo con las variantes de cada regla; piso de stop 0,375% | **72 h** | Fase 9: maker 2 pb, taker 5,5 pb + spread de la señal, 10% del ATR en el stop |
| `h72_sombra.recorrer` | `h72_sombra.py` | ¿Funciona un setup con stop a 3,2 ATR, objetivo en el pool y salida a 72 h? Fase 16, **sombra hacia adelante** | Límite en el nivel, se llena al tocar, 4 h | Stop a K×ATR o objetivo, stop primero | **72 h** | Fase 9 + funding real de Binance |
| `seguimiento._resolver_paper_bruto` | `execution/seguimiento.py` | Cómo se resuelven los trades **VIRTUAL y PAPER del bot** (señales que el bot rechazó o modo PAPER) | Límite, 4 h, **se llena al tocar**, velas de 15 m | Stop/objetivo del trade | **Ninguno desde el 2026-11-17** (como LIVE); **24 h** para lo colocado antes | R neto de `costos_r` |
| `signal_tracker.py` (paper A/B) | `signal_tracker.py` | **Otra estrategia**: seguimiento histórico del paper A (imán) y B (reversión). No es el bot | **A mercado** al precio de la señal | Stop de 1 ATR de 4h (mín. 0,8%), objetivo en el pool − 0,3% | **48 h** (A) | R neto de `costos_r` |

## Corte de la regla de salida del paper y los virtuales (2026-11-17 00:00 UTC)

El resolutor de VIRTUAL y PAPER del bot (`seguimiento._resolver_paper_bruto`) cerraba por tiempo a las 24 h; **desde el corte se alinea con LIVE: sin cierre por tiempo** (la posición abierta es pendiente y no cuenta). Rige por la
hora en que se COLOCÓ la orden: lo anterior conserva la regla de 24 h y no se reescribe (cada resultado nuevo lleva `regla_salida`: `24h` o `sin_tiempo`); el panel separa lo anterior como "regla de 24 h".
Validación contra `bot_sim` (`validar_resolutor_virtual.py`, sobre las 24 órdenes demo reales con velas de 15 min armadas desde 1 min): **23 de 24 coinciden** en estado, salida y R (a 3 decimales).
**Discrepancia conocida:** BTC del 30/10 15:16: el resolutor la da por no llenada y `bot_sim` y el exchange la llenaron, porque el resolutor empieza en la vela de 15 min **siguiente** a la colocación y el llenado ocurrió en la misma vela.
Diferencias que siguen siendo reglas del resolutor y no se tocaron: llena al **tocar** (no al atravesar) y usa velas de 15 min.

## Por qué no se unificaron

* **`G.simular` y `h72_sombra.recorrer` no pueden cambiar sus reglas**: las evaluaciones de la Fase 9 y de la Fase 16 están **preregistradas** con esas reglas (llenado al tocar, 72 h). Cambiarlas ahora invalidaría el preregistro. Por eso tampoco se les puso la regla de "atravesar" ni se les quitó el cierre a las 72 h.
* **`bot_sim.simular` es el único que representa al bot**: el gating tiene que medir lo que el bot hace, no una variante. Sus reglas (atravesar, sin cierre por tiempo, velas de 1 minuto) salen de **validarlo contra las 24 órdenes demo reales** (`validar_simulador_bot.py`): los 6 cancelados no se llenan, los 18 cerrados coinciden en llenado y salida y el R difiere en 0,000 de media (máximo 0,19).
* **El resolutor de paper/virtual del bot se alineó con LIVE (sin cierre por tiempo) desde el corte del 2026-11-17**; ver la sección de arriba.
* **El paper A/B** queda como histórico, rotulado "otra estrategia".

## Reglas que difieren entre ellos (resumen)

| Regla | `bot_sim` | `G.simular` | `h72` | paper virtual (bot) | paper A/B |
|---|---|---|---|---|---|
| Llenado | atraviesa | toca | toca | toca | a mercado |
| Cierre por tiempo | no | 72 h | 72 h | no desde el 17/11 (24 h antes) | 48 h |
| Vela | 1 min | 5 min | 5 min | 15 min | 15 min |
| Stop | el del bot | el del bot (o variantes) | K × ATR 1h | el del bot | 1 ATR de 4h |

La validación del simulador del bot se repite con `python3 validar_simulador_bot.py` en la VM y los tests de sus reglas están en `tests/test_bot_sim.py`.
