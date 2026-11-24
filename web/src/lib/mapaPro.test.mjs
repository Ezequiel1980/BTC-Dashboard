import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import {
  ESCALONES, PALETA, alinearConVelas, anchoParaDibujosAlBorde, aplicarTick, casillerosDerecha, escalarRango, extenderVivos, firmaDeRango, colorDePercentil, fmtM, grillaIntensidad, grillasDeValor, imagenDeGrilla, lecturaDeCelda, lecturasDe, vistaDeRango,
} from './mapaPro.js';
import { dibujarCalor, dibujarCalorRectangulos, dibujarPerfil } from './mapaProDibujo.js';
import { cargarVelas, normalizarVelas } from './mapaProDatos.js';
import { carrilPerfil } from './layoutDerecha.js';

const cerca = (a, b, t = 1e-6) => assert.ok(Math.abs(a - b) < t, `${a} !~ ${b}`);

// ── la paleta es la del mapa principal (no se importa de allá: ese archivo no se toca) ──
{
  const fuente = readFileSync(fileURLToPath(new URL('./eventosPrimitive.js', import.meta.url)), 'utf8');
  const bloque = fuente.slice(fuente.indexOf('const PALETA = ['), fuente.indexOf('];', fuente.indexOf('const PALETA = [')));
  const originales = [...bloque.matchAll(/hasta:\s*([\d.]+),\s*color:\s*'(\d+),(\d+),(\d+)',\s*alfa:\s*([\d.]+)/g)]
    .map((m) => ({ hasta: Number(m[1]), color: [Number(m[2]), Number(m[3]), Number(m[4])], alfa: Number(m[5]) }));
  assert.equal(originales.length, 6, 'se leyeron los seis escalones del archivo original');
  assert.deepEqual(PALETA, originales, 'la paleta de Mapa Pro dejó de coincidir con la de eventosPrimitive.js');
  assert.equal(ESCALONES.length, 6);
}

// ── color por percentil: en cada corte salta de escalón; la opacidad escala el alfa ──
assert.deepEqual(colorDePercentil(0.5, 1), [12, 20, 108, Math.round(0.95 * 255)]);
assert.deepEqual(colorDePercentil(0.635, 1).slice(0, 3), [30, 84, 178]);                     // en el corte pasa al siguiente
assert.deepEqual(colorDePercentil(0.634999, 1).slice(0, 3), [12, 20, 108]);
assert.deepEqual(colorDePercentil(0.995, 1).slice(0, 3), [225, 64, 69]);
assert.deepEqual(colorDePercentil(5, 1).slice(0, 3), [225, 64, 69]);                          // fuera de rango: el último
assert.equal(colorDePercentil(0.995, 0.5)[3], Math.round(0.5 * 255));
assert.equal(colorDePercentil(0.995, 7)[3], 255);                                             // la opacidad no pasa de 255

