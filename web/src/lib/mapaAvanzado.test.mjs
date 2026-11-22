import assert from 'node:assert/strict';
import {
  CONFIG_POR_DEFECTO, LIMITE_CELDAS, borrarDisposicion, cargarDisposiciones, cargarUltima, contarCeldas, csvDeVentana, filtrarPorLiquidezMinima,
  guardarDisposicion, guardarUltima, jsonDeVentana, nivelesDesdePerfil, normalizarConfig, ventanaDeMapa,
} from './mapaAvanzado.js';

const cerca = (a, b, t = 1e-6) => assert.ok(Math.abs(a - b) < t, `${a} !~ ${b}`);
const PRECIO = 100;

// niveles planos desde un perfil del modelo por eventos
const perfil = { niveles: [
  { precio: 95, lado: 'long', total: 30, porTier: { x10: 10, x25: 20 } },
  { precio: 105, lado: 'short', total: 7, porTier: { x50: 7 } },
  { precio: 90, lado: 'long', total: 5, porTier: { x100: 5, x10: 0 } },
  { precio: NaN, lado: 'long', total: 9, porTier: { x10: 9 } },
] };
const niveles = nivelesDesdePerfil(perfil);
assert.deepEqual(niveles.map((n) => [n.precio, n.tier, n.valor]), [[95, 'x10', 10], [95, 'x25', 20], [105, 'x50', 7], [90, 'x100', 5]]);   // sin ceros ni NaN
assert.deepEqual(nivelesDesdePerfil(null), []);

// ventana: recorta barras, pero los acumulados son SIEMPRE desde el precio (no arrancan de cero en el borde de la ventana)
const ancha = ventanaDeMapa(niveles, PRECIO, -10, 10, { nBarras: 40 });
const solo = ventanaDeMapa(niveles, PRECIO, -10, -3, { nBarras: 40 });                       // una ventana que NO incluye lo cercano al precio
cerca(ancha.totalAbajo, 35); cerca(ancha.totalArriba, 7);                                    // 10+20+5 abajo, 7 arriba
assert.ok(solo.barras.every((b) => b.x0 < PRECIO * 0.97 + 1e-9));
assert.ok(solo.cumArriba.length === 0 && solo.cumAbajo.length > 0);
const ultimaAbajo = (v, p) => v.cumAbajo.filter((x) => x.precio >= p).length;
// el acumulado en el extremo izquierdo de AMBAS ventanas es el mismo (el total hasta ahí desde el precio)
cerca(ancha.cumAbajo[0].valor, solo.cumAbajo[0].valor);
cerca(ancha.cumAbajo[0].valor, 35);
assert.ok(ultimaAbajo(ancha, PRECIO * 0.9) > 0);
// un nivel CERCANO al precio queda fuera de la ventana (-10,-3) pero SÍ cuenta en el acumulado: el borde izquierdo acumula todo desde el precio
const conCercano = [...niveles, { precio: 98, tier: 'x10', valor: 40 }];
const wCerca = ventanaDeMapa(conCercano, PRECIO, -10, -3, { nBarras: 40 });
assert.ok(wCerca.barras.every((b) => b.x0 < PRECIO * 0.97 + 1e-9), 'la barra de 98 (-2%) está fuera de la ventana');
cerca(wCerca.cumAbajo[0].valor, 75);                                                          // 35 + los 40 del nivel cercano, no sólo lo visible
cerca(wCerca.totalAbajo, 75);
// los acumulados bajan hacia el precio y suben hacia afuera
for (let i = 1; i < ancha.cumAbajo.length; i++) assert.ok(ancha.cumAbajo[i - 1].valor >= ancha.cumAbajo[i].valor - 1e-9);
for (let i = 1; i < ancha.cumArriba.length; i++) assert.ok(ancha.cumArriba[i - 1].valor <= ancha.cumArriba[i].valor + 1e-9);
// bordes invertidos o iguales, precio inválido
assert.deepEqual(ventanaDeMapa(niveles, PRECIO, 5, -5, { nBarras: 40 }).desdePct, -5);
assert.equal(ventanaDeMapa(niveles, PRECIO, 3, 3), null); assert.equal(ventanaDeMapa(niveles, 0, -5, 5), null);
// los apalancamientos ocultos no suman
const sin25 = ventanaDeMapa(niveles, PRECIO, -10, 10, { nBarras: 40, tiers: ['x10', 'x50', 'x100'] });
cerca(sin25.totalAbajo, 15);

// exportar
const csv = csvDeVentana(ancha, { simbolo: 'BTCUSDT' });
const lineas = csv.trim().split('\n');
assert.equal(lineas[0], 'simbolo,precio_desde,precio_hasta,centro,distancia_pct,x10_usd,x25_usd,x50_usd,x100_usd,total_usd,lado,acumulado_usd');
assert.equal(lineas.length, ancha.barras.length + 1);
assert.ok(lineas.every((l) => l.split(',').length === 12), 'todas las filas tienen las mismas columnas');
const sumaCsv = lineas.slice(1).reduce((s, l) => s + Number(l.split(',')[9]), 0);
cerca(sumaCsv, ancha.barras.reduce((s, b) => s + Math.round(b.total), 0), 1);            // el total exportado es el que se ve
assert.ok(lineas.slice(1).some((l) => l.split(',')[10] === 'abajo') && lineas.slice(1).some((l) => l.split(',')[10] === 'arriba'));
// la distancia exportada tiene el signo del lado: negativa abajo del precio, positiva arriba
for (const l of lineas.slice(1)) { const c = l.split(','); assert.equal(Math.sign(Number(c[4])), c[10] === 'abajo' ? -1 : 1, l); }
assert.equal(csvDeVentana(null), '');
const js = JSON.parse(jsonDeVentana(ancha, { simbolo: 'BTCUSDT', generado: 'x' }));
assert.equal(js.simbolo, 'BTCUSDT'); assert.deepEqual(js.ventana_pct, [-10, 10]); assert.equal(js.barras.length, ancha.barras.length); assert.equal(js.total_abajo_usd, 35);
assert.ok(js.unidad.includes('USD') && js.unidad.includes('no contratos'));

