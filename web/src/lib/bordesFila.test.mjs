import assert from 'node:assert/strict';
import { bordesFila } from './bordesFila.js';

// escala lineal: 1 USD = 0,5 px (y crece hacia abajo)
const lineal = { priceToCoordinate: (p) => 1000 - p * 0.5 };
let b = bordesFila(lineal, 100, 10);
assert.deepEqual(b, [1000 - 105 * 0.5, 1000 - 95 * 0.5]);
assert.equal(b[1] - b[0], 5);                       // mismo alto a cualquier precio

// escala logarítmica: la misma fila mide MENOS píxeles a precio alto
const log = { priceToCoordinate: (p) => 1000 - Math.log(p) * 100 };
const bajo = bordesFila(log, 50000, 48), alto = bordesFila(log, 80000, 48);
assert.ok((alto[1] - alto[0]) < (bajo[1] - bajo[0]), 'en log una fila alta es más chica');
assert.ok(bajo[0] < bajo[1] && alto[0] < alto[1]);   // siempre [arriba, abajo]

// fuera de escala
assert.equal(bordesFila({ priceToCoordinate: () => null }, 100, 10), null);
console.log('ok: bordesFila');
