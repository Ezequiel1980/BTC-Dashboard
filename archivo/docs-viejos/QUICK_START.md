# Quick Start - Liquidation Pools Collector

**Resumen ejecutivo: qué hay, cómo usarlo, y cuándo.**

---

## 📦 Archivos Generados

```
liquidation-pools/
│
├── 🐍 CORE (Python Backend)
│   ├── collector.py              ← Recolecta OI, calcula pools, monitorea liq
│   ├── requirements.txt          ← Dependencias Python
│   └── cron_setup.sh             ← Script de instalación en VM
│
├── ⚛️ FRONTEND (web/)
│   ├── src/components/LiquidationChart.jsx ← Velas + heatmap (TradingView)
│   ├── src/components/LiquidationMap.jsx   ← Contenedor y paneles
│   ├── src/lib/heatmapPrimitive.js        ← El overlay sobre el chart
│   ├── src/App.jsx               ← Ya cablea el componente
│   ├── dev-data/                 ← Snapshot para trabajar sin la VM
│   └── package.json              ← Vite + React + Tailwind
│
├── 🚀 DEPLOY (deploy/)
│   ├── nginx-liq-terminal.conf   ← Sirve el build y el JSON
│   └── deploy.sh                 ← Build + rsync + nginx en un comando
│
├── 📚 DOCUMENTACIÓN
│   ├── README.md                 ← Overview + setup
│   ├── LIQUIDATION_LOGIC_EXPLAINED.md  ← Explicación línea por línea
│   ├── DEPLOY_TO_VM.md          ← Cómo deployar a openclaw-vm2
│   ├── REACT_INTEGRATION.md     ← Cómo integrar React component
│   └── QUICK_START.md           ← Este archivo
```

---

## 🚀 Inicio Rápido (5 minutos)

### 1. Clon o descarga los archivos

```bash
git clone <repo> ~/liquidation-pools
cd ~/liquidation-pools
```

### 2. Prueba local (dev)

```bash
# Setup
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Ejecuta una vez
python3 collector.py

# Verifica output
cat ~/liq-collector/liq_levels.json | jq '.'
```

Deberías ver JSON con estructura de pools. ✓

### 3. Deploy a VM

```bash
scp {collector.py,requirements.txt,cron_setup.sh} user@openclaw-vm2:~/
ssh user@openclaw-vm2 'bash ~/cron_setup.sh'
```

Espera mensaje "✓ Instalación completada". ✓

### 4. Levanta el dashboard

```bash
cd web
npm install
npm run dev          # http://localhost:5173
```

Usa el snapshot de `web/dev-data/`, así que anda sin la VM. Deberías ver el
heatmap con datos reales. ✓

### 5. Publicalo

```bash
bash deploy/deploy.sh
```

Build, rsync a `/var/www/liq-terminal`, config de nginx y verificación, todo
en un comando. Queda en `http://openclaw-vm2/`. ✓

---

## 📖 Lectura Recomendada (por rol)

### Si eres **Data Engineer** 👨‍💻

1. Empieza por [LIQUIDATION_LOGIC_EXPLAINED.md](LIQUIDATION_LOGIC_EXPLAINED.md)
   - Entiende la fórmula de liquidación
   - Entiende cómo se estiman precios de entrada
   - Entiende cómo se agregan pools

2. Luego lee `collector.py` línea por línea
   - Sección "LÓGICA DE POOLS" es lo importante
   - Resto es networking + caching

3. Modifica según necesites:
   - LEVERAGE_LEVELS, SAFETY_MARGIN, OI_PERCENTILE
   - Agregar decay exponencial
   - Conectar a base de datos

### Si eres **Frontend Developer** 🎨

1. Empieza por [REACT_INTEGRATION.md](REACT_INTEGRATION.md)
   - Cómo integrar el componente
   - Dónde obtener datos
   - Cómo personalizar estilos

2. Entiende la estructura JSON (`collector.py` línea 400-420)

3. Modifica web/src/components/LiquidationMap.jsx:
   - Cambiar colores, fonts, layout
   - Agregar más métricas
   - Conectar a WebSocket para updates en vivo

### Si eres **DevOps / SRE** 🔧

1. Empieza por [DEPLOY_TO_VM.md](DEPLOY_TO_VM.md)
   - Cómo instalar en openslaw-vm2
   - Cómo monitorear
   - Cómo debuggear

2. Setup cron job + log rotation

3. Configura alertas:
   - Si JSON no se actualiza en >30 min
   - Si collector.py consume >50% CPU
   - Si API error rate >10%

### Si eres **Quant / Trader** 📊

1. Entiende la fórmula en [LIQUIDATION_LOGIC_EXPLAINED.md](LIQUIDATION_LOGIC_EXPLAINED.md)

2. Interpreta el heatmap:
   - Bandas claras/ámbar = concentración de liquidaciones
   - Zona sin color = no hay pool ahí
   - Arriba del precio = shorts; abajo = longs
   - Línea azul punteada = precio del último ciclo del collector

