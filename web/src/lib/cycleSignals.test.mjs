// node src/lib/cycleSignals.test.mjs — clasificación del régimen con la tendencia de fondo del servidor.
import assert from 'node:assert/strict';
import { classifyRegime, explicarFondo } from './cycleSignals.js';

const fondoUp = { estado: 'up', desde: '2026-10-04', precio_desde: 86530, revision: null, hoy: { mayer: 1.1, sma_sube: true }, reglas: 'x' };
const fondoDown = { ...fondoUp, estado: 'down', hoy: { mayer: 0.85, sma_sube: false } };

// La tendencia de fondo manda sobre el Mayer del día: un día con Mayer 0,89 no pasa a R4 si el fondo sigue alcista.
assert.equal(classifyRegime(0, 0, 0.89, 0.3, null, fondoUp).reg, 'R2');
// y un rebote con Mayer 1,06 no pasa a R2 si el fondo es bajista
assert.equal(classifyRegime(0, 0, 1.06, 0.3, { trend: 'down' }, fondoDown).reg, 'R4');
// la "tendencia previa" del navegador ya no influye si hay fondo
assert.equal(classifyRegime(0, 0, 1.0, 0.3, { trend: 'down' }, fondoUp).trend, 'up');
// R1/R3 por conteo de señales siguen mandando
assert.equal(classifyRegime(4, 0, 0.9, 0.3, null, fondoUp).reg, 'R1');
assert.equal(classifyRegime(0, 4, 1.3, 0.8, null, fondoDown).reg, 'R3');
// sin fondo (data.json viejo): la regla anterior como respaldo
assert.equal(classifyRegime(0, 0, 0.9, 0.3, null, null).reg, 'R4');
// R2 con NUPL que no acompaña: indeterminado, no R2 por descarte
assert.equal(classifyRegime(0, 0, 1.1, 0.1, null, fondoUp).reg, null);

// Explicación
const e = explicarFondo({ ...fondoUp, hoy: { mayer: 0.896, sma_sube: true }, revision: { hacia: 'down', cierres_precio: 2, confirmados: 0, necesarios: 4 } });
assert.ok(e.linea.includes('alcista'));
assert.ok(e.revision.includes('10% bajo la SMA200') && e.revision.includes('2 cierre') && e.revision.includes('todavía no'));
assert.equal(explicarFondo(fondoUp).revision, null, 'sin nada en contra no hay revisión');
assert.equal(explicarFondo(null), null);
console.log('cycleSignals: ok');
