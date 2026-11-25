import assert from 'node:assert/strict';
import { EXPLICACIONES, balance, escenariosLiquidez, senales } from './macroSenales.js';

const por = (ls, id) => ls.find((l) => l.id === id);
const item = (id, ultimo, cambio_4 = 0, serie = null) => ({ id, ultimo, cambio_4, serie: serie ?? Array.from({ length: 60 }, (_, i) => [`2026-01-${(i % 28) + 1}`, i]) });
const base = (extra = {}) => ({ liquidez_neta: null, tasas: null, fondeo: null, credito: { items: [] }, cot_ust: null, ...extra });

// ── sin datos: nada se inventa ──
{
  const ls = senales({});
  assert.ok(ls.length >= 10);
  assert.ok(ls.every((l) => l.estado === 'sin-dato'), 'sin datos, todo "sin-dato"');
  const b = balance(ls);
  assert.equal(b.total, 0);
  assert.match(b.texto, /Sin datos/);
  assert.ok(senales(null).every((l) => l.estado === 'sin-dato'));
}

// ── liquidez: dirección con banda muerta ──
{
  const liq = (c4, c13, neta = 5.8) => base({ liquidez_neta: { resumen: { neta_t: neta, cambio_4s_t: c4, cambio_13s_t: c13 } } });
  assert.equal(por(senales(liq(0.2, 0.1)), 'liquidez').estado, 'favorable');
  assert.equal(por(senales(liq(0.2, null)), 'liquidez').estado, 'favorable', 'sin 13 semanas se juzga por las 4');
  assert.equal(por(senales(liq(-0.2, -0.1)), 'liquidez').estado, 'adverso');
  assert.equal(por(senales(liq(0.2, -0.1)), 'liquidez').estado, 'neutral', 'corto y largo en conflicto');
  assert.equal(por(senales(liq(0.05, 0.5)), 'liquidez').estado, 'neutral', 'exactamente la banda muerta (0,05) no cuenta');
  assert.equal(por(senales(liq(-0.05, -0.5)), 'liquidez').estado, 'neutral');
  assert.equal(por(senales(liq(0.0501, 0)), 'liquidez').estado, 'favorable', 'justo pasada la banda');
  assert.equal(por(senales(liq(null, null)), 'liquidez').estado, 'sin-dato');
}

// ── fondeo: SOFR − IORB ──
{
  const f = (pb) => base({ fondeo: { sofr_iorb_pb: pb, p99_iorb_pb: pb + 8, serie: [] } });
  assert.equal(por(senales(f(-3)), 'fondeo').estado, 'favorable');
  assert.equal(por(senales(f(0)), 'fondeo').estado, 'favorable', 'cero: SOFR igual a IORB');
  assert.equal(por(senales(f(4)), 'fondeo').estado, 'neutral');
  assert.equal(por(senales(f(8)), 'fondeo').estado, 'neutral', '8 pb es el techo de neutral');
  assert.equal(por(senales(f(8.1)), 'fondeo').estado, 'adverso');
  assert.match(por(senales(f(4)), 'fondeo').valor, /\+4\.0 pb/);
}

// ── curva ──
{
  const c = (pb) => base({ tasas: { curva_10_2_pb: pb } });
  assert.equal(por(senales(c(-1)), 'curva').estado, 'adverso');
  assert.equal(por(senales(c(0)), 'curva').estado, 'neutral', 'cero no es invertida');
  assert.equal(por(senales(c(28)), 'curva').estado, 'neutral');
  assert.equal(por(senales(base({ tasas: { curva_10_2_pb: null } })), 'curva').estado, 'sin-dato');
}

