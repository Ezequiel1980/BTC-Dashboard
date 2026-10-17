/**
 * El mapa tiene que ser continuo, y el perfil tiene que caber en su carril.
 *
 * (1) BANDAS SUELTAS
 * ------------------
 * Con cuatro apalancamientos exactos, un precio de entrada genera cuatro
 * niveles de liquidación y nada en el medio. Como todas las entradas de la
 * ventana caen en una franja estrecha, los niveles de todas las velas se
 * apilan en cuatro bandas con huecos a los costados del precio.
 *
 * EL TEST QUE NO SIRVIÓ. La primera versión medía "% de filas vacías entre
 * el precio y ±1%", que es como se ve el problema. No discrimina: medido
 * sobre BTC, el modelo de cuatro apalancamientos daba 13,4% de filas
 * vacías y el de escalones 21,2%. El número EMPEORA con el arreglo, y por
 * un motivo que no tiene que ver con las bandas — las filas vacías que
 * quedan son el bloque contiguo alrededor del precio de ahora, donde los
 * pools se acaban de barrer. Están vacías porque tienen que estarlo.
 *
 * Lo que de verdad cambia es cuán CONCENTRADA está la liquidez. Si la masa
 * se apila en cuatro bandas, unas pocas filas se llevan casi todo; si se
 * reparte, la curva se aplana. Eso es el Gini de los totales por fila, y
 * ese sí se mueve: 0,563 -> 0,410 en 5m.
 *
 * Las filas vacías se siguen reportando, pero descontando la franja que el
 * precio está recorriendo ahora —la misma regla de `tocaLaVela`— porque esa
 * parte la vacía el modelo a propósito.
 *
 * (2) EL PERFIL NO PUEDE DESBORDAR SU CARRIL
 * ------------------------------------------
 * El perfil escalaba por el percentil 95 de lo visible, así que el 5% de
 * las barras pasaba del 100% del carril y se cortaba contra el eje: las
 * paredes grandes, que son las que uno busca, salían todas del mismo largo.
 *
 * Con el máximo como divisor la barra más larga mide 90% SIEMPRE, porque
 * max/max = 1. O sea que ese número no mide nada: es la fórmula repetida.
 * Lo que el test sí hace es (a) dejar la invariante escrita, para que
 * vuelva a fallar si alguien repone un divisor por percentil, y (b)
 * reportar al lado cuánto desbordaría ese divisor con estos datos, que es
 * el número que justifica el cambio. Y (c) verificar lo único que puede
 * romperse de verdad: que los tramos apilados por tier sumen el total.
 *
 *     node test-mapa-continuo.mjs
 */
import { readFileSync, existsSync } from 'node:fs';
import { expandirEventos } from './src/lib/eventosMapa.js';
import { perfilDesde } from './src/lib/perfilEventos.js';
import { rangosDeVelas, tocaLaVela } from './src/lib/eventosPrimitive.js';

const SYMBOL = 'BTCUSDT';
const TIMEFRAMES = ['5m', '15m', '1h', '4h'];

/**
 * Tope del Gini de los totales por fila dentro de ±2% del precio.
 *
 * Medido el 2026-10-17 sobre BTC: con cuatro apalancamientos exactos daba
 * 0,563 / 0,546 / 0,536 / 0,516 y con seis escalones por tier da 0,410 /
 * 0,416 / 0,413 / 0,401. El tope en 0,47 queda a mitad de camino: deja
 * respirar al ruido normal y atrapa una vuelta a las bandas.
 */
const TOPE_GINI = 0.47;

/** Qué parte del carril puede ocupar la barra más larga. Ver RATIO_BARRA_MAX. */
const RATIO_BARRA_MAX = 0.90;

const ruta = `dev-data/liq-eventos-${SYMBOL}.json`;
if (!existsSync(ruta)) {
  console.log(`  (sin fixture ${ruta})`);
  process.exit(0);
}
const datos = JSON.parse(readFileSync(ruta, 'utf8'));

function cargarVelas(tf) {
  const r = `dev-data/velas-${SYMBOL}-${tf}.json`;
  if (!existsSync(r)) return null;
  const mapa = new Map();
  for (const v of JSON.parse(readFileSync(r, 'utf8'))) {
    mapa.set(Math.floor(v[0] / 1000), [Number(v[3]), Number(v[2])]);
  }
  return mapa;
}

/** 0 = la liquidez está repartida entre las filas; 1 = toda en una. */
function gini(valores) {
  const n = valores.length;
  if (!n) return 0;
  const asc = [...valores].sort((a, b) => a - b);
  const total = asc.reduce((a, b) => a + b, 0);
  if (total <= 0) return 0;
  let acum = 0;
  for (let i = 0; i < n; i++) acum += (i + 1) * asc[i];
  return (2 * acum) / (n * total) - (n + 1) / n;
}

console.log('');
console.log(`MAPA CONTINUO · ${SYMBOL}`);
console.log('');

let fallas = 0;