3. Trading ideas:
   - Long: si volumen x10+ está arriba (baja liquidación)
   - Short: si volumen x3 está abajo (baja liquidación)
   - Nivel de toma de ganancias: donde haya concentración de liquidación

---

## 🔍 Estructura del Código Python

```python
# collector.py  (cron cada 15 min)

1. CONFIGURACIÓN
   - API URLs, apalancamientos, decay, buckets, rutas

2. UTILIDADES
   - fetch_with_retry()                   ← backoff exponencial

3. FETCH BINANCE
   - fetch_open_interest_history()        ← ojo: campo 'sumOpenInterest'
   - fetch_klines()
   - fetch_funding_rate()                 ← ojo: campo 'fundingTime'
   - fetch_long_short_ratio()             ← dato REAL de posicionamiento
   - fetch_current_price()

4. LÓGICA DE POOLS  ← CORE LOGIC AQUÍ
   - calculate_liquidation_price()        ← fórmula central (long y short)
   - long_share_from_funding()            ← FALLBACK si falla el dato real
   - compute_atr()                        ← True Range, 14 velas de 4h
   - adaptive_bucket_and_range()          ← bucket y rango según el ATR
   - build_new_cohorts()                  ← ΔOI → posiciones nuevas
   - decay_weight()                       ← 0.5^(edad/7d)
   - update_extremes()                    ← ¿hasta dónde llegó el precio?
   - prune_cohorts()                      ← limpia cruzadas + lápidas
   - aggregate_pools()                    ← buckets adaptativos
   - magnet_score()                       ← desbalance ponderado por distancia

5. HEATMAP
   - build_heatmap()                      ← matriz precio × tiempo

6. LIQUIDACIONES REALES
   - get_recent_liquidations()            ← lee liq_events.jsonl

7. PERSISTENCIA
   - load_json(), save_json()             ← escritura atómica
   - load_state()                         ← estado acumulado entre corridas

8. MAIN LOOP
   - collect_and_compute()                ← todo junto

# liq_listener.py  (systemd, siempre corriendo)
   - run_forever_with_reconnect()         ← WebSocket forceOrder
   - append_event() / trim_old_events()   ← escribe liq_events.jsonl
```

---

## 📊 JSON Output Explicado

```json
{
  "timestamp": "2026-08-22T12:00:00Z",    ← Cuándo se calculó
  "price": 78500.25,                      ← Precio BTC/USDT en ese momento
  
  "pools": {                              ← DATOS PRINCIPALES
    "x3": [                               ← Apalancamiento 3x
      {
        "price": 52125.00,                ← Precio de liquidación
        "volume": 157.71,                 ← BTC acumulados (ya con decay)
        "side": "long"                    ← long liquida abajo, short arriba
      },
      // ... más niveles
    ],
    "x5": [...],                          ← Similar para otros leverages
    "x10": [...],
    "x25": [...]
  },
  
  "liquidations_executed": [              ← Liquidaciones reales (si WebSocket activo)
    {
      "price": 71200.00,
      "quantity": 2.5,
      "timestamp": "2026-08-22T11:58:30Z",
      "side": "SELL"
    }
  ],
  
  "metadata": {                           ← Parámetros usados (para debugging)
    "leverage_levels": [3, 5, 10, 25],
    "safety_margin_bps": 50,
    "decay_half_life_days": 7,
    "oi_percentile_threshold": 70
  }
}
```

---

## ⚙️ Parámetros Clave (Qué Cambiar)

| Parámetro | Ubicación | Efecto |
|-----------|-----------|--------|
| `LEVERAGE_LEVELS` | `collector.py:15` | Qué apalancamientos mostrar (ej: [3, 5, 10, 25]) |
| `SAFETY_MARGIN` | `collector.py:17` | Margen de seguridad en liq (50 bps = 0.005) |
| `OI_PERCENTILE` | `collector.py:19` | Umbral de OI significativo (70 = top 30%) |
| `DECAY_HALF_LIFE_DAYS` | `collector.py:18` | Media vida de decay (7 días = olvida liq antiguas) |

**Cuando cambiar:**
- **Mayor SAFETY_MARGIN**: Si ves que liquidaciones reales ocurren después de predicción
- **Mayor OI_PERCENTILE**: Si quieres enfocarte en OI muy alto (menos ruido)
- **Menor DECAY_HALF_LIFE**: Si mercado es muy volátil (olvida historial rápido)

---

## 🧪 Testing & Validation

### Prueba 1: ¿El JSON está bien formado?

```bash
python3 -c "import json; json.load(open('/home/user/liq-collector/liq_levels.json'))" && echo "✓ JSON válido"
```

### Prueba 2: ¿El precio es realista?

```bash
jq '.price' ~/liq-collector/liq_levels.json
# Debe estar ±5% del precio actual de Binance
```

