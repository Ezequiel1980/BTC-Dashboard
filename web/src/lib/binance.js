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

// 1W sigue fuera del selector. 1D volvió el 2026-11-18 a pedido de Ezequiel, pero con su propia grilla: 28 columnas diarias y
// celdas de 0,25% (el mapa por eventos las arma en liq_pools_eventos_render.py), no las 120 filas de entonces.
export const INTERVALS = [
  { id: '5m', label: '5m' },
  { id: '15m', label: '15m' },
  { id: '1h', label: '1H' },
  { id: '4h', label: '4H' },
  { id: '1d', label: '1D' },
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
 * Las velas que la VM guardó la última vez que Binance sí respondió.
 *
 * El camino normal sigue siendo pedirle a Binance directo. Esto es el plan
 * B, y existe porque el plan A falla entero: el 2026-10-16 Binance devolvió
 * 418 durante horas, también a una IP residencial sin tráfico previo. Sin
 * velas no hay eje de precios, sin eje `priceToCoordinate` no devuelve
 * coordenadas y el heatmap no se dibuja — o sea que un bloqueo de Binance
 * se llevaba puesto también el mapa de liquidaciones, que es dato nuestro.
 *
 * Son hasta 1000 velas por timeframe, menos historia que las 1500 que pide
 * el camino normal. Alcanza para encuadrar los pools, que es lo que hay que
 * poder ver cuando lo demás falla.
 */
async function fetchCache(symbol, interval) {
  const res = await fetch(`/api/velas-${symbol}-${interval}.json`);
  if (!res.ok) throw new Error(`caché de velas: HTTP ${res.status}`);
  const datos = await res.json();
  if (!Array.isArray(datos) || !datos.length) {
    throw new Error('caché de velas vacía');
  }
  return datos;
}

/** Si la última carga vino del caché, para que la UI lo pueda decir. */
export let ultimaFuenteVelas = 'binance';

/**
 * Las últimas `limit` velas, sin la paginación ni el respaldo de la VM de
 * `fetchKlines`. Es para corregir la cola del gráfico: la vela en vivo se
 * arma con muestras del precio cada 250 ms (y con la pestaña en segundo
 * plano el navegador las espacia hasta un minuto), así que pierde mechas y
 * puede abrir la vela siguiente lejos del cierre real. Binance tiene la
 * versión oficial.
 */
export async function fetchUltimasVelas(symbol, interval, limit = 3) {
  const filas = await fetchPage(symbol, interval, { limit: String(Math.min(1500, limit)) });
  return filas.map(toCandle);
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
  // Las velas salen de la VM, no de Binance.
  //
  // El 418 es un bloqueo de IP por insistir después de un 429, y acá el
  // navegador, la VM y el desarrollo salen por la MISMA IP residencial: la
  // VM es Multipass sobre la máquina de casa. O sea que el peso de los
  // catorce crons, del bot y de cada recarga del navegador se suma en una
  // sola cuenta, y el navegador era la parte que nadie podía medir ni
  // frenar: cada carga en 5m paginaba hasta 20 requests de 1500 velas para
  // cubrir 250 días que después nadie mira.
  //
  // Ahora el único que habla con Binance es el cliente de la VM, que lee
  // X-MBX-USED-WEIGHT-1M y frena al 70% del límite. El precio en vivo sigue
  // llegando por WebSocket, que no consume peso de la API REST.
  const cache = await fetchCache(symbol, interval);
  ultimaFuenteVelas = 'cache';
  return cache.map(toCandle);
}

/** La versión que pagina contra Binance. Sin uso desde el navegador. */
async function fetchKlinesDirecto(symbol = 'BTCUSDT', interval = '4h', maxDays = TOTAL_HISTORY_DAYS) {
  const targetMs = maxDays * 24 * 60 * 60_000;
  const stepMs = INTERVAL_MS[interval] ?? INTERVAL_MS['4h'];

  // Con una sola página alcanza para toda la ventana: es el caso común
  // (4H, 1D, 1W ya cubren 250 días con margen dentro de 1500 velas).
  const candlesForTarget = Math.ceil(targetMs / stepMs);
  if (candlesForTarget <= MAX_LIMIT_PER_REQUEST) {
    try {
      const raw = await fetchPage(symbol, interval, { limit: String(candlesForTarget) });
      ultimaFuenteVelas = 'binance';
      return raw.map(toCandle);
    } catch (e) {
      const raw = await fetchCache(symbol, interval);
      ultimaFuenteVelas = 'cache';
      return raw.map(toCandle);
    }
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
    let raw;
    try {
      raw = await fetchPage(symbol, interval, {
        limit: String(MAX_LIMIT_PER_REQUEST),
        endTime: String(endTime),
      });
    } catch (e) {
      // Si falla la PRIMERA página no hay nada que mostrar y se va al
      // caché. Si falla una posterior ya hay velas suficientes para
      // dibujar: se corta y se usa lo que llegó, que es mejor que
      // reemplazar todo por una copia más corta.
      if (i === 0) {
        const cache = await fetchCache(symbol, interval);
        ultimaFuenteVelas = 'cache';
        return cache.map(toCandle);
      }
      break;
    }
    if (!raw.length) break;

    pages.unshift(raw);
    const oldestOpenMs = raw[0][0];
    coveredMs = Date.now() - oldestOpenMs;
    endTime = oldestOpenMs - 1;

    if (raw.length < MAX_LIMIT_PER_REQUEST) break; // se acabó el historial del símbolo
  }

  ultimaFuenteVelas = 'binance';
  return pages.flat().map(toCandle);
}