// ── grilla de intensidad ──
// mapa chico: 5 filas (precios 100..104, bucket 1) × 6 columnas; tiempos 0..5
const mapaBase = () => ({
  nRows: 5, nCols: 6, times: [0, 1, 2, 3, 4, 5], prices: [100, 101, 102, 103, 104], bucket: 1,
  porNivel: {
    x25: [
      { fila: 1, c0: 0, c1: 5, precio: 101, v: 10, nivel: 'x25' },
      { fila: 3, c0: 2, c1: 5, precio: 103, v: 50, nivel: 'x25' },
    ],
    x100: [{ fila: 3, c0: 0, c1: 1, precio: 103, v: 1, nivel: 'x100' }],
  },
});
const celda = (t, nCols, f, c) => t[f * nCols + c];
{
  const m = mapaBase();
  const copia = JSON.stringify(m);
  // absoluta: el percentil sale de la curva publicada
  const curva = { qs: [0.1, 0.5, 0.9], v: [1, 10, 100] };
  const t = grillaIntensidad(m, { escala: 'abs', escalaAbs: curva, umbralQ: 0 });
  cerca(celda(t, 6, 1, 3), 0.5);                                                              // 10 USD -> p50
  cerca(celda(t, 6, 3, 3), 0.5 + 0.4 * (40 / 90), 1e-6);                                      // 50 USD interpolado entre p50 y p90
  cerca(celda(t, 6, 3, 0), 0.1);                                                       // el x100 chico también se pinta (percentil 0,1 de la curva)
  assert.equal(celda(t, 6, 0, 3), 0);                                                         // fila sin pools
  assert.equal(JSON.stringify(m), copia, 'grillaIntensidad no modifica el mapa');
  // umbral: lo que queda por debajo no se pinta
  const t2 = grillaIntensidad(m, { escala: 'abs', escalaAbs: curva, umbralQ: 0.3 });
  assert.equal(celda(t2, 6, 3, 0), 0);
  cerca(celda(t2, 6, 1, 3), 0.5);
  // sin curva, 'abs' cae a 'apal' en vez de dibujar sin escala
  const t3 = grillaIntensidad(m, { escala: 'abs', escalaAbs: null, umbralQ: 0 });
  assert.ok(celda(t3, 6, 3, 3) > 0);
}
{
  // global: percentil por rango entre las celdas visibles; el piso (umbral) deja afuera a las de menor valor
  const m = mapaBase();
  const t = grillaIntensidad(m, { escala: 'global', umbralQ: 0.5 });
  cerca(celda(t, 6, 3, 3), 2 / 3);                                                              // 50 USD es la mayor de 3 celdas: percentil 2/3
  cerca(celda(t, 6, 1, 3), 1 / 3);                                                              // 10 USD es el piso (la mediana): entra, con percentil 1/3
  assert.equal(celda(t, 6, 3, 0), 0, '1 USD queda por debajo del piso y no se pinta');
  // apal: cada apalancamiento contra el suyo; el x100 con una sola celda cae en el piso y se pinta con percentil 0
  const a = grillaIntensidad(m, { escala: 'apal', umbralQ: 0 });
  assert.equal(celda(a, 6, 1, 3), 0, 'la menor de su apalancamiento tiene percentil 0 y no se pinta');
  cerca(celda(a, 6, 3, 3), 0.5);
  // vista: con una vista que no incluye las celdas grandes, el percentil se recalcula contra lo visible
  const v = grillaIntensidad(m, { escala: 'global', umbralQ: 0, vista: { c0: 0, c1: 1, f0: 0, f1: 4 } });
  assert.ok(celda(v, 6, 1, 3) > 0, 'sin la celda de 50 en la muestra, la de 10 ya no es la menor');
}
{
  // la vela quita el pool donde el precio pasó (y un bucket de aire / las columnas vecinas)
  const m = mapaBase();
  const velas = new Map([[3, [100.6, 101.4]]]);                                               // la vela de la columna 3 tocó el nivel 101
  const t = grillaIntensidad(m, { velas, escala: 'abs', escalaAbs: { qs: [0.5, 0.9], v: [1, 100] }, umbralQ: 0 });
  assert.equal(celda(t, 6, 1, 3), 0);
  assert.equal(celda(t, 6, 1, 2), 0, 'columna vecina: el halo la apaga también');
  assert.equal(celda(t, 6, 1, 4), 0);
  assert.ok(celda(t, 6, 1, 0) > 0 && celda(t, 6, 1, 5) > 0, 'lejos de la vela el pool se pinta');
  assert.ok(celda(t, 6, 3, 3) > 0, 'el nivel 103 queda a más de un bucket de la vela');
}

// ── imagen: fila 0 = precio más alto; alfa 0 donde no se pinta ──
{
  const t = new Float32Array(5 * 6);
  t[1 * 6 + 2] = 0.8;                                                                         // fila de grilla 1 (precio bajo)
  const img = imagenDeGrilla(t, 5, 6, 1);
  assert.equal(img.width, 6); assert.equal(img.height, 5);
  const k = ((5 - 1 - 1) * 6 + 2) * 4;                                                        // fila de imagen 3
  assert.deepEqual([...img.data.slice(k, k + 4)], [0, 145, 145, 255]);
  assert.equal(img.data.slice(0, 4).every((x) => x === 0), true);
  const medio = imagenDeGrilla(t, 5, 6, 0.5);
  assert.equal(medio.data[k + 3], 128);
}

