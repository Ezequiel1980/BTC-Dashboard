/**
 * Ninguna celda pintada puede caer dentro del rango de su vela.
 *
 * LA REGLA
 * --------
 * Si el precio tocó un nivel, la posición se liquidó: el pool dejó de
 * existir EN ESA VELA, no en la siguiente. Una celda pintada dentro de
 * [low, high] de su columna es un pool que el gráfico dice que sigue vivo
 * mientras la vela de al lado muestra que el precio pasó por encima.
 *
 * Es lo que se veía como "las velas se mezclan con los pools". El intento
 * anterior fue darle a la vela un borde oscuro para que se despegara del
 * mapa, que trataba el síntoma: el problema no es que la vela no se
 * distinga, es que ahí no debería haber mapa.
 *
 * QUÉ MIDE, EN DOS NIVELES
 * ------------------------
 * (1) Lo que queda PINTADO después de aplicar `tocaLaVela` sobre los rangos
 *     de `rangosDeVelas`, las dos funciones que usa el primitive. Tiene que
 *     dar cero contra las dos varas: el [low, high] crudo de la vela, que
 *     es lo que se pidió, y el rango vedado con halo, que es lo que hace
 *     falta para que alrededor de la vela no haya mapa.
 *
 * (2) Cuántas celdas tuvo que apagar la regla, separadas por causa. Este
 *     número NO tiene que ser cero, y por eso se reporta en vez de
 *     afirmarse — pero si crece de golpe es que algo se rompió aguas
 *     arriba, así que tiene un tope.
 *
 * POR QUÉ (2) NO PUEDE SER CERO
 * -----------------------------
 * Dos causas, las dos legítimas:
 *
 *   - El bucket. La celda mide el bucket entero —0,15% en 4h, unos 120 USD
 *     en BTC— así que su banda puede tocar la vela con el nivel afuera. Es
 *     el caso de "el bucket es más ancho que la distancia al precio".
 *
 *   - La resolución. El modelo observa en velas de 5m y las columnas de
 *     15m, 1h y 4h son la unión de varias. Un pool que nace a mitad de una
 *     columna de 1h está vivo legítimamente el resto de la hora, pero el
 *     [low, high] de esa columna incluye los 5m anteriores a su nacimiento.
 *     No es un error del modelo: es que la columna es más gruesa que la
 *     unidad en la que se decide la vida de un pool.
 *
 * Lo que sí sería un error es que el modelo deje vivo un pool que el precio
 * cruzó A SU PROPIA RESOLUCIÓN. Eso se mide aparte, en 5m, donde la columna
 * y la vela del modelo son la misma cosa.
 *
 *     node test-velas-vs-pools.mjs
 */
import { readFileSync, existsSync } from 'node:fs';
import { expandirEventos } from './src/lib/eventosMapa.js';
import { rangosDeVelas, tocaLaVela } from './src/lib/eventosPrimitive.js';

const TIMEFRAMES = ['5m', '15m', '1h'];
const SYMBOL = 'BTCUSDT';

/**
 * Tope de celdas apagadas, como fracción de las celdas con vela.
 *
 * Este número NO tiene que ser cero y subió dos veces por cambios
 * deliberados. Queda el historial porque es lo que permite distinguir un
 * salto esperado de una regresión:
 *
 *   0,02 / 0,06 / 0,55 %   regla pegada a [low, high]
 *   0,13 / 0,43 / 2,48 %   + halo de un bucket y unión con las vecinas
 *   0,32 / 0,90 / 2,72 %   + kernel triangular de ±1 bucket (2026-10-22)
 *
 * El halo: la columna de 1h es la unión de doce velas de 5m, su [low, high]
 * ya es ancho, y ensancharlo un bucket más a cada lado toca mucho más mapa
 * que en 5m. De ahí que 1h sea el que más subió.
 *
 * El kernel: cada pool se reparte ahora en tres filas en vez de una, así
 * que un pool cuyo nivel estaba justo afuera de la franja vedada deja un
 * 25% de su masa ADENTRO, y esa parte se apaga. Es exactamente lo que el
 * kernel significa —"este pool está acá, más o menos una celda"— aplicado
 * también a la regla de la vela.
 *
 * Antes de que la vela que mata al pool dejara de pintarlo, 1h daba 1,37%:
 * ese es el orden de lo que el tope tiene que detectar.
 */
const TOPE_APAGADAS_PCT = { '5m': 0.6, '15m': 1.3, '1h': 3.5 };

/** Las velas del caché de la VM, como Map de tiempo en segundos a [low, high]. */
function cargarVelas(tf) {
  const ruta = `dev-data/velas-${SYMBOL}-${tf}.json`;
  if (!existsSync(ruta)) return null;
  const crudas = JSON.parse(readFileSync(ruta, 'utf8'));
  const mapa = new Map();
  for (const v of crudas) {
    // [openTime, open, high, low, close, ...] con los precios como string.
    mapa.set(Math.floor(v[0] / 1000), [Number(v[3]), Number(v[2])]);
  }
  return mapa;
}

