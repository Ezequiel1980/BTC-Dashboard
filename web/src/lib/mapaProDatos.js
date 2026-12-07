// Mapa Pro: de dónde salen las velas.
//
// SÓLO de la VM (`/api/velas-<SIM>-<tf>.json`, formato de klines de Binance), igual que el mapa principal (ver fetchKlines en binance.js). Mapa Pro NO habla
// con Binance desde el navegador: el navegador, la VM y el desarrollo salen por la misma IP, y el único que puede tocar la API REST es el cliente de la VM,
// que mide el peso y frena al 70 % del límite (el bloqueo 418 del 2026-10-16 salió de sumar pedidos desde varios lados).

const aVela = (k) => ({ time: Math.round(Number(k[0]) / 1000), open: Number(k[1]), high: Number(k[2]), low: Number(k[3]), close: Number(k[4]), volume: Number(k[5]) });

/** Quita duplicados y ordena por tiempo (si una vela viene repetida queda la última versión). */
export function normalizarVelas(velas) {
  const por = new Map();
  for (const v of velas) if (Number.isFinite(v.time) && Number.isFinite(v.close)) por.set(v.time, v);
  return [...por.values()].sort((a, b) => a.time - b.time);
}

/** Las velas de un timeframe, como las guarda la VM. Lanza si el archivo no está o no tiene forma de lista. */
export async function cargarVelas({ simbolo, tf, fetcher = fetch }) {
  const r = await fetcher(`/api/velas-${simbolo}-${tf}.json`, { cache: 'no-store' });
  if (!r.ok) throw new Error(`velas de la VM: HTTP ${r.status}`);
  const filas = await r.json();
  if (!Array.isArray(filas) || !filas.length) throw new Error('velas de la VM: archivo vacío o con formato inesperado');
  return normalizarVelas(filas.map(aVela));
}
