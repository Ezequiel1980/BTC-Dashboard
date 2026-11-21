import assert from 'node:assert/strict';
import fs from 'node:fs';
import { expandirEventos } from './eventosMapa.js';
import { perfilDesde } from './perfilEventos.js';
import { cortarEnColumna, velasDiarias, columnaDeFecha, fechaDeColumna, cierresPorColumna, paredesCercanas } from './repeticion.js';

const dias = (n) => Array.from({ length: n }, (_, i) => new Date(Date.UTC(2026, 0, 1 + i)).toISOString().replace('.000Z', 'Z'));
const precios = Array.from({ length: 21 }, (_, i) => 80 + i * 2);               // 80..120, de a 2

function base() {
  return {
    timeframe: '1d', times: dias(10), prices: [...precios], bucket: 2, bucket_pct: 2, price: 100, unidad: 'usd', decay: false, rango_pct: 20,
    // campos agregados con la ventana completa: NO deben viajar al corte
    acumulados: { x: 1 }, paredes: { x: 1 }, percentiles: { x: 1 }, totales_por_nivel: { x: 1 }, escala_abs: { x: 1 }, ratio_largos: 9, pools_en_ventana: 5,
    segments: {
      x10: {
        long: [[8, 0, 3, 5], [8, 4, 9, 7], [10, 2, 2, 3], [12, 5, 9, 11]],
        short: [[14, 3, 6, 4], [14, 7, 9, 6], [2, 0, 9, 99]],
      },
    },
  };
}

// ── forma del corte ──
let c = cortarEnColumna(base(), 4);
assert.equal(c.times.length, 5);
assert.deepEqual(c.times, dias(10).slice(0, 5));
for (const k of ['acumulados', 'paredes', 'percentiles', 'totales_por_nivel', 'escala_abs', 'ratio_largos', 'pools_en_ventana']) assert.equal(c[k], undefined, `${k} no debe viajar`);
// lo que nace después del corte desaparece; lo que seguía en pie queda con c1 = último
assert.deepEqual(c.segments.x10.long, [[8, 0, 3, 5], [8, 4, 4, 7], [10, 2, 2, 3], [12, 5 > 4 ? undefined : 0, 0, 0]].filter((s) => s[1] !== undefined));
assert.deepEqual(c.segments.x10.short, [[14, 3, 4, 4], [2, 0, 4, 99]]);
// corte fuera de rango se acota
assert.equal(cortarEnColumna(base(), 999).times.length, 10);
assert.equal(cortarEnColumna(base(), -5).times.length, 1);
assert.equal(cortarEnColumna({}, 3), null);

// ── recorte de filas alrededor del precio de ese día ──
c = cortarEnColumna(base(), 4, { precioRef: 100, rangoPct: 0.1 });         // 90..110
assert.deepEqual(c.prices, [90, 92, 94, 96, 98, 100, 102, 104, 106, 108, 110]);
assert.equal(c.price, 100);
// la fila 8 (precio 96) pasa a ser la 3; la 2 (84) y la 12 (104 -> pero nace en 5) quedan fuera/afuera
assert.deepEqual(c.segments.x10.long.map((s) => s[0]), [3, 3, 5]);
assert.equal(c.segments.x10.short.length, 1);                              // sólo la fila 14 (108); la fila 2 (84) está fuera del rango
assert.equal(cortarEnColumna(base(), 4, { precioRef: 1e9, rangoPct: 0.1 }), null);

