import assert from 'node:assert/strict';
import zlib from 'node:zlib';
import { PASO_TF_SEG, crearCache, cuadrosValidos, etiquetaInstante, indiceVigente, leerGzJson, velasCerradas } from './repeticionIntradia.js';

// velas cerradas: la vela que abrió en 3600 con paso 3600 recién cierra en 7200
const velas = [0, 3600, 7200, 10800].map((t) => ({ time: t, close: 1 }));
assert.deepEqual(velasCerradas(velas, 7200, 3600).map((v) => v.time), [0, 3600]);          // la de 7200 abre justo ahora: está en curso
assert.deepEqual(velasCerradas(velas, 7199, 3600).map((v) => v.time), [0]);                // un segundo antes, la de 3600 todavía no cerró
assert.deepEqual(velasCerradas(velas, 100000, 3600).length, 4);
assert.deepEqual(velasCerradas(null, 10, 3600), []);
assert.equal(PASO_TF_SEG['1h'], 3600); assert.equal(PASO_TF_SEG['4h'], 14400);

// índice vigente: el último cuadro con t <= instante
const c = [{ t: 100 }, { t: 200 }, { t: 300 }];
assert.equal(indiceVigente(c, 99), -1);
assert.equal(indiceVigente(c, 100), 0);
assert.equal(indiceVigente(c, 250), 1);
assert.equal(indiceVigente(c, 300), 2);
assert.equal(indiceVigente(c, 10 ** 9), 2);
assert.equal(indiceVigente([], 5), -1); assert.equal(indiceVigente(null, 5), -1);

// etiqueta
assert.equal(etiquetaInstante(Date.UTC(2026, 10, 21, 20, 0)), '2026-11-21 20:00 UTC');

// índice robusto: descarta basura, repetidos y ordena
const crudo = { cuadros: [
  { t: 300, archivo: '20261121T0300Z.json.gz' }, { t: 100, archivo: '20261121T0100Z.json.gz' }, { t: 100, archivo: '20261121T0100Z.json.gz' },
  { t: 'x', archivo: '20261121T0200Z.json.gz' }, { t: 5, archivo: '../etc/passwd' }, { t: 6 }, null, { t: 7, archivo: '20261121T0700Z.json.gz.exe' },
] };
assert.deepEqual(cuadrosValidos(crudo).map((x) => x.t), [100, 300]);
assert.deepEqual(cuadrosValidos(null), []); assert.deepEqual(cuadrosValidos({}), []);

// lectura de un .json.gz real
const obj = { symbol: 'BTCUSDT', t: 1, timeframes: { '1h': { times: [1, 2, 3] } }, texto: 'acentuación ñ' };
const gz = zlib.gzipSync(Buffer.from(JSON.stringify(obj), 'utf-8'));
const ab = gz.buffer.slice(gz.byteOffset, gz.byteOffset + gz.byteLength);
assert.deepEqual(await leerGzJson(ab), obj);
await assert.rejects(() => leerGzJson(new TextEncoder().encode('esto no es gzip').buffer));

// caché: tope y recencia
const k = crearCache(2);
k.set('a', 1); k.set('b', 2);
assert.equal(k.get('a'), 1);                 // 'a' pasa a ser el más nuevo
k.set('c', 3);                               // se va 'b', no 'a'
assert.equal(k.get('b'), undefined); assert.equal(k.get('a'), 1); assert.equal(k.get('c'), 3); assert.equal(k.size, 2);

console.log('repeticionIntradia: OK');
