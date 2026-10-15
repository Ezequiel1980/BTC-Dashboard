/**
 * Binance USD-M Futures, consumido directo desde el browser.
 *
 * Binance responde con `access-control-allow-origin: *`, así que no hace falta
 * proxear nada por la VM: las velas vienen de la fuente y sin intermediarios.
 */

const REST = 'https://fapi.binance.com';

/** Verificado en vivo (2026-09-08): 1500 devuelve 1500 filas, 2000 tira
 * error -1130 ("limit inválido"). No es 500 (el default si no se manda el
 * parámetro) ni 180 (un número que circulaba en otra parte del proyecto sin
 * haber sido probado contra la API real). */
const MAX_LIMIT_PER_REQUEST = 1500;

/**
 * Techo de profundidad total, en días. Coincide a propósito con
 * HISTORY_LIMIT de collector.py (1500 velas de 4h ≈ 250 días): el heatmap de
 * pools nunca va a pedir mostrar más atrás que eso, así que no tiene sentido
 * que el precio pagine más lejos — sería historia que ningún pool puede
 * llegar a cubrir.
 */
const TOTAL_HISTORY_DAYS = 250;

const INTERVAL_MS = {
  '5m': 5 * 60_000,
  '15m': 15 * 60_000,
  '1h': 60 * 60_000,
  '4h': 4 * 60 * 60_000,
  '1d': 24 * 60 * 60_000,
  '1w': 7 * 24 * 60 * 60_000,
};

// 1D y 1W salieron del selector: a esa escala el rango de precios es tan
// amplio que las 120 filas del mapa no distinguen niveles útiles, y el
// interés abierto real (30 días) ocupaba una franja mínima del ancho.
export const INTERVALS = [
  { id: '5m', label: '5m' },
  { id: '15m', label: '15m' },
  { id: '1h', label: '1H' },
  { id: '4h', label: '4H' },
];

function toCandle(k) {
  return {
    time: k[0] / 1000,
    open: Number(k[1]),
    high: Number(k[2]),
    low: Number(k[3]),
    close: Number(k[4]),
  };
}

async function fetchPage(symbol, interval, params) {
  const qs = new URLSearchParams({ symbol, interval, ...params });
  const res = await fetch(`${REST}/fapi/v1/klines?${qs}`);
  if (!res.ok) throw new Error(`Binance klines: HTTP ${res.status}`);
  return res.json();
}

/**
 * Velas en el formato que espera lightweight-charts, cubriendo la MISMA
 * profundidad calendario en cualquier timeframe — antes `limit` era un
 * número de velas fijo (500), así que 15m mostraba 5 días y 4H mostraba 83:
 * cambiar de timeframe cambiaba cuánto pasado se veía, no sólo el detalle.
 *
 * Se pagina hacia atrás con `endTime` mientras: (a) no se llegó a
 * TOTAL_HISTORY_DAYS, (b) Binance siga devolviendo páginas llenas — una
 * página incompleta significa que se llegó al listing del símbolo, no hay
 * más historia que pedir aunque falten días para el techo.
 */
export async function fetchKlines(symbol = 'BTCUSDT', interval = '4h', maxDays = TOTAL_HISTORY_DAYS) {
  const targetMs = maxDays * 24 * 60 * 60_000;
  const stepMs = INTERVAL_MS[interval] ?? INTERVAL_MS['4h'];

  // Con una sola página alcanza para toda la ventana: es el caso común
  // (4H, 1D, 1W ya cubren 250 días con margen dentro de 1500 velas).
  const candlesForTarget = Math.ceil(targetMs / stepMs);
  if (candlesForTarget <= MAX_LIMIT_PER_REQUEST) {
    const raw = await fetchPage(symbol, interval, { limit: String(candlesForTarget) });
    return raw.map(toCandle);
  }

  // Timeframes finos (15m, y 1h para ventanas grandes) necesitan varias
  // páginas. Como Binance no da un "dame las últimas N horas" directo, se
  // camina hacia atrás con endTime = apertura de la vela más vieja recibida
  // menos 1ms, hasta cubrir targetMs o quedarse sin más historia.
  const pages = [];
  let endTime = Date.now();
  let coveredMs = 0;
  const MAX_PAGES = 20; // cota dura: ni un bug de paginación puede colgar el browser

  for (let i = 0; i < MAX_PAGES && coveredMs < targetMs; i++) {
    const raw = await fetchPage(symbol, interval, {
      limit: String(MAX_LIMIT_PER_REQUEST),
      endTime: String(endTime),
    });
    if (!raw.length) break;

    pages.unshift(raw);
    const oldestOpenMs = raw[0][0];
    coveredMs = Date.now() - oldestOpenMs;
    endTime = oldestOpenMs - 1;

    if (raw.length < MAX_LIMIT_PER_REQUEST) break; // se acabó el historial del símbolo
  }

  return pages.flat().map(toCandle);
}
