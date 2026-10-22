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
 * reparte, la curva se aplana. Eso es el Gini de los totales por fila.
 *
 * SOBRE TODAS LAS COLUMNAS, NO SOBRE LA ÚLTIMA. La primera versión medía
 * la última foto —una columna— y daba 0,563 contra 0,410, una mejora que
 * parecía enorme. Era en buena parte suerte: el Gini de una columna
 * suelta va de 0,17 a 0,71 DENTRO DEL MISMO MAPA, o sea que su variación
 * natural es más ancha que el efecto que se quiere detectar. Un test
 * construido sobre eso falla o pasa según el día.
 *
 * Con la mediana sobre todas las columnas el número se queda quieto y la
 * mejora se ve como es, más chica:
 *
 *                       5m      15m     1h      4h
 *     4 apalancamientos 0,586   0,577   0,557   0,353
 *     24 escalones      0,498   0,419   0,480   0,379
 *
 * En 4h el estadístico NO distingue —da parecido con los dos modelos— así
 * que ahí se reporta pero no se exige. Un test que no puede fallar cuando
 * el defecto está presente no prueba nada, y decirlo es mejor que dejar
 * un OK que no significa nada.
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
 * (3) EL RAYADO HORIZONTAL
 * ------------------------
 * Un pool cae en UNA fila. Con los escalones de apalancamiento los niveles
 * se acercaron, pero siguen siendo discretos: en 5m dos escalones vecinos
 * caen en filas separadas por una o dos, y la del medio recibe menos.
 *
 * EL SEGUNDO TEST QUE NO SIRVIÓ. La consigna pedía "% de filas vacías
 * alternadas en ±2% < 10%". Da CERO antes y después: las filas no quedan
 * vacías, quedan tenues. Y medir el hundimiento sobre el valor crudo
 * tampoco lo encuentra —0,2% en 5m— porque la diferencia de valor entre
 * una fila y su vecina es de un 10%.
 *
 * Donde sí está es en el ESCALÓN DE PALETA. La rampa tiene seis escalones,
 * y un 10% de diferencia alcanza para saltar uno: la fila sale de otro
 * color y el ojo lee una raya. Medido así da 9,7% en 5m, 11,9% en 15m,
 * 8,1% en 1h y 3,3% en 4h.
 *
 *     node test-mapa-continuo.mjs
 */
import { readFileSync, existsSync } from 'node:fs';
import { expandirEventos } from './src/lib/eventosMapa.js';
import { perfilDesde } from './src/lib/perfilEventos.js';
import {
  percentilAbsoluto, rangosDeVelas, tocaLaVela,
} from './src/lib/eventosPrimitive.js';

const SYMBOL = 'BTCUSDT';
const TIMEFRAMES = ['5m', '15m', '1h', '4h'];

/**
 * Tope de la MEDIANA del Gini por columna, dentro de ±2% del precio.
 *
 * 0,54 queda por encima de los tres valores medidos con escalones —0,498 /
 * 0,419 / 0,480— y por debajo de los tres del modelo de cuatro
 * apalancamientos —0,586 / 0,577 / 0,557—, que es el defecto que tiene que
 * atrapar. El margen es chico porque el efecto es chico: no da para más.
 */
const TOPE_GINI = 0.54;

/**
 * Timeframes donde el Gini discrimina. En 4h da 0,353 con el modelo viejo
 * y 0,379 con el nuevo: no separa, así que exigirlo sería un OK vacío.
 */
const GINI_EXIGIBLE = new Set(['5m', '15m', '1h']);

/** Qué parte del carril puede ocupar la barra más larga. Ver RATIO_BARRA_MAX. */
const RATIO_BARRA_MAX = 0.90;

/**
 * Tope de celdas que son una raya: su escalón de paleta es menor que el de
 * sus DOS vecinas verticales.
 *
 * Medido el 2026-10-17 sobre BTC. Sin el kernel triangular de ±1 bucket:
 * 9,7% / 11,9% / 8,1% / 3,3% en 5m / 15m / 1h / 4h. Con el kernel: 1,5% /
 * 1,9% / 1,6% / 0,3%. El tope en 3% deja margen y atrapa que el kernel se
 * apague.
 */
const TOPE_RAYAS_PCT = 3.0;

