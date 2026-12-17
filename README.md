# Liquidation Terminal

Mapa de liquidaciones de criptomonedas (inferido del interés abierto de Binance), un bot que opera señales derivadas de ese mapa (instancia demo en
Bybit **demo** e instancia paralela con cuenta real en Bitunix, `/bot-real/`), y las herramientas alrededor: seguimiento de ballenas de Hyperliquid, diario de operaciones, contexto de mercado e
investigación con validación estadística. Corre en una VM (`openclaw-vm2`, Multipass) detrás de nginx.

> Este README es solo la puerta de entrada. Lo que está medido y decidido vive en [docs/](docs/): empezá por
> [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md), sobre todo su sección **"Dónde tocar qué"**.

## Qué hay

| Parte | Qué es | Dónde |
|---|---|---|
| **Mapa** (`/`) | Pools de liquidación por eventos (5m/15m/1h/4h/1D) y el mapa largo de 365 días; perfil, dibujo, filtro de antigüedad | [web/](web/), modelo en `liq_pools_eventos*.py`, `mapa_largo_*.py` |
| **LIQ-Bot** (`/bot/`) | Señales A/B y ejecución en Bybit demo (BTC y ETH); sombras sin dinero para otros símbolos y estrategias | `execution/`, `signals/`, [docs/BOT.md](docs/BOT.md) |
| **Smart Money** (`/smart-money/`) | Libro de órdenes, Whale Tracker de Hyperliquid, flujos on-chain, capitalizaciones y rescates de stablecoins | [hyperliquid-whale-tracker/](hyperliquid-whale-tracker/), `flujos_colector.py`, `capitalizaciones_colector.py` |
| **Contexto** (`/contexto/`) | Ciclo de BTC, macro, ETF | `btc_cycle/`, `informe/` |
| **Journal** (`/journal/`) | Diario de operaciones: Bitunix, y los trades del bot en dos cuentas (demo real y simulado); calculadora de riesgo | [trading-journal/](trading-journal/) |
| **Investigación** (`/investigacion/`) | Resultados de los estudios y veredictos | [investigacion/](investigacion/), [docs/INVESTIGACION_ESTRATEGIAS.md](docs/INVESTIGACION_ESTRATEGIAS.md) |

## Cómo está armado el repo

```
vm/         lo que corre en la VM con su misma forma (vm/liq-collector ~ ~/liq-collector, vm/home ~ ~): los colectores y procesos de cron/systemd.
            Es idéntico a la VM (python deploy/desplegar.py). Ver vm/README.md: qué se movió y qué quedó en la raíz, y por qué
raíz        todavía el bot, el modelo del mapa y las sombras (congelados hasta sus veredictos), las librerías compartidas y los estudios
            cerrados (*_test.py, *_estudio.py); la lista de lo que corre en la VM está en deploy/manifiesto.json y deploy/crontab.vm
execution/  el bot: ciclo, órdenes, seguimiento, avisos, kill switch, pausas     signals/  setups, modelo, reglas, sesgo, tamaño
tests/      pytest de producción        qa/       pruebas con navegador y el arnés de identidad del modelo (modelo_identico.py)
web/        front React 19 + Vite (multi-página)      trading-journal/, hyperliquid-whale-tracker/   servicios Docker propios
deploy/     deploy.sh, nginx, logrotate, backups, comparar_vm.py y el estado de la VM (estado_vm/)
investigacion/  código y resultados de los estudios        docs/  documentación        archivo/  lo retirado, con README de motivos
```

## Reglas que valen para todo

