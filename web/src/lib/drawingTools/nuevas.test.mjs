import assert from 'node:assert/strict';
import { construir, cuerpoNuevoEn, defExtra, opcionesPorDefecto, esTipoNuevo, ajustesDe, HERRAMIENTAS_EXTRA, NIVELES_RETROCESO } from './nuevas.js';
import { puntosDe, tipoDe, HERRAMIENTAS, defDe } from './herramientas.js';
import { anclas, cuerpoEn } from './edicion.js';

const cerca = (a, b, t = 1e-6) => assert.ok(Math.abs(a - b) <= t, `${a} vs ${b}`);
const W = 800, H = 400;
const mk = (type, pts, extra = {}) => {
  const def = HERRAMIENTAS_EXTRA.find((h) => h.type === type);
  return { id: 'x', type, points: pts.map(([time, price]) => ({ time, price })), opciones: opcionesPorDefecto(def), ...extra };
};

// la lista del mapa principal NO cambió y las herramientas nuevas se encuentran aparte
assert.equal(HERRAMIENTAS.length, 8);
assert.equal(puntosDe('fibExtension'), 3);
assert.equal(puntosDe('lineaH'), 1);
assert.equal(tipoDe('fibRetroceso'), 'fibRetroceso');
assert.equal(tipoDe('posicionLong'), 'posicion');
assert.equal(tipoDe('linea'), 'linea');
assert.equal(defDe('regla').label, 'Regla');
assert.ok(esTipoNuevo('fibCanal') && !esTipoNuevo('rectangulo'));
assert.ok(ajustesDe('linea').length === 2 && ajustesDe('fibRetroceso').length > 0);

// cada dibujo lleva SU copia de opciones
const o1 = opcionesPorDefecto(defExtra('fibRetroceso')); o1.niveles[0].on = false;
assert.equal(opcionesPorDefecto(defExtra('fibRetroceso')).niveles[0].on, true);

// retroceso: 0 en el segundo punto, 1 en el primero; 0.5 al medio; los niveles apagados no se dibujan
{
  const d = mk('fibRetroceso', [[0, 200], [10, 100]]);                 // de 200 a 100 (bajó)
  const pts = [{ x: 100, y: 100 }, { x: 300, y: 300 }];                // y de pantalla: 200 arriba -> 100 abajo
  const g = construir(d, pts, W, H);
  const hor = g.lineas.filter((l) => l.y1 === l.y2);
  const por = (v) => hor.find((l) => Math.abs(l.y1 - (300 + (100 - 300) * v)) < 1e-6);
  assert.ok(por(0) && por(0.5) && por(1) && por(0.618));
  assert.equal(hor.length, NIVELES_RETROCESO.filter((n) => n.on).length);
  // el texto del 0.5 trae el precio 150
  assert.ok(g.textos.some((t) => t.t.startsWith('0.5') && t.t.includes('150')), JSON.stringify(g.textos.map((t) => t.t)));
  // extender a la derecha llega al borde
  d.opciones.extDer = true;
  assert.equal(construir(d, pts, W, H).lineas.find((l) => l.y1 === l.y2).x2, W);
  // apagar el relleno y la tendencia
  d.opciones.fondo = false; d.opciones.tendencia = false;
  const g2 = construir(d, pts, W, H);
  assert.equal(g2.rellenos.length, 0);
  assert.equal(g2.lineas.filter((l) => l.dash).length, 0);
}

// extensión: nivel 1 = C + (B − A)
{
  const d = mk('fibExtension', [[0, 100], [10, 200], [20, 150]]);
  const pts = [{ x: 0, y: 300 }, { x: 100, y: 100 }, { x: 200, y: 200 }];
  const g = construir(d, pts, W, H);
  const uno = g.lineas.find((l) => l.y1 === l.y2 && Math.abs(l.y1 - (200 + (100 - 300) * 1)) < 1e-6);
  assert.ok(uno, 'nivel 1 en C + (B-A)');
  assert.ok(g.textos.some((t) => t.t.startsWith('1 ') && t.t.includes('250')));      // 150 + 100
  assert.equal(construir(mk('fibExtension', [[0, 1], [1, 2]]), pts.slice(0, 2), W, H).lineas.length, 1);   // con 2 puntos sólo el borrador
}

