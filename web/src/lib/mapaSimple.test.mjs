import assert from 'node:assert/strict';
import { armarMapa, fmtCorto, nivelesPlanos, techoRedondo } from './mapaSimple.js';

// nivelesPlanos: del modelo por eventos (ya en USD) o de los pools del collector (volumen del activo -> USD con el precio)
let r = nivelesPlanos({ porTier: { x10: { niveles: [{ precio: 99, valor: 5 }, { precio: 101, valor: 0 }] }, x25: { niveles: [{ precio: 98, valor: 2 }] } }, precio: 100 });
assert.equal(r.fuente, 'eventos');
assert.deepEqual(r.niveles.map((n) => [n.tier, n.precio, n.valor]), [['x10', 99, 5], ['x25', 98, 2]]);   // el nivel de valor 0 no entra
r = nivelesPlanos({ pools: { x10: [{ price: 102, volume: 2 }], x50: [{ price: 90, volume: 0 }] }, precio: 100 });
assert.equal(r.fuente, 'cohortes');
assert.deepEqual(r.niveles, [{ precio: 102, tier: 'x10', valor: 200 }]);
assert.equal(nivelesPlanos({ precio: 100 }).niveles.length, 0);

// armarMapa: barras apiladas, rango, acumulados
const niveles = [
  { precio: 95, tier: 'x10', valor: 10 }, { precio: 95.2, tier: 'x25', valor: 5 },   // abajo, misma zona
  { precio: 98, tier: 'x50', valor: 7 },
  { precio: 103, tier: 'x100', valor: 4 }, { precio: 108, tier: 'x10', valor: 6 },    // arriba
  { precio: 200, tier: 'x10', valor: 999 },                                              // fuera del rango
];
const m = armarMapa(niveles, 100, 10, 20);
assert.equal(m.barras.length, 20);
assert.equal(m.lo, 90);
assert.equal(m.hi, 110);
assert.equal(m.totalAbajo, 22);
assert.equal(m.totalArriba, 10);
assert.equal(m.barras.reduce((s, b) => s + b.total, 0), 32, 'lo que está fuera del rango no entra');
// cada barra es la suma de sus apalancamientos
for (const b of m.barras) assert.equal(b.total, b.porTier.x10 + b.porTier.x25 + b.porTier.x50 + b.porTier.x100);
// acumulado abajo: crece hacia la izquierda (se alejan del precio); arriba: crece hacia la derecha
assert.ok(m.cumAbajo[0].valor >= m.cumAbajo[m.cumAbajo.length - 1].valor);
assert.equal(m.cumAbajo[0].valor, 22);
assert.equal(m.cumArriba[m.cumArriba.length - 1].valor, 10);
assert.equal(m.maxBarra, 15);                                                          // 10 + 5 en la misma barra

// apalancamientos visibles: apagar x10 saca sus niveles de las barras y de los acumulados
const sin10 = armarMapa(niveles, 100, 10, 20, ['x25', 'x50', 'x100']);
assert.equal(sin10.totalAbajo, 12);
assert.equal(sin10.totalArriba, 4);

// un rango más chico deja afuera lo lejano
assert.equal(armarMapa(niveles, 100, 5, 20).barras.reduce((s, b) => s + b.total, 0), 10 + 5 + 7 + 4);

// ejes
assert.equal(techoRedondo(3.4e6), 5e6);
assert.equal(techoRedondo(1.2e6), 2e6);
assert.equal(techoRedondo(0), 1);
assert.equal(fmtCorto(3_400_000), '3.4M');
assert.equal(fmtCorto(210_000_000), '210M');
assert.equal(fmtCorto(1_500), '1.5K');
assert.equal(fmtCorto(12), '12');

console.log('mapaSimple: ok');
