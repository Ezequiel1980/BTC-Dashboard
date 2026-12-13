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
| Riesgo por operación | 55 USD fijos | 0,111 % del saldo en USDT (`BOT_RIESGO_PCT_CAPITAL`) |

## Poner en marcha (lo hace Ezequiel; yo no manejo claves)
1. En Bybit: subcuenta, API key sólo con "Contract - Orders & Positions" (sin retiros), IP de la VM en la lista.
2. `cp deploy/bot_real/env.example ~/liq-real/.env`, completar `BYBIT_API_KEY/SECRET`, `chmod 600`.
3. `~/liq-collector/correr_bot_real.sh estado` — debe mostrar entorno mainnet.
4. **Arranca en PAPER**: no manda ninguna orden real. Para operar de verdad:
   `~/liq-collector/correr_bot_real.sh modo A LIVE`
5. Instalar los crons de `crontab-bot-real.txt`.

Reanudar tras un kill switch: `~/liq-collector/correr_bot_real.sh reanudar` (el botón del panel apunta al demo).
