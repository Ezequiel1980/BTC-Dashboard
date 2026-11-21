# Liquidation Pools Collector + Dashboard

Sistema completo para recolectar y visualizar pools de liquidación de BTC/USDT en Binance Perpetuals.

## 📋 Contenido

```
liquidation-pools/
├── collector.py          # Cron cada 15 min: recolecta OI, calcula pools
├── liq_listener.py       # Daemon systemd: WebSocket forceOrder en tiempo real
├── signal_tracker.py     # Cron cada 15 min (después de collector.py): paper trading
├── backtest.py           # Event study offline sobre 30 días de histórico real
├── cron_setup.sh         # Instalador del backend (cron + systemd)
├── check_streams.py      # ¿Qué streams de Binance entregan datos acá?
├── requirements.txt      # Dependencias Python
├── web/                  # Dashboard (Vite + React + Tailwind)
│   ├── src/components/
│   │   ├── LiquidationMap.jsx    # Contenedor: datos, controles, paneles
│   │   ├── LiquidationChart.jsx  # Velas + heatmap (lightweight-charts)
│   │   └── StrategyPanel.jsx     # Scorecard + paper trading + cascadas
│   ├── src/hooks/usePaperTrades.js
│   ├── src/lib/
│   │   ├── binance.js            # Klines directo del browser
│   │   ├── heatmapPrimitive.js   # El overlay sobre el chart
│   │   └── heatColor.js          # Rampa de color
│   ├── dev-data/         # Snapshot para trabajar sin la VM
│   └── dist/             # Build; es lo que sirve nginx
└── deploy/
    ├── nginx-liq-terminal.conf
    ├── logrotate-liq.conf
    └── deploy.sh         # Build + rsync + nginx + logrotate, todo en uno
```

### Dos procesos, a propósito

Un cron job no puede mantener abierta una conexión WebSocket entre corridas.
Por eso el sistema son dos procesos:

| | `collector.py` | `liq_listener.py` |
|---|---|---|
| Cómo corre | cron, cada 15 min | systemd, siempre |
| Qué hace | OI → pools proyectados | WebSocket → liquidaciones reales |
| Escribe | `liq_levels.json`, `liq_state.json` | `liq_events.jsonl` |

El collector lee `liq_events.jsonl` al armar su output, así que el JSON final
combina los pools inferidos con las liquidaciones efectivamente ejecutadas.

---

## 🔧 Instalación

### Paso 1: Dependencias locales (dev)

```bash
cd ~/liquidation-pools
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Paso 2: Prueba local

```bash
python3 collector.py
```

Esto genera `~/liq-collector/liq_levels.json` con la estructura de pools.

### Paso 3: Deploy a openclaw-vm2

```bash
ssh user@openclaw-vm2 'bash -s' < cron_setup.sh
```

Esto:
- Crea `~/liq-collector/` en la VM
- Copia `collector.py`
- Instala dependencias en virtualenv
- Configura cron job para ejecutar cada 15 minutos

### Paso 4: El dashboard

Desarrollo local (usa el snapshot de `web/dev-data/`, no necesita la VM):

```bash
cd web
npm install
npm run dev            # http://localhost:5173
```

Para trabajar contra los datos reales de la VM en vez del snapshot:

```bash
VITE_API_TARGET=http://openclaw-vm2 npm run dev
```

Para refrescar el snapshot de desarrollo:

```bash
LIQ_DATA_DIR=./tmp python collector.py
cp tmp/liq_levels.json web/dev-data/liq-levels.json
```

### Paso 5: Publicar el dashboard

```bash
bash deploy/deploy.sh
```

Buildea, sube `web/dist` a `/var/www/liq-terminal`, instala la config de nginx,
ajusta los permisos que nginx necesita para leer el JSON del collector, y
verifica que `/` y `/api/liq-levels.json` respondan 200.

```bash
bash deploy/deploy.sh --web-only    # sólo el front, sin tocar nginx
bash deploy/deploy.sh --nginx       # forzar reinstalación de la config
VM_HOST=otra-vm bash deploy/deploy.sh
```

En el primer deploy además instala `logrotate` para los logs y habilita
`loginctl enable-linger`, sin el cual el listener no sobrevive un reboot
(los servicios `systemd --user` se apagan al cerrar sesión).

### HTTPS

Si tenés un dominio apuntando a la VM:

```bash
ssh user@openclaw-vm2 'sudo apt install -y certbot python3-certbot-nginx'
ssh user@openclaw-vm2 'sudo certbot --nginx -d tu-dominio.com'
```

certbot edita la config de nginx y deja la renovación automática andando.

---

## 🧮 Lógica de Pools de Liquidación

### Concepto General

Cuando un trader abre una posición apalancada en Binance, hay un precio específico donde su posición es liquidada. Este script **estima dónde estos precios se concentran** y **cuánto volumen hay en cada zona**.

### Fórmula de Liquidación

Para una posición LONG con apalancamiento **L** y precio de entrada **E**:

```
Precio de Liquidación = E × (1 - 1/L ± Safety Margin)
```

**Ejemplos concretos:**

| Leverage | Fórmula | Caída % | Ejemplo (E=$70,000) |
|----------|---------|---------|---------------------|
| x3  | 1 - 1/3 + 0.005 = 0.6717 | 32.8% | $47,020 |
| x5  | 1 - 1/5 + 0.005 = 0.8050 | 19.5% | $56,350 |
| x10 | 1 - 1/10 + 0.005 = 0.9050 | 9.5% | $63,350 |
| x25 | 1 - 1/25 + 0.005 = 0.9600 | 4.0% | $67,200 |

**Intuición:**
- Mayor apalancamiento → liquidación más cercana
- Menor apalancamiento → más margen antes de liquidar
- El margen de 0.5% (50 bps) es conservador (incluye fees, slippage)

### Algoritmo Paso a Paso

```
1. Fetch OI histórico + klines 4h (30 días) + funding rate
   ↓
