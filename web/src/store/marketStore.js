import { create } from 'zustand';

/* ── Persistencia en localStorage ────────────────────────────────────────────
 * Van ARRIBA del create() a propósito. El store se inicializa al importar el
 * módulo y llama a estas funciones en ese momento; si se declararan abajo
 * como `const fn = () => …` quedarían en zona muerta temporal (TDZ) y la app
 * entera moría con "readBool is not a function" — un fallo que el build no
 * detecta porque sintácticamente es válido. Ya pasó (2026-08-30).
 *
 * localStorage puede tirar excepción (modo privado, cookies bloqueadas) o
 * devolver basura de una versión vieja del esquema: ante cualquier duda se
 * usa el default, nunca se rompe el arranque. */
function readJson(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw == null ? fallback : JSON.parse(raw);
  } catch {
    return fallback;
  }
}

function writeJson(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* sin persistencia, la sesión igual funciona */
  }
}

function readBool(key, fallback) {
  const v = readJson(key, fallback);
  return typeof v === 'boolean' ? v : fallback;
}

/**
 * Estado global del mercado.
 *
 * POR QUÉ un store y no Context: el precio llega por WebSocket varias veces
 * por segundo. Con Context, cada tick re-renderiza TODO el subárbol del
 * provider — incluidos el heatmap y el orderbook, que no dependen del precio
 * y son lo más caro de pintar. Con selectores de zustand, un tick de precio
 * sólo re-renderiza los componentes que leen `price`; el resto ni se entera.
 *
 * Regla de uso: SIEMPRE suscribirse con un selector estrecho
 *   const price = useMarketStore(s => s.price)          ✅
 *   const { price } = useMarketStore()                  ❌ re-render en todo
 */
export const useMarketStore = create((set, get) => ({
  // ── Mercado en vivo ──────────────────────────────────────────────────────
  // Arranca con el último precio conocido de la sesión anterior, no en null.
  //
  // Son páginas servidas como documentos separados: cada navegación recarga
  // todo y el WebSocket vuelve a abrirse desde cero, así que el header pasaba
  // uno o dos segundos en "$—" y "conectando" en CADA cambio de página. El
  // precio de hace unos segundos no es el actual, pero es muchísimo más
  // informativo que un guión, y el punto de conexión al lado ya avisa que
  // todavía no es en vivo.
  price: readJson('mkt.lastPrice', null),
  /** +1 subió, -1 bajó, 0 sin cambio: para el color del tick, no para lógica. */
  tick: 0,
  chg24h: null,
  volume24h: null,
  dominance: null,
  /** 'connecting' | 'open' | 'closed' | 'error' */
  connection: 'connecting',

  setPrice: (price) => {
    writeJson('mkt.lastPrice', price);
    const prev = get().price;
    if (price === prev) return; // corta el re-render si el valor no cambió
    set({ price, tick: prev == null ? 0 : Math.sign(price - prev) });
  },
  setMarketStats: (stats) => set(stats),
  setConnection: (connection) => set({ connection }),

  // ── Alertas del algoritmo ────────────────────────────────────────────────
  /** [{ id, kind, severity: 'bull'|'bear'|'warn'|'info', title, detail }] */
  alerts: [],
  setAlerts: (alerts) => set({ alerts }),

  // ── Preferencias de UI (persisten en localStorage) ───────────────────────
  sidebarCollapsed: readBool('ui.sidebarCollapsed', false),
  toggleSidebar: () =>
    set((s) => {
      const next = !s.sidebarCollapsed;
      writeJson('ui.sidebarCollapsed', next);
      return { sidebarCollapsed: next };
    }),

  /** Apalancamientos visibles en el mapa de liquidaciones. */
  visibleLeverages: readJson('ui.visibleLeverages', ['3x', '5x', '10x', '25x']),
  toggleLeverage: (lev) =>
    set((s) => {
      const next = s.visibleLeverages.includes(lev)
        ? s.visibleLeverages.filter((l) => l !== lev)
        : [...s.visibleLeverages, lev];
      writeJson('ui.visibleLeverages', next);
      return { visibleLeverages: next };
    }),

  timeframe: readJson('ui.timeframe', '1h'),
  setTimeframe: (timeframe) => {
    writeJson('ui.timeframe', timeframe);
    set({ timeframe });
  },
}));