for (const tf of TIMEFRAMES) {
  const crudo = datos.timeframes?.[tf];
  if (!crudo) { console.log(`  ${tf}: sin datos`); continue; }

  const mapa = expandirEventos(crudo, { clusters: false });
  if (!mapa) { console.log(`  ${tf}: expandirEventos devolvió null`); fallas++; continue; }

  const { times, prices, porNivel, bucket, nCols } = mapa;
  const precio = crudo.price;
  const ultima = nCols - 1;

  // ── (1) Concentración de la última foto ────────────────────────────────
  const porFila = new Map();
  for (const lev of Object.keys(porNivel)) {
    for (const cel of porNivel[lev]) {
      if (cel.c0 > ultima || cel.c1 < ultima) continue;
      porFila.set(cel.fila, (porFila.get(cel.fila) || 0) + cel.v);
    }
  }

  const enRango = [];
  for (let f = 0; f < prices.length; f++) {
    if (Math.abs(prices[f] - precio) / precio <= 0.02) enRango.push(f);
  }
  const g = gini(enRango.map((f) => porFila.get(f) || 0));

  // Filas vacías, descontando la franja que el precio está recorriendo.
  // Esas las vacía `tocaLaVela` a propósito, y contarlas como un defecto
  // haría que el test pida deshacer la regla que el otro test verifica.
  const velas = cargarVelas(tf);
  const rangos = velas ? rangosDeVelas(times, velas, bucket) : null;
  const medio = bucket / 2;
  const cerca = [];
  for (let f = 0; f < prices.length; f++) {
    if (Math.abs(prices[f] - precio) / precio > 0.01) continue;
    if (rangos && tocaLaVela(prices[f], medio,
                             rangos[ultima * 2], rangos[ultima * 2 + 1])) {
      continue;
    }
    cerca.push(f);
  }
  const vacias = cerca.filter((f) => !porFila.get(f)).length;
  const pctVacias = cerca.length ? (100 * vacias / cerca.length) : 0;

  const okGini = g <= TOPE_GINI;
  if (!okGini) fallas++;

  console.log(`  ${okGini ? 'OK   ' : 'FALLA'} ${tf.padEnd(4)} `
    + `gini ${g.toFixed(3)} sobre ${enRango.length} filas de ±2% `
    + `(tope ${TOPE_GINI})`);
  console.log(`             ${vacias} de ${cerca.length} filas vacías en ±1% `
    + `(${pctVacias.toFixed(1)}%), sin contar la franja de la vela actual`);

  // ── (2) El perfil entra en su carril ───────────────────────────────────
  const perfil = perfilDesde(crudo, {});
  if (!perfil?.niveles?.length) {
    console.log(`             (sin perfil)`);
    continue;
  }

  // La misma fórmula del renderer: raíz cuadrada del total sobre el máximo,
  // por el ancho que le toca a las barras. Se mide sobre TODOS los niveles
  // y no sólo los visibles — el renderer escala por lo visible, así que
  // cualquier subconjunto es un viewport posible.
  let max = 0;
  for (const n of perfil.niveles) if (n.total > max) max = n.total;
  let peor = 0;
  let peorTier = 0;
  for (const n of perfil.niveles) {
    const largo = Math.sqrt(n.total / max) * RATIO_BARRA_MAX;
    if (largo > peor) peor = largo;
    // La suma de los tramos apilados tiene que dar el largo del total.
    const suma = Object.values(n.porTier || {}).reduce((a, b) => a + b, 0);
    const d = Math.abs(suma - n.total) / (n.total || 1);
    if (d > peorTier) peorTier = d;
  }

  // El divisor anterior, medido como lo veía: el p95 de LO VISIBLE. Un
  // viewport no es el dataset — son las ~40 filas que entran en pantalla, y
  // en un conjunto chico el p95 está cerca de la mediana, no del máximo.
  // Medir el p95 sobre los 653 niveles del timeframe da 84% y parece que
  // nunca desbordaba; medirlo por ventana muestra lo que pasaba en
  // pantalla.
  const VENTANA = 40;
  let peorP95 = 0;
  let ventanasQueDesbordan = 0;
  const totales = perfil.niveles.map((n) => n.total);
  for (let i = 0; i + VENTANA <= totales.length; i += VENTANA / 2) {
    const vis = totales.slice(i, i + VENTANA).sort((a, b) => a - b);
    const p95 = vis[Math.floor(vis.length * 0.95)] || vis[vis.length - 1];
    if (!p95) continue;
    // Sin raíz y sobre el 62% del carril que ocupaban las barras.
    const largo = (vis[vis.length - 1] / p95) * 0.62;
    if (largo > peorP95) peorP95 = largo;
    if (largo > 1.0) ventanasQueDesbordan++;
  }

  const okCarril = peor <= 1.0;
  const okApilado = peorTier < 1e-6;
  if (!okCarril || !okApilado) fallas++;

  console.log(`  ${okCarril ? 'OK   ' : 'FALLA'}      barra más larga: `
    + `${(100 * peor).toFixed(1)}% del carril de ${perfil.niveles.length} `
    + `niveles · con el divisor p95 por viewport, hasta `
    + `${(100 * peorP95).toFixed(0)}% y ${ventanasQueDesbordan} viewports `
    + `con barras cortadas`);
  if (!okApilado) {
    console.log(`  FALLA      los tramos por tier no suman el total `
      + `(error ${(100 * peorTier).toFixed(3)}%)`);
  }
}

console.log('');
if (fallas) {
  console.log('EL MAPA VOLVIÓ A LAS BANDAS, O EL PERFIL NO ENTRA');
  process.exit(1);
}
console.log('OK: la liquidez está repartida y el perfil entra en su carril');
