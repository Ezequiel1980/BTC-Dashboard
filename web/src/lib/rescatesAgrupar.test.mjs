// node src/lib/rescatesAgrupar.test.mjs — agrupación de series diarias en semanas (lunes) y meses.
import assert from 'node:assert/strict';
import { agrupar } from './rescatesAgrupar.js';

const f = ['2026-11-01', '2026-11-02', '2026-11-08', '2026-11-09', '2026-11-15', '2026-12-01'];   // dom, lun, dom, lun, dom, mar
const v = [1, 2, 3, 4, 5, 6];
assert.deepEqual(agrupar(f, v, 'dia', 'suma'), { fechas: f, datos: v }, 'diario no toca nada');
const sem = agrupar(f, v, 'semana', 'suma');
assert.deepEqual(sem.fechas, ['2026-10-26', '2026-11-02', '2026-11-09', '2026-11-30'], 'las semanas empiezan el lunes: el domingo 1/11 cae en la semana del 26/10');
assert.deepEqual(sem.datos, [1, 2 + 3, 4 + 5, 6]);
const mes = agrupar(f, v, 'mes', 'suma');
assert.deepEqual(mes.fechas, ['2026-11', '2026-12']);
assert.deepEqual(mes.datos, [1 + 2 + 3 + 4 + 5, 6]);
// precios: se queda con el último valor del período y no inventa donde falta
const p = agrupar(f, [10, 11, null, 13, null, null], 'mes', 'ultimo');
assert.deepEqual(p.datos, [13, null]);
assert.deepEqual(agrupar([], [], 'mes', 'suma'), { fechas: [], datos: [] });
console.log('rescatesAgrupar: ok');