// canal: nivel 0 sobre la base, nivel 1 sobre el tercer punto
{
  const d = mk('fibCanal', [[0, 100], [10, 110], [5, 120]]);
  const pts = [{ x: 100, y: 300 }, { x: 300, y: 200 }, { x: 200, y: 150 }];
  const g = construir(d, pts, W, H);
  const lv = g.lineas.filter((l) => !l.dash);
  const yBase = 300 + ((200 - 300) / 200) * (200 - 100);   // 250 en x=200
  const ancho = 150 - yBase;                                // -100
  assert.ok(lv.some((l) => Math.abs(l.y1 - 300) < 1e-6));                                 // v=0 en el inicio de la base
  assert.ok(lv.some((l) => Math.abs((l.y1 + (l.y2 - l.y1) * (200 - l.x1) / (l.x2 - l.x1)) - (yBase + ancho)) < 1e-6));   // v=1 pasa por el 3er punto
}

// zona temporal: líneas verticales en la sucesión
{
  const g = construir(mk('fibTiempo', [[0, 1], [1, 2]]), [{ x: 100, y: 10 }, { x: 110, y: 20 }], W, H);
  const xs = g.lineas.filter((l) => l.x1 === l.x2).map((l) => l.x1);
  assert.deepEqual(xs, [100, 110, 120, 130, 150, 180, 230, 310, 440, 650, 990]);
}

// círculos: el nivel 1 pasa por los dos puntos
{
  const g = construir(mk('fibCirculos', [[0, 1], [1, 2]]), [{ x: 0, y: 0 }, { x: 60, y: 80 }], W, H);
  const c1 = g.circulos.find((c) => Math.abs(c.r - 50) < 1e-9);
  assert.ok(c1); cerca(c1.cx, 30); cerca(c1.cy, 40);
}

// abanico: cada rayo parte del primer punto
{
  const g = construir(mk('fibAbanico', [[0, 1], [1, 2]]), [{ x: 100, y: 100 }, { x: 200, y: 300 }], W, H);
  assert.ok(g.lineas.length >= 3 && g.lineas.every((l) => l.x1 === 100 && l.y1 === 100));
  assert.ok(g.lineas.every((l) => l.x2 === W));
}

// líneas básicas
{
  const gh = construir(mk('lineaH', [[0, 123]]), [{ x: 50, y: 70 }], W, H);
  assert.deepEqual([gh.lineas[0].x1, gh.lineas[0].x2, gh.lineas[0].y1], [0, W, 70]);
  assert.ok(gh.textos[0].t.includes('123'));
  const gv = construir(mk('lineaV', [[0, 1]]), [{ x: 50, y: 70 }], W, H);
  assert.deepEqual([gv.lineas[0].y1, gv.lineas[0].y2], [0, H]);
  assert.equal(construir(mk('cruz', [[0, 1]]), [{ x: 5, y: 5 }], W, H).lineas.length, 2);
  const rayo = construir(mk('rayo', [[0, 1], [1, 2]]), [{ x: 100, y: 100 }, { x: 200, y: 150 }], W, H).lineas[0];
  assert.equal(rayo.x2, W); cerca(rayo.y2, 100 + 0.5 * 700);
  const ext = construir(mk('lineaExt', [[0, 1], [1, 2]]), [{ x: 100, y: 100 }, { x: 200, y: 150 }], W, H).lineas[0];
  assert.equal(ext.x1, 0); assert.equal(ext.x2, W);
  const ang = construir(mk('angulo', [[0, 1], [1, 2]]), [{ x: 0, y: 100 }, { x: 100, y: 0 }], W, H);
  assert.ok(ang.textos[0].t.startsWith('45.0'));
  const info = construir(mk('lineaInfo', [[0, 100], [3600, 110]], { intervaloSeg: 3600 }), [{ x: 0, y: 100 }, { x: 100, y: 0 }], W, H);
  assert.ok(info.textos[0].t.includes('1 velas') && info.textos[0].t.includes('10'));
  // la tendencia de siempre extendida
  const tend = { id: 't', type: 'linea', points: [{ time: 0, price: 1 }, { time: 1, price: 2 }], opciones: { extDer: true } };
  assert.equal(construir(tend, [{ x: 100, y: 100 }, { x: 200, y: 150 }], W, H).lineas[0].x2, W);
}

