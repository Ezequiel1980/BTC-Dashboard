# Instancia real del LIQ-Bot (paralela al demo)

Mismo código, datos separados. Nada de lo que escribe esta instancia toca al bot demo.

| | Demo | Real |
|---|---|---|
| Datos y estado | `~/liq-collector` | `~/liq-real` |
| Credenciales | `~/liq-bot/.env` | `~/liq-real/.env` |
| Script | `correr_bot.sh` | `correr_bot_real.sh` |
| Panel | `/bot/` | `/bot-real/` (`/api/bot-real-status.json`) |
| Telegram | sin prefijo | `[REAL]` |
| Portón del scorecard | aplica | anulado (`BOT_GATING_OVERRIDE=1`) |
| Riesgo por operación | 55 USD fijos | 0,106 % del saldo en USDT (= 55 USD sobre los 51.858 del demo; sube a 0,55 con 10.000 USDT) (`BOT_RIESGO_PCT_CAPITAL`) |

## Poner en marcha (lo hace Ezequiel; yo no manejo claves)
1. En Bybit: subcuenta, API key sólo con "Contract - Orders & Positions" (sin retiros), IP de la VM en la lista.
2. `cp deploy/bot_real/env.example ~/liq-real/.env`, completar `BYBIT_API_KEY/SECRET`, `chmod 600`.
3. `~/liq-collector/correr_bot_real.sh estado` — debe mostrar entorno mainnet.
4. **Arranca en PAPER**: no manda ninguna orden real. Para operar de verdad:
   `~/liq-collector/correr_bot_real.sh modo A LIVE`
5. Instalar los crons de `crontab-bot-real.txt`.

Reanudar tras un kill switch: `~/liq-collector/correr_bot_real.sh reanudar-seguro` (primero cruza las posiciones con Bybit —huérfanas o sin stop— y comprueba que se pueda leer el saldo; el `reanudar` a secas levanta el freno sin ningún chequeo). El botón del panel apunta al demo, no sirve acá.

## Guardas del script (`correr_bot_real.sh` se niega a arrancar si…)
- `~/liq-real/.env` tiene CRLF, define `LIQ_DATA_DIR`/`LIQ_ENV_FILE`, o `BYBIT_ENV` no es exactamente `mainnet`.
- `BOT_MODO_DEFECTO` está y no es PAPER ni OFF (el paso a LIVE es siempre explícito).
- `alertas.env` (compartido con el demo y cargado después del `.env`) define algo que no sea `LIQ_TELEGRAM_*`.

## Quién puede ver el estado
`/api/bot-real-status.json` incluye saldo, composición de la billetera y las órdenes vivas. nginx lo sirve **sólo a loopback y redes privadas** (10/8, 172.16/12, 192.168/16): desde cualquier otra IP da 403. No exponer el puerto 80 de la VM a Internet sin revisar esto.