// liquidez mínima: filtra celdas chicas, no toca el original, cuenta lo quitado
const mapa = { porNivel: { x10: [{ v: 5 }, { v: 50 }, { v: 500 }], x25: [{ v: 1 }] }, nRows: 1 };
const copia = JSON.stringify(mapa);
const r = filtrarPorLiquidezMinima(mapa, 50);
assert.equal(r.quitadas, 2); assert.deepEqual(r.mapa.porNivel.x10.map((c) => c.v), [50, 500]); assert.deepEqual(r.mapa.porNivel.x25, []);
assert.equal(JSON.stringify(mapa), copia, 'no muta el original');
assert.equal(filtrarPorLiquidezMinima(mapa, 0).mapa, mapa); assert.equal(filtrarPorLiquidezMinima(null, 5).mapa, null);
assert.deepEqual(filtrarPorLiquidezMinima(mapa, 1e9).mapa.porNivel, {});                 // nada alcanza: vacío, no celdas fantasma
assert.equal(contarCeldas(mapa), 4); assert.equal(contarCeldas(null), 0); assert.equal(LIMITE_CELDAS, 60000);

// configuración: robusta ante basura
assert.deepEqual(normalizarConfig(undefined), CONFIG_POR_DEFECTO); assert.deepEqual(normalizarConfig('hola'), CONFIG_POR_DEFECTO); assert.deepEqual(normalizarConfig([1, 2]), CONFIG_POR_DEFECTO);
const rara = normalizarConfig({ simbolo: 'btc usdt;', tf: '3m', niveles: ['x1000'], lados: [], fusion: 7, minUsd: -5, edadHoras: 1e9, umbralQ: 5, opacidad: 'x', escala: 'otra' });
// lo inválido vuelve al valor por defecto; los números fuera de rango se acotan al límite (no se descartan)
assert.deepEqual(rara, { ...CONFIG_POR_DEFECTO, edadHoras: 720, umbralQ: 0.95 });
const buena = normalizarConfig({ simbolo: 'ETHUSDT', tf: '4h', niveles: ['x100', 'x25'], lados: ['short'], fusion: 4, minUsd: 250000, edadHoras: 48, umbralQ: 0.7, opacidad: 0.6, escala: 'apal' });
assert.deepEqual(buena, { simbolo: 'ETHUSDT', tf: '4h', niveles: ['x25', 'x100'], lados: ['short'], fusion: 4, minUsd: 250000, edadHoras: 48, umbralQ: 0.7, opacidad: 0.6, escala: 'apal' });
assert.deepEqual(normalizarConfig(buena), buena, 'normalizar es idempotente');
assert.equal(normalizarConfig({ minUsd: '1000' }).minUsd, 1000); assert.equal(normalizarConfig({ minUsd: null }).minUsd, 0);

// almacenamiento: guardar, listar, borrar; y que no explote sin él
const memoria = () => { const m = new Map(); return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, v), raw: m }; };
const st = memoria();
assert.deepEqual(cargarDisposiciones(st), {});
const g = guardarDisposicion(st, '  Solo shorts grandes  ', { ...buena });
assert.equal(g.ok, true); assert.deepEqual(Object.keys(g.disposiciones), ['Solo shorts grandes']);
assert.deepEqual(cargarDisposiciones(st)['Solo shorts grandes'], buena);
assert.equal(guardarDisposicion(st, '   ', buena).ok, false);
const largo = guardarDisposicion(st, 'x'.repeat(100), buena);
assert.ok(Object.keys(largo.disposiciones).every((k) => k.length <= 40), 'el nombre se recorta al guardar, no sólo al releer');
assert.equal(largo.ok, true); assert.ok(Object.keys(cargarDisposiciones(st)).every((k) => k.length <= 40));
assert.deepEqual(Object.keys(borrarDisposicion(st, 'Solo shorts grandes')), ['x'.repeat(40)]);
st.setItem('liq.mapaAvanzado.disposiciones.v1', '{esto no es json'); assert.deepEqual(cargarDisposiciones(st), {});
st.setItem('liq.mapaAvanzado.disposiciones.v1', JSON.stringify({ a: 5, b: { tf: 'raro' }, c: null })); assert.deepEqual(Object.keys(cargarDisposiciones(st)), ['b']);
assert.equal(cargarDisposiciones(st).b.tf, '1h');
assert.deepEqual(cargarUltima(memoria()), CONFIG_POR_DEFECTO);
assert.equal(guardarUltima(st, buena), true); assert.deepEqual(cargarUltima(st), buena);
const roto = { getItem() { throw new Error('bloqueado'); }, setItem() { throw new Error('cuota'); } };
assert.deepEqual(cargarDisposiciones(roto), {}); assert.deepEqual(cargarUltima(roto), CONFIG_POR_DEFECTO);
assert.equal(guardarUltima(roto, buena), false); assert.equal(guardarDisposicion(roto, 'a', buena).ok, false);
assert.deepEqual(cargarUltima(null), CONFIG_POR_DEFECTO);

console.log('mapaAvanzado: OK');
