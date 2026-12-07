import assert from 'node:assert/strict';
import { sma, ema, rsi, bollinger, macd, vwap, seriesSobrePrecio, panelesDe, nuevoIndicador, tituloIndicador } from './indicadores.js';

const cerca = (a, b, tol = 1e-9) => assert.ok(Math.abs(a - b) <= tol, `${a} vs ${b}`);

// SMA: ventana móvil y nulos al principio
const s = sma([1, 2, 3, 4, 5], 3);
assert.deepEqual(s, [null, null, 2, 3, 4]);

// EMA: sembrada con la SMA, después alfa = 2/(n+1)
const e = ema([1, 2, 3, 4, 5], 3);
assert.deepEqual(e.slice(0, 2), [null, null]);
cerca(e[2], 2); cerca(e[3], 3); cerca(e[4], 4);   // serie lineal: la EMA sembrada con la SMA la sigue sin retraso

// RSI: sólo subas -> 100; sólo bajas -> 0; en la mitad ~50
assert.equal(rsi([1, 2, 3, 4, 5, 6], 3)[3], 100);
assert.equal(rsi([6, 5, 4, 3, 2, 1], 3)[3], 0);
const r = rsi([1, 2, 1, 2, 1, 2, 1, 2, 1, 2], 4);
assert.ok(r[9] > 40 && r[9] < 60, `RSI alternado ${r[9]}`);
assert.equal(rsi([1, 2], 14).every((x) => x == null), true);   // pocos datos: nada

// Bollinger: serie constante -> bandas pegadas a la media
const b = bollinger([5, 5, 5, 5, 5], 3, 2);
assert.equal(b.sup[4], 5); assert.equal(b.inf[4], 5);
const b2 = bollinger([1, 2, 3], 3, 2);
cerca(b2.medio[2], 2); cerca(b2.sup[2], 2 + 2 * Math.sqrt(2 / 3));

// MACD: la histograma es línea − señal
const cierres = Array.from({ length: 60 }, (_, i) => 100 + Math.sin(i / 4) * 5 + i * 0.1);
const m = macd(cierres, 12, 26, 9);
const k = m.hist.findIndex((x) => x != null);
assert.ok(k >= 33, `primer valor del histograma en ${k}`);
cerca(m.hist[50], m.linea[50] - m.senal[50]);

// VWAP: se reinicia cada día UTC y con volumen 0 no hay valor
const dia = 86400;
const vs = [
  { time: 0, open: 1, high: 3, low: 1, close: 2, volume: 10 },
  { time: 3600, open: 2, high: 4, low: 2, close: 3, volume: 10 },
  { time: dia, open: 9, high: 9, low: 9, close: 9, volume: 5 },
  { time: dia + 3600, open: 9, high: 9, low: 9, close: 9, volume: 0 },
];
const w = vwap(vs, 1);
cerca(w.medio[0], 2);                              // (3+1+2)/3
cerca(w.medio[1], (2 * 10 + 3 * 10) / 20);          // tp1 = 3 -> (2*10+3*10)/20
cerca(w.medio[2], 9);                               // día nuevo: arranca de cero
cerca(w.medio[3], 9);
assert.equal(vwap([{ time: 0, open: 1, high: 1, low: 1, close: 1, volume: 0 }]).medio[0], null);

// Armado de series según el catálogo
const velas = Array.from({ length: 80 }, (_, i) => ({ time: i * 3600, open: 100 + i, high: 102 + i, low: 99 + i, close: 101 + i, volume: 10 + i }));
const ind = [nuevoIndicador('ema', []), { ...nuevoIndicador('sma', []), visible: false }, nuevoIndicador('vwap', []), nuevoIndicador('rsi', []), nuevoIndicador('macd', [])];
const sobre = seriesSobrePrecio(velas, ind);
assert.equal(sobre.length, 1 + 3);                  // EMA + VWAP con 2 bandas; la SMA oculta no cuenta
assert.ok(sobre.every((x) => x.datos.length === velas.length));
const paneles = panelesDe(velas, ind);
assert.deepEqual(paneles.map((p) => p.tipo), ['rsi', 'macd']);
assert.equal(tituloIndicador(ind[3]), 'RSI 14 14');
assert.notEqual(nuevoIndicador('ema', [ind[0]]).color, ind[0].color);   // no repite color

console.log('indicadores.test.mjs OK');