// anclas y selección
{
  const d = mk('fibExtension', [[0, 1], [1, 2], [2, 3]]);
  const pts = [{ x: 0, y: 300 }, { x: 100, y: 100 }, { x: 200, y: 200 }];
  assert.equal(anclas(d, pts).length, 3);
  assert.ok(cuerpoEn(d, pts, 150, 200 + (100 - 300) * 1, W, 6, H));       // sobre el nivel 1
  assert.ok(!cuerpoEn(d, pts, 150, 395, W, 6, H));                       // lejos
  const h = mk('lineaH', [[0, 1]]);
  assert.ok(cuerpoEn(h, [{ x: 50, y: 70 }], 700, 72, W, 6, H));          // a todo el ancho
  assert.ok(cuerpoNuevoEn(mk('lineaV', [[0, 1]]), [{ x: 50, y: 70 }], 51, 300, W, H));
  // las de siempre no cambian
  assert.ok(cuerpoEn({ type: 'linea', points: [{}, {}] }, [{ x: 0, y: 0 }, { x: 100, y: 100 }], 50, 50, W));
}

// ───────── canales, tridentes, formas y flechas ─────────
{
  // regresión: cierres que suben 1 por vela -> línea con esa pendiente y bandas pegadas (residuo 0)
  const velas = Array.from({ length: 10 }, (_, i) => ({ time: i * 60, close: 100 + i }));
  const conv = { x: (t) => t, y: (p) => 1000 - p, velas };
  const d = mk('regresion', [[0, 100], [540, 109]]);
  const g = construir(d, [{ x: 0, y: 900 }, { x: 540, y: 891 }], W, H, undefined, conv);
  const media = g.lineas.find((l) => l.dash);
  assert.equal(media.x1, 0); assert.equal(media.x2, 540);
  cerca(media.y1, 900); cerca(media.y2, 891);
  const bandas = g.lineas.filter((l) => !l.dash);
  assert.equal(bandas.length, 2);
  bandas.forEach((l) => { cerca(l.y1, 900, 1e-6); cerca(l.y2, 891, 1e-6); });   // sin dispersión, las bandas coinciden con la media
  // con ruido las bandas se separan
  const ruido = velas.map((v, i) => ({ ...v, close: v.close + (i % 2 ? 2 : -2) }));
  const g2 = construir(d, [{ x: 0, y: 900 }, { x: 540, y: 891 }], W, H, undefined, { ...conv, velas: ruido });
  const [sup, inf] = g2.lineas.filter((l) => !l.dash);
  assert.ok(Math.abs(sup.y1 - inf.y1) > 4);
  // extender a la derecha llega al borde
  d.opciones.extDer = true;
  assert.equal(construir(d, [{ x: 0, y: 900 }, { x: 540, y: 891 }], W, H, undefined, conv).lineas.find((l) => !l.dash).x2, W);
  // sin velas: cae a la línea simple en vez de romper
  assert.equal(construir(mk('regresion', [[0, 1], [1, 2]]), [{ x: 0, y: 0 }, { x: 10, y: 10 }], W, H, undefined, null).lineas.length, 1);
  // y se puede seleccionar con el convertidor
  assert.ok(cuerpoEn(mk('regresion', [[0, 100], [540, 109]]), [{ x: 0, y: 900 }, { x: 540, y: 891 }], 270, 895.5, W, 6, H, conv));
}

{
  // tridente: la mediana pasa por el medio de b y c; las paralelas tienen su misma pendiente
  const pts = [{ x: 100, y: 300 }, { x: 200, y: 100 }, { x: 300, y: 200 }];
  const g = construir(mk('tridente', [[0, 1], [1, 2], [2, 3]]), pts, W, H);
  const med = g.lineas.find((l) => l.x1 === 100 && l.y1 === 300 && !l.dash);
  const m = (med.y2 - med.y1) / (med.x2 - med.x1);
  cerca(m, (150 - 300) / (250 - 100));                 // hacia el medio (250,150)
  const par = g.lineas.filter((l) => !l.dash && l !== med);
  assert.equal(par.length, 2);
  par.forEach((l) => cerca((l.y2 - l.y1) / (l.x2 - l.x1), m));
  // Schiff: la mediana parte del medio de a-b
  const gs = construir(mk('tridenteSchiff', [[0, 1], [1, 2], [2, 3]]), pts, W, H);
  assert.ok(gs.lineas.some((l) => l.x1 === 150 && l.y1 === 200));
  assert.equal(construir(mk('tridente', [[0, 1], [1, 2]]), pts.slice(0, 2), W, H).lineas.length, 1);   // con 2 puntos: sólo el borrador
}

