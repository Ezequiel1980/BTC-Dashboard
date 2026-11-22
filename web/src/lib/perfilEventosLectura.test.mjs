// lecturaEnPrecio, nivelesClave y fmtCompacto: lo que alimenta el tooltip y las líneas del eje.
import assert from 'node:assert/strict';
import { lecturaEnPrecio, nivelesClave, fmtCompacto } from './perfilEventos.js';

const data = {
  precio: 100, bucket: 1,
  niveles: [
    { precio: 95, total: 50, porTier: { x25: 50 }, lado: 'long' },
    { precio: 98, total: 30, porTier: { x10: 30 }, lado: 'long' },
    { precio: 102, total: 20, porTier: { x50: 20 }, lado: 'short' },
    { precio: 103, total: 70, porTier: { x25: 40, x100: 30 }, lado: 'short' },
    { precio: 110, total: 200, porTier: { x100: 200 }, lado: 'short' },
  ],
  acumulados: {
    short: [{ precio: 102, acumulado: 20 }, { precio: 103, acumulado: 90 }, { precio: 110, acumulado: 290 }],
    long: [{ precio: 98, acumulado: 30 }, { precio: 95, acumulado: 80 }],
  },
};

// arriba del spot: acumulado de shorts hasta ese precio, distancia con signo
let l = lecturaEnPrecio(data, 103);
assert.equal(l.lado, 'short'); assert.equal(l.acumulado, 90); assert.ok(Math.abs(l.distPct - 3) < 1e-9);
assert.equal(l.nivel.total, 70); assert.deepEqual(l.nivel.porTier, { x25: 40, x100: 30 });
// entre niveles: toma el último punto <= precio
assert.equal(lecturaEnPrecio(data, 105).acumulado, 90);
// antes del primer nivel: 0
assert.equal(lecturaEnPrecio(data, 100.5).acumulado, 0);
// abajo: longs, distancia negativa
l = lecturaEnPrecio(data, 95);
assert.equal(l.lado, 'long'); assert.equal(l.acumulado, 80); assert.ok(l.distPct < 0);
assert.equal(lecturaEnPrecio(data, 96.5).acumulado, 30);
// sin nivel en ese precio
assert.equal(lecturaEnPrecio(data, 106).nivel, null);
// entradas inválidas
assert.equal(lecturaEnPrecio(null, 100), null);
assert.equal(lecturaEnPrecio(data, NaN), null);

// niveles clave: mayor primero, separados, máx n
let k = nivelesClave(data, { n: 3, sepPct: 0.01 });
assert.deepEqual(k.map((x) => x.precio), [110, 103, 95]);
assert.equal(k[0].lado, 'short'); assert.equal(k[2].lado, 'long');
// 102 y 103 están a 1% (no menor): con sepPct 0,02 el 102 queda fuera por el 103
k = nivelesClave(data, { n: 5, sepPct: 0.02 });
assert.ok(!k.some((x) => x.precio === 102));
// uno por lado: el mayor de arriba (110) y el mayor de abajo (95)
k = nivelesClave(data, { n: 2, porLado: 1 });
assert.deepEqual(k.map((x) => x.precio).sort((a, b) => a - b), [95, 110]);
assert.deepEqual(nivelesClave(null), []);

assert.equal(fmtCompacto(1234567), '1,23M');
assert.equal(fmtCompacto(12345), '12,3k');
assert.equal(fmtCompacto(2.5e9), '2,50B');
assert.equal(fmtCompacto(NaN), '—');
console.log('ok: perfilEventosLectura');
