/**
 * Binance USD-M Futures, consumido directo desde el browser.
 *
 * Binance responde con `access-control-allow-origin: *`, así que no hace falta
 * proxear nada por la VM: las velas vienen de la fuente y sin intermediarios.
 */

const REST = 'https://fapi.binance.com';

export const INTERVALS = [
  { id: '15m', label: '15m' },
  { id: '1h', label: '1H' },
  { id: '4h', label: '4H' },
  { id: '1d', label: '1D' },
  { id: '1w', label: '1W' },
];

/**
 * Velas en el formato que espera lightweight-charts.
 * `time` va en SEGUNDOS UTC; Binance las manda en milisegundos.
 */
export async function fetchKlines(symbol = 'BTCUSDT', interval = '4h', limit = 500) {
  const url = `${REST}/fapi/v1/klines?symbol=${symbol}&interval=${interval}&limit=${limit}`;
  const res = await fetch(url);
  if (!res.ok) throw new Error(`Binance klines: HTTP ${res.status}`);

  const raw = await res.json();
  return raw.map((k) => ({
    time: k[0] / 1000,
    open: Number(k[1]),
    high: Number(k[2]),
    low: Number(k[3]),
    close: Number(k[4]),
  }));
}
