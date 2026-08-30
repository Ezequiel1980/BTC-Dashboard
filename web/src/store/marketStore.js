import { create } from 'zustand';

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
  price: null,
  /** +1 subió, -1 bajó, 0 sin cambio: para el color del tick, no para lógica. */
  tick: 0,
  chg24h: null,
  volume24h: null,
  dominance: null,
  /** 'connecting' | 'open' | 'closed' | 'error' */
  connection: 'connecting',

  setPrice: (price) => {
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
      writeBool('ui.sidebarCollapsed', next);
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

/* localStorage puede tirar excepción (modo privado, cookies bloqueadas) o
 * devolver basura de una versión vieja del esquema. Nunca debe romper el
 * arranque de la app: ante cualquier duda, se usa el default. */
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
const readBool = (key, fallback) => {
  const v = readJson(key, fallback);
  return typeof v === 'boolean' ? v : fallback;
};
const writeBool = writeJson;
