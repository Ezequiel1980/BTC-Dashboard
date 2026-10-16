/**
 * Verifica la normalización del mapa por eventos.
 *
 * La pregunta que contesta: con la escala por apalancamiento, ¿el bloque de
 * x100 cercano al precio alcanza el amarillo/rojo, o sigue hundido por las
 * bandas de x25 del borde del rango?
 *
 * Se mide reproduciendo el cálculo del primitive sobre los datos reales, en
 * vez de mirar la pantalla: el color de una celda es una función de los
 * percentiles de su apalancamiento, y eso se puede evaluar sin dibujar.
 *
 *     node test-eventos.mjs
 */
import { readFileSync, existsSync } from 'node:fs';
import { expandirEventos } from './src/lib/eventosMapa.js';

const UMBRAL_Q = 0.50;

/** El nombre del color para un t de 0 a 1, con la rampa del primitive. */
function color(t) {
  if (t <= 0) return 'bajo umbral';
  if (t >= 0.85) return 'ROJO';
  if (t >= 0.60) return 'AMARILLO';
  if (t >= 0.30) return 'VERDE';
  return 'AZUL';
}

function cortes(vals, umbralQ = UMBRAL_Q) {
  const v = [...vals].sort((a, b) => a - b);
  const q = (p) => v[Math.min(Math.floor(v.length * p), v.length - 1)];
  const piso = q(umbralQ);
  const techo = q(0.97);
  return {
    piso,
    rango: Math.max(techo - piso, v[v.length - 1] - piso, 1),
    p50: q(0.5), p97: techo, max: v[v.length - 1], n: v.length,
  };
}

/**
 * La intensidad máxima en una banda de precio, bajo una escala dada.
 *
 * `global = true` junta todos los apalancamientos en una muestra; `false`
 * normaliza cada uno contra el suyo.
 */
function intensidadEnBanda(mapa, piso, techo, global) {
  const niveles = Object.keys(mapa.porNivel);
  const muestras = global
    ? { todos: niveles.flatMap((l) => mapa.porNivel[l].map((c) => c.v)) }
    : Object.fromEntries(niveles.map(
        (l) => [l, mapa.porNivel[l].map((c) => c.v)]));

  const cs = {};
  for (const k of Object.keys(muestras)) {
    if (muestras[k].length) cs[k] = cortes(muestras[k]);
  }

  let mejor = { t: 0, nivel: null, v: 0 };
  for (const lev of niveles) {
    const corte = cs[global ? 'todos' : lev];
    if (!corte) continue;
    for (const cel of mapa.porNivel[lev]) {
      if (cel.precio < piso || cel.precio > techo) continue;
      if (cel.v < corte.piso) continue;
      const t = Math.min(1, (cel.v - corte.piso) / corte.rango);
      if (t > mejor.t) mejor = { t, nivel: lev, v: cel.v };
    }
  }
  return { ...mejor, cortes: cs };
}

let fallas = 0;

const CASOS = [
  // El criterio de aceptación: el bloque de shorts de BTC en 5m.
  { symbol: 'BTCUSDT', tf: '5m', piso: 82600, techo: 83050,
    nombre: 'bloque de shorts 82.650–83.000' },
];

console.log('MAPA POR EVENTOS · intensidad del bloque de la prueba');
console.log('');

for (const caso of CASOS) {
  const ruta = `dev-data/liq-eventos-${caso.symbol}.json`;
  if (!existsSync(ruta)) {
    console.log(`  (sin fixture ${ruta})`);
    continue;
  }
  const d = JSON.parse(readFileSync(ruta, 'utf8'));
  const tf = d.timeframes[caso.tf];
  if (!tf) continue;

  const mapa = expandirEventos(tf, { clusters: true });
  if (!mapa) { console.log('  expandirEventos devolvió null'); fallas++; continue; }

  // Los tiempos TIENEN que ser números (segundos), no strings ISO.
  //
  // `timeScale.timeToCoordinate()` compara contra el tipo con el que se
  // alimentó la serie. Con strings devuelve null en todas las columnas y el
  // mapa se dibuja vacío SIN UN SOLO ERROR en consola: el primitive recorre
  // sus celdas, las descarta por coordenada NaN y termina sin pintar. Es el
  // bug que dejó el modo Eventos en blanco, y es invisible salvo que se
  // chequee el tipo.
  if (typeof mapa.times?.[0] !== 'number') {
    console.log(`  FALLA: times[0] es ${typeof mapa.times?.[0]} ` +
      `(${JSON.stringify(mapa.times?.[0])}), tiene que ser number en segundos`);
    fallas++;
  }
  if (!Number.isFinite(mapa.desde) || !Number.isFinite(mapa.hasta)
      || mapa.hasta <= mapa.desde) {
    console.log('  FALLA: la ventana (desde/hasta) no es un rango válido');
    fallas++;
  }

  console.log(`${caso.symbol} ${caso.tf} · precio ${tf.price.toFixed(0)} · ` +
    `${caso.nombre}`);
  console.log(`  ventana ${((mapa.hasta - mapa.desde) / 3600).toFixed(1)} h · ` +
    `times[0]=${mapa.times[0]} (${typeof mapa.times[0]})`);
  console.log(`  niveles: ` + Object.keys(mapa.porNivel)
    .map((k) => `${k}=${mapa.porNivel[k].length} celdas`).join('  '));
  console.log('');

  for (const global of [true, false]) {
    const r = intensidadEnBanda(mapa, caso.piso, caso.techo, global);
    const etiqueta = global ? 'global          ' : 'por apalancamiento';
    console.log(`  escala ${etiqueta}  t=${r.t.toFixed(2)}  ` +
      `${color(r.t).padEnd(12)} (${r.nivel ?? '-'}, ` +
      `${(r.v / 1e6).toFixed(1)}M)`);
    for (const k of Object.keys(r.cortes)) {
      const c = r.cortes[k];
      console.log(`     ${k.padEnd(6)} n=${String(c.n).padStart(3)} ` +
        `p50 ${(c.p50 / 1e6).toFixed(1)}M  p97 ${(c.p97 / 1e6).toFixed(1)}M  ` +
        `max ${(c.max / 1e6).toFixed(1)}M`);
    }
    console.log('');
  }

  // La condición de aceptación: con escala por apalancamiento el bloque tiene
  // que llegar al menos a amarillo.
  const r = intensidadEnBanda(mapa, caso.piso, caso.techo, false);
  if (r.t < 0.60) {
    console.log(`  FALLA: con escala por apalancamiento el bloque da ` +
      `${color(r.t)} (t=${r.t.toFixed(2)}), se esperaba AMARILLO o ROJO`);
    fallas++;
  } else {
    console.log(`  OK: el bloque llega a ${color(r.t)} con escala por ` +
      `apalancamiento`);
  }
}

console.log('');
console.log(fallas ? `HAY ${fallas} FALLAS` : 'OK');
process.exit(fallas ? 1 : 0);
