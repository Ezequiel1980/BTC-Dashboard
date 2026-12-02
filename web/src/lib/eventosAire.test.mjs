import assert from 'node:assert/strict';
import { haloEnCeldas, rangosDeVelas, AIRE_MIN_PX } from './eventosPrimitive.js';

// ── haloEnCeldas: el aire se pide en píxeles ──
assert.equal(AIRE_MIN_PX, 3);
assert.deepEqual(haloEnCeldas(7, 4), { haloCols: 1, haloBuckets: 1 }, '4h (columnas de ~7 px): igual que antes');
assert.deepEqual(haloEnCeldas(6, 3), { haloCols: 1, haloBuckets: 1 }, '5m de 12 h (~6 px): igual que antes');
assert.deepEqual(haloEnCeldas(1.05, 3.2), { haloCols: 3, haloBuckets: 1 }, '5m/15m ampliados (~1 px por columna): 3 columnas de aire');
assert.equal(haloEnCeldas(0.2, 3).haloCols, 8, 'tope de columnas');
assert.equal(haloEnCeldas(5, 0.1).haloBuckets, 12, 'tope de escalones');
assert.deepEqual(haloEnCeldas(0, NaN), { haloCols: 1, haloBuckets: 1 }, 'sin medida: el mínimo de siempre');
assert.equal(haloEnCeldas(NaN, 0.5).haloBuckets, 6, 'escalón de medio píxel: 6 escalones = 3 px');

// ── rangosDeVelas con más columnas de aire ──
{
  const times = [0, 1, 2, 3, 4, 5, 6, 7, 8];
  const velas = new Map([[4, [100, 110]]]);                     // una sola vela, en la columna 4
  const r = (op) => rangosDeVelas(times, velas, 2, op);
  const vedada = (rg, c) => Number.isFinite(rg[c * 2]);
  const base = r();                                              // por defecto: 1 columna a cada lado (comportamiento de siempre)
  assert.deepEqual(times.filter((c) => vedada(base, c)), [3, 4, 5]);
  const ancho = r({ haloCols: 3, haloBuckets: 1 });
  assert.deepEqual(times.filter((c) => vedada(ancho, c)), [1, 2, 3, 4, 5, 6, 7]);
  assert.equal(ancho[1 * 2], 98); assert.equal(ancho[1 * 2 + 1], 112);   // rango de la vela ± 1 escalón
  const alto = r({ haloCols: 1, haloBuckets: 4 });
  assert.equal(alto[4 * 2], 92); assert.equal(alto[4 * 2 + 1], 118);
  // sin vela en ninguna columna cercana nada se veda, por grande que sea el halo
  assert.equal(Number.isFinite(rangosDeVelas(times, new Map(), 2, { haloCols: 8, haloBuckets: 12 })[0]), false);
  // el ensanche no se propaga de columna en columna (el halo no crece a lo largo del mapa)
  assert.equal(Number.isFinite(ancho[0]), false, 'la columna 0 queda a 4 de la vela: fuera del halo de 3');
}

console.log('eventosAire.test.mjs OK');