// ── valores por celda y lectura ──
{
  const g = grillasDeValor(mapaBase());
  assert.equal(g.x25[1 * 6 + 4], 10);
  assert.equal(g.x25[3 * 6 + 1], 0);
  assert.equal(g.x100[3 * 6 + 1], 1);
  const l = lecturaDeCelda(g, 6, 1, 3);
  assert.deepEqual(l, { total: 1, porTier: { x100: 1 } });
  const dos = lecturaDeCelda(g, 6, 3, 3);
  assert.deepEqual(dos, { total: 50, porTier: { x25: 50 } });
  assert.equal(lecturaDeCelda(g, 6, 0, 0), null);
  assert.equal(lecturaDeCelda(g, 6, -1, 0), null);
}

// ── lecturas: sólo lo vivo (long debajo del precio, short encima), acumulado por distancia, sesgo, zonas ──
{
  const perfil = {
    precio: 100,
    niveles: [
      { precio: 99.5, lado: 'long', total: 40, porTier: { x25: 40 } },
      { precio: 97, lado: 'long', total: 100, porTier: { x10: 60, x50: 40 } },
      { precio: 100.5, lado: 'short', total: 10, porTier: { x25: 10 } },
      { precio: 103, lado: 'short', total: 20, porTier: { x100: 20 } },
      { precio: 101, lado: 'long', total: 999, porTier: { x25: 999 } },                       // un long ARRIBA del precio ya se barrió: no cuenta
    ],
  };
  const r = lecturasDe(perfil, 100);
  const d1 = r.distancias.find((d) => d.pct === 1);
  cerca(d1.arriba, 10); cerca(d1.abajo, 40);
  const d5 = r.distancias.find((d) => d.pct === 5);
  cerca(d5.arriba, 30); cerca(d5.abajo, 140);
  assert.ok(r.sesgo < 0, 'más combustible abajo que arriba');
  cerca(r.sesgo, (30 - 140) / 170, 1e-9);
  assert.ok(r.zonasAbajo.length >= 1 && r.zonasArriba.length >= 1);
  assert.ok(r.zonasAbajo.every((z) => z.lado === 'long' && z.borde < 100) && r.zonasArriba.every((z) => z.lado === 'short' && z.borde > 100));
  assert.equal(r.mayorZona.notional, 100);
  // contra un precio vivo que se movió, lo que el precio cruzó deja de contar
  const r2 = lecturasDe(perfil, 98);
  assert.equal(r2.distancias.find((d) => d.pct === 5).abajo, 100, 'sólo queda el long de 97 por debajo de 98');
  assert.equal(lecturasDe(null, 100), null);
  assert.equal(lecturasDe({ niveles: [], precio: 1 }), null);
}

// ── formato ──
assert.equal(fmtM(1234567), '1,23M'); assert.equal(fmtM(12345678), '12,3M'); assert.equal(fmtM(2.5e9), '2,50B'); assert.equal(fmtM(4500), '5k'); assert.equal(fmtM(NaN), '—');

// ── alineación con las velas ──
{
  const velas = [10, 11, 12, 13, 14, 15, 16].map((time) => ({ time, open: 1, high: 1, low: 1, close: 1 }));
  assert.deepEqual(alinearConVelas([12, 13, 14], velas), { idx0: 2, contiguo: true, cubiertas: 3 });
  assert.deepEqual(alinearConVelas([99, 100], velas), { idx0: -1, contiguo: false, cubiertas: 0 });
  const hueco = velas.filter((v) => v.time !== 13);
  const a = alinearConVelas([12, 13, 14], hueco);
  assert.equal(a.contiguo, false); assert.equal(a.cubiertas, 2);                              // falta una vela en el medio: se avisa
  const vr = vistaDeRango(mapaBase(), 2, 3, 5, 101, 102);
  assert.ok(vr.c0 >= 0 && vr.c1 <= 5 && vr.f0 >= 0 && vr.f1 <= 4 && vr.c0 <= vr.c1 && vr.f0 <= vr.f1);
}