- **Bot, motor y sombras congelados** hasta sus veredictos preregistrados (cronograma en [docs/INVESTIGACION_ESTRATEGIAS.md](docs/INVESTIGACION_ESTRATEGIAS.md)). Cambiar una regla del bot exige subir `config_version`.
- **El modelo del mapa es idéntico byte a byte**: toda refactorización se acepta solo si `qa/modelo_identico.py` lo confirma.
- **Lo predictivo se valida con las tres puertas** de `validacion.py` (permutación, PBO contra ruido, stress) y siempre contra la tasa base. Casi nada pasó: ver [docs/VALIDACION_LIQUIDEZ.md](docs/VALIDACION_LIQUIDEZ.md).
- **Telegram es solo del bot**: ninguna otra pieza manda mensajes.
- **Una sola definición de R** (neto de comisiones y deslizamiento) en todos los bots; ver [docs/SIMULADORES.md](docs/SIMULADORES.md).
- **Gráficos nuevos usan `web/src/lib/graficos/` y `components/graficos/` (SerieSvg, Barra)**, no colores a mano: la curva es monótona (no inventa extremos), la animación nunca cambia el dato y se apaga con `prefers-reduced-motion` o el interruptor "Movimiento" de la barra superior. El mapa queda fuera de este sistema.
- Binance comparte IP con el navegador y la VM: todo pedido pasa por `binance_cliente.py` y los crons evitan el minuto 0.

## Desarrollo

```bash
bash verificar.sh            # todo: pytest (1487 + 1 salteado), Journal, Tracker, front (pruebas, build, smoke), sintaxis de .sh
bash verificar.sh rapido     # sin el pytest lento
cd web && npm install && npm run dev      # front local; web/dev-data/ trae los JSON de ejemplo para trabajar sin la VM
```

Python 3.13 (en la VM 3.14); dependencias en [requirements.txt](requirements.txt) (sin pines exactos a propósito, ver su comentario).

## Despliegue

- **Código de la VM, verificado por hash:** `python deploy/desplegar.py` PLANIFICA (compara repo y VM, no cambia nada) y `--aplicar` sube sólo lo que cambió, con backup en `~/deploy-backups/` y verificación del sha256. Se guía por `deploy/manifiesto.json`; bot, motor y sombras están protegidos (`--incluir-protegidos`); `deploy/crontab.vm` es el crontab declarado (`--cron` lo instala con backup).
- **Todo menos Journal y Tracker:** `bash deploy/deploy.sh` (`--web-only` salta nginx; sin `rsync` borra el web root y copia: mejor publicar a un directorio temporal y cambiar). Siempre **verificar el contenido servido, no el 200**: nginx devuelve el `index.html` con 200 para rutas que no existen.
- **Journal y Tracker** se despliegan a mano (`scp` de `app/` y `docker compose up -d --build` en `~/trading-journal` / `~/hyperliquid-whale-tracker`).
- **Qué hay realmente en la VM:** `python deploy/comparar_vm.py` compara hashes contra el repo; el último relevamiento está en [deploy/estado_vm/](deploy/estado_vm/). El crontab de la VM (`ssh openclaw-vm2 crontab -l`) es la lista de procesos vivos.
- Cualquier cron nuevo: backup del crontab, `flock`, diff y verificar que el log escribe.

## Documentación

| Documento | Para qué |
|---|---|
| [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md) | Máquina, rutas, endpoints, procesos, dónde tocar qué |
| [docs/OPERACION.md](docs/OPERACION.md) | Qué corre en la VM, qué está respaldado y qué no, cómo rearmarla, cuánto margen queda |
| [docs/BOT.md](docs/BOT.md) | El bot: señales, sizing, entornos de Bybit, kill switch, portón de LIVE |
| [docs/SIMULADORES.md](docs/SIMULADORES.md) | Qué mide cada simulador (no mezclar sus R) |
| [docs/VALIDACION_LIQUIDEZ.md](docs/VALIDACION_LIQUIDEZ.md) | Qué se midió del modelo de liquidez y qué no |
| [docs/INVESTIGACION_ESTRATEGIAS.md](docs/INVESTIGACION_ESTRATEGIAS.md) | Preregistros, fases y veredictos |
| [docs/LIQUIDATION_LOGIC_EXPLAINED.md](docs/LIQUIDATION_LOGIC_EXPLAINED.md) | Cómo se infiere un pool desde el interés abierto (primera versión del modelo) |
| [docs/PLAN_TD_Y_REESTRUCTURA.md](docs/PLAN_TD_Y_REESTRUCTURA.md) | Plan vigente: funciones a rescatar de TradingDifferent y reestructuración |
| [docs/CHANGELOG.md](docs/CHANGELOG.md) | Historia de cambios |
| [archivo/README.md](archivo/README.md) | Lo retirado y por qué |
