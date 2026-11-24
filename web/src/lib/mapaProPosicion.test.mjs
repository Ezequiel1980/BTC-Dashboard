import assert from 'node:assert/strict';
import { POSICION_POR_DEFECTO, armarPosicion, conPrecios, invertirPosicion, normalizarCfgPosicion, resumenPosicion } from './mapaProPosicion.js';

const cerca = (a, b, t = 1e-9) => assert.ok(Math.abs(a - b) < t, `${a} !~ ${b}`);

// armar: long con stop 1 % y R:R 2 sobre 100
{
  const p = armarPosicion({ side: 'long', entrada: 100, time: 50, stopPct: 1, rr: 2 });
  assert.deepEqual(p.map((x) => x.time), [50, 50, 50]);
  cerca(p[0].price, 100); cerca(p[1].price, 102); cerca(p[2].price, 99);            // entrada, objetivo, stop
  const s = armarPosicion({ side: 'short', entrada: 100, time: 50, stopPct: 1, rr: 2 });
  cerca(s[1].price, 98); cerca(s[2].price, 101);                                    // un short es el espejo
}

// resumen: distancias, R:R y tamaño por riesgo (el stop a 2 USD de distancia: con 1 USD de distancia multiplicar y dividir darían lo mismo)
{
  const d = { type: 'posicion', side: 'long', points: armarPosicion({ side: 'long', entrada: 200, time: 1, stopPct: 1, rr: 3 }) };
  const r = resumenPosicion(d, { riesgoUsd: 50 });
  cerca(r.stopPct, 1); cerca(r.objetivoPct, 3); cerca(r.rr, 3);
  cerca(r.tamano.monedas, 25);                                                      // 50 USD de riesgo ÷ 2 USD de distancia al stop
  cerca(r.tamano.nocional, 25 * 200); cerca(r.tamano.gananciaUsd, 25 * 6); cerca(r.tamano.perdidaUsd, 50);
  assert.equal(resumenPosicion(d, { riesgoUsd: 0 }).tamano, null);
  const sinStop = { ...d, points: [d.points[0], d.points[1], { ...d.points[2], price: 200 }] };
  assert.equal(resumenPosicion(sinStop).rr, null, 'stop sobre la entrada: sin R:R, no se divide por cero');
  assert.equal(resumenPosicion(sinStop, { riesgoUsd: 10 }).tamano, null);
}

// validar el orden de los precios
{
  const d = { id: 'a', type: 'posicion', side: 'long', color: '#fff', points: [{ time: 1, price: 100 }, { time: 2, price: 104 }, { time: 3, price: 98 }] };
  const ok = conPrecios(d, { entrada: 101, stop: 99, objetivo: 106 });
  assert.equal(ok.error, undefined);
  assert.deepEqual(ok.d.points.map((p) => p.price), [101, 106, 99]);
  assert.deepEqual(ok.d.points.map((p) => p.time), [1, 2, 3], 'los tiempos no se tocan');
  assert.equal(ok.d.color, '#fff'); assert.equal(d.points[0].price, 100, 'no muta el original');
  assert.match(conPrecios(d, { entrada: 101, stop: 102, objetivo: 106 }).error, /long/);          // stop arriba de la entrada en un long
  assert.match(conPrecios(d, { entrada: 101, stop: 99, objetivo: 100 }).error, /long/);           // objetivo debajo
  assert.match(conPrecios(d, { entrada: NaN, stop: 99, objetivo: 106 }).error, /números/);
  assert.match(conPrecios(d, { entrada: 101, stop: 0, objetivo: 106 }).error, /números/);
  const corto = { ...d, side: 'short' };
  assert.equal(conPrecios(corto, { entrada: 100, stop: 102, objetivo: 96 }).error, undefined);
  assert.match(conPrecios(corto, { entrada: 100, stop: 98, objetivo: 96 }).error, /short/);
  assert.match(conPrecios(corto, { entrada: 100, stop: 100, objetivo: 96 }).error, /short/, 'igual a la entrada no vale');
}

// invertir: espeja las distancias y cambia el lado; hacerlo dos veces devuelve el original
{
  const d = { type: 'posicion', side: 'long', points: armarPosicion({ side: 'long', entrada: 100, time: 1, stopPct: 1, rr: 2 }) };
  const i = invertirPosicion(d);
  assert.equal(i.side, 'short'); cerca(i.points[1].price, 98); cerca(i.points[2].price, 101);
  const v = invertirPosicion(i);
  assert.equal(v.side, 'long'); v.points.forEach((p, k) => cerca(p.price, d.points[k].price));
  assert.equal(d.side, 'long', 'no muta');
  assert.equal(conPrecios(i, { entrada: 100, stop: 101, objetivo: 98 }).error, undefined, 'el resultado es una posición válida');
}

// configuración: lo inválido vuelve al valor por defecto y lo fuera de rango se acota
{
  assert.deepEqual(normalizarCfgPosicion(null), POSICION_POR_DEFECTO);
  assert.deepEqual(normalizarCfgPosicion({ modo: 'rarisimo', stopPct: 'x', rr: null, riesgoUsd: undefined }), POSICION_POR_DEFECTO);
  const c = normalizarCfgPosicion({ modo: 'tres-clics', stopPct: 9999, rr: -3, riesgoUsd: -5 });
  assert.equal(c.modo, 'tres-clics'); assert.equal(c.stopPct, 50); assert.equal(c.rr, 0.2); assert.equal(c.riesgoUsd, 0);
  assert.deepEqual(normalizarCfgPosicion(normalizarCfgPosicion({ stopPct: 3, rr: 1.5 })), normalizarCfgPosicion({ stopPct: 3, rr: 1.5 }), 'idempotente');
}

console.log('mapaProPosicion.test.mjs OK');
