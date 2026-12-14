import assert from 'node:assert/strict';
import { anclas, anclaEn, moverAncla, trasladar, cuerpoEn, imanPrecio, velaMasCercana, nuevoId, ordenValido, dibujoValido } from './edicion.js';

// --- anclas por tipo ---
const lin = { id: 'a', type: 'linea', points: [{ time: 1, price: 10 }, { time: 5, price: 20 }] };
const ptsLin = [{ x: 100, y: 200 }, { x: 300, y: 100 }];
assert.equal(anclas(lin, ptsLin).length, 2);
assert.equal(anclaEn(lin, ptsLin, 103, 198)?.id, 'p0');
assert.equal(anclaEn(lin, ptsLin, 300, 102)?.id, 'p1');
assert.equal(anclaEn(lin, ptsLin, 200, 150), null);

const rect = { id: 'r', type: 'rectangulo', points: [{ time: 1, price: 10 }, { time: 5, price: 20 }] };
const ptsRect = [{ x: 100, y: 300 }, { x: 200, y: 100 }];
assert.equal(anclas(rect, ptsRect).length, 4);

// --- mover ancla ---
const l2 = moverAncla(lin, 'p1', { time: 9, price: 30 });
assert.deepEqual(l2.points[1], { time: 9, price: 30 });
assert.deepEqual(lin.points[1], { time: 5, price: 20 }, 'no muta');
// esquinas del rectángulo: c2 = (x de a, y de b)
const r2 = moverAncla(rect, 'c2', { time: 0, price: 25 });
assert.deepEqual(r2.points, [{ time: 0, price: 10 }, { time: 5, price: 25 }]);
const r3 = moverAncla(rect, 'c3', { time: 8, price: 7 });
assert.deepEqual(r3.points, [{ time: 1, price: 7 }, { time: 8, price: 20 }]);
// posición: objetivo y stop sólo cambian de precio
const pos = { id: 'p', type: 'posicion', side: 'long', points: [{ time: 1, price: 100 }, { time: 3, price: 110 }, { time: 3, price: 95 }] };
const pos2 = moverAncla(pos, 'p1', { time: 99, price: 120 });
assert.deepEqual(pos2.points[1], { time: 3, price: 120 });
const pos3 = moverAncla(pos, 'p0', { time: 2, price: 101 });
assert.deepEqual(pos3.points[0], { time: 2, price: 101 });
// el arrastre no puede cruzar la entrada: el stop de un long no pasa por encima de la entrada (el tiempo sí se mueve)
const pos4 = moverAncla(pos, 'p2', { time: 7, price: 105 });
assert.equal(pos4.points[2].price, 95, 'stop por encima de la entrada: se queda donde estaba');
assert.equal(pos4.points[2].time, 3, 'el tiempo de un stop/objetivo no cambia (comparten el de la entrada)');
const pos5 = moverAncla(pos, 'p1', { time: 3, price: 99 });
assert.equal(pos5.points[1].price, 110, 'objetivo por debajo de la entrada: se queda');
const pos6 = moverAncla(pos, 'p0', { time: 2, price: 120 });
assert.equal(pos6.points[0].price, 100, 'entrada por encima del objetivo: se queda');
const corto = { id: 's', type: 'posicion', side: 'short', points: [{ time: 1, price: 100 }, { time: 3, price: 90 }, { time: 3, price: 105 }] };
assert.equal(moverAncla(corto, 'p2', { time: 3, price: 95 }).points[2].price, 105, 'short: el stop no baja de la entrada');
assert.equal(moverAncla(corto, 'p1', { time: 3, price: 80 }).points[1].price, 80, 'short: objetivo más abajo es válido');
assert.ok(ordenValido('long', 100, 110, 95) && !ordenValido('long', 100, 95, 110));
assert.ok(ordenValido('short', 100, 90, 105) && !ordenValido('short', 100, 105, 90));
assert.ok(!ordenValido('long', 100, NaN, 95));

// --- dibujos guardados: sólo los de forma válida ---
assert.ok(dibujoValido(lin) && dibujoValido(pos) && dibujoValido({ id: 'x', type: 'rayoH', points: [{ time: 'abc', price: 5 }] }));
for (const malo of [null, 7, {}, { id: 'a', type: 'linea' }, { id: 'a', type: 'linea', points: null }, { id: 'a', type: 'linea', points: [] },
  { id: 'a', type: 'linea', points: [{ time: 1 }] }, { id: 'a', type: 'linea', points: [{ price: 3 }] }, { id: 'a', type: 'linea', points: [null] },
  { id: 'a', type: 'linea', points: [{ time: NaN, price: 3 }] }, { id: 'a', type: 'linea', points: [{ time: 1, price: '3' }] },
  { type: 'linea', points: [{ time: 1, price: 3 }] }, { id: 'a', points: [{ time: 1, price: 3 }] }]) {
  assert.ok(!dibujoValido(malo), `debería rechazar ${JSON.stringify(malo)}`);
}

// --- trasladar ---
const aTP = (x, y) => ({ time: x / 10, price: 1000 - y });
const mov = trasladar(lin, ptsLin, 50, -20, aTP);
assert.deepEqual(mov.points, [{ time: 15, price: 820 }, { time: 35, price: 920 }]);
assert.equal(trasladar(lin, ptsLin, 50, 0, () => null), null, 'si no se puede convertir, no se mueve');

// --- hit-test del cuerpo ---
assert.ok(cuerpoEn(lin, ptsLin, 200, 150, 1000));
assert.ok(!cuerpoEn(lin, ptsLin, 200, 190, 1000));
const rayo = { id: 'h', type: 'rayoH', points: [{ time: 1, price: 10 }] };
assert.ok(cuerpoEn(rayo, [{ x: 100, y: 50 }], 700, 52, 1000));
assert.ok(!cuerpoEn(rayo, [{ x: 100, y: 50 }], 50, 50, 1000), 'a la izquierda del inicio no es el rayo');
assert.ok(cuerpoEn(pos, [{ x: 100, y: 200 }, { x: 140, y: 120 }, { x: 140, y: 240 }], 500, 150, 1000));
assert.ok(!cuerpoEn(pos, [{ x: 100, y: 200 }, { x: 140, y: 120 }, { x: 140, y: 240 }], 500, 300, 1000));

// --- imán ---
const vela = { open: 100, high: 110, low: 95, close: 105 };
const aY = (p) => 1000 - p * 10;       // 10 px por unidad
assert.equal(imanPrecio(vela, 109.4, aY), 110, 'cerca del máximo: se pega');
assert.equal(imanPrecio(vela, 102.5, aY), 102.5, 'lejos de todo: queda donde está');
assert.equal(velaMasCercana([{ time: 10 }, { time: 20 }, { time: 30 }], 24).time, 20);
assert.equal(velaMasCercana([{ time: 10 }, { time: 20 }, { time: 30 }], 26).time, 30);
assert.equal(velaMasCercana([], 5), null);

// --- ids: tienen que funcionar sin crypto.randomUUID (contexto no seguro, como la VM por HTTP) ---
const original = globalThis.crypto;
Object.defineProperty(globalThis, 'crypto', { value: {}, configurable: true });
const a = nuevoId(), b = nuevoId();
assert.ok(typeof a === 'string' && a.length > 8 && a !== b, 'id sin randomUUID');
Object.defineProperty(globalThis, 'crypto', { value: original, configurable: true });

console.log('edicion.test.mjs: ok');
