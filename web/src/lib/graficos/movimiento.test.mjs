import assert from 'node:assert/strict';
import { MOVIMIENTO } from './tema.js';

// Sin window (node): no hay preferencia que respetar, se anima.
const { animar, debeAnimar, easeOutCubic, movimientoReducido } = await import('./movimiento.js');
assert.equal(movimientoReducido(), false);
assert.equal(debeAnimar(100), true);
assert.equal(debeAnimar(MOVIMIENTO.maxPuntosAnimados + 1), false);   // series enormes: no se animan

// prefers-reduced-motion
globalThis.window = { matchMedia: () => ({ matches: true }), localStorage: { getItem: () => null } };
assert.equal(movimientoReducido(), true);
assert.equal(debeAnimar(10), false);
// interruptor propio
globalThis.window = { matchMedia: () => ({ matches: false }), localStorage: { getItem: (k) => (k === 'lt.movimiento' ? 'reducido' : null) } };
assert.equal(movimientoReducido(), true);
// almacenamiento que tira excepción: no rompe
globalThis.window = { matchMedia: () => { throw new Error('x'); }, localStorage: { getItem: () => { throw new Error('x'); } } };
assert.equal(movimientoReducido(), false);
delete globalThis.window;

// pestaña oculta
globalThis.document = { hidden: true };
assert.equal(debeAnimar(10), false);
delete globalThis.document;

// interruptor propio: se recuerda y marca <html>
const { fijarMovimientoReducido, movimientoDelSistema } = await import('./movimiento.js');
const memoria = {};
const clases = new Set();
globalThis.window = { matchMedia: () => ({ matches: false }), localStorage: { getItem: (k) => memoria[k] ?? null, setItem: (k, v) => { memoria[k] = v; } } };
globalThis.document = { hidden: false, documentElement: { classList: { toggle: (c, on) => (on ? clases.add(c) : clases.delete(c)) } } };
assert.equal(movimientoDelSistema(), false);
fijarMovimientoReducido(true);
assert.equal(memoria['lt.movimiento'], 'reducido');
assert.ok(clases.has('lt-sin-movimiento'));
assert.equal(movimientoReducido(), true);
assert.equal(debeAnimar(10), false);
fijarMovimientoReducido(false);
assert.equal(memoria['lt.movimiento'], 'normal');
assert.ok(!clases.has('lt-sin-movimiento'));
assert.equal(movimientoReducido(), false);
delete globalThis.window;
delete globalThis.document;

// easing: extremos exactos y monótono
assert.equal(easeOutCubic(0), 0);
assert.equal(easeOutCubic(1), 1);
assert.ok(easeOutCubic(0.5) > 0.5);

// animar: el ÚLTIMO cuadro es p === 1 exacto, y los intermedios nunca se pasan
const vistos = [];
await new Promise((ok) => animar({ duracion: 60, alCuadro: (p) => vistos.push(p), alTerminar: ok }));
assert.equal(vistos[vistos.length - 1], 1);
assert.ok(vistos.every((p, i) => p >= 0 && p <= 1 && (i === 0 || p >= vistos[i - 1])));
// duración 0: un único cuadro final
const cero = [];
await new Promise((ok) => animar({ duracion: 0, alCuadro: (p) => cero.push(p), alTerminar: ok }));
assert.deepEqual(cero, [1]);
// cancelar: no llama más cuadros
let n = 0;
const cancelar = animar({ duracion: 200, alCuadro: () => { n += 1; } });
cancelar();
await new Promise((r) => setTimeout(r, 80));
assert.equal(n, 0);
console.log('ok: movimiento');
