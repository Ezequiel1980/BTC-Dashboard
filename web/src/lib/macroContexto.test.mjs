import assert from 'node:assert/strict';
import { percentil, resumenCot, tramo, CATEGORIAS_COT } from './macroContexto.js';

const cerca = (a, b, t = 1e-9) => assert.ok(Math.abs(a - b) < t, `${a} !~ ${b}`);

// percentil: proporción de observaciones <= valor; con poca historia NO se calcula
const h = Array.from({ length: 100 }, (_, i) => i + 1);
cerca(percentil(50, h), 50);
cerca(percentil(100, h), 100);
cerca(percentil(0, h), 0);
assert.equal(percentil(5, [1, 2, 3, 4, 5]), null, 'sobre 5 datos no se calcula');
assert.equal(percentil(NaN, h), null);
assert.equal(percentil(5, null), null);
assert.equal(percentil(5, [...h.slice(0, 30), NaN, undefined]) !== null, true, 'los no finitos no cuentan ni rompen');

// resumenCot
const fila = (fecha, oi, lev) => ({ fecha, oi, dealer: [10, 10], asset: [20, 5], lev, other: [1, 1], nonrept: [3, 4] });
const serie = Array.from({ length: 30 }, (_, i) => fila(`2026-01-${String(i + 1).padStart(2, '0')}`, 1000, [100 + i, 200]));
const r = resumenCot({ serie });
assert.equal(r.fecha, '2026-01-30'); assert.equal(r.semanas, 30);
const lev = r.filas.find((f) => f.clave === 'lev');
assert.equal(lev.largos, 129); assert.equal(lev.cortos, 200); assert.equal(lev.neto, -71);
assert.equal(lev.cambioSemanal, 1);                                         // de −72 a −71
cerca(lev.netoPctOi, -0.071);
cerca(lev.percentil, 100);                                                  // el neto más alto de toda la historia
const asset = r.filas.find((f) => f.clave === 'asset');
assert.equal(asset.neto, 15); assert.equal(asset.cambioSemanal, 0);
assert.equal(r.filas.length, CATEGORIAS_COT.length);
// una sola semana: no hay cambio ni percentil, pero no revienta
const una = resumenCot({ serie: [fila('2026-01-01', 1000, [1, 2])] });
assert.equal(una.filas[0].cambioSemanal, null); assert.equal(una.filas[0].percentil, null);
// sin interés abierto: no divide por cero
const sinOi = resumenCot({ serie: [fila('2026-01-01', 0, [1, 2])] });
assert.equal(sinOi.filas[0].netoPctOi, null);
assert.equal(resumenCot({ serie: [] }), null); assert.equal(resumenCot(null), null);

// tramo: 1 año hacia atrás desde la última fecha
const sem = Array.from({ length: 200 }, (_, i) => ({ fecha: new Date(Date.UTC(2023, 0, 4 + 7 * i)).toISOString().slice(0, 10), neta_t: 5 }));
const ult = sem[sem.length - 1].fecha;
const a1 = tramo(sem, '1y');
assert.ok(a1.length >= 52 && a1.length <= 54, `1 año = ~53 semanas, dio ${a1.length}`);
assert.equal(a1[a1.length - 1].fecha, ult);
assert.ok(tramo(sem, '3y').length > a1.length && tramo(sem, '3y').length <= 158);
assert.equal(tramo(sem, 'todo').length, 200);
assert.deepEqual(tramo([], '1y'), []); assert.deepEqual(tramo(null, '1y'), []);

console.log('macroContexto: OK');