// ── dibujo: canvas falso que registra las llamadas ──
const ctxFalso = () => {
  const llamadas = [];
  const reg = (n) => (...a) => { llamadas.push([n, ...a]); };
  const ctx = new Proxy({ llamadas, imageSmoothingEnabled: null }, {
    get: (o, k) => (k in o ? o[k] : reg(String(k))),
    set: (o, k, v) => { o[k] = v; if (k === 'fillStyle') llamadas.push(['fillStyle', v]); return true; },
  });
  return ctx;
};
const tr = { x0: 100, dx: 10, y0: 1100, dy: -10, plot: { x: 0, y: 0, w: 400, h: 300 } };                // x(i)=100+10i ; y(p)=1100-10p
{
  // mapa 6 columnas con idx0=2 → columna c ocupa [x(2+c), x(3+c)] = [120+10c, 130+10c]
  const g = { nCols: 6, nRows: 5, prices: [100, 101, 102, 103, 104], bucket: 1, idx0: 2 };
  const ctx = ctxFalso();
  const r = dibujarCalor(ctx, { fake: 'imagen' }, g, tr, { dpr: 1, rayas: false });
  const di = ctx.llamadas.find((l) => l[0] === 'drawImage');
  assert.ok(di, 'se hizo un drawImage');
  // columnas visibles: 0..4 (la última, la 5, no se dibuja: su ancho es cero); filas: todas
  assert.deepEqual(di.slice(2, 6), [0, 0, 5, 5]);                                              // fuente: sx, sy, sw, sh
  assert.deepEqual(di.slice(6, 10), [120, 1100 - 10 * 104.5, 50, 50]);                        // destino: x(2)=120 … ancho 5 columnas; alto 5 filas de 10 px
  assert.deepEqual(r, { columnas: 5, filas: 5 });
  assert.equal(ctx.llamadas.filter((l) => l[0] === 'drawImage').length, 1, 'UN solo drawImage, no uno por celda');
}
{
  // vista recortada: sólo se pide a la imagen lo que se ve
  const g = { nCols: 6, nRows: 5, prices: [100, 101, 102, 103, 104], bucket: 1, idx0: 2 };
  const ctx = ctxFalso();
  const tr2 = { ...tr, plot: { x: 145, y: 0, w: 20, h: 300 } };                                  // sólo se ven las columnas centradas en x 145..165
  dibujarCalor(ctx, {}, g, tr2, { dpr: 1, rayas: false });
  const di = ctx.llamadas.find((l) => l[0] === 'drawImage');
  assert.ok(di[4] <= 4 && di[4] >= 1, `recorte horizontal: ${di[4]} columnas`);
  // fuera de la pantalla: no dibuja nada
  const ctx2 = ctxFalso();
  const fuera = dibujarCalor(ctx2, {}, g, { ...tr, plot: { x: 1000, y: 0, w: 100, h: 300 } }, { dpr: 1 });
  assert.deepEqual(fuera, { columnas: 0, filas: 0 });
  assert.equal(ctx2.llamadas.some((l) => l[0] === 'drawImage'), false);
}
{
  // la técnica por rectángulos pinta los MISMOS bloques: una fila continua con el mismo valor es UN fillRect
  const g = { nCols: 6, nRows: 5, prices: [100, 101, 102, 103, 104], bucket: 1, idx0: 2 };
  const t = new Float32Array(30);
  for (let c = 0; c < 6; c++) t[1 * 6 + c] = 0.7;                                              // una fila entera con el mismo percentil
  t[3 * 6 + 1] = 0.7; t[3 * 6 + 2] = 0.9;                                                       // dos valores distintos seguidos
  const ctx = ctxFalso();
  const r = dibujarCalorRectangulos(ctx, t, g, tr, { opacidad: 1, dpr: 1 });
  const rects = ctx.llamadas.filter((l) => l[0] === 'fillRect' && l[4] !== 300);              // sin las rayas verticales (alto = plot.h)
  assert.equal(r.columnas, 3, 'tres bloques: la fila completa y dos celdas');
  assert.equal(rects.length, 3);
  const grande = rects.find((l) => l[3] === 50);
  assert.equal(grande[1], 120);                                                                // desde x(2) hasta x(7): 5 columnas (la sexta no se dibuja)
}
{
  // perfil: barras proporcionales al máximo visible y apiladas por apalancamiento
  const perfil = {
    precio: 100, bucket: 1,
    niveles: [
      { precio: 99, lado: 'long', total: 100, porTier: { x10: 40, x50: 60 }, acumulado: 100 },
      { precio: 101, lado: 'short', total: 50, porTier: { x25: 50 }, acumulado: 50 },
    ],
    acumulados: { long: [{ precio: 99, acumulado: 100 }, { precio: 98, acumulado: 130 }], short: [{ precio: 101, acumulado: 50 }, { precio: 102, acumulado: 80 }] },
  };
  const trp = { x0: 0, dx: 10, y0: 200, dy: -1, plot: { x: 0, y: 0, w: 1000, h: 150 } };
  const ctx = ctxFalso();
  const cajas = dibujarPerfil(ctx, perfil, trp);
  assert.equal(cajas.length, 2);
  const grande = ctx.llamadas.filter((l) => l[0] === 'fillRect');
  const anchoTotal = grande.slice(0, 2).reduce((s, l) => s + l[3], 0);
  cerca(anchoTotal, 0.9 * 190, 1e-6);
  cerca(grande[2][3], 0.5 * 0.9 * 190, 1e-6);                                                  // la mitad del máximo mide la mitad: escala lineal, sin comprimir                                                          // la barra más grande ocupa el 90% del carril de 190 px
  assert.deepEqual(dibujarPerfil(ctxFalso(), null, trp), []);
}