// ── cortes por tramos (HY, VIX, MOVE, NFCI): cada límite pertenece al tramo de arriba ──
{
  const cred = (...items) => base({ credito: { items } });
  const casos = [
    ['hy', 'hy', [[3.99, 'favorable'], [4, 'neutral'], [4.99, 'neutral'], [5, 'adverso']]],
    ['vix', 'vix', [[19.9, 'favorable'], [20, 'neutral'], [29.9, 'neutral'], [30, 'adverso']]],
    ['move', 'move', [[79.9, 'favorable'], [80, 'neutral'], [119.9, 'neutral'], [120, 'adverso']]],
    ['nfci', 'nfci', [[-0.4, 'favorable'], [-0.001, 'favorable'], [0, 'neutral'], [0.49, 'neutral'], [0.5, 'adverso']]],
  ];
  for (const [id, idSenal, pares] of casos) {
    for (const [v, esperado] of pares) assert.equal(por(senales(cred(item(id, v))), idSenal).estado, esperado, `${id} ${v}`);
  }
  // el ensanchamiento rápido del HY se menciona
  assert.match(por(senales(cred(item('hy', 3.6, 0.5))), 'hy').lectura, /Se ensanchó/);
  assert.doesNotMatch(por(senales(cred(item('hy', 3.6, 0.49))), 'hy').lectura, /Se ensanchó/);
  // percentil contra su propia serie
  const p = por(senales(cred(item('vix', 59, 0))), 'vix').percentil;
  assert.ok(p > 95, 'el último valor de una serie creciente es de lo más alto de su historia');
}

// ── dólar: variación porcentual a 4 semanas ──
{
  const dol = (ultimo, c4) => base({ credito: { items: [item('dolar', ultimo, c4)] } });
  assert.equal(por(senales(dol(102.1, 2.1)), 'dolar').estado, 'adverso');   // 2,1/100 = +2,1 %
  assert.equal(por(senales(dol(101.9, 1.9)), 'dolar').estado, 'neutral');   // +1,9 %
  assert.equal(por(senales(dol(97.9, -2.1)), 'dolar').estado, 'favorable'); // 2,1/100 = −2,1 %
  assert.equal(por(senales(dol(100, null)), 'dolar').estado, 'sin-dato');
  // la base es el valor de hace 4 semanas, no el de hoy: 123,6 con +2,28 es +1,88 % (neutral), no +1,84 %
  assert.match(por(senales(dol(123.5978, 2.2776)), 'dolar').valor, /\+1\.9 %/);
}

// ── swaps ──
{
  const sw = (v) => base({ credito: { items: [item('swaps', v, 0)] } });
  assert.equal(por(senales(sw(146)), 'swaps').estado, 'favorable');
  assert.equal(por(senales(sw(1000)), 'swaps').estado, 'neutral');
  assert.equal(por(senales(sw(10000)), 'swaps').estado, 'neutral');
  assert.equal(por(senales(sw(10001)), 'swaps').estado, 'adverso');
}

// ── base trade: percentil del corto neto de los fondos apalancados ──
{
  // serie donde el corto neto/OI crece semana a semana: el último es el máximo (percentil 100)
  const ser = (crece) => Array.from({ length: 60 }, (_, i) => ({ fecha: `2026-${i}`, oi: 1000, lev: [100, 100 + (crece ? i : 60 - i) * 10] }));
  const alto = senales(base({ cot_ust: { mercados: { '2Y': { serie: ser(true) }, '10Y': { serie: ser(true) } } } }));
  assert.equal(por(alto, 'basetrade').estado, 'adverso');
  const bajo = senales(base({ cot_ust: { mercados: { '2Y': { serie: ser(false) } } } }));
  assert.equal(por(bajo, 'basetrade').estado, 'favorable');
  // el borde exacto: 48 de 60 valores <= el último (percentil 80,0) ya es adverso; con 47 (78,3) es neutral
  const vals = (cuantosMenores) => [...Array.from({ length: cuantosMenores }, (_, i) => i), ...Array.from({ length: 59 - cuantosMenores }, (_, i) => 100 + i), cuantosMenores];
  const serieV = (vs) => vs.map((v, i) => ({ fecha: `2026-${i}`, oi: 1000, lev: [0, v * 10] }));
  assert.equal(por(senales(base({ cot_ust: { mercados: { '2Y': { serie: serieV(vals(47)) } } } })), 'basetrade').estado, 'adverso');
  assert.equal(por(senales(base({ cot_ust: { mercados: { '2Y': { serie: serieV(vals(46)) } } } })), 'basetrade').estado, 'neutral');
  // borde inferior: 18 de 60 (percentil 30,0) ya NO es favorable; 17 (28,3) sí
  assert.equal(por(senales(base({ cot_ust: { mercados: { '2Y': { serie: serieV(vals(17)) } } } })), 'basetrade').estado, 'neutral');
  assert.equal(por(senales(base({ cot_ust: { mercados: { '2Y': { serie: serieV(vals(16)) } } } })), 'basetrade').estado, 'favorable');
  // menos de 26 semanas: el percentil no se calcula y queda sin dato
  const corta = senales(base({ cot_ust: { mercados: { '2Y': { serie: ser(true).slice(0, 10) } } } }));
  assert.equal(por(corta, 'basetrade').estado, 'sin-dato');
  // oi = 0 no rompe
  assert.equal(por(senales(base({ cot_ust: { mercados: { '2Y': { serie: [{ oi: 0, lev: [0, 0] }] } } } })), 'basetrade').estado, 'sin-dato');
}