{
  // canal plano: la horizontal está en el tercer punto
  const g = construir(mk('canalPlano', [[0, 1], [1, 2], [2, 3]]), [{ x: 100, y: 300 }, { x: 300, y: 200 }, { x: 200, y: 100 }], W, H);
  assert.ok(g.lineas.some((l) => l.y1 === 100 && l.y2 === 100));
  assert.equal(g.rellenos.length, 1);
  // rectángulo rotado: 4 lados y el lado c-a perpendicular
  const r = construir(mk('rectRotado', [[0, 1], [1, 2], [2, 3]]), [{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 30, y: 40 }], W, H);
  assert.equal(r.lineas.length, 4);
  assert.deepEqual(r.rellenos[0].poli.map((q) => q.map(Math.round)), [[0, 0], [100, 0], [100, 40], [0, 40]]);
  // círculo: radio = distancia; elipse: semiejes del recuadro
  const c = construir(mk('circulo', [[0, 1], [1, 2]]), [{ x: 10, y: 10 }, { x: 13, y: 14 }], W, H).circulos[0];
  assert.equal(c.r, 5);
  const e = construir(mk('elipse', [[0, 1], [1, 2]]), [{ x: 0, y: 0 }, { x: 80, y: 40 }], W, H).circulos[0];
  assert.deepEqual([e.cx, e.cy, e.r, e.ry], [40, 20, 40, 20]);
  assert.ok(cuerpoNuevoEn(mk('elipse', [[0, 1], [1, 2]]), [{ x: 0, y: 0 }, { x: 80, y: 40 }], 80, 20, W, H));      // sobre el borde derecho
  assert.ok(!cuerpoNuevoEn(mk('elipse', [[0, 1], [1, 2]]), [{ x: 0, y: 0 }, { x: 80, y: 40 }], 40, 20, W, H));     // el centro no es borde
  // triángulo
  const t = construir(mk('triangulo', [[0, 1], [1, 2], [2, 3]]), [{ x: 0, y: 0 }, { x: 10, y: 0 }, { x: 5, y: 8 }], W, H);
  assert.equal(t.lineas.length, 3); assert.equal(t.rellenos.length, 1);
}

{
  // polilínea: n puntos -> n-1 segmentos; cerrada suma uno; la trayectoria termina en flecha
  const pts5 = [0, 1, 2, 3, 4].map((i) => ({ x: i * 10, y: i * i }));
  const pl = mk('polilinea', pts5.map((_, i) => [i, i]));
  assert.equal(construir(pl, pts5, W, H).lineas.length, 4);
  pl.opciones.cerrar = true;
  assert.equal(construir(pl, pts5, W, H).lineas.length, 5);
  const tr = mk('trayectoria', pts5.map((_, i) => [i, i]));
  const gt = construir(tr, pts5, W, H);
  assert.equal(gt.lineas.length, 4); assert.equal(gt.rellenos.length, 1);
  assert.equal(puntosDe('polilinea'), Infinity);
  // flechas: la punta está en el segundo punto
  const f = construir(mk('flecha', [[0, 1], [1, 2]]), [{ x: 0, y: 0 }, { x: 50, y: 0 }], W, H);
  assert.deepEqual(f.rellenos[0].poli[0], [50, 0]);
  // marcador de flecha y flechas de un clic se seleccionan por su relleno
  const mf = mk('marcadorFlecha', [[0, 1], [1, 2]]);
  assert.ok(cuerpoNuevoEn(mf, [{ x: 0, y: 100 }, { x: 80, y: 100 }], 40, 101, W, H));
  const fa = mk('flechaArriba', [[0, 1]]);
  assert.ok(cuerpoNuevoEn(fa, [{ x: 200, y: 200 }], 200, 215, W, H));          // el cuerpo cae debajo de la punta
  const fb = construir(mk('flechaAbajo', [[0, 1]]), [{ x: 200, y: 200 }], W, H).rellenos[0].poli;
  assert.ok(fb.every(([, y]) => y <= 200));                                  // la de abajo se dibuja hacia arriba del punto
  // todas las herramientas nuevas tienen id único y puntos > 0
  const ids = HERRAMIENTAS_EXTRA.map((h) => h.id);
  assert.equal(new Set(ids).size, ids.length);
  assert.ok(HERRAMIENTAS_EXTRA.every((h) => h.puntos >= 1));
}

console.log('nuevas.test.mjs OK');
