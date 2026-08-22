# Deploy a openclaw-vm2 - Guía Paso a Paso

Esta guía te lleva a través del deploy del Liquidation Pools Collector a openclaw-vm2.

## 🏗 Arquitectura: dos procesos

- **`liq_listener.py`** — daemon de larga duración (systemd service `liq-listener.service`).
  Mantiene abierta la conexión WebSocket `forceOrder` de Binance y va apendeando
  cada liquidación ejecutada a `liq_events.jsonl`.
- **`collector.py`** — cron job cada 15 min. Calcula los pools de liquidación
  desde OI/klines y lee `liq_events.jsonl` para poblar `liquidations_executed`
  en el output final.

Un cron job no puede mantener un WebSocket abierto entre corridas, por eso
son procesos separados: uno vive siempre, el otro corre y termina.

---

## ⚠️ Antes de empezar: lecciones de un deploy real

Estos tres problemas no se ven hasta que corrés contra la VM de verdad:

1. **Python muy nuevo en la VM (3.13+/3.14) y `requirements.txt` con versiones
   viejas pineadas** → pip intenta compilar numpy/pandas desde source y falla
   con `setuptools.build_meta` no disponible. Ya está resuelto en el repo
   (rangos mínimos sin pin exacto), pero si volvés a pinear versiones exactas,
   verificá que tengan wheel para la versión de Python de la VM.
2. **Scripts editados en Windows con CRLF rompen bash en la VM** (`$'\r':
   command not found`). Si editás `.sh` o `.py` desde Windows, convertí a LF
   antes de subir: `python -c "d=open(f,'rb').read(); open(f,'wb').write(d.replace(b'\r\n',b'\n'))"`.
3. **Git Bash de Windows no trae `rsync`.** `deploy/deploy.sh` ya detecta esto
   y cae a `scp -r` automáticamente — no hace falta instalar nada, pero un
   `scp -r` no borra archivos viejos del deploy anterior como sí hace
   `rsync --delete`. Si un deploy deja assets huérfanos, limpiá `${WEB_ROOT}`
   a mano una vez.

Y algo que no es un bug pero conviene saber: `nginx` **no** viene instalado en
una VM Ubuntu limpia. `deploy.sh` escribe la config pero no instala el
paquete — hacelo antes del primer deploy: `sudo apt install -y nginx`.

## 📋 Pre-requisitos

- [ ] SSH access a openclaw-vm2 (con SSH key)
- [ ] Python 3.10+ en la VM
- [ ] pip y virtualenv disponibles
- [ ] Permiso de write a `~` (home directory)
- [ ] ~500 MB de espacio libre

---

## 🚀 Opción A: Deploy Automático (Recomendado)

Este es el camino más rápido.

### Paso 1: Prepara los archivos

En tu máquina local (donde tiene el repo):

```bash
cd ~/liquidation-pools
ls -la
# Verifica que existan:
# - collector.py
# - liq_listener.py
# - requirements.txt
# - cron_setup.sh
```

### Paso 2: Deploy con SCP

```bash
# Copia todos los archivos a la VM
scp collector.py user@openclaw-vm2:~/
scp liq_listener.py user@openclaw-vm2:~/
scp requirements.txt user@openclaw-vm2:~/
scp cron_setup.sh user@openclaw-vm2:~/

# O todo de una:
scp {collector.py,liq_listener.py,requirements.txt,cron_setup.sh} user@openclaw-vm2:~/
```

### Paso 3: Ejecuta el script de setup

```bash
ssh user@openclaw-vm2 'bash ~/cron_setup.sh'
```

**Espera el mensaje:**
```
✓ Instalación completada!

📋 Detalles:
   Directorio de trabajo: /home/user/liq-collector
   Collector: /home/user/liq-collector/collector.py
   Output JSON: /home/user/liq-collector/liq_levels.json
   Logs: /home/user/liq-collector/setup.log

⏱  Próxima ejecución: próximo quarter de hora
```

### Paso 4: Verifica que está corriendo

```bash
# SSH a la VM
ssh user@openclaw-vm2

# Espera 15-20 min (o fuerza ejecución manual)
cd ~/liq-collector
source venv/bin/activate
python3 collector.py

# Verifica que se generó liq_levels.json
ls -lh liq_levels.json
cat liq_levels.json | jq '.' | head -20
```

**Salida esperada:**
```json
{
  "timestamp": "2026-08-22T12:00:00Z",
  "price": 78500.25,
  "pools": {
    "x3": [...],
    "x5": [...],
    "x10": [...],
    "x25": [...]
  }
}
```

---

## 🔧 Opción B: Deploy Manual (Si A falla)

### Paso 1: SSH a la VM

```bash
ssh user@openclaw-vm2
```

### Paso 2: Crea directorio de trabajo

```bash
mkdir -p ~/liq-collector
cd ~/liq-collector
```

### Paso 3: Descarga los archivos