// ── velas: sólo de la VM (nunca de Binance) ──
{
  const k = (tt) => [tt * 1000, '1', '2', '0.5', '1.5', '10'];
  const pedidos = [];
  const f = async (url) => { pedidos.push(String(url)); return { ok: true, json: async () => [k(7200), k(3600), k(3600)] }; };
  const v = await cargarVelas({ simbolo: 'BTCUSDT', tf: '1h', fetcher: f });
  assert.deepEqual(v.map((x) => x.time), [3600, 7200], 'sale ordenada y sin repetidas');
  assert.equal(v[0].high, 2); assert.equal(v[0].close, 1.5);
  assert.deepEqual(pedidos, ['/api/velas-BTCUSDT-1h.json'], 'pide un solo archivo local');
  assert.ok(pedidos.every((u) => !/binance/i.test(u)), 'ningún pedido va a Binance');
  await assert.rejects(cargarVelas({ simbolo: 'BTCUSDT', tf: '1h', fetcher: async () => ({ ok: false, status: 404 }) }), /HTTP 404/);
  await assert.rejects(cargarVelas({ simbolo: 'BTCUSDT', tf: '1h', fetcher: async () => ({ ok: true, json: async () => [] }) }), /vac/);
  await assert.rejects(cargarVelas({ simbolo: 'BTCUSDT', tf: '1h', fetcher: async () => ({ ok: true, json: async () => ({ x: 1 }) }) }), /vac|formato/);
  assert.deepEqual(normalizarVelas([{ time: 2, close: 1 }, { time: 1, close: 1 }, { time: 2, close: 9 }, { time: NaN, close: 1 }]).map((x) => [x.time, x.close]), [[1, 1], [2, 9]]);
}

// ── precio en vivo sobre las velas ──
{
  const P = 300;
  const v0 = [{ time: 1200, open: 10, high: 12, low: 9, close: 11 }, { time: 1500, open: 11, high: 13, low: 10, close: 12 }];
  const copia = JSON.stringify(v0);
  // mismo período: extiende máximo, mínimo y cierre, sin tocar la apertura ni la lista original
  const a = aplicarTick(v0, 14, 1500 + 100, P);
  assert.equal(a.length, 2); assert.deepEqual(a[1], { time: 1500, open: 11, high: 14, low: 10, close: 14 });
  assert.equal(JSON.stringify(v0), copia, 'no muta la lista original');
  const b = aplicarTick(a, 9, 1500 + 200, P);
  assert.deepEqual(b[1], { time: 1500, open: 11, high: 14, low: 9, close: 9 });
  // un tick que no cambia nada devuelve LA MISMA lista (no se vuelve a dibujar)
  assert.equal(aplicarTick(v0, 12, 1500 + 10, P), v0);
  // período nuevo: abre una vela desde el cierre anterior
  const c = aplicarTick(v0, 12.5, 1800 + 5, P);
  assert.equal(c.length, 3); assert.deepEqual(c[2], { time: 1800, open: 12, high: 12.5, low: 12, close: 12.5 });
  // archivo atrasado dos períodos: se rellenan velas planas (marcadas) para que el eje siga contiguo
  const d = aplicarTick(v0, 13, 2100 + 5, P);
  assert.deepEqual(d.map((x) => x.time), [1200, 1500, 1800, 2100]);
  assert.equal(d[2].sintetica, true); assert.equal(d[2].open, 12); assert.equal(d[2].close, 12);
  assert.equal(d[3].sintetica, undefined);
  // demasiado atraso: no se inventa nada
  assert.equal(aplicarTick(v0, 13, 1500 + 20 * P, P), v0);
  // entradas inválidas o reloj atrasado: no toca
  assert.equal(aplicarTick(v0, 0, 1600, P), v0); assert.equal(aplicarTick(v0, NaN, 1600, P), v0); assert.equal(aplicarTick([], 5, 1600, P).length, 0);
  assert.equal(aplicarTick(v0, 13, 1300, P), v0);
}

