# Archivo: lo retirado del repo y por qué

Movido con `git mv` el 2026-11-21 (la historia de cada archivo se conserva con `git log --follow`). Nada de acá se despliega ni lo importa
código vivo (verificado con grep antes de mover). Para recuperar algo: `git mv archivo/<ruta> <ruta original>`.

| Ruta | Era | Por qué se retiró |
|---|---|---|
| `docs-viejos/README_original.md` | README de la primera etapa (collector + `forceOrder`) | Describía una arquitectura que ya no existe: el stream `@forceOrder` está mudo desde esta red y se usó Supabase/Express como ejemplo. Reemplazado por `README.md`. |
| `docs-viejos/QUICK_START.md` | Resumen de la primera etapa | Obsoleto; lo vigente está en `docs/ARQUITECTURA.md`. |
| `docs-viejos/REACT_INTEGRATION.md` | Guía para integrar el componente `LiquidationMap` | El front ya es un build multi-página de Vite con otro diseño. |
| `docs-viejos/DEPLOY_TO_VM.md` | Guía de deploy de la primera etapa | Reemplazada por `deploy/deploy.sh` y el README. |
| `scripts/cron_setup.sh` | Instalador de crons de la primera etapa | **Peligroso**: reinstalaba `collector.py` y `liq_heatmap.py` sin candado y en los minutos sincronizados (0, 15, 30, 45) que causaron el 418 de Binance. Los crons los instala `deploy.sh` con `flock`. |
| `hyperliquid-monitor/` | Monitor de Hyperliquid (contenedor :8088) | Dado de baja (lo dice el propio `deploy/nginx-liq-terminal.conf`). Su volumen Docker sigue en la VM (`hyperliquid-monitor_hlm-data`). |
| `hyperliquid-paper-trader/` | Paper trader de Hyperliquid (contenedor :8089) | Dado de baja con el monitor; su barrido de 12 combinaciones dio negativo (el score apuntaba a momentum, no a reversión: `investigacion/intentos.jsonl`). Volumen en la VM: `hyperliquid-paper-trader_hlpt-data`. |
| `paginas-viejas/{whales,btc_cycle,informe}_index.html` | Páginas estáticas de un solo archivo | Migradas al front de Vite; `deploy.sh` ya no las sube (pisaban el build nuevo). Quedan como referencia del diseño anterior. |
| `componentes-sin-uso/ChartContainer.jsx` | Contenedor genérico de gráficos de lightweight-charts | Nadie lo importaba (verificado con grep, 2026-12-09); los gráficos usan `web/src/lib/graficos/` y `components/graficos/`. |

No se borraron los volúmenes Docker de la VM: borrarlos es irreversible y no se pidió.