// ── NO SE FILTRA EL FUTURO: alterar todo lo posterior al corte no cambia nada de lo que se ve ──
function futuroAlterado(tf, cut) {
  const t = JSON.parse(JSON.stringify(tf));
  for (const lados of Object.values(t.segments)) {
    for (const lado of Object.keys(lados)) {
      lados[lado] = lados[lado].map(([f, c0, c1, v]) => (c0 > cut ? [f, c0, c1, v * 1000 + 7] : [f, c0, c1 > cut ? c1 + 0 : c1, v]));
      lados[lado].push([5, cut + 1, cut + 3, 1e12], [6, cut + 2, cut + 2, 1e12]);        // pools que nacen en el futuro
    }
  }
  // un pool vivo que en la realidad murió DESPUÉS del corte: da igual cuándo
  t.segments.x10.long = t.segments.x10.long.map(([f, c0, c1, v]) => (c0 <= cut && c1 > cut ? [f, c0, 9, v] : [f, c0, c1, v]));
  t.times = t.times.map((x, i) => (i > cut ? '2099-01-01T00:00:00Z' : x));
  t.price = 12345; t.paredes = { futuro: true }; t.percentiles = { q: 'futuro' };
  return t;
}
for (const cut of [0, 3, 4, 6, 8]) {
  const a = cortarEnColumna(base(), cut, { precioRef: 100, rangoPct: 0.2 });
  const b = cortarEnColumna(futuroAlterado(base(), cut), cut, { precioRef: 100, rangoPct: 0.2 });
  assert.deepEqual(a, b, `el corte en ${cut} depende del futuro`);
  assert.deepEqual(expandirEventos(a, { clusters: false }), expandirEventos(b, { clusters: false }));
  assert.deepEqual(perfilDesde(a), perfilDesde(b));
}

// ── el estado cortado coincide con la columna del mapa completo ──
// valor por fila en la columna `cut` del mapa completo vs. última columna del cortado (sin recorte de filas)
function columna(mapa, col, nRows) {
  const v = new Array(nRows).fill(0);
  for (const celdas of Object.values(mapa.porNivel)) for (const ce of celdas) if (ce.c0 <= col && ce.c1 >= col) v[ce.fila] += ce.v;
  return v;
}
for (const cut of [1, 3, 4, 6, 9]) {
  const completo = expandirEventos(base(), { clusters: false });
  const corte = expandirEventos(cortarEnColumna(base(), cut), { clusters: false });
  assert.deepEqual(columna(corte, cut, 21), columna(completo, cut, 21), `columna ${cut}`);
}

// ── los módulos existentes no cambian: sin cortar, el resultado es el de siempre ──
const sinCortar = expandirEventos(base(), { clusters: false });
assert.equal(sinCortar.nCols, 10);

// ── ayudantes ──
const crudas = [[Date.UTC(2026, 0, 1), '100', '110', '95', '105'], [Date.UTC(2026, 0, 2), '105', '120', '100', '118']];
const v = velasDiarias(crudas);
assert.deepEqual(v[1], { time: Date.UTC(2026, 0, 2) / 1000, open: 105, high: 120, low: 100, close: 118 });
assert.deepEqual(velasDiarias(null), []);
assert.deepEqual(cierresPorColumna(dias(3), v), [105, 118, null]);
assert.equal(columnaDeFecha(dias(10), '2026-01-05'), 4);
assert.equal(columnaDeFecha(dias(10), '2030-01-05'), -1);
assert.equal(fechaDeColumna(dias(10), 2), '2026-01-03');

// paredes: más fuerte primero, separadas por lado del precio, dentro de la distancia máxima
const perf = perfilDesde(cortarEnColumna(base(), 9, { precioRef: 100, rangoPct: 0.2 }));
const w = paredesCercanas(perf, { n: 3, maxDistPct: 0.2 });
assert.ok(w.arriba.every((x) => x.dist > 0) && w.abajo.every((x) => x.dist < 0));
assert.ok(w.arriba.length + w.abajo.length > 0);
for (const lista of [w.arriba, w.abajo]) for (let i = 1; i < lista.length; i++) assert.ok(lista[i - 1].total >= lista[i].total);
assert.deepEqual(paredesCercanas(null), { arriba: [], abajo: [] });

// ── con datos reales (si el fixture está): ningún campo agregado viaja y las columnas coinciden ──
const ruta = new URL('../../dev-data/liq-eventos-BTCUSDTLARGO.json', import.meta.url);
if (fs.existsSync(ruta)) {
  const tf = JSON.parse(fs.readFileSync(ruta, 'utf-8')).timeframes['1d'];
  const completo = expandirEventos(tf, { clusters: false });
  for (const cut of [60, 200, 300]) {
    const corte = expandirEventos(cortarEnColumna(tf, cut), { clusters: false });
    assert.equal(corte.nCols, cut + 1);
    const a = columna(corte, cut, tf.prices.length);
    const b = columna(completo, cut, tf.prices.length);
    for (let i = 0; i < a.length; i++) assert.ok(Math.abs(a[i] - b[i]) < 1e-6 * Math.max(1, b[i]), `fila ${i} col ${cut}`);
  }
}

console.log('repeticion: OK');