2. ΔOI por vela = posiciones NUEVAS (el OI total no dice a qué precio entraron)
   ↓
3. Filtra aperturas significativas (percentil 70 de ΔOI)
   ↓
4. Precio de entrada = hlc3 de la vela
   ↓
5. Separa longs/shorts según el funding rate, reparte por apalancamiento
   ↓
6. Para cada cohorte: liq = E × (1 - 1/L + 0.005) long
                      liq = E × (1 + 1/L - 0.005) short
   ↓
7. Merge con el estado acumulado (dedup por cohorte + lápidas)
   ↓
8. Limpia: cruzadas (precio ya las liquidó) y evaporadas (decay < 1%)
   ↓
9. Agrupa en buckets de $250 aplicando decay 0.5^(edad/7d)
   ↓
10. Output: pools actuales + heatmap precio×tiempo + liquidaciones reales
```

Detalle completo en [LIQUIDATION_LOGIC_EXPLAINED.md](LIQUIDATION_LOGIC_EXPLAINED.md).

### Ejemplo de Salida JSON

Ver [EXAMPLE_OUTPUT.json](EXAMPLE_OUTPUT.json) (generado por una corrida real).

```json
{
  "timestamp": "2026-08-22T05:39:28Z",
  "price": 77210.40,
  "pools": {
    "x10": [
      {"price": 56875.00, "volume": 460.12, "side": "long"},
      {"price": 84875.00, "volume": 112.04, "side": "short"}
    ],
    "x3": [...], "x5": [...], "x25": [...]
  },
  "heatmap": {
    "times":  ["2026-08-17T08:00:00Z", "..."],   // 30 velas de 4h
    "prices": [58290.0, "..."],                  // 50 niveles
    "bucket": 750,
    "z_by_leverage": {
      "x10": {
        "long":  [[/* z[precio][tiempo] */]],
        "short": [[/* idem */]]
      }
    },
    "ohlc": [{"t": "...", "o": 0, "h": 0, "l": 0, "c": 0}]
  },
  "liquidations_executed": [
    {"price": 77120.50, "quantity": 0.412,
     "timestamp": "2026-08-22T04:12:08Z", "side": "SELL"}
  ],
  "stale": false,
  "metadata": {
    "leverage_levels": [3, 5, 10, 25],
    "safety_margin_bps": 50,
    "decay_half_life_days": 7,
    "funding_rate": 0.00008732,
    "long_share": 0.6697,
    "long_share_source": "position_ratio",
    "price_bucket": 1050,
    "price_range": 0.7,
    "atr_4h": 1735.4,
    "magnet": {"score": -0.3777, "pull_up": 62.28, "pull_down": 137.9},
    "scorecard": {
      "n": 0, "hit_rate": null, "pending": 5,
      "criterion": "mfe_before_mae", "target": 0.005, "horizon_hours": 24,
      "base_rate": null, "base_rate_by_side": {"long": 0.4913, "short": 0.3064}
    },
    "cascade": {
      "up":   {"depth": 1, "swept": [{"price": 80275, "volume": 152.5, "side": "short"}], "cumulative_volume": 152.5, "reach_pct": 0.0003},
      "down": {"depth": 1, "swept": [{"price": 74575, "volume": 309.6, "side": "long"}],  "cumulative_volume": 309.6, "reach_pct": 0.0004}
    },
    "active_cohorts": 117
  }
}
```

`side` distingue los dos pools: `long` liquida por debajo del precio, `short`
por encima. `stale: true` indica que Binance no respondió y se está sirviendo
el último estado conocido.

`long_share` sale del ratio real de posicionamiento de Binance
(`long_share_source: "position_ratio"`); si ese endpoint falla, cae a un
estimado por funding rate (`"funding_fallback"`) — nunca es ambiguo cuál se
usó. `price_bucket` y `price_range` no son fijos: se derivan del `atr_4h` de cada
corrida (sección "Buckets y rango adaptativos" en
[LIQUIDATION_LOGIC_EXPLAINED.md](LIQUIDATION_LOGIC_EXPLAINED.md)), así que
van a variar entre corridas según la volatilidad del momento.
`magnet.score` pondera cada pool por volumen y cercanía (no sólo volumen como
el desbalance simple de "Presión" en el dashboard) — positivo tira hacia
arriba, negativo hacia abajo.

---

## 📊 Visualización (React Component)

`web/src/components/LiquidationMap.jsx` renderiza:

### 1. **Chart principal** (`lightweight-charts`, la librería de TradingView)
- **Velas** de BTC/USDT, traídas directo de Binance por el browser
- **Heatmap de pools superpuesto**, dibujado debajo de las velas
- **Eje X:** tiempo · **Eje Y:** precio · **Color:** liquidez acumulada y viva
- Crosshair, pan y zoom nativos; el heatmap sigue la escala
- Timeframe 1H / 4H / 1D — las celdas del heatmap siempre miden 4h

El overlay es un *series primitive*: lightweight-charts da el canvas y las
funciones de conversión precio→pixel y tiempo→pixel, y el heatmap se dibuja
con esas mismas conversiones. Por eso queda pegado al pan y al zoom sin
código de sincronización. Detalle en `web/src/lib/heatmapPrimitive.js`.

### 2. **Tiempo real** (WebSocket de Binance, directo al browser)
- Precio latiendo, con la última vela extendiéndose en vivo
- Liquidaciones ejecutadas: flecha en el chart y destello en el nivel
- Indicador de conexión, con reconexión automática y backoff
- `?demo=1` en la URL inventa liquidaciones, para ver cómo se comporta

### 3. **Perfil de liquidez y controles**
- Histograma horizontal contra el eje de precio: el largo de cada barra es el
  volumen de ese nivel. Va como primitive del chart y no como panel HTML, así
  comparte la escala y no se desalinea al hacer zoom
- Filtros de apalancamiento (x3/x5/x10/x25) y de lado (longs/shorts/ambos),
  que afectan tanto al heatmap como al perfil
- Barra de lectura rápida: liquidez arriba vs abajo, presión (desbalance
  simple), **imán** (desbalance ponderado por distancia — ver más abajo),
  nivel más cercano, % de longs (dato real de Binance) y cohortes activas
- Aviso si el JSON lleva más de 35 min sin actualizarse (el collector murió)

### 4. **Señal cuantitativa** (backend, sin UI propia todavía)
- `long_share` sale de datos reales de posicionamiento de Binance
  (`topLongShortPositionRatio`), no de una inferencia por funding rate
- Buckets y rango del mapa se adaptan al ATR(14, 4h) de cada corrida en vez
  de usar $250/±40% fijos — más resolución en calma, más alcance en volatilidad
- `magnet.score`: pondera cada pool por volumen **y** cercanía (modelo de
  gravedad), a diferencia del desbalance simple que trata igual un pool a
  2% que uno a 25%
- `metadata.scorecard`: rolling de las últimas 50 evaluaciones de "¿el
  barrido de un nivel mayor terminó revirtiendo, o no?" — la única métrica
  del sistema que se compara contra lo que el precio hizo después

---

## 📐 ¿Esto tiene edge? — `backtest.py`

Antes de creerle al mapa, la pregunta obligada: ¿los barridos de niveles
mayores (P80+ de volumen) anticipan reversiones, o es una linda historia sin
sustento? `backtest.py` reconstruye los pools de los últimos 30 días (el
máximo que da Binance) con la misma lógica del collector, detecta cada
barrido confirmado, y mide qué pasó después — retorno por horizonte, tasa de
acierto, por apalancamiento y lado.

```bash
python3 backtest.py
python3 backtest.py --confirm-within 3 --reversal-target 0.005 --csv eventos.csv
```

**No es** un simulador de trades con stops/targets — es un event study. Eso
es el `metadata.scorecard` del collector, corriendo en vivo con datos reales
en vez de histórico reconstruido (ver la sección de scorecard en
[LIQUIDATION_LOGIC_EXPLAINED.md](LIQUIDATION_LOGIC_EXPLAINED.md)).

Con 30 días de historia la muestra es chica — de un puñado de eventos, varios
suelen ser el mismo movimiento de mercado cruzando niveles de distintos
apalancamientos al mismo tiempo (no observaciones independientes). El script
lo señala explícitamente en la salida. Es una primera mirada, no evidencia
estadística — no arriesgar capital con esto solo.

**Qué dice hoy: no se detecta edge.** Con el criterio actual (¿la reversión
llegó antes que el movimiento en contra?), 0 de 7 eventos ganaron la carrera,
contra una tasa base de 33% medida sobre el mismo histórico. Con n=7 eso no
prueba que la estrategia no sirva — pero desde luego no prueba que sirva.

Vale contar cómo cambió, porque es la parte que más fácil se lee mal: una
versión anterior reportaba 57% de acierto "por encima del breakeven a 2R" y
parecía prometedor. Ese número estaba mal por dos motivos. Medía la excursión
máxima favorable, sin mirar si el stop se habría tocado antes; y la comparaba
contra el breakeven de un trade con stop, que es otra cosa. Contra la tasa
base real de ese criterio (~76%), aquel 57% ya estaba *por debajo* del azar.
La conclusión favorable era un artefacto del benchmark equivocado.

---

## 🧪 Paper trading — `signal_tracker.py`

Corre encadenado con `collector.py` en el mismo cron (`&&`, así siempre lee
el JSON recién escrito, nunca uno de un ciclo atrás). Evalúa en cada corrida
si se cumplen las condiciones de alguno de los dos setups de la estrategia y,
si es así, abre una posición **virtual** — sin capital real, todo en R
(múltiplos de riesgo), la unidad estándar para medir si una estrategia tiene
edge antes de arriesgar dinero.

- **Setup A** (Deriva al imán): desbalance fuerte + imán en la misma
  dirección + pool mayor a 1,5–4%. Entra en la dirección del imán, sale
  0,3% antes del pool, stop a 1×ATR, vence a las 48h.
- **Setup B** (Reversión post-barrido): usa `new_major_sweeps` que publica
  `collector.py` en cada corrida como disparador — un barrido de nivel mayor
  entra en una ventana de confirmación de 12h; si el precio cierra de vuelta
  del lado original, abre la reversión. T1 = origen del impulso (cierra la
  mitad), T2 = pool mayor más cercano del lado opuesto, y vence a las 48h
  igual que el A (sin ese vencimiento, un trade cuyo T2 quedó en `None` sólo
  podía cerrar por stop, y bloqueaba el único slot de Setup B para siempre).

Setup B entra con la mitad del tamaño de Setup A, y ese peso se aplica de
verdad sobre expectativa, R acumulado y drawdown. El win rate va sin
ponderar a propósito: es la frecuencia de aciertos de la regla, y esa
pregunta no depende de con cuánto tamaño se entró.

Simplificación deliberada: como máximo una posición abierta por setup a la
vez — la pregunta que este script responde es si las *reglas* tienen edge,
no cómo dimensionar una cartera con posiciones superpuestas.

```bash
python3 signal_tracker.py            # una corrida (lo llama el cron)
python3 signal_tracker.py --dry-run  # muestra qué haría, no guarda estado
```

Salida en `paper_trades.json`: `stats.n` (trades cerrados), `win_rate`,
`expectancy_r`, `max_drawdown_r`, posiciones abiertas y las últimas 20
cerradas. Como el scorecard, arranca en `n=0` — necesita tiempo real
corriendo para decir algo. La aritmética de R parcial en Setup B (T1 cierra
la mitad, el resto sigue a T2 o al stop) está cubierta con 12 casos
sintéticos antes de confiar en el mecanismo con datos reales — incluido un
caso límite real que apareció recién al testear: si la confirmación tarda,
el precio puede recuperar tanto que el T1 calculado queda del lado
equivocado de la entrada. Se descarta ese target en vez de abrir un trade
con un objetivo ya superado.

Todo esto se ve en el dashboard, sección "Paper trading (setups A/B)" —
trades, tasa de acierto, expectativa en R, drawdown máximo, posiciones
abiertas y el historial reciente.

---

## 💥 Simulador de cascadas — y por qué NO hay confluencia con order book

La confluencia con el order book real de Binance (mejora planeada
originalmente) se descartó **después de medirla, no antes de intentarla**:
el endpoint de profundidad sólo cubre ±0,37% alrededor del precio con el
máximo de 1000 niveles por lado, y los pools mayores viven a 1,5%–60% de
distancia. Construirla hubiera dado "sin datos" siempre — una señal que
nunca dispara es peor que no tenerla, porque parece que funciona.

En su lugar, `collector.py` corre un **simulador de cascadas**: si se barre
el pool más cercano, ¿el impacto de precio de ese volumen alcanza al
siguiente? Usa el modelo de impacto de raíz cuadrada (Kyle/Almgren-Chriss),
el estándar cuando no hay order book profundo real — sólo necesita
volatilidad y volumen diario, ambos ya disponibles en las velas.

`metadata.cascade.up` / `.down` en el output: `depth` (niveles en la
cadena), `swept` (cuáles), `cumulative_volume`, `reach_pct`. El coeficiente
de impacto es de la literatura, **no calibrado contra este mercado** —
igual que los pesos de apalancamiento, es la parte más débil del modelo.
Detalle y verificación en
[LIQUIDATION_LOGIC_EXPLAINED.md](LIQUIDATION_LOGIC_EXPLAINED.md).

---

## ⚠️ Streams de Binance que se quedan mudos

Hay un modo de falla que cuesta caro descubrir: **algunos streams aceptan la
conexión, responden OK al SUBSCRIBE, y después no mandan un solo mensaje**.
Sin error, sin cierre. El síntoma se parece a "el mercado está tranquilo".

Desde la red donde se desarrolló esto:

| stream | entrega |
|---|---|
| `@trade` | ✅ |
| `@depth5@100ms` | ✅ |
| `@aggTrade` | ❌ mudo |
| `@markPrice@1s` | ❌ mudo |
| `@kline_1m` | ❌ mudo |
| `@forceOrder` | ❌ mudo |

Por eso el front usa `@trade` y no `@aggTrade`. Y por eso importa verificar
esto **en la VM** antes de confiar en `liq_listener.py`: si `forceOrder` está
mudo ahí, el daemon corre para siempre sin capturar nada.

```bash
python3 check_streams.py 60
```

La prueba clave es `markPrice@1s`: emite exactamente un mensaje por segundo
por diseño. Si da 0, el problema es la red, no el mercado. `liq_listener.py`
también avisa en su log si pasa media hora sin recibir nada.

### 2. **Tarjetas de Leverage**
Para cada apalancamiento muestra:
- Total volumen
- Volumen arriba del precio actual
- Volumen abajo del precio actual
- Nivel más cercano y distancia

### 3. **Recent Liquidations**
Muestra liquidaciones ejecutadas en tiempo real (si WebSocket está activo)

---

## ⚙️ Parámetros Configurables

En `collector.py`, al inicio:

```python
LEVERAGE_LEVELS = [3, 5, 10, 25]      # Qué apalancamientos monitorear
SAFETY_MARGIN = 0.005                 # 50 bps margen de liquidación
DECAY_HALF_LIFE_DAYS = 7              # Decay exponencial de volumen antiguo
OI_PERCENTILE = 70                    # Solo usar OI en percentil 70+
```

**Ajustes según caso de uso:**

- **Mayor SAFETY_MARGIN** → niveles más conservadores
- **Mayor DECAY_HALF_LIFE** → mantiene más historia de volumen
- **Mayor OI_PERCENTILE** → solo enfoca en OI muy alto (más picos fuertes)

---

## 🔄 Cron Job Details

El script se ejecuta cada 15 minutos:

```bash
*/15 * * * * cd ~/liq-collector && ~/liq-collector/venv/bin/python3 collector.py >> ~/liq-collector/collector.log 2>&1
```

### Archivos Generados

| Archivo | Propósito | Refresh |
|---------|-----------|---------|
| `liq_levels.json` | Output principal (consumed by React) | 15 min |
| `liq_cache.json` | Backup para recuperación si API falla | 15 min |
| `collector.log` | Logs de ejecución | 15 min (append) |

### Monitoreo

```bash
# Ver logs en tiempo real
tail -f ~/liq-collector/collector.log