// ── firma del rango: el calor sólo se rehace si cambia el rango de las velas, no su cierre ──
{
  const base = [{ time: 1, open: 1, high: 5, low: 1, close: 3 }, { time: 2, open: 3, high: 6, low: 2, close: 4 }];
  const f0 = firmaDeRango(base);
  assert.equal(firmaDeRango(base.map((v, i) => (i === 1 ? { ...v, close: 5.5 } : v))), f0, 'otro cierre: misma firma (no se rehace el calor)');
  assert.equal(firmaDeRango(base.map((v, i) => (i === 1 ? { ...v, high: 7 } : v))) === f0, false, 'otro máximo: cambia');
  assert.equal(firmaDeRango(base.map((v, i) => (i === 1 ? { ...v, low: 1.5 } : v))) === f0, false, 'otro mínimo: cambia');
  assert.equal(firmaDeRango([...base, { time: 3, open: 4, high: 4, low: 4, close: 4 }]) === f0, false, 'vela nueva: cambia');
  assert.equal(firmaDeRango([]), '0|undefined|');
}

// ── margen derecho y dibujos hasta el borde ──
{
  // el perfil (190 px) queda después de la última vela, con 8 casilleros de aire
  const ancho = 1150; const m = 144; const carril = 190;
  const d = casillerosDerecha(ancho, m, carril);
  const dx = ancho / (m + d);                                                       // ancho de un casillero con ese margen
  assert.ok(d * dx >= carril + 8 * dx - 1e-6, 'entra el perfil más la separación');
  assert.ok((d - 1) * (ancho / (m + d - 1)) < carril + 8 * (ancho / (m + d - 1)), 'y es el mínimo que alcanza');
  assert.ok(casillerosDerecha(1150, 300, 190) > casillerosDerecha(1150, 100, 190), 'con más velas visibles hace falta más margen');
  assert.equal(casillerosDerecha(250, 100, 190), 28, 'panel muy angosto: valor por defecto');
  assert.equal(casillerosDerecha(1150, 0, 190), 28);
  // la primitiva de dibujos corta en (ancho - carril(ancho)): con el ancho que se le da, ese corte cae en el borde del gráfico
  for (const plotW of [600, 800, 1090, 1150, 1500]) {
    const w = anchoParaDibujosAlBorde(plotW, carrilPerfil);
    cerca(carrilPerfil(w).inicio, plotW, 1e-6);
  }
  // un panel chico (carril de 48 px mínimo) también cierra
  cerca(carrilPerfil(anchoParaDibujosAlBorde(120, carrilPerfil)).inicio, 120, 1e-6);
}