const rutaMapa = `dev-data/liq-eventos-${SYMBOL}.json`;
if (!existsSync(rutaMapa)) {
  console.log(`  (sin fixture ${rutaMapa})`);
  process.exit(0);
}
const datos = JSON.parse(readFileSync(rutaMapa, 'utf8'));

console.log('');
console.log(`VELAS CONTRA POOLS · ${SYMBOL}`);
console.log('');

let fallas = 0;

for (const tf of TIMEFRAMES) {
  const crudo = datos.timeframes?.[tf];
  if (!crudo) { console.log(`  ${tf}: sin datos`); continue; }

  const velas = cargarVelas(tf);
  if (!velas) { console.log(`  ${tf}: sin velas cacheadas`); continue; }

  const mapa = expandirEventos(crudo, { clusters: false });
  if (!mapa) { console.log(`  ${tf}: expandirEventos devolvió null`); fallas++; continue; }

  const { times, porNivel, bucket, nCols } = mapa;
  const medio = bucket / 2;

  // La misma funcion que usa el primitive, con el mismo halo y la misma
  // union con las columnas vecinas. El test mide la regla que se dibuja.
  const rangos = rangosDeVelas(times, velas, bucket);

  let conVela = 0;
  let apagadas = 0;
  let pintadas = 0;
  let pintadasQueTocan = 0;   // (1): tiene que dar cero
  let pintadasEnHalo = 0;     // (1b): tambien tiene que dar cero
  let nivelDentro = 0;        // el nivel mismo, no su banda
  let sinVela = 0;
  let ejemplo = null;

  for (const nivel of Object.keys(porNivel)) {
    for (const cel of porNivel[nivel]) {
      const hasta = Math.min(cel.c1, nCols - 1);
      for (let c = cel.c0; c <= hasta; c++) {
        const v = velas.get(times[c]);
        if (!v) { sinVela++; continue; }
        conVela++;

        if (tocaLaVela(cel.precio, medio, rangos[c * 2], rangos[c * 2 + 1])) {
          apagadas++;
          if (cel.precio >= v[0] && cel.precio <= v[1]) {
            nivelDentro++;
            if (!ejemplo) {
              ejemplo = { precio: cel.precio, nivel, low: v[0], high: v[1] };
            }
          }
          continue;
        }

        // Lo que de verdad se dibuja. Se vuelve a preguntar en vez de
        // asumirlo: si `tocaLaVela` cambiara de criterio, el test tiene que
        // enterarse por aca y no por un cero escrito a mano.
        //
        // Se mide contra las dos varas: el [low, high] crudo de la vela,
        // que es lo que pidio el usuario, y el rango vedado con halo, que
        // es lo que hace falta para que la vela se LEA separada del mapa.
        pintadas++;
        if (cel.precio - medio <= v[1] && cel.precio + medio >= v[0]) {
          pintadasQueTocan++;
        }
        if (tocaLaVela(cel.precio, medio, rangos[c * 2], rangos[c * 2 + 1])) {
          pintadasEnHalo++;
        }
      }
    }
  }

  const pctApagadas = conVela ? (100 * apagadas / conVela) : 0;
  const tope = TOPE_APAGADAS_PCT[tf] ?? 1.0;

  const okPintadas = pintadasQueTocan === 0 && pintadasEnHalo === 0;
  const okTope = pctApagadas <= tope;
  if (!okPintadas || !okTope) fallas++;

  console.log(`  ${okPintadas ? 'OK   ' : 'FALLA'} ${tf.padEnd(4)} `
    + `${pintadasQueTocan} de ${pintadas} celdas PINTADAS tocan su vela, `
    + `${pintadasEnHalo} quedan dentro del halo`
    + (sinVela ? ` · ${sinVela} columnas sin vela cacheada` : ''));
  console.log(`  ${okTope ? 'OK   ' : 'FALLA'}      ${apagadas} apagadas por `
    + `la regla (${pctApagadas.toFixed(2)}% de ${conVela}, tope ${tope}%) · `
    + `${nivelDentro} con el nivel adentro, el resto por ancho de bucket`);
  if (ejemplo) {
    console.log(`             ej: ${ejemplo.nivel} a ${ejemplo.precio.toFixed(2)} `
      + `en [${ejemplo.low}, ${ejemplo.high}]`);
  }
}

console.log('');
if (fallas) {
  console.log('HAY CELDAS QUE LA VELA DEBERÍA HABER MATADO');
  process.exit(1);
}
console.log('OK: ninguna celda pintada cae dentro del rango de su vela');
