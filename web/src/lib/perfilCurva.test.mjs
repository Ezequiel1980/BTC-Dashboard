import assert from 'node:assert/strict';
import { curvaLiquidacion, concentracionTramo } from './perfilCurva.js';

// Filas como las deja perfilReal: de precio alto a bajo. Marca 100, 5 tramos de 20 a 120.
const fila = (desde, hasta, long = 0, short = 0, n = 0) => ({ desde, hasta, long, short, n, posiciones: [] });
const filas = [
  fila(100, 120, 0, 40, 1),   // sobre la marca: cortos 40
  fila(80, 100, 5, 10, 2),    // contiene la marca (100 no, 80<=marca<100 si marca=90)
  fila(60, 80, 30, 0, 1),
  fila(40, 60, 20, 0, 1),
  fila(20, 40, 10, 0, 1),
];
const c = curvaLiquidacion(filas, 90);

// Orden ascendente de precio.
assert.deepEqual(c.buckets.map((b) => b.desde), [20, 40, 60, 80, 100]);
assert.equal(c.idxMarca, 3);

// Largos: acumulan desde la marca hacia ABAJO.
assert.deepEqual(c.buckets.map((b) => b.accLargo), [65, 55, 35, 5, 0]);
assert.equal(c.totalLargo, 65);
// Cortos: acumulan desde la marca hacia ARRIBA.
assert.deepEqual(c.buckets.map((b) => b.accCorto), [0, 0, 0, 10, 50]);
assert.equal(c.totalCorto, 50);
assert.equal(c.maxAcum, 65);
assert.equal(c.maxBarra, 40);
assert.deepEqual(c.fueraDeLado, { largo: 0, corto: 0 });

// Una posición del lado equivocado se ve en las barras pero no entra a la curva, y se informa.
const raras = [
  fila(100, 120, 7, 0, 1),    // largo por ENCIMA de la marca
  fila(80, 100, 0, 3, 1),
  fila(60, 80, 0, 4, 1),      // corto por DEBAJO de la marca
];
const r = curvaLiquidacion(raras, 90);
assert.deepEqual(r.fueraDeLado, { largo: 7, corto: 4 });
assert.equal(r.totalLargo, 0);
assert.equal(r.totalCorto, 3);
assert.equal(r.buckets[2].accLargo, 0);   // el tramo de arriba no acumula largos

// Marca exactamente en el borde inferior del tramo: pertenece a ese tramo (desde <= marca < hasta).
assert.equal(curvaLiquidacion(filas, 80).idxMarca, 3);
assert.equal(curvaLiquidacion(filas, 100).idxMarca, 4);
// Marca fuera del rango: se ancla al extremo, sin romper.
assert.equal(curvaLiquidacion(filas, 500).idxMarca, 4);
assert.equal(curvaLiquidacion(filas, 1).idxMarca, 0);

// Entradas inválidas.
assert.equal(curvaLiquidacion([], 90), null);
assert.equal(curvaLiquidacion(null, 90), null);
assert.equal(curvaLiquidacion(filas, 0), null);
assert.equal(curvaLiquidacion(filas, NaN), null);

// No muta la entrada.
assert.deepEqual(filas.map((f) => f.desde), [100, 80, 60, 40, 20]);

// Concentración por tramo.
const k = concentracionTramo([{ wallet: 'a', usd: 60 }, { wallet: 'a', usd: 20 }, { wallet: 'b', usd: 20 }]);
assert.equal(k.wallet, 'a');
assert.equal(k.pct, 80);
assert.equal(k.nWallets, 2);
assert.equal(concentracionTramo([]), null);
assert.equal(concentracionTramo(null), null);
assert.equal(concentracionTramo([{ wallet: 'a', usd: 0 }]), null);

console.log('perfilCurva: ok');