// ── escalar un eje: arrastrar sobre la barra de precios o de tiempo ──
{
  const a = escalarRango(100, 200, 2);
  cerca(a.lo, 50); cerca(a.hi, 250);                                               // el doble de ancho, mismo centro (150)
  const c = escalarRango(100, 200, 0.5);
  cerca(c.lo, 125); cerca(c.hi, 175);                                              // la mitad
  const tope = escalarRango(100, 200, 10, { maxAncho: 300 });
  cerca(tope.hi - tope.lo, 300); cerca((tope.lo + tope.hi) / 2, 150);               // el tope no mueve el centro
  const piso = escalarRango(100, 200, 0.001, { minAncho: 20 });
  cerca(piso.hi - piso.lo, 20); cerca((piso.lo + piso.hi) / 2, 150);
  assert.deepEqual(escalarRango(100, 200, 0), { lo: 100, hi: 200 });               // factor inválido: no toca
  assert.deepEqual(escalarRango(100, 200, NaN), { lo: 100, hi: 200 });
  assert.deepEqual(escalarRango(200, 100, 2), { lo: 200, hi: 100 });               // rango invertido: no toca
  const ida = escalarRango(escalarRango(100, 200, 1.7).lo, escalarRango(100, 200, 1.7).hi, 1 / 1.7);
  cerca(ida.lo, 100, 1e-9); cerca(ida.hi, 200, 1e-9);                              // ampliar y volver da el original
}

// ── los pools vivos avanzan con las velas que llegaron después del último cálculo del modelo ──
{
  const mapa = () => ({
    nRows: 3, nCols: 5, times: [0, 300, 600, 900, 1200], prices: [100, 101, 102], bucket: 1, precio: 101,
    porNivel: { x25: [
      { fila: 0, c0: 1, c1: 4, precio: 100, v: 5, nivel: 'x25', vivo: true },       // vivo: llega a la última columna
      { fila: 2, c0: 0, c1: 2, precio: 102, v: 7, nivel: 'x25', vivo: false },      // ya murió dentro del modelo
      { fila: 1, c0: 3, c1: 4, precio: 101, v: 9, nivel: 'x25', vivo: true },
    ] },
  });
  const vela = (time, low, high) => ({ time, open: low, high, low, close: high });
  const m0 = mapa();
  const copia = JSON.stringify(m0);

  // tres velas nuevas que no tocan los niveles de 100 ni 101 (ni 102)
  const a = extenderVivos(m0, [vela(1200, 99, 99.5), vela(1500, 103, 104), vela(1800, 103, 104), vela(2100, 103, 104)]);
  assert.equal(a.nCols, 8); assert.deepEqual(a.times, [0, 300, 600, 900, 1200, 1500, 1800, 2100]);
  assert.equal(a.porNivel.x25[0].c1, 7); assert.equal(a.porNivel.x25[0].vivo, true);       // el vivo avanza hasta la última vela
  assert.equal(a.porNivel.x25[1].c1, 2);                                                   // el muerto no se toca
  assert.equal(JSON.stringify(m0), copia, 'no muta el mapa original');
  assert.equal(a.extendidoEn, 3);

  // la segunda vela nueva (columna 6) toca el nivel 100: el pool llega hasta la columna anterior (5) y deja de estar vivo
  const b2 = extenderVivos(mapa(), [vela(1500, 103, 104), vela(1800, 99.6, 100.4), vela(2100, 103, 104)]);
  assert.equal(b2.porNivel.x25[0].c1, 5); assert.equal(b2.porNivel.x25[0].vivo, false);
  assert.equal(b2.porNivel.x25[2].c1, 7, 'el de 101 no lo toca esa vela: sigue');
  // si la PRIMERA vela nueva ya lo toca, no se extiende nada
  const c = extenderVivos(mapa(), [vela(1500, 99, 100.2)]);
  assert.equal(c.porNivel.x25[0].c1, 4); assert.equal(c.nCols, 6);
  // un hueco entre velas corta la extensión: no se inventa lo que no hay
  const d = extenderVivos(mapa(), [vela(1500, 103, 104), vela(2100, 103, 104)]);
  assert.equal(d.nCols, 6); assert.equal(d.porNivel.x25[0].c1, 5);
  // sin velas posteriores (o sólo las que ya están en el modelo): el mismo objeto
  const m1 = mapa();
  assert.equal(extenderVivos(m1, [vela(900, 99, 99.5), vela(1200, 99, 99.5)]), m1);
  assert.equal(extenderVivos(m1, []), m1); assert.equal(extenderVivos(null, [vela(1500, 1, 2)]), null);
}

console.log('mapaPro.test.mjs OK');