### Prueba 3: ¿Los pools tienen volumen?

```bash
jq '.pools.x5 | length' ~/liq-collector/liq_levels.json
# Debe ser > 0
```

### Prueba 4: ¿Hubo liquidaciones reales?

```bash
jq '.liquidations_executed | length' ~/liq-collector/liq_levels.json
# Si WebSocket está activo, debe ser > 0
```

### Prueba 5: ¿El cron job corre?

```bash
grep "\[OK\] Ciclo completado" ~/liq-collector/collector.log | wc -l
# Debe tener múltiples líneas si lleva corriendo horas
```

---

## 🚨 Errores Comunes

| Error | Causa | Solución |
|-------|-------|----------|
| `ModuleNotFoundError: requests` | Deps no instaladas | `pip install -r requirements.txt` |
| `API Error 429 Too Many Requests` | Rate limit de Binance | Script reintenta automáticamente |
| `liq_levels.json vacío` | Falla en fetch | Ver `collector.log`, verifica conexión a Binance |
| `Cron job no ejecuta` | No registrado en crontab | `crontab -e` y agregar línea |
| `React component no carga datos` | Ruta JSON incorrecta | Verificar endpoint en `fetch()` |

---

## 📈 Métrica: ¿Está funcionando bien?

Cada 15 minutos deberías ver:

✓ `liq_levels.json` actualizado (timestamp ≤ 15 min atrás) y `stale: false`
✓ `price` dentro de ±0.5% del precio actual de Binance
✓ `pools` con elementos para los 4 leverages, y con **ambos** `side`
✓ Volumen acumulado > 100 BTC (mínimo)
✓ Niveles de liquidación en rango ±40% del precio actual
  (x3 liquida a −33%: con ±20% ese pool saldría siempre vacío)
✓ `metadata.active_cohorts` estable, no creciendo sin techo cada corrida

Si no ves esto, revisa `collector.log`:
```bash
tail -50 ~/liq-collector/collector.log | grep -i error
```

---

## 🎯 Próximos Pasos (Roadmap)

### Fase 1: MVP (✓ Hecho)
- [x] Collector que calcula pools cada 15 min
- [x] Longs y shorts separados vía funding rate
- [x] Acumulación entre corridas + decay + limpieza por cruce
- [x] Heatmap precio × tiempo (30 velas de 4h)
- [x] WebSocket forceOrder como daemon systemd
- [x] React component que visualiza heatmap
- [x] Deploy a VM con cron job

### Fase 2: Mejoras (TODO)
- [ ] Supabase para persistencia histórica
- [ ] Machine learning para predecir liquidaciones futuras
- [ ] Alertas (Telegram/Discord) cuando vol concentrado cambia

### Fase 3: Producción (TODO)
- [ ] Dashboard multi-símbolo (BTC, ETH, SOL)
- [ ] Análisis de correlación entre pools
- [ ] Backtesting de estrategias de trading basadas en liq

---

## 💬 FAQ

**P: ¿Por qué 15 minutos de intervalo?**
A: Es el sweet spot entre freshness y rate limits de Binance. Puedes cambiar a 10 min si quieres.

**P: ¿Puedo usar esto para trading automático?**
A: Sí, pero necesitas conectar liquidaciones reales (WebSocket) para validar. Las predicciones no son 100% precisas.

**P: ¿Funciona para otros símbolos (ETH, SOL)?**
A: Sí, cambia `SYMBOL = "BTCUSDT"` a `SYMBOL = "ETHUSDT"` en `collector.py`. Requiere cambio mínimo.

**P: ¿Cuánta memoria/CPU usa?**
A: ~50MB RAM, <1% CPU por ejecución. Muy ligero.

**P: ¿Qué pasa si Binance API falla?**
A: Script cachea último estado en `liq_cache.json` y retorna eso. Sin pérdida de datos.

---

## 📞 Soporte

1. Revisa `collector.log` para errores
2. Verifica que Binance API está UP: `curl https://fapi.binance.com/fapi/v1/ticker/price?symbol=BTCUSDT`
3. Revisa la sección de Troubleshooting en [DEPLOY_TO_VM.md](DEPLOY_TO_VM.md)
4. Si nada funciona, comienza por [LIQUIDATION_LOGIC_EXPLAINED.md](LIQUIDATION_LOGIC_EXPLAINED.md) y valida lógica manualmente

---

**¡Listo! Ahora sigue el path según tu rol. 🚀**

**Data Engineer?** → [LIQUIDATION_LOGIC_EXPLAINED.md](LIQUIDATION_LOGIC_EXPLAINED.md)
**Frontend Dev?** → [REACT_INTEGRATION.md](REACT_INTEGRATION.md)
**DevOps?** → [DEPLOY_TO_VM.md](DEPLOY_TO_VM.md)
**Trader?** → Lee README.md y usa el dashboard 📊
