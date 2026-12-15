# Bitunix, etapa 2: escritura de órdenes

## Estado (14/12/2026)
- **2a hecha:** `signals/bitunix_ordenes.py` (cliente de escritura) + `tests/test_bitunix_ordenes.py` (61 tests, 14/14 mutaciones). Nada del bot lo importa y NO está en la VM.
- **Apagado por defecto:** sin `BITUNIX_ESCRITURA=1` ninguna función toca la red. No hay testnet: prender esa variable = dinero real.
- **2b pendiente:** conectar el bot (ver abajo).

## Reglas que impone el módulo
Toda orden que abre lleva stop del lado correcto y `clientId`; HEDGE manda `tradeSide` OPEN/CLOSE y cerrar exige `positionId`; la firma cubre el cuerpo exacto; una respuesta incierta (timeout, JSON ilegible, 5xx) o `30042` se resuelve CONSULTANDO por `clientId`, nunca reenviando.

## Qué falta para 2b (el bot habla Bybit en ~25 puntos)
1. Interfaz de exchange: `ordenes._colocar_real`, `seguimiento` (cierre, PnL realizado, órdenes vencidas), `reporte` (posiciones, comisiones/funding), `control` (reconciliación) y `kill_switch` (cierre de emergencia) usan rutas y formatos de Bybit. Hace falta una capa que traduzca a un formato común, sin tocar la lógica de decisión.
2. PnL realizado: Bitunix da `realizedPNL` y `fee` por orden (get_order_detail / get_history_orders) y `get_history_positions`; hay que verificar en vivo que coinciden con el saldo.
3. Decidir ONE_WAY vs HEDGE (hoy HEDGE; Multi-Trade "Cerrar" promedia).
4. Fijar apalancamiento y margen aislado por símbolo antes de abrir (la cuenta decía 40 y la posición salió con 1).

## Primera prueba en vivo (la hace Ezequiel; yo no opero)
- Cuenta con saldo mínimo, un solo símbolo, cantidad mínima (BTC 0.0001, ETH 0.003).
- Revisar primero el cuerpo exacto con `preparar_orden(...)` (no manda nada).
- Comprobar en la primera orden: que SL/TP se aceptan sin `slStopType` (la doc usa "MARK" en los ejemplos y "MARK_PRICE" en las tablas), que el lado de la posición vuelve como SELL/BUY, y que `get_order_detail` por `clientId` devuelve la orden.
- Después, probar a propósito un timeout (cortar la red) y confirmar que se resuelve por consulta sin duplicar.
