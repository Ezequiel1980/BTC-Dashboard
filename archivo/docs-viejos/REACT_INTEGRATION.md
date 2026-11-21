# React Integration Guide

Guía completa para integrar el componente `LiquidationMap` en tu aplicación React.

---

## 📦 Setup Inicial

### 1. Instala dependencias

```bash
npm install react-plotly.js plotly.js
```

### 2. Copia el componente

> **Nota:** el repo ya trae una app lista en `web/` (Vite + React + Tailwind) con
> el componente cableado. Para trabajar sobre el proyecto, `cd web && npm run dev`
> y listo — no hace falta nada de esta guía. Lo de abajo aplica sólo si querés
> llevar el componente a **otro** proyecto React.

Copia `web/src/components/LiquidationMap.jsx` a tu proyecto React:

```bash
cp LiquidationMap.jsx src/components/
```

### 3. Estructura recomendada

```
src/
├── components/
│   └── LiquidationMap/
│       ├── LiquidationMap.jsx       (componente principal)
│       ├── LiquidationMap.css       (estilos opcionales)
│       └── index.js                 (export)
├── hooks/
│   └── useLiquidationData.js        (hook personalizado - opcional)
└── pages/
    └── Dashboard.jsx                 (página que usa el componente)
```

---

## 🚀 Uso Básico

### Opción A: Uso Directo

```jsx
// src/pages/Dashboard.jsx
import React from 'react';
import LiquidationMap from '../components/LiquidationMap';

export default function Dashboard() {
  return (
    <div className="dashboard">
      <LiquidationMap />
    </div>
  );
}
```

### Opción B: Con props personalizados (requiere modificación)

```jsx
// src/components/LiquidationMap.jsx (modificado)
export function LiquidationMap({ dataSource = '/api/liq-levels.json', refreshInterval = 60000 }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  
  useEffect(() => {
    const fetchData = async () => {
      try {
        const response = await fetch(dataSource);
        const json = await response.json();
        setData(json);
      } catch (err) {
        console.error(err);
      } finally {
        setLoading(false);
      }
    };

    fetchData();
    const interval = setInterval(fetchData, refreshInterval);
    return () => clearInterval(interval);
  }, [dataSource, refreshInterval]);

  // ... rest of component
}
```

---

## 🔌 Fuentes de Datos (Data Source)

### Opción 1: Desde archivo local (desarrollo)

```jsx
// En public/api/liq-levels.json
// Copia manualmente o con build script

fetch('/api/liq-levels.json')
  .then(r => r.json())
  .then(data => setData(data))
```

### Opción 2: Desde backend Express

```javascript
// server.js
const express = require('express');
const fs = require('fs');
const path = require('path');

app.get('/api/liq-levels.json', (req, res) => {
  try {
    const data = fs.readFileSync(
      path.expanduser('~/liq-collector/liq_levels.json'),
      'utf-8'
    );
    res.json(JSON.parse(data));
  } catch (err) {
    res.status(500).json({ error: 'Data not available' });
  }
});

app.listen(3001, () => console.log('API ready'));
```

**Frontend:**
```jsx
const [data, setData] = useState(null);

useEffect(() => {
  fetch('http://localhost:3001/api/liq-levels.json')
    .then(r => r.json())
    .then(setData);
}, []);
```

### Opción 3: Desde S3 / Cloud Storage

```jsx
// AWS S3
import { S3Client, GetObjectCommand } from '@aws-sdk/client-s3';

const s3Client = new S3Client({ region: 'us-east-1' });

async function fetchFromS3() {
  const command = new GetObjectCommand({
    Bucket: 'my-bucket',
    Key: 'liq-levels.json'
  });
  
  const response = await s3Client.send(command);
  const data = JSON.parse(await response.Body.transformToString());
  return data;
}
```

### Opción 4: Desde Supabase (PostgreSQL)

```jsx
// Primero, collector.py inserta en Supabase:
# En collector.py (agregar al final):
import supabase

supabase_client = supabase.create_client(
  SUPABASE_URL, 
  SUPABASE_KEY
)

supabase_client.table('liquidation_levels').insert(output).execute()

// Frontend:
import { createClient } from '@supabase/supabase-js';

const supabase = createClient(SUPABASE_URL, SUPABASE_KEY);

useEffect(() => {
  const fetchLatest = async () => {
    const { data } = await supabase
      .from('liquidation_levels')
      .select('*')
      .order('timestamp', { ascending: false })
      .limit(1)
      .single();
    
    setData(data);
  };
  
  fetchLatest();
}, []);
```

---

## 🎨 Personalización de Estilos

### Tailwind CSS (incluido en componente)

Si usas Tailwind, no necesitas nada más. Si no:

```bash
npm install -D tailwindcss postcss autoprefixer
npx tailwindcss init -p
```

### Estilos personalizados

