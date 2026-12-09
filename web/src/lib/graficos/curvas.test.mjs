import assert from 'node:assert/strict';
import { area, interpolar, segmentosMonotonos, tramos, trazoMonotono, trazoRecto, usarSuave } from './curvas.js';

const P = (ys, dx = 10) => ys.map((y, i) => ({ x: i * dx, y }));

// huecos: null corta, no se interpola a través
assert.equal(tramos(P([1, 2, null, 3, 4, 5])).length, 2);
assert.equal(tramos(P([null, null])).length, 0);
assert.equal(trazoRecto(P([1, null, 2])), '');                    // un punto suelto no hace línea
assert.equal(trazoRecto(P([1, 2])), 'M0,1 L10,2');

// la curva monótona pasa por cada dato y NUNCA se pasa de los extremos entre vecinos (muestreo de la Bézier)
const bez = (a, b, c, d, t) => (1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t * t * c + t ** 3 * d;
const series = [
  [0, 0, 10, 10, 0, 0, -5, -5, 20, 1],      // mesetas y picos
  [1, 5, 2, 8, 3, 9, 1],                    // zigzag
  [0, 1, 100, 101, 102],                    // salto brusco
  [3, 3, 3, 3],                             // plana
  [5, 4, 3, 2, 1],                          // monótona decreciente
];
for (const ys of series) {
  const segs = segmentosMonotonos(P(ys));
  assert.equal(segs.length, ys.length - 1);
  segs.forEach((s, k) => {
    assert.equal(s.p0.y, ys[k]);              // pasa por el dato
    assert.equal(s.p1.y, ys[k + 1]);
    const lo = Math.min(ys[k], ys[k + 1]) - 1e-9;
    const hi = Math.max(ys[k], ys[k + 1]) + 1e-9;
    for (let i = 0; i <= 50; i++) {
      const y = bez(s.p0.y, s.c1.y, s.c2.y, s.p1.y, i / 50);
      assert.ok(y >= lo && y <= hi, `sobrepasa: ${y} fuera de [${lo}, ${hi}] en el tramo ${k} de ${ys}`);
    }
  });
}

// x repetida o decreciente: cae a recta, sin NaN
const rara = segmentosMonotonos([{ x: 0, y: 1 }, { x: 0, y: 2 }, { x: 5, y: 3 }]);
assert.ok(rara.every((s) => [s.c1, s.c2].every((c) => Number.isFinite(c.x) && Number.isFinite(c.y))));
assert.ok(!/NaN/.test(trazoMonotono([{ x: 0, y: 1 }, { x: 0, y: 2 }, { x: 5, y: 3 }])));

// huecos también en la curva suave: dos tramos, dos "M"
assert.equal((trazoMonotono(P([1, 2, 3, null, 5, 4])).match(/M/g) || []).length, 2);

// área: un polígono cerrado por tramo, baja hasta la base
const a = area(P([1, 2, null, 3, 4]), 50);
assert.equal((a.match(/Z/g) || []).length, 2);
assert.ok(a.includes('L10,50') && a.includes('L0,50'));

// suavizado sólo si hay aire entre puntos
assert.equal(usarSuave(30, 300), true);      // 10,3 px por punto
assert.equal(usarSuave(300, 300), false);    // ~1 px por punto: queda recto
assert.equal(usarSuave(1, 300), false);

// interpolar: el final es EXACTAMENTE el destino; los huecos no se animan
assert.deepEqual(interpolar([0, 10, null], [10, 20, 5], 0.5), [5, 15, 5]);
const fin = [1, null, 3];
assert.equal(interpolar([9, 9, 9], fin, 1), fin);
assert.deepEqual(interpolar([9, 9, 9], [1, null, 3], 0), [9, null, 9]);
console.log('ok: curvas');