/**
 * Los cortes de PALETA en eventosPrimitive.js, y el umbral por defecto.
 *
 * Copiados y no importados porque el primitive los tiene dentro de un
 * objeto con colores y alfas que acá no hacen falta. Si se desincronizan,
 * el test mide un rayado que no es el que se ve — así que van con el mismo
 * comentario de los dos lados.
 */
const CORTES = [0.635, 0.76, 0.885, 0.96, 0.99];
const UMBRAL = 0.50;

/**
 * El escalón de paleta de un valor, por percentil absoluto. -1 si no se
 * pinta. Es la misma cuenta que hace el primitive: `percentilAbsoluto`
 * seguido del recorrido de PALETA.
 */
function escalon(v, curva) {
  if (v <= 0 || !curva?.v?.length) return -1;
  const q = percentilAbsoluto(v, curva);
  if (q < UMBRAL) return -1;
  let i = 0;
  while (i < CORTES.length && q >= CORTES[i]) i++;
  return i;
}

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

  // ── (1) Concentración, columna por columna ─────────────────────────────
  const enRango = [];
  for (let f = 0; f < prices.length; f++) {
    if (Math.abs(prices[f] - precio) / precio <= 0.02) enRango.push(f);
  }

  const grilla = new Float64Array(prices.length * nCols);
  for (const lev of Object.keys(porNivel)) {
    for (const cel of porNivel[lev]) {
      const hasta = Math.min(cel.c1, nCols - 1);
      for (let c = cel.c0; c <= hasta; c++) grilla[cel.fila * nCols + c] += cel.v;
    }
  }

  const ginis = [];
  for (let c = 0; c < nCols; c++) {
    ginis.push(gini(enRango.map((f) => grilla[f * nCols + c])));
  }
  ginis.sort((a, b) => a - b);
  const g = ginis[Math.floor(ginis.length / 2)] ?? 0;

  // La última foto, para las filas vacías de más abajo.
  const porFila = new Map();
  for (const f of enRango) porFila.set(f, grilla[f * nCols + ultima]);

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

  const exigible = GINI_EXIGIBLE.has(tf);
  const okGini = !exigible || g <= TOPE_GINI;
  if (!okGini) fallas++;

  console.log(`  ${okGini ? 'OK   ' : 'FALLA'} ${tf.padEnd(4)} `
    + `gini ${g.toFixed(3)} (mediana de ${ginis.length} columnas, `
    + `${enRango.length} filas de ±2%, rango `
    + `${ginis[0].toFixed(2)}–${ginis[ginis.length - 1].toFixed(2)}) `
    + (exigible ? `tope ${TOPE_GINI}` : 'no se exige: acá no discrimina'));
  console.log(`             ${vacias} de ${cerca.length} filas vacías en ±1% `
    + `(${pctVacias.toFixed(1)}%), sin contar la franja de la vela actual`);

  // ── (3) El rayado horizontal ───────────────────────────────────────────
  const curva = crudo.escala_abs;
  let rayas = 0;
  let comparables = 0;
  if (curva) {
    const grid = new Float64Array(prices.length * nCols);
    for (const lev of Object.keys(porNivel)) {
      for (const cel of porNivel[lev]) {
        const hasta = Math.min(cel.c1, nCols - 1);
        for (let c = cel.c0; c <= hasta; c++) grid[cel.fila * nCols + c] += cel.v;
      }
    }
    for (const f of enRango) {
      if (f <= 0 || f >= prices.length - 1) continue;
      for (let c = 0; c < nCols; c++) {
        const v = escalon(grid[f * nCols + c], curva);
        const a = escalon(grid[(f - 1) * nCols + c], curva);
        const b = escalon(grid[(f + 1) * nCols + c], curva);
        if (v < 0 || a < 0 || b < 0) continue;
        comparables++;
        if (v < a && v < b) rayas++;
      }
    }
  }
  const pctRayas = comparables ? (100 * rayas / comparables) : 0;
  const okRayas = !curva || pctRayas <= TOPE_RAYAS_PCT;
  if (!okRayas) fallas++;
  console.log(`  ${okRayas ? 'OK   ' : 'FALLA'}      ${rayas} de ${comparables} `
    + `celdas son una raya (${pctRayas.toFixed(1)}%, tope ${TOPE_RAYAS_PCT}%)`
    + (curva ? '' : ' · sin escala_abs, no se mide'));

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