**Opción B.1: Via Git Clone**
```bash
# Si tienes el repo en GitHub
git clone https://github.com/your-user/liquidation-pools.git .
```

**Opción B.2: Via SCP**
```bash
# Desde tu máquina local:
scp -r ~/liquidation-pools/* user@openclaw-vm2:~/liq-collector/
```

**Opción B.3: Manual (copia/pega)**
```bash
# En la VM, edita con nano/vi
nano collector.py
# Pega el contenido del archivo local

nano requirements.txt
# Pega dependencias

chmod +x collector.py
```

### Paso 4: Setup Python

```bash
cd ~/liq-collector

# Crea virtualenv
python3 -m venv venv
source venv/bin/activate

# Instala dependencias
pip install --upgrade pip
pip install -r requirements.txt

# Verifica instalación
python3 -c "import requests, websocket, numpy, pandas; print('✓ All deps installed')"
```

### Paso 5: Prueba manual

```bash
cd ~/liq-collector
source venv/bin/activate
python3 collector.py

# Si ves esto, está funcionando:
# 2026-08-22 12:00:15 [INFO] ========================================
# 2026-08-22 12:00:15 [INFO] Iniciando ciclo de recolección
# 2026-08-22 12:00:15 [INFO] Precio actual: $78500.25
# ...
# 2026-08-22 12:00:20 [INFO] [OK] Ciclo completado. 61 niveles en total
```

### Paso 6: Verifica output

```bash
ls -lh liq_levels.json
cat liq_levels.json | jq '.price'  # Debe mostrar precio actual
```

### Paso 7: Setup cron job (manual)

```bash
# Edita crontab
crontab -e

# Añade esta línea al final:
*/15 * * * * cd ~/liq-collector && ~/liq-collector/venv/bin/python3 collector.py >> ~/liq-collector/collector.log 2>&1

# Guarda (Ctrl+O, Enter, Ctrl+X)
```

### Paso 8: Verifica cron job

```bash
# Lista cron jobs
crontab -l

# Debe mostrar:
# */15 * * * * cd ~/liq-collector && ...
```

---

## ✅ Post-Deploy Checklist

Ejecuta esto para verificar que todo está funcionando:

```bash
#!/bin/bash
# post-deploy-check.sh

echo "🔍 Post-Deploy Check"
echo ""

cd ~/liq-collector || exit 1

echo "1. Archivos:"
ls -lh collector.py requirements.txt 2>/dev/null && echo "   ✓ Archivos presentes" || echo "   ✗ Archivos faltantes"

echo ""
echo "2. Virtualenv:"
[ -d venv ] && echo "   ✓ Virtualenv existe" || echo "   ✗ Virtualenv falta"

echo ""
echo "3. Dependencias:"
source venv/bin/activate
python3 -c "import requests, numpy, pandas; print('   ✓ Dependencias OK')" 2>/dev/null || echo "   ✗ Error en dependencias"

echo ""
echo "4. Última ejecución:"
if [ -f liq_levels.json ]; then
    timestamp=$(jq -r '.timestamp' liq_levels.json)
    price=$(jq -r '.price' liq_levels.json)
    echo "   ✓ JSON existe"
    echo "   Timestamp: $timestamp"
    echo "   Price: $price"
else
    echo "   ✗ liq_levels.json no existe (ejecutar manualmente)"
fi

echo ""
echo "5. Cron job:"
crontab -l | grep -q collector.py && echo "   ✓ Cron job registrado" || echo "   ✗ Cron job no registrado"

echo ""
echo "5b. Listener (WebSocket forceOrder):"
if systemctl --user is-active --quiet liq-listener.service; then
    echo "   ✓ liq-listener.service activo"
    if [ -f liq_events.jsonl ]; then
        echo "   Liquidaciones capturadas: $(wc -l < liq_events.jsonl)"
    else
        echo "   (aún sin eventos — normal si recién arrancó)"
    fi
else
    echo "   ✗ liq-listener.service no está activo"
    echo "     systemctl --user status liq-listener.service"
fi

echo ""
echo "6. Logs:"
if [ -f collector.log ]; then
    lines=$(wc -l < collector.log)
    echo "   ✓ Collector.log existe ($lines líneas)"
    echo "   Últimas 3 líneas:"
    tail -3 collector.log | sed 's/^/      /'
else
    echo "   ✗ Collector.log no existe (normal si es primera ejecución)"
fi

echo ""
echo "✅ Check completado"
```

**Ejecútalo:**
```bash
bash post-deploy-check.sh
```

---

## 📊 Monitoreo Post-Deploy

### Ver logs en tiempo real

```bash
ssh user@openclaw-vm2 'tail -f ~/liq-collector/collector.log'
```

### Estadísticas de ejecución