```css
/* src/components/LiquidationMap/LiquidationMap.css */

.liquidation-map {
  width: 100%;
  height: 100%;
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  border-radius: 12px;
  overflow: hidden;
}

.liquidation-map__header {
  padding: 20px;
  background: rgba(255, 255, 255, 0.1);
  backdrop-filter: blur(10px);
  color: white;
}

.liquidation-map__price {
  font-size: 2rem;
  font-weight: bold;
  color: #4ade80;
}

.liquidation-map__controls {
  display: flex;
  gap: 10px;
  margin-top: 10px;
}

.liquidation-map__button {
  padding: 8px 12px;
  border-radius: 6px;
  background: rgba(255, 255, 255, 0.2);
  border: 1px solid rgba(255, 255, 255, 0.3);
  color: white;
  cursor: pointer;
  transition: all 0.2s;
}

.liquidation-map__button:hover {
  background: rgba(255, 255, 255, 0.3);
}

.liquidation-map__button--active {
  background: #4ade80;
  color: black;
}

/* Stats cards */
.liquidation-stats__card {
  padding: 16px;
  border-radius: 8px;
  background: white;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.1);
}

.liquidation-stats__card--x3 {
  border-left: 4px solid #3b82f6;  /* blue */
}

.liquidation-stats__card--x5 {
  border-left: 4px solid #10b981;  /* green */
}

.liquidation-stats__card--x10 {
  border-left: 4px solid #f59e0b;  /* yellow */
}

.liquidation-stats__card--x25 {
  border-left: 4px solid #ef4444;  /* red */
}
```

---

## 🪝 Hook Personalizado (Opcional)

```jsx
// src/hooks/useLiquidationData.js
import { useState, useEffect } from 'react';

export function useLiquidationData(dataSource, refreshInterval = 60000) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [lastUpdated, setLastUpdated] = useState(null);

  useEffect(() => {
    const fetchData = async () => {
      try {
        setLoading(true);
        const response = await fetch(dataSource);
        
        if (!response.ok) {
          throw new Error(`HTTP ${response.status}`);
        }
        
        const json = await response.json();
        setData(json);
        setLastUpdated(new Date());
        setError(null);
      } catch (err) {
        setError(err.message);
        console.error('Error fetching liquidation data:', err);
      } finally {
        setLoading(false);
      }
    };

    // Fetch immediately
    fetchData();

    // Set interval for refresh
    const interval = setInterval(fetchData, refreshInterval);

    // Cleanup
    return () => clearInterval(interval);
  }, [dataSource, refreshInterval]);

  // Función para refetch manual
  const refetch = async () => {
    try {
      setLoading(true);
      const response = await fetch(dataSource);
      const json = await response.json();
      setData(json);
      setLastUpdated(new Date());
      setError(null);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  return {
    data,
    loading,
    error,
    lastUpdated,
    refetch
  };
}
```

**Uso:**
```jsx
import { useLiquidationData } from '../hooks/useLiquidationData';

export default function Dashboard() {
  const { data, loading, error, lastUpdated, refetch } = useLiquidationData(
    '/api/liq-levels.json',
    60000  // refresh cada 60 seg
  );

  if (loading) return <div>Cargando...</div>;
  if (error) return <div>Error: {error}</div>;

  return (
    <div>
      <LiquidationMap data={data} />
      <button onClick={refetch}>Refresh</button>
      <p>Última actualización: {lastUpdated?.toLocaleTimeString()}</p>
    </div>
  );
}
```

---

## 🔄 Actualización en Tiempo Real (WebSocket)

Para actualización más frecuente que el cron job (15 min):

```jsx
// src/hooks/useLiquidationWebSocket.js
import { useEffect, useState } from 'react';

export function useLiquidationWebSocket(wsUrl) {
  const [data, setData] = useState(null);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    const ws = new WebSocket(wsUrl);

    ws.onopen = () => {
      console.log('WebSocket connected');
      setConnected(true);
    };

    ws.onmessage = (event) => {
      try {
        const newData = JSON.parse(event.data);
        setData(newData);
      } catch (err) {
        console.error('Error parsing WebSocket message:', err);
      }
    };

    ws.onerror = (error) => {
      console.error('WebSocket error:', error);
      setConnected(false);
    };

    ws.onclose = () => {
      console.log('WebSocket closed');
      setConnected(false);
      // Reconecta en 3 segundos
      setTimeout(() => {
        console.log('Attempting to reconnect...');
        // Reinitialize connection
      }, 3000);
    };

    return () => {
      if (ws.readyState === WebSocket.OPEN) {
        ws.close();
      }
    };
  }, [wsUrl]);

  return { data, connected };
}
```

**Uso:**
```jsx
const { data, connected } = useLiquidationWebSocket('ws://localhost:8000/ws/liq-data');

return (
  <div>
    <div className={`status ${connected ? 'online' : 'offline'}`}>
      {connected ? '🟢 Live' : '🔴 Offline'}
    </div>
    <LiquidationMap data={data} />
  </div>
);
```

---

## 📱 Responsive Design

El componente usa Tailwind, que es mobile-first. Para más control:

