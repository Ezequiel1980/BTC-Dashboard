import assert from 'node:assert/strict';
import { agrupar, efectos, modoDe, rebasar, recortar, totales, RANGOS } from './treasuryDrain.js';

const filas = [['2026-11-02', 10, 5, 0], ['2026-11-04', -4, 20, 8], ['2026-11-09', 0, -6, 0], ['2026-12-03', 2, 1, 0]];
assert.equal(recortar(filas, 20).length, 1, 'recorta desde la última fecha de los datos');
assert.equal(recortar(filas, null).length, 4);
assert.equal(modoDe(RANGOS.find((r) => r.id === '1y')), 'dia');
assert.equal(modoDe(RANGOS.find((r) => r.id === '4y')), 'semana');
assert.equal(modoDe(RANGOS.find((r) => r.id === 'todo')), 'semana');

const sem = agrupar(filas.slice(0, 3), 'semana');
assert.deepEqual(sem.map((x) => x.fecha), ['2026-11-02', '2026-11-09'], 'semanas que empiezan el lunes');
assert.equal(sem[0].bonos, 6); assert.equal(sem[0].letras, 25); assert.equal(sem[0].rrp, 8);

const e = efectos(sem);
assert.deepEqual(e.bonosSale, [-6, 0]);                      // bonos netos de la semana = +6 -> drena
assert.equal(efectos([{ bonos: 6, letras: 0, rrp: 0 }]).bonosSale[0], -6);
assert.equal(e.rrp[0], -8, 'la parte con RRP queda aparte');
assert.equal(e.letrasSale[0], -(25 - 8), 'el resto de las letras sí drena');
assert.equal(e.letrasVuelve[1], 6, 'emisión neta negativa = devuelve efectivo (barra hacia arriba)');

// el RRP nunca puede superar la emisión neta de letras
assert.equal(efectos([{ bonos: 0, letras: 3, rrp: 10 }]).rrp[0], -3);
assert.equal(efectos([{ bonos: 0, letras: 3, rrp: 10 }]).letrasSale[0], -0);

// rebasar: último dato conocido, base 100 en el primer valor disponible, sin mirar al futuro
const r = rebasar([['2026-11-01', 50], ['2026-11-05', 100]], ['2026-10-30', '2026-11-02', '2026-11-04', '2026-11-06']);
assert.deepEqual(r, [null, 100, 100, 200]);
assert.deepEqual(rebasar(null, ['2026-11-02']), [null]);

const t = totales(sem);
assert.equal(t.bonos, 6); assert.equal(t.letras, 19); assert.equal(t.rrp, 8);
console.log('treasuryDrain ok');