```bash
ssh user@openclaw-vm2 '
  echo "Ciclos completados hoy:"
  grep "\[OK\] Ciclo completado" ~/liq-collector/collector.log | wc -l
  
  echo ""
  echo "Últimas 5 ejecuciones:"
  grep "\[OK\] Ciclo completado" ~/liq-collector/collector.log | tail -5
'
```

### Verificar que JSON se actualiza

```bash
# Ejecutar cada minuto durante 20 minutos
watch -n 60 'ls -lh ~/liq-collector/liq_levels.json && stat ~/liq-collector/liq_levels.json | grep Modify'
```

---

## 🚨 Troubleshooting

### Problema: "collector.py: Permission denied"

**Solución:**
```bash
ssh user@openclaw-vm2 'chmod +x ~/liq-collector/collector.py'
```

---

### Problema: "ModuleNotFoundError: No module named 'requests'"

**Solución:**
```bash
ssh user@openclaw-vm2 '
  cd ~/liq-collector
  source venv/bin/activate
  pip install -r requirements.txt
'
```

---

### Problema: "Cron job no ejecuta nada"

**Verifica que está en crontab:**
```bash
ssh user@openclaw-vm2 'crontab -l | grep collector'
```

**Si no aparece, añade manualmente:**
```bash
ssh user@openclaw-vm2 '
  (crontab -l 2>/dev/null; echo "*/15 * * * * cd ~/liq-collector && ~/liq-collector/venv/bin/python3 collector.py >> ~/liq-collector/collector.log 2>&1") | crontab -
'
```

**Verifica que se ejecutó:**
```bash
ssh user@openclaw-vm2 'sleep 60 && tail ~/liq-collector/collector.log'
```

---

### Problema: "API Error: 429 Too Many Requests"

**Binance está rate-limitando.** Esto es normal.
- El script reintenta automáticamente con backoff exponencial
- Si persiste, espera 1 hora
- Verifica que no hay otras instancias de collector corriendo

```bash
ssh user@openclaw-vm2 'ps aux | grep collector.py'
# Debe mostrar solo el cron job, no múltiples instancias
```

---

### Problema: "liq_levels.json vacío o corrupto"

**Solución:**
```bash
ssh user@openclaw-vm2 '
  cd ~/liq-collector
  source venv/bin/activate
  python3 collector.py  # Ejecutar manualmente
  
  # Verifica output
  cat liq_levels.json | jq '.' | head -30
'
```

---

## 🔄 Mantenimiento

### Rotación de logs (evitar crecimiento infinito)

En crontab, agrega esto (Domingo 2 AM):
```bash
0 2 * * 0 gzip ~/liq-collector/collector.log && mv ~/liq-collector/collector.log.gz ~/liq-collector/collector.log.$(date +\%Y\%m\%d).gz && touch ~/liq-collector/collector.log
```

**O manualmente:**
```bash
ssh user@openclaw-vm2 '
  cd ~/liq-collector
  gzip collector.log
  mv collector.log.gz collector.log.$(date +%Y%m%d).gz
'
```

### Backup de datos

```bash
# Backup local
ssh user@openclaw-vm2 'tar czf - ~/liq-collector/liq_*.json' > liq-collector-backup-$(date +%Y%m%d).tar.gz

# Restaurar
tar xzf liq-collector-backup-*.tar.gz -C ~/
```

### Update del código

```bash
# Si hay cambios en collector.py:
scp collector.py user@openclaw-vm2:~/liq-collector/

# El cron job seguirá funcionando (no necesita restart)
```

---

## 🎯 Integración con Frontend

El JSON está disponible en:
```
~/liq-collector/liq_levels.json (filesystem local)
```

**Para servir vía HTTP** (opcional):

### Con Python HTTP Server

```bash
ssh user@openclaw-vm2 '
  # Crear symlink a ~/public_html o similar
  ln -s ~/liq-collector ~/public_html/liq-data
  
  # O servir con Python:
  cd ~/liq-collector && python3 -m http.server 8000
  # http://openclaw-vm2:8000/liq_levels.json
'
```

### Con Nginx (producción)

```bash
ssh user@openclaw-vm2 'sudo tee /etc/nginx/sites-enabled/liq-collector' << 'EOF'
server {
    listen 80;
    server_name openclaw-vm2;
    
    location /api/liq-levels.json {
        alias /home/user/liq-collector/liq_levels.json;
        add_header 'Cache-Control' 'max-age=60';
    }
}
EOF

sudo systemctl restart nginx
```

---

## 📞 Support

Si algo falla:

1. **Revisa logs:** `tail -50 ~/liq-collector/collector.log`
2. **Prueba manual:** `cd ~/liq-collector && source venv/bin/activate && python3 collector.py`
3. **Verifica Binance API:** `curl https://fapi.binance.com/fapi/v1/ticker/price?symbol=BTCUSDT`
4. **Checkea cron:** `crontab -l` y `grep collector /var/log/syslog`

---

**¡Deploy completado! 🚀**