# Último output
cat ~/liq-collector/liq_levels.json | jq '.'

# Estadísticas
grep "\[OK\] Ciclo completado" ~/liq-collector/collector.log | wc -l
```

---

## 🐛 Troubleshooting

### Problema: API Binance retorna 400 Bad Request

**Solución:** Verifica que el símbolo sea `BTCUSDT` (perpetuals, no spot)

```python
# En collector.py
SYMBOL = "BTCUSDT"  # ✓ Correcto
# SYMBOL = "BTCUSD"  # ✗ Incorrecto
```

### Problema: WebSocket no conecta

El listener es un proceso aparte y **opcional**: si no corre, el collector
funciona igual y `liquidations_executed` sale vacío (los pools proyectados no
dependen del WebSocket).

```bash
systemctl --user status liq-listener.service
journalctl --user -u liq-listener.service -n 50
```

Si el servicio muere al cerrar sesión SSH, falta habilitar lingering:

```bash
sudo loginctl enable-linger $USER
```

### Problema: `liquidations_executed` siempre vacío

El collector sólo reporta liquidaciones de los últimos 15 min. Primero,
verificá que el listener esté escribiendo:

```bash
wc -l ~/liq-collector/liq_events.jsonl
tail -2 ~/liq-collector/liq_events.jsonl
```

Si el archivo está vacío y el servicio figura activo, el sospechoso es el
stream mudo (ver la sección de arriba), no el daemon:

```bash
cd ~/liq-collector && venv/bin/python3 check_streams.py 60
```

### Problema: los pools crecen sin parar / volumen inflado

Señal de que el estado se corrompió. Borralo y dejá que se reconstruya:

```bash
rm ~/liq-collector/liq_state.json   # se regenera en la próxima corrida
```

### Problema: JSON corrupto o vacío

**Solución:** Revisa los logs:

```bash
tail -30 ~/liq-collector/collector.log
```

Si ves errores de API, el script usa `liq_cache.json` como fallback.

### Problema: Permisos de archivo

```bash
# Arreglar permisos en VM
chmod 755 ~/liq-collector
chmod 644 ~/liq-collector/*.json
chmod 755 ~/liq-collector/venv/bin/python3
```

---

## 📡 API Integration

### Fetch desde React

```jsx
useEffect(() => {
  fetch('/api/liq-levels.json')
    .then(r => r.json())
    .then(data => setData(data))
}, []);
```

### Servir desde Backend (ej. Express)

```javascript
app.get('/api/liq-levels.json', (req, res) => {
  const data = fs.readFileSync(
    path.expanduser('~/liq-collector/liq_levels.json'),
    'utf-8'
  );
  res.json(JSON.parse(data));
});
```

### Subir a Supabase (para persistencia)

```python
# En collector.py, al final:
import supabase

client = supabase.create_client(SUPABASE_URL, SUPABASE_KEY)
client.table('liquidation_levels').insert(output).execute()
```

---

## 📈 Performance Notes

- **API Rate Limit:** Binance permite 1200 req/min. Este script usa ~10 req por ciclo → 0.7% del límite
- **WebSocket (forceOrder):** Consume ~10KB/min de bandwidth
- **JSON Size:** ~50KB por update
- **Computation:** ~2-3 segundos por ciclo

---

## 🚀 Production Checklist

- [ ] Verificar que `cron_setup.sh` se ejecuta sin errores
- [ ] Confirmar que `liq_levels.json` se actualiza cada 15 min
- [ ] Probar React component con datos reales
- [ ] Configurar logs rotation (evitar que `collector.log` crezca infinito)
- [ ] Agregar alertas si JSON no se actualiza en >30 min
- [ ] Backupear `liq_cache.json` regularmente
- [ ] Monitorear uso de CPU/memoria en VM

### Log Rotation (crontab)

```bash
# Cada domingo a las 2 AM, comprime y borra logs anteriores a 30 días
0 2 * * 0 find ~/liq-collector -name "collector.log*" -mtime +30 -delete
0 2 * * 0 gzip ~/liq-collector/collector.log && mv ~/liq-collector/collector.log.gz ~/liq-collector/collector.log.$(date +\%Y\%m\%d).gz
```

---

## 📝 Licencia

MIT

---

## 🤝 Soporte

Para issues o preguntas:
1. Revisa `collector.log` para errores
2. Verifica que Binance API esté disponible
3. Confirma conectividad SSH a openclaw-vm2
4. Revisa la sección de Troubleshooting arriba

¡Happy liquidation hunting! 🚀