// ── balance ──
{
  const L = (...e) => e.map((estado) => ({ estado }));
  assert.match(balance(L('adverso', 'adverso', 'favorable', 'neutral')).texto, /adversas/, 'la mitad o más adversas: tenso');
  assert.match(balance(L('favorable', 'favorable', 'neutral')).texto, /favorables/);
  assert.match(balance(L('favorable', 'adverso', 'neutral')).texto, /mezcladas/);
  const b = balance(L('favorable', 'sin-dato', 'adverso'));
  assert.equal(b.total, 2, 'sin dato no cuenta');
  assert.deepEqual([b.favorable, b.neutral, b.adverso], [1, 0, 1]);
}

// ── escenarios mecánicos de liquidez ──
{
  const d = { liquidez_neta: {
    resumen: { componentes: { walcl_t: 6.7, tga_t: 0.9, rrp_t: 0.0 } },
    serie: Array.from({ length: 52 }, (_, i) => ({ tga_t: 0.8 + i * 0.01 })),
  } };
  const e = escenariosLiquidez(d);
  const g = (id) => e.find((x) => x.id === id);
  assert.ok(Math.abs(g('hoy').neta_t - 5.8) < 1e-9 && g('hoy').delta_t === 0);
  assert.ok(Math.abs(g('tga-').delta_t - 0.2) < 1e-9, 'el Tesoro gasta: la liquidez sube');
  assert.ok(Math.abs(g('tga+').delta_t + 0.2) < 1e-9, 'el Tesoro acumula: la liquidez baja');
  const med = g('mediana');
  assert.ok(med && Math.abs(med.tga_t - 1.06) < 1e-9, 'mediana de 52 valores 0,80..1,31 es el elemento 26 (índice 26) = 1,06');
  assert.ok(Math.abs(med.delta_t - (0.9 - 1.06)) < 1e-9);
  const e25 = escenariosLiquidez({ liquidez_neta: { resumen: d.liquidez_neta.resumen, serie: d.liquidez_neta.serie.slice(-25) } });
  assert.equal(e25.find((x) => x.id === 'mediana'), undefined, '25 semanas no alcanzan para una mediana de 1 año');
  assert.ok(escenariosLiquidez({ liquidez_neta: { resumen: d.liquidez_neta.resumen, serie: d.liquidez_neta.serie.slice(-26) } }).find((x) => x.id === 'mediana'));
  // con poca historia no hay mediana
  assert.equal(escenariosLiquidez({ liquidez_neta: { resumen: d.liquidez_neta.resumen, serie: [] } }).find((x) => x.id === 'mediana'), undefined);
  assert.equal(escenariosLiquidez({}), null);
}

// ── todas las explicaciones están completas ──
for (const [k, v] of Object.entries(EXPLICACIONES)) {
  assert.ok(v.que && v.como && v.ojo, `explicación completa: ${k}`);
}
// cada lectura apunta a una explicación que existe
for (const l of senales({})) assert.ok(EXPLICACIONES[l.tema], `tema ${l.tema} de ${l.id}`);

console.log('macroSenales.test.mjs OK');
