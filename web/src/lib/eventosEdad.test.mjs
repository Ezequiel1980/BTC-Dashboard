import assert from 'node:assert/strict';
import { columnaMinimaPorEdad, expandirEventos } from './eventosMapa.js';
import { perfilDesde } from './perfilEventos.js';

// Un timeframe sintético: 13 columnas de 1 hora (00:00 ... 12:00), 3 filas de precio.
const times = Array.from({ length: 13 }, (_, i) => `2026-11-21T${String(i).padStart(2, '0')}:00:00Z`);
const tf = {
  times,
  prices: [99, 100, 101],
  bucket: 1,
  price: 100,
  segments: {
    x25: {
      long: [
        [0, 0, 12, 10],    // fila 0: ya existía al empezar la ventana y sigue vivo (VIEJO)
        [1, 8, 12, 20],    // fila 1: nació en la columna 8 (4 h antes del final) y sigue vivo
        [1, 2, 5, 7],      // fila 1: nació en la columna 2 y murió en la 5 (VIEJO, ya muerto)
      ],
      short: [
        [2, 11, 12, 30],   // fila 2: nació hace 1 h y sigue vivo
      ],
    },
  },
};

// ── columnaMinimaPorEdad ───────────────────────────────────────────────────
assert.equal(columnaMinimaPorEdad(tf, 0), 0, '0 = sin filtro');
assert.equal(columnaMinimaPorEdad(tf, undefined), 0);
assert.equal(columnaMinimaPorEdad(tf, -5), 0, 'un valor negativo no filtra');
assert.equal(columnaMinimaPorEdad(tf, 4), 8, 'las últimas 4 h arrancan en la columna 8');
assert.equal(columnaMinimaPorEdad(tf, 1), 11);
assert.equal(columnaMinimaPorEdad(tf, 12), 0, 'una ventana igual a todo el tramo = todas las columnas');
assert.equal(columnaMinimaPorEdad(tf, 9999), 0, 'más horas que la ventana = todo');
assert.equal(columnaMinimaPorEdad(tf, 0.5), 12, 'media hora: sólo la última columna');
assert.equal(columnaMinimaPorEdad({ times: [] }, 5), 0, 'sin columnas no rompe');
assert.equal(columnaMinimaPorEdad(null, 5), 0);
assert.equal(columnaMinimaPorEdad({ times: ['no es fecha'] }, 5), 0, 'una fecha ilegible no filtra (no esconde datos)');

const celdas = (mapa) => Object.values(mapa.porNivel).flat();
const filas = (mapa) => [...new Set(celdas(mapa).map((c) => c.fila))].sort();

// ── expandirEventos ────────────────────────────────────────────────────────
const todos = expandirEventos(tf, { clusters: false });
assert.deepEqual(filas(todos), [0, 1, 2], 'sin filtro están las tres filas');

const igual = expandirEventos(tf, { clusters: false, edadMaxHoras: 0 });
assert.deepEqual(JSON.parse(JSON.stringify(igual)), JSON.parse(JSON.stringify(todos)),
  'edadMaxHoras = 0 deja el mapa EXACTAMENTE como estaba (cero regresión)');
const enorme = expandirEventos(tf, { clusters: false, edadMaxHoras: 9999 });
assert.deepEqual(JSON.parse(JSON.stringify(enorme)), JSON.parse(JSON.stringify(todos)), 'más horas que la ventana = igual a todos');

const ult4 = expandirEventos(tf, { clusters: false, edadMaxHoras: 4 });
assert.deepEqual(filas(ult4), [1, 2], 'últimas 4 h: se van los dos pools viejos (fila 0, y el muerto de la fila 1)');
const c1 = celdas(ult4).filter((c) => c.fila === 1);
assert.equal(c1.length, 1);
assert.equal(c1[0].v, 20, 'en la fila 1 queda SÓLO el pool nacido en la columna 8 (el de 7 no)');
assert.equal(c1[0].c0, 8);
assert.equal(c1[0].vivo, true, 'el pool vivo sigue marcado como vivo');

const ult1 = expandirEventos(tf, { clusters: false, edadMaxHoras: 1 });
assert.deepEqual(filas(ult1), [2], 'última hora: sólo el short de la fila 2');

assert.equal(expandirEventos(tf, { clusters: false, edadMaxHoras: 0.5, niveles: ['x25'], sides: ['long'] }), null,
  'si no queda ningún pool el mapa es null (como con cualquier otro filtro vacío)');

// El filtro y la fusión de filas conviven
const fus = expandirEventos(tf, { clusters: false, fusion: 2, edadMaxHoras: 4 });
assert.ok(fus && celdas(fus).every((c) => c.c0 >= 8), 'con fusión de filas el filtro sigue aplicando por columna de nacimiento');

// ── perfilDesde: el perfil de la derecha respeta el mismo filtro ────────────
const perfilTodos = perfilDesde(tf, {});
const sumaTotal = (p) => p.niveles.reduce((s, n) => s + n.total, 0);
assert.equal(sumaTotal(perfilTodos), 10 + 20 + 30, 'sin filtro: todo lo vivo (el pool muerto no cuenta)');
assert.equal(sumaTotal(perfilDesde(tf, { edadMaxHoras: 0 })), 60);
assert.equal(sumaTotal(perfilDesde(tf, { edadMaxHoras: 4 })), 20 + 30, 'últimas 4 h: sin el pool viejo que sigue vivo');
assert.equal(sumaTotal(perfilDesde(tf, { edadMaxHoras: 1 })), 30);
assert.equal(perfilDesde(tf, { edadMaxHoras: 0.5, sides: ['long'] }), null);

console.log('eventosEdad.test: OK');