```jsx
// src/components/LiquidationMap.jsx (modificado)
export function LiquidationMap() {
  const [isMobile, setIsMobile] = useState(window.innerWidth < 768);

  useEffect(() => {
    const handleResize = () => setIsMobile(window.innerWidth < 768);
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

  if (isMobile) {
    return <MobileView data={data} />;  // Componente alternativo
  }

  return <DesktopView data={data} />;
}
```

---

## 🧪 Testing

```jsx
// src/components/LiquidationMap.test.jsx
import { render, screen, waitFor } from '@testing-library/react';
import LiquidationMap from './LiquidationMap';

describe('LiquidationMap', () => {
  beforeEach(() => {
    // Mock fetch
    global.fetch = jest.fn(() =>
      Promise.resolve({
        ok: true,
        json: () => Promise.resolve({
          timestamp: new Date().toISOString(),
          price: 78500,
          pools: {
            x3: [],
            x5: [],
            x10: [],
            x25: []
          },
          liquidations_executed: [],
          metadata: {}
        })
      })
    );
  });

  test('renders loading state', () => {
    render(<LiquidationMap />);
    expect(screen.getByText(/Cargando/i)).toBeInTheDocument();
  });

  test('renders price after loading', async () => {
    render(<LiquidationMap />);
    
    await waitFor(() => {
      expect(screen.getByText(/78,500/)).toBeInTheDocument();
    });
  });

  test('displays all leverage levels', async () => {
    render(<LiquidationMap />);
    
    await waitFor(() => {
      expect(screen.getByText('x3')).toBeInTheDocument();
      expect(screen.getByText('x5')).toBeInTheDocument();
      expect(screen.getByText('x10')).toBeInTheDocument();
      expect(screen.getByText('x25')).toBeInTheDocument();
    });
  });
});
```

---

## 📊 Ejemplo de Página Completa

```jsx
// src/pages/LiquidationDashboard.jsx
import React, { useState } from 'react';
import LiquidationMap from '../components/LiquidationMap';
import { useLiquidationData } from '../hooks/useLiquidationData';

export default function LiquidationDashboard() {
  const { data, loading, error, lastUpdated } = useLiquidationData(
    '/api/liq-levels.json',
    60000
  );

  if (error) {
    return (
      <div className="p-6 bg-red-50 border border-red-200 rounded-lg">
        <h1 className="text-2xl font-bold text-red-800">Error</h1>
        <p className="mt-2 text-red-700">{error}</p>
        <p className="mt-4 text-sm text-red-600">
          Verifica que el collector está corriendo en la VM y JSON es accesible.
        </p>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-gray-900 text-white p-6">
      {/* Header */}
      <div className="mb-6">
        <h1 className="text-4xl font-bold">Liquidation Heat Map</h1>
        <p className="text-gray-400 mt-2">
          BTC/USDT Perpetuals - Binance Futures
        </p>
      </div>

      {/* Status */}
      <div className="mb-6 flex gap-4">
        <div className={`px-4 py-2 rounded ${loading ? 'bg-yellow-900' : 'bg-green-900'}`}>
          {loading ? '⏳ Updating...' : '✅ Live'}
        </div>
        
        {lastUpdated && (
          <div className="px-4 py-2 bg-gray-800 rounded">
            Last updated: {lastUpdated.toLocaleTimeString()}
          </div>
        )}
      </div>

      {/* Main Component */}
      <div className="bg-gray-800 rounded-lg shadow-lg overflow-hidden">
        {loading ? (
          <div className="p-12 text-center">
            <div className="animate-spin text-4xl mb-4">⚙️</div>
            <p>Cargando datos de liquidación...</p>
          </div>
        ) : (
          <LiquidationMap />
        )}
      </div>

      {/* Footer Info */}
      <div className="mt-6 text-sm text-gray-500">
        <p>
          💡 Tip: Los colores más intensos indican más volumen de liquidaciones
          potenciales en ese nivel de precio y apalancamiento.
        </p>
      </div>
    </div>
  );
}
```

---

## 🔐 CORS (Si backend está en otro dominio)

```javascript
// server.js (backend)
const cors = require('cors');
const express = require('express');

const app = express();

app.use(cors({
  origin: ['http://localhost:3000', 'https://yourfrontend.com'],
  methods: ['GET'],
  credentials: true
}));

app.get('/api/liq-levels.json', (req, res) => {
  // ... serve data
});
```

---

## 🚀 Deployment

### Vercel

```bash
npm run build
vercel deploy
```

**vercel.json:**
```json
{
  "env": {
    "REACT_APP_API_URL": "@liq-api-url"
  },
  "rewrites": [
    {
      "source": "/api/:path*",
      "destination": "https://your-backend.com/api/:path*"
    }
  ]
}
```

### Docker

```dockerfile
FROM node:18-alpine

WORKDIR /app

COPY package*.json ./
RUN npm ci

COPY . .

RUN npm run build

EXPOSE 3000

CMD ["npm", "start"]
```

---

**¡Listo para integrar! 🎉**
