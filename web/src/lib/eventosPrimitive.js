import {
  limiteMapa, zonaExtension,
} from './layoutDerecha.js';
import { bordesFila } from './bordesFila.js';
import { suavizarFilas, suavizarColumnas, cuantizar } from './suavizarFilas.js';

/**
 * EventosPrimitive — el mapa de pools por eventos, como bloques sólidos.
 *
 * POR QUÉ NO REUSA heatmapPrimitive
 * ---------------------------------
 * El de cohortes normaliza con gamma adaptativa sobre TODO el mapa y deja un
 * pixel de separación entre filas para que se distingan las bandas. Las dos
 * decisiones son correctas ahí y las dos están mal acá:
 *
 *   - La gamma adaptativa busca que la mediana de cada mapa caiga en el mismo
 *     punto de la rampa. Eso hace comparables dos símbolos, y es justo lo que
 *     NO se quiere cuando la pregunta es "cuál de estos pools es grande": el
 *     color tiene que salir de los percentiles de lo que se está mirando.
 *
 *   - La separación entre filas convierte un bloque de cuatro celdas
 *     contiguas en cuatro líneas finas. Es exactamente lo que Ezequiel
 *     señaló comparando contra Trading Different.
 *
 * Cambiar el de cohortes para arreglar esto rompería el mapa de cohortes, que
 * funciona. Dos primitivas con dos modelos de color es lo honesto cuando los
 * modelos de color son dos.
 *
 * TRES ESCALAS DE COLOR, Y POR QUÉ
 * --------------------------------
 *   'abs'     (el default) el percentil de la celda contra la distribución
 *             de 30 DÍAS del símbolo, que el servidor publica en
 *             `escala_abs`. Amarillo quiere decir la misma cantidad de
 *             dinero hoy que mañana, en cualquier zoom y en cualquier
 *             símbolo.
 *
 *   'apal'    el percentil contra las celdas VISIBLES de su propio
 *             apalancamiento.
 *
 *   'global'  el percentil contra todas las celdas visibles juntas.
 *
 * Las dos últimas contestan "cuál de estos pools es el más grande de los que
 * estoy mirando", que sirve para explorar una zona. Pero tienen un defecto
 * que no se puede arreglar desde adentro: con cortes por percentil del
 * viewport, el 6% de lo visible es amarillo y el 3% es rojo POR
 * CONSTRUCCIÓN. Un mapa tranquilo y uno en pánico se ven igual, y al hacer
 * zoom sobre una zona azul aparece un rojo que no estaba.
 *
 * Por eso el default es 'abs'. Las otras dos quedan porque la pregunta
 * "cuál es el más grande de acá" sigue siendo una pregunta válida.
 */

/**
 * Paleta DISCRETA de cinco colores, con cortes por percentil.
 *
 * Discreta y no un degradado continuo: con un degradado, la diferencia entre
 * una celda de p70 y una de p85 es un cambio de tono que el ojo no separa, y
 * el mapa se lee como una mancha. Con cinco escalones, cada celda pertenece
 * visiblemente a una categoría y las zonas calientes saltan.
 *
 * Los cortes van por percentil de lo visible y no por valor absoluto, así que
 * el mapa se reescala solo al hacer zoom: lo que importa es cuán grande es un
 * pool COMPARADO con los que se están mirando.
 */
// `alfa` es un multiplicador de la opacidad del control, no un valor fijo:
// los escalones bajos se pintan mas transparentes que los altos, asi la
// densidad del mapa tambien se lee en la opacidad y no solo en el tono.
//
// EL PISO NO PUEDE SER INVISIBLE
// ------------------------------
// Durante un rato el primer escalon fue alfa 0.30. Medido sobre el mapa del
// 2026-10-17: el modelo pinta el 95,9% de las filas visibles (mediana de 246
// filas de 267 por columna), pero en pantalla se contaban ~25 lineas sueltas.
// La causa no era el dato sino este numero: azul marino al 30% de alfa,
// multiplicado por el 85% del control de opacidad, sobre un fondo casi negro,
// da un color a tres puntos de RGB del fondo. El escalon se dibujaba y no se
// veia.
//
// El riesgo opuesto —el mapa como meseta de color plano— venia de que
// `agrupar()` igualaba todas las celdas de una zona contigua al maximo del
// grupo, no del alfa. Con los clusters apagados cada celda lleva su propio
// percentil, asi que el piso puede ser visible sin que la zona se aplaste.
// Ademas la primitiva va con zOrder 'bottom': las velas se dibujan encima y
// un fondo mas presente no las tapa.
//
// Seis escalones en vez de cinco porque al subir el piso el primer tramo
// —del umbral a p60— se comia casi la mitad de las celdas visibles con un
// solo color. Partido en dos, la mitad baja del mapa tambien tiene relieve.
// LOS CORTES SALEN DE UNA MEDICION, NO DE REPARTIR LA RAMPA EN PARTES
// IGUALES
// -------------------------------------------------------------------
// Estuvieron en 0,45 / 0,62 / 0,80 / 0,92 / 0,98, que es un reparto
// razonable de la rampa y daba un mapa amarillo entero. El motivo es que
// la distribucion de lo que se DIBUJA no es la de la curva: esta
// comprimida en el medio, asi que repartir la rampa en partes parejas
// manda demasiadas celdas a los escalones altos.
//
// Los cortes anteriores —0,62 / 0,74 / 0,86 / 0,97 / 0,995— salieron de
// medir contra la CURVA ABSOLUTA, que era el default de entonces. Con el
// default en 'global' la variable que indexa la paleta es otra: el
// percentil dentro de lo visible, que se reparte uniforme entre el umbral
// y 1 por definicion. Eso hace la cuenta directa.
//
// Entre el umbral (0,50) y 1 hay medio punto de percentil para repartir
// entre los seis escalones, y la fraccion del area pintada que se lleva
// cada uno es su ancho dividido 0,5. Los objetivos pedidos —rojo 2%,
// amarillo 6%, verde 15%, el resto teal y azul— dan:
//
//     rojo      2%  -> ancho 0,010 -> corte 0,990
//     amarillo  6%  -> ancho 0,030 -> corte 0,960
//     verde    15%  -> ancho 0,075 -> corte 0,885
//     teal     25%  -> ancho 0,125 -> corte 0,760
//     azul     25%  -> ancho 0,125 -> corte 0,635
//     marino   27%  -> el resto hasta el umbral
//
// Los porcentajes son del AREA PINTADA, no de la pantalla: sobre el total
// de celdas de la banda visible son mas chicos, porque la mitad de las
// celdas no llega al umbral y otro tanto esta vacio.
//
// COLORES MEDIDOS DE TRADING DIFFERENT (2026-11-22)
// Primero se subió el brillo "a ojo" (cian 0,198,198) y quedó fluorescente. Se midieron
// los colores de una captura de TD (cuantizada): son saturados en tono pero OSCUROS —
// cian dominante 0,145,145 (valor 0,57), marino 0,0,97, verde 0,194,0, amarillo
// 230,228,63, rojo 225,64,69 (amarillo y rojo con saturación 0,72). Mismos cortes y
// mismos seis escalones; con fondo negro los escalones altos van opacos.
const PALETA = [
  { hasta: 0.635, color: '12,20,108', alfa: 0.95 },  // azul marino, el fondo del mapa
  { hasta: 0.76, color: '30,84,178', alfa: 0.92 },   // azul
  { hasta: 0.885, color: '0,145,145', alfa: 1.00 },  // cian oscuro (el dominante en TD)
  { hasta: 0.96, color: '0,190,20', alfa: 1.00 },    // verde
  { hasta: 0.99, color: '230,228,63', alfa: 1.00 },  // amarillo
  { hasta: 1.01, color: '225,64,69', alfa: 1.00 },   // rojo
];

/**
 * El rayado vertical: una línea oscura de 1px en cada borde de vela.
 *
 * POR QUÉ NO ALCANZABA ACHICAR EL RECTÁNGULO
 * ------------------------------------------
 * Antes la trama salía de dibujar cada columna al 70% del espaciado, con el
 * 30% de aire repartido a los lados. Funciona cuando una celda es una
 * columna, y no cuando no lo es: el dibujo hace run-length —un bloque de 150
 * columnas con la misma intensidad es UN fillRect— así que el aire quedaba
 * en los extremos del bloque y el interior salía macizo. Las rayas que se
 * veían eran casualidad, los bordes entre columnas de valor distinto.
 *
 * Dibujar columna por columna lo arreglaría y costaría el run-length, que
 * está ahí porque son cientos de miles de celdas. En vez de eso la trama se
 * pinta encima en una sola pasada de nCols líneas, después de todas las
 * celdas.
 *
 * Negro con alfa y no el color del fondo: sobre el fondo —que es casi
 * negro— la línea no se nota, y sobre una celda la oscurece. Una sola
 * pasada sirve para las dos cosas.
 */
const RAYA_COLUMNA = 'rgba(0,0,0,0.55)';

/**
 * Cuánto se agranda el rango de la vela, en múltiplos del bucket.
 *
 * Con la regla pegada a [low, high] quedaban celdas pintadas justo arriba y
 * justo abajo de cada vela. Medido sobre la captura de 15m: en un recuadro
 * de 190×100 px centrado en el recorrido del precio, el 54% era fondo, el
 * 9% velas y el 18% celdas de la rampa —teal, azul y marino— o sea que el
 * mapa envolvía la vela por los cuatro lados.
 *
 * Son pools vivos de verdad: están a precios que la vela no tocó. Pero el
 * borde de la vela y el borde de la celda terminan a un par de píxeles, y a
 * esa distancia el ojo no los separa. Un bucket de aire a cada lado es lo
 * que hace que la vela se lea como un objeto sobre el mapa y no como parte
 * de él.
 *
 * También se mira el rango de las velas VECINAS. Una vela que baja fuerte
 * deja la celda de abajo sin tocar en su columna, y el precio llega ahí en
 * la columna siguiente: la celda queda pintada justo en el hueco entre dos
 * velas, que es donde más molesta.
 */
const HALO_BUCKETS = 1;

/**
 * El aire, medido en PÍXELES y no en unidades del dato.
 *
 * Una columna de aire y un escalón de precio miden lo que miden en pantalla: con 121 columnas (4h) son ~7 px, pero con 865 (5m, 72 h) o 961 (15m, 240 h)
 * son ~1 px, y la vela volvía a quedar pegada al mapa (la sonda de aire dio 1,32 % > 0,15 % el 2026-12-02). Se pide un mínimo de píxeles de aire y se
 * traduce a columnas y escalones: en 4h da 1 y 1, igual que antes; en 5m/15m, varias columnas.
 *
 * @param {number} anchoColPx   ancho de una columna en píxeles
 * @param {number} altoBucketPx alto de un escalón de precio en píxeles (0 o NaN si no se pudo medir: queda el mínimo)
 */
export const AIRE_MIN_PX = 3;
export function haloEnCeldas(anchoColPx, altoBucketPx, minPx = AIRE_MIN_PX) {
  const cols = anchoColPx > 0 ? Math.ceil(minPx / anchoColPx) : 1;
  const buckets = altoBucketPx > 0 ? Math.ceil(minPx / altoBucketPx) : HALO_BUCKETS;
  return { haloCols: Math.min(8, Math.max(1, cols)), haloBuckets: Math.min(12, Math.max(HALO_BUCKETS, buckets)) };
}

/**
 * ¿La celda cae dentro del rango que recorrió el precio en esa vela?
 *
 * Si el precio pasó por el nivel, la posición se liquidó y el pool dejó de
 * existir en esa vela. Pintarlo igual dibuja una celda justo encima de la
 * vela que la explica, que es lo que se veía como "las velas se mezclan con
 * los pools". Ninguna cantidad de borde en la vela lo arregla: el problema
 * no es que la vela no se distinga del mapa, es que ahí no debería haber
 * mapa.
 *
 * Se compara la BANDA de la celda —`precio ± medio`— y no el precio del
 * nivel. La celda mide el bucket entero: con 0,15% en 4h son unos 120 USD
 * en BTC, y el nivel puede caer fuera del rango de la vela con la celda
 * tapándole media vela igual. Comparar la banda también apaga la fila que
 * contiene al precio cuando el bucket es más ancho que la distancia, que es
 * el caso que importa cerca del precio actual.
 *
 * Exportada porque la verifica `test-velas-vs-pools.mjs`. Un test que
 * reimplementa la regla que quiere verificar comprueba su propia copia.
 *
 * @param {number} precio  el nivel de la celda
 * @param {number} medio   medio bucket
 * @param {number} bajo    el low de la vela, o Infinity si no hay vela
 * @param {number} alto    el high de la vela, o -Infinity si no hay vela
 */
export function tocaLaVela(precio, medio, bajo, alto) {
  // Se tocan si ninguno termina antes de que empiece el otro. Sin vela los
  // extremos vienen invertidos, el rango es vacío y no toca con nada: la
  // celda se pinta, que es lo correcto cuando no se sabe por dónde pasó el
  // precio.
  return precio - medio <= alto && precio + medio >= bajo;
}

/**
 * El rango vedado de cada columna: [lo, hi] por columna, en un Float64Array
 * de `nCols * 2`.
 *
 * Es la unión del rango de la vela de esa columna con el de sus dos
 * vecinas, más `HALO_BUCKETS` de aire a cada lado. Donde no hay vela el
 * rango queda invertido —Infinity, -Infinity— que está vacío y no veda
 * nada: sin saber por dónde pasó el precio, la celda se pinta.
 *
 * Exportada por el mismo motivo que `tocaLaVela`: la verifica
 * `test-velas-vs-pools.mjs`, y un test que reimplementa la regla comprueba
 * su propia copia.
 *
 * @param {Array<number>} times  el tiempo de cada columna, en segundos
 * @param {Map<number, [number, number]>|null} velas  tiempo -> [low, high]
 * @param {number} bucket  el alto de una celda, en precio
 */
export function rangosDeVelas(times, velas, bucket, { haloCols = 1, haloBuckets = HALO_BUCKETS } = {}) {
  const nCols = times.length;
  const crudos = new Float64Array(nCols * 2);
  for (let c = 0; c < nCols; c++) {
    const v = velas?.get(times[c]);
    crudos[c * 2] = v ? v[0] : Infinity;
    crudos[c * 2 + 1] = v ? v[1] : -Infinity;
  }

  // Se arma aparte de `crudos` y no in-place: una pasada sobre el mismo
  // array propagaría el ensanche de una columna a la siguiente y el halo
  // crecería a lo largo del mapa.
  const halo = bucket * haloBuckets;
  const rangos = new Float64Array(nCols * 2);
  for (let c = 0; c < nCols; c++) {
    let lo = crudos[c * 2];
    let hi = crudos[c * 2 + 1];
    for (let k = c - haloCols; k <= c + haloCols; k++) {
      if (k === c || k < 0 || k >= nCols) continue;
      if (crudos[k * 2] < lo) lo = crudos[k * 2];
      if (crudos[k * 2 + 1] > hi) hi = crudos[k * 2 + 1];
    }
    // Sin vela en ninguna de las tres el rango sigue vacío: -Infinity más
    // el halo sigue siendo -Infinity.
    rangos[c * 2] = lo - halo;
    rangos[c * 2 + 1] = hi + halo;
  }
  return rangos;
}

/**
 * Aire entre filas, en píxeles.
 *
 * En cero: con el bucket por timeframe las filas de 1h y 4h son bandas
 * anchas, y restarles un píxel no agregaba información —ya se distinguen por
 * color— mientras que en 5m, con filas de ~2px, el píxel se comía la mitad
 * de la celda y el mapa se leía como un rayado horizontal que competía con
 * el vertical. La separación que importa es la de columnas.
 */
const SEPARACION_FILAS = 0;

/**
 * El percentil absoluto de un valor contra la curva de 30 días.
 *
 * `curva.v` son los valores en los percentiles `curva.qs`, ordenados. Una
 * búsqueda binaria da el primer percentil cuyo valor alcanza al de la
 * celda.
 *
 * Interpola entre dos puntos de la curva. Sin interpolar, los 44 puntos que
 * publica el servidor convertirían la rampa continua en 44 escalones, y
 * como la paleta tiene seis cortes, dos celdas que difieren en un 20% de
 * notional caerían en el mismo escalón con más frecuencia de la necesaria.
 *
 * @param {number} v  el valor de la celda, en USD
 * @param {{qs:number[], v:number[]}} curva
 */
export function percentilAbsoluto(v, curva) {
  const vals = curva.v;
  const qs = curva.qs;
  const n = vals.length;
  if (!n) return 0;
  if (v <= vals[0]) return qs[0];
  if (v >= vals[n - 1]) return qs[n - 1];

  let lo = 0;
  let hi = n - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (vals[mid] < v) lo = mid + 1; else hi = mid;
  }
  // `lo` es el primer punto que alcanza a `v`; se interpola con el anterior.
  const v1 = vals[lo];
  const v0 = vals[lo - 1];
  const q1 = qs[lo];
  const q0 = qs[lo - 1];
  if (v1 === v0) return q1;
  return q0 + (q1 - q0) * ((v - v0) / (v1 - v0));
}

/**
 * El color de una celda según su percentil dentro de lo visible.
 *
 * `q` va de 0 a 1 y es la posición de la celda en la distribución, no su
 * valor normalizado: con valores muy sesgados —y los notional de pools lo
 * son— normalizar por (v - min) / (max - min) deja casi todo en el primer
 * escalón.
 */
// ESTILO "LIMPIO" (sólo el mapa principal lo activa): rampa CONTINUA verde oscuro → oliva → oro → naranja → magenta → violeta, en vez
// de los 6 escalones azul/cian/verde/amarillo/rojo. La mayoría de las celdas (el "fondo") queda en verde oscuro y sólo lo cargado de
// verdad cambia de tono, así una zona se lee de un vistazo. Es una tabla precalculada: indexar es barato, interpolar por celda no.
const STOPS_LIMPIO = [
  { at: 0.0, c: [14, 58, 44], a: 0.82 },
  { at: 0.55, c: [26, 92, 58], a: 0.88 },
  { at: 0.8, c: [60, 130, 50], a: 0.92 },
  { at: 0.92, c: [150, 150, 30], a: 0.95 },
  { at: 0.965, c: [225, 170, 15], a: 0.98 },
  { at: 0.985, c: [240, 110, 25], a: 1 },
  { at: 0.995, c: [215, 55, 170], a: 1 },
  { at: 1.0, c: [150, 70, 235], a: 1 },
];
const N_LIMPIO = 128;
const LUT_LIMPIO = Array.from({ length: N_LIMPIO }, (_, i) => {
  const q = i / (N_LIMPIO - 1);
  let k = 0;
  while (k < STOPS_LIMPIO.length - 2 && q > STOPS_LIMPIO[k + 1].at) k++;
  const lo = STOPS_LIMPIO[k];
  const hi = STOPS_LIMPIO[k + 1];
  const u = Math.max(0, Math.min(1, (q - lo.at) / (hi.at - lo.at)));
  const m = (x, y) => Math.round(x + (y - x) * u);
  return { color: `${m(lo.c[0], hi.c[0])},${m(lo.c[1], hi.c[1])},${m(lo.c[2], hi.c[2])}`, alfa: lo.a + (hi.a - lo.a) * u };
});

// DEGRADÉ CONTINUO con los MISMOS colores de la paleta clásica (azul marino, azul, cian, verde, amarillo, rojo): entre un color y el
// siguiente se interpola en vez de saltar. Se usa con los pools integrados; sin eso la paleta sigue siendo la de 6 escalones.
const STOPS_CONTINUA = [
  { at: 0.0, c: [12, 20, 108], a: 0.95 },
  { at: 0.60, c: [12, 20, 108], a: 0.95 },
  { at: 0.72, c: [30, 84, 178], a: 0.93 },
  { at: 0.83, c: [0, 145, 145], a: 1 },
  { at: 0.92, c: [0, 190, 20], a: 1 },
  { at: 0.975, c: [230, 228, 63], a: 1 },
  { at: 1.0, c: [225, 64, 69], a: 1 },
];
const LUT_CONTINUA = Array.from({ length: N_LIMPIO }, (_, i) => {
  const q = i / (N_LIMPIO - 1);
  let k = 0;
  while (k < STOPS_CONTINUA.length - 2 && q > STOPS_CONTINUA[k + 1].at) k++;
  const lo = STOPS_CONTINUA[k];
  const hi = STOPS_CONTINUA[k + 1];
  const u = Math.max(0, Math.min(1, (q - lo.at) / (hi.at - lo.at)));
  const m = (x, y) => Math.round(x + (y - x) * u);
  return { color: `${m(lo.c[0], hi.c[0])},${m(lo.c[1], hi.c[1])},${m(lo.c[2], hi.c[2])}`, alfa: lo.a + (hi.a - lo.a) * u };
});

function colorDe(q, opacidad, estilo, continuo) {
  if (continuo && estilo !== 'limpio') {
    const p = LUT_CONTINUA[Math.max(0, Math.min(N_LIMPIO - 1, Math.round(q * (N_LIMPIO - 1))))];
    return `rgba(${p.color},${(opacidad * p.alfa).toFixed(3)})`;
  }
  if (estilo === 'limpio') {
    const p = LUT_LIMPIO[Math.max(0, Math.min(N_LIMPIO - 1, Math.round(q * (N_LIMPIO - 1))))];
    return `rgba(${p.color},${(opacidad * p.alfa).toFixed(3)})`;
  }
  for (const paso of PALETA) {
    if (q < paso.hasta) {
      return `rgba(${paso.color},${(opacidad * paso.alfa).toFixed(3)})`;
    }
  }
  const ultimo = PALETA[PALETA.length - 1];
  return `rgba(${ultimo.color},${(opacidad * ultimo.alfa).toFixed(3)})`;
}

class EventosRenderer {
  constructor(source) {
    this._source = source;
  }

  draw(target) {
    const src = this._source;
    const data = src._data;
    if (!data || !src._series || !src._chart) return;

    const { times, prices, porNivel, bucket } = data;
    // La guarda mira `porNivel`, que es la forma que devuelve
    // `expandirEventos` desde que los apalancamientos se mantienen separados.
    // Durante un rato miró `celdas`, el campo de la versión anterior: como ya
    // no existe, `draw()` retornaba en la primera línea y el mapa quedaba
    // vacío sin un error en consola ni un fetch fallido. Todo lo demás
    // —datos, endpoint, tipos, intensidad— estaba bien y daba verde.
    if (!porNivel || !Object.keys(porNivel).length || !prices?.length) return;

    const series = src._series;
    const timeScale = src._chart.timeScale();

    // Alto de una celda en pixeles. Se mide una vez: la escala puede ser
    // logarítmica, pero en un rango de ±4% la diferencia es despreciable.
    // El alto de una celda se mide en el CENTRO de la banda, no en su borde.
    //
    // `priceToCoordinate` CLAMPEA los precios fuera del rango visible: dos
    // precios distintos por debajo del mínimo visible devuelven la misma
    // coordenada. `prices[0]` es el extremo inferior de la banda de ±4% y
    // casi nunca está visible, así que yA y yB daban los dos 0, el alto
    // quedaba en 0 y `draw()` retornaba en su quinta línea.
    //
    // El centro de la banda es el precio actual, que está visible por
    // construcción. Si aun así saliera cero —escala degenerada— se cae a
    // medir sobre el alto del panel dividido por las filas, que es
    // aproximado pero dibuja.
    const medio = Math.floor(prices.length / 2);
    const yA = series.priceToCoordinate(prices[medio]);
    const yB = series.priceToCoordinate(prices[medio] + bucket);
    if (yA === null || yB === null) return;

    let altoCelda = Math.abs(yA - yB);
    if (!altoCelda) {
      const yTop = series.priceToCoordinate(prices[prices.length - 1]);
      const yBot = series.priceToCoordinate(prices[0]);
      if (yTop !== null && yBot !== null && Math.abs(yBot - yTop) > 1) {
        altoCelda = Math.abs(yBot - yTop) / prices.length;
      }
    }
    if (!altoCelda) return;

    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const _t0 = performance.now();
      let _t1 = _t0;
      const W = limiteMapa(mediaSize.width);
      const H = mediaSize.height;

      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, W, H);
      ctx.clip();

      // ── Coordenadas de columna, con recorte ──────────────────────────
      const xs = new Float64Array(times.length);
      for (let c = 0; c < times.length; c++) {
        const x = timeScale.timeToCoordinate(times[c]);
        xs[c] = x === null ? NaN : x;
      }

      // Ancho de columna: se mide con dos columnas válidas consecutivas.
      let anchoCol = 0;
      for (let c = 0; c < times.length - 1; c++) {
        if (!Number.isNaN(xs[c]) && !Number.isNaN(xs[c + 1])) {
          anchoCol = xs[c + 1] - xs[c];
          if (anchoCol > 0) break;
        }
      }
      if (!anchoCol) anchoCol = 4;

      // La extensión de los pools vivos más allá de la última vela.
      const ultima = times.length - 1;
      // Los pools terminan en la ÚLTIMA VELA (sin extensión): lo que está a la
      // derecha es del perfil, y que un pool "naciera" del perfil confundía.
      // El mapa sí puede dibujar hasta el eje (`W`), por si hay datos ahí.
      const zona = zonaExtension(mediaSize.width, xs[ultima] || W, anchoCol, {
        columnas: 0, separacion: 0, limite: W,
      });

      // --- Intensidad por apalancamiento -------------------------------
      //
      // Cada apalancamiento se normaliza contra SUS propias celdas visibles.
      // Un x100 grande para x100 sale amarillo aunque haya x25 con mas
      // notional absoluto, que es lo que corrige el problema medido: con la
      // escala global el mapa lo dominaban bandas de x25 en el borde del
      // rango (maximo global a +3,8% del precio) y el bloque de x100 cercano
      // salia azul, 17 de 48.
      //
      // La intensidad final de una celda es el MAXIMO de las intensidades
      // normalizadas de los apalancamientos que la ocupan. Maximo y no suma:
      // la pregunta es "hay algo grande aca?", y dos cosas medianas de
      // apalancamientos distintos no hacen una grande.
      const nCols = data.nCols;
      const nRows = data.nRows;
      const suave = src._suave === true;

      // ── Recorte visible y caché de la grilla ya suavizada ────────────
      // Armar la grilla (percentiles, aire de las velas, suavizado, cuantizado) costaba ~20 ms por cuadro y se rehacía en
      // cada movimiento del gráfico: de ahí el "microlag". Ahora el resultado se guarda y se reutiliza mientras no cambie
      // el recorte visible (en pasos de 8 columnas y 4 filas), el zoom (en pasos de ~5 %) ni los datos. Un paneo normal
      // sólo dibuja.
      let cLo = 0;
      let cHi = nCols - 1;
      {
        let primero = -1;
        for (let c = 0; c < nCols; c++) { const x = xs[c]; if (!Number.isNaN(x) && x <= 0) primero = c; }
        if (primero > 0) cLo = primero;
        for (let c = Math.max(cLo, 0); c < nCols; c++) { const x = xs[c]; if (!Number.isNaN(x) && x >= W) { cHi = c; break; } }
      }
      let fLo = nRows;
      let fHi = -1;
      for (let f = 0; f < nRows; f++) {
        const yc = series.priceToCoordinate(prices[f]);
        if (yc === null) continue;
        if (yc < -8 - altoCelda || yc > H + 8 + altoCelda) continue;
        if (f < fLo) fLo = f;
        if (f > fHi) fHi = f;
      }
      if (fHi < 0) { fLo = 0; fHi = nRows - 1; }
      const cLoQ = Math.max(0, Math.floor(cLo / 8) * 8);
      const cHiQ = Math.min(nCols - 1, Math.ceil((cHi + 1) / 8) * 8);
      const fLoQ = Math.max(0, Math.floor(fLo / 4) * 4);
      const fHiQ = Math.min(nRows - 1, Math.ceil((fHi + 1) / 4) * 4);
      const claveVista = [
        cLoQ, cHiQ, fLoQ, fHiQ,
        Math.round(Math.log(Math.max(anchoCol, 0.01)) * 20), Math.round(Math.log(Math.max(altoCelda, 0.01)) * 20),
        src._umbralQ, src._escala, src._suave === true ? 1 : 0, bucket,
      ].join('|');
      const cache = src._tcache;
      const acierto = !!cache && cache.data === data && cache.velas === src._velas && cache.escalaAbs === src._escalaAbs
        && cache.clave === claveVista;
      let tGrid;
      if (acierto) {
        tGrid = cache.tGrid;
        src._percentilesVisibles = cache.percentiles;
      } else {
      tGrid = new Float32Array(nRows * nCols);
      // Integración de pools entre filas vecinas (sólo vista, ver suavizarFilas.js). La máscara guarda las celdas que toca una vela:
      // siguen vacías después de suavizar, para no perder el aire alrededor de las velas.
      const mascaraAire = suave ? new Uint8Array(nRows * nCols) : null;

      // El rango que recorrió el precio en cada columna, para `tocaLaVela`.
      // Infinity / -Infinity donde no hay vela: un rango invertido está
      // vacío y no toca con nada, así que la celda se pinta.
      // Alto de un escalón de precio en píxeles, medido sobre las primeras celdas que estén en pantalla.
      let altoBucketPx = 0;
      for (const lev0 of Object.keys(data.porNivel)) {
        for (const cel0 of data.porNivel[lev0].slice(0, 40)) {
          const ya = series.priceToCoordinate(cel0.precio - bucket / 2);
          const yb = series.priceToCoordinate(cel0.precio + bucket / 2);
          if (ya !== null && yb !== null && Math.abs(ya - yb) > 0) { altoBucketPx = Math.abs(ya - yb); break; }
        }
        if (altoBucketPx) break;
      }
      const rangos = rangosDeVelas(times, src._velas, bucket, haloEnCeldas(anchoCol, altoBucketPx));
      const medioBucket = bucket / 2;
      const porNivelPct = {};

      const niveles = Object.keys(data.porNivel);

      // La curva absoluta, si la hay y si está pedida. Si el JSON es de una
      // versión anterior del servidor no viene, y se cae a 'apal' en vez de
      // dibujar sin escala.
      const curva = src._escala === 'abs' && src._escalaAbs?.v?.length
        ? src._escalaAbs
        : null;
      const global = !curva && src._escala === 'global';

      // Con escala global, una sola muestra; por apalancamiento, una por
      // nivel; con la absoluta no hace falta ninguna.
      const muestras = global
        ? { todos: [] }
        : Object.fromEntries(niveles.map((l) => [l, []]));

      const visiblesPorNivel = {};
      for (const lev of niveles) {
        const lista = [];
        for (const cel of data.porNivel[lev]) {
          if (cel.fila < fLoQ || cel.fila > fHiQ || cel.c1 < cLoQ || cel.c0 > cHiQ) continue;
          lista.push(cel);
          if (!curva) (global ? muestras.todos : muestras[lev]).push(cel.v);
        }
        visiblesPorNivel[lev] = lista;
      }

      const cortes = {};
      for (const clave of Object.keys(curva ? {} : muestras)) {
        const vals = muestras[clave];
        if (!vals.length) continue;
        vals.sort((a, b) => a - b);
        const q = (pp) => vals[Math.min(
          Math.floor(vals.length * pp), vals.length - 1)];
        const piso = q(src._umbralQ ?? 0.50);
        const techo = q(0.97);
        cortes[clave] = {
          // El array ordenado viaja en el corte: lo necesita el cálculo de
          // percentil de cada celda y ordenarlo una vez por nivel es mucho
          // más barato que por celda.
          orden: vals,
          piso,
          // Si el rango es casi plano, techo - piso tiende a cero y todo
          // saldria del mismo color; ahi manda el maximo.
          rango: Math.max(techo - piso, vals[vals.length - 1] - piso, 1),
          p50: q(0.50), p75: q(0.75), p90: q(0.90), p97: techo,
          max: vals[vals.length - 1], n: vals.length,
        };
      }

      // ── La escala absoluta ───────────────────────────────────────────
      //
      // Un camino aparte y no un `corte` sintético: acá no hay que ordenar
      // nada ni mirar lo visible. El percentil de la celda sale de la curva
      // de 30 días, y el umbral del control se aplica sobre ESE percentil,
      // así que "p30" quiere decir lo mismo en las tres escalas.
      if (curva) {
        const umbral = src._umbralQ ?? 0;
        for (const lev of niveles) {
          for (const cel of visiblesPorNivel[lev]) {
            const q = percentilAbsoluto(cel.v, curva);
            if (q < umbral) continue;
            const base = cel.fila * nCols;
            const hasta = Math.min(cel.c1, cHiQ);
            for (let c = Math.max(cel.c0, cLoQ); c <= hasta; c++) {
              if (tocaLaVela(cel.precio, medioBucket,
                             rangos[c * 2], rangos[c * 2 + 1])) { if (mascaraAire) mascaraAire[base + c] = 1; continue; }
              if (q > tGrid[base + c]) tGrid[base + c] = q;
            }
          }
        }
      }

      for (const lev of curva ? [] : niveles) {
        const corte = cortes[global ? 'todos' : lev];
        if (!corte) continue;
        porNivelPct[lev] = corte;

        // El valor de la celda se convierte a su PERCENTIL dentro de la
        // distribución del nivel, que es lo que indexa la paleta. Con el
        // valor normalizado linealmente, la asimetría de los notional
        // —unos pocos pools enormes y una cola larga de chicos— dejaba
        // casi todo en el primer escalón de color.
        const orden = corte.orden;
        const n = orden.length;

        for (const cel of visiblesPorNivel[lev]) {
          if (cel.v < corte.piso) continue;
          // Percentil por búsqueda binaria sobre los valores ordenados.
          let lo = 0;
          let hi = n;
          while (lo < hi) {
            const mid = (lo + hi) >> 1;
            if (orden[mid] < cel.v) lo = mid + 1; else hi = mid;
          }
          const q = n ? lo / n : 0;

          const base = cel.fila * nCols;
          const hasta = Math.min(cel.c1, cHiQ);
          for (let c = Math.max(cel.c0, cLoQ); c <= hasta; c++) {
            if (tocaLaVela(cel.precio, medioBucket,
                           rangos[c * 2], rangos[c * 2 + 1])) { if (mascaraAire) mascaraAire[base + c] = 1; continue; }
            if (q > tGrid[base + c]) tGrid[base + c] = q;
          }
        }
      }

      src._percentilesVisibles = curva
        ? { absoluta: { dias: src._escalaAbs.dias } }
        : (global ? { global: cortes.todos } : porNivelPct);

      _t1 = performance.now();
      if (suave) {
        suavizarFilas(tGrid, mascaraAire, nRows, nCols, altoCelda);
        suavizarColumnas(tGrid, mascaraAire, nRows, nCols, anchoCol);
        cuantizar(tGrid);
      }
      src._tcache = {
        data, velas: src._velas, escalaAbs: src._escalaAbs, clave: claveVista, tGrid, percentiles: src._percentilesVisibles,
      };
      }

      const _t2 = performance.now();
      // --- Bloques solidos, desde la grilla de intensidad --------------
      //
      // Altura COMPLETA de la celda, sin el pixel de separacion que usa el
      // mapa de cohortes: cuatro celdas contiguas tienen que leerse como un
      // bloque, no como cuatro lineas.
      const opacidad = src._opacity ?? 1;
      const estilo = src._estilo === 'limpio' ? 'limpio' : 'clasico';
      const limpio = estilo === 'limpio';   // en "limpio" las filas de 4 px o más llevan 1 px de aire: se lee la cuadrícula de celdas
      // La separación entre filas se achica si la fila es fina: con el zoom
      // alejado una fila puede medir menos de un píxel, y restarle uno fijo
      // la haría desaparecer — el mapa se vaciaría justo al alejar, que es
      // cuando más se quiere ver el conjunto. Tope del 40% del alto de
      // fila: siempre queda más celda que aire. Hoy `SEPARACION_FILAS` está
      // en cero y esto no hace nada, pero el tope es la parte difícil de
      // volver a deducir si hay que reactivarla.
      const separacion = Math.min(SEPARACION_FILAS, altoCelda * 0.4);
      const alto = Math.max(altoCelda - separacion, 0.75);
      const ultimaX = Number.isNaN(xs[ultima]) ? W : xs[ultima];

      // NITIDEZ: con filas de 2 px o más, los bordes se redondean al píxel. Con
      // bordes fraccionarios cada fila se mezcla con la vecina (antialiasing) y
      // las bandas salen borrosas. Por debajo de 2 px se deja fraccionario a
      // propósito: ahí varias filas caben en un píxel y la mezcla es el
      // promedio correcto; redondear haría ganar a una fila al azar.
      const afilar = altoCelda >= 2;
      for (let f = fLoQ; f <= fHiQ; f++) {
        // Los bordes de ESTA fila (no un alto único): en escala logarítmica cada
        // fila mide distinto.
        const borde = bordesFila(series, data.prices[f], bucket);
        if (borde === null) continue;
        let y = borde[0];
        let altoFila = Math.max(borde[1] - borde[0] - separacion, 0.75);
        if (afilar) {
          const ya = Math.round(borde[0]);
          const yb = Math.round(borde[1]);
          y = ya;
          altoFila = Math.max(yb - ya, 1);
        }
        if (y + altoFila < 0 || y > H) continue;

        const base = f * nCols;
        let c = cLoQ;
        while (c <= cHiQ) {
          const t = tGrid[base + c];
          if (t <= 0) { c++; continue; }
          // Run-length sobre la intensidad: un bloque de 150 columnas con el
          // mismo color es UN fillRect.
          let c1 = c;
          while (c1 + 1 <= cHiQ && tGrid[base + c1 + 1] === t) c1++;

          const x0 = xs[c];
          let x1 = c1 >= nCols - 1
            ? Math.max(ultimaX, zona.hasta)
            : xs[c1 + 1];
          if (Number.isNaN(x0)) { c = c1 + 1; continue; }
          if (Number.isNaN(x1)) x1 = Math.min(x0 + anchoCol, W);

          // Ancho completo: la trama vertical la pinta la pasada de rayas
          // de más abajo, no el recorte del rectángulo.
          let xa = Math.max(x0, 0);
          let xb = Math.min(x1, W);
          if (anchoCol >= 3) { xa = Math.round(xa); xb = Math.round(xb); }   // mismo criterio que las filas
          if (xb > xa) {
            ctx.fillStyle = colorDe(t, opacidad, estilo, suave);
            ctx.fillRect(xa, y, xb - xa, limpio && altoFila >= 4 ? altoFila - 1 : altoFila);
          }
          c = c1 + 1;
        }
      }

      const _t3 = performance.now();
      // ── La trama vertical ────────────────────────────────────────────
      //
      // Una línea de 1px en cada borde de vela, encima de las celdas. Se
      // dibuja al final y en una sola pasada: son `nCols` rectángulos
      // contra los cientos de miles que costaría partir cada bloque.
      //
      // Sólo si hay lugar: por debajo de 3px de espaciado la raya se come
      // más de un tercio de la columna y el mapa se lee como una reja. Con
      // el zoom muy alejado se prefiere el bloque macizo.
      if (anchoCol >= 3) {
        ctx.fillStyle = RAYA_COLUMNA;
        for (let c = 0; c < nCols; c++) {
          const x = xs[c];
          if (Number.isNaN(x) || x < 0 || x > W) continue;
          ctx.fillRect(Math.round(x), 0, 1, H);
        }
      }

      ctx.restore();
      try { (window.__liqPerf ||= []).push([_t1 - _t0, _t2 - _t1, _t3 - _t2, performance.now() - _t3, nRows * nCols]); if (window.__liqPerf.length > 300) window.__liqPerf.shift(); } catch { /* medicion opcional */ }
    });
  }
}

class EventosPaneView {
  constructor(source) {
    this._renderer = new EventosRenderer(source);
  }
  zOrder() {
    // Debajo de las velas: el mapa es contexto, las velas son el dato.
    return 'bottom';
  }
  renderer() {
    return this._renderer;
  }
}

export class EventosPrimitive {
  constructor() {
    this._data = null;
    this._velas = null;
    this._series = null;
    this._chart = null;
    this._paneViews = [new EventosPaneView(this)];
    this._opacity = 1;
    // p50: se pinta la mitad de lo visible y la otra mitad queda en negro.
    //
    // Estuvo en p30, que pintaba entre el 62% y el 98% segun el simbolo, y
    // sin fondo negro no se pueden separar zonas — que es exactamente lo
    // que Ezequiel marco comparando contra Trading Different, donde la
    // mayor parte del mapa no tiene color. El negro no es espacio
    // desperdiciado: es lo que convierte una mancha continua en zonas.
    this._umbralQ = 0.50;
    this._escala = 'abs';
    this._escalaAbs = null;
    this._percentilesVisibles = null;
  }

  attached({ chart, series, requestUpdate }) {
    this._chart = chart;
    this._series = series;
    this._requestUpdate = requestUpdate;
  }

  detached() {
    this._chart = null;
    this._series = null;
    this._requestUpdate = null;
  }

  paneViews() {
    return this._paneViews;
  }

  /**
   * @param {object} data  { times:number[], prices:number[], bucket:number,
   *                         celdas:[{precio,c0,c1,v,vivo}] }
   */
  /**
   * El rango [low, high] de cada vela, como Map de tiempo a [bajo, alto].
   *
   * Lo necesita la regla de "una celda no se pinta si su vela la tocó": sin
   * las velas, la primitiva no tiene cómo saber dónde estuvo el precio.
   */
  setVelas(mapa) {
    this._velas = mapa;
    this._requestUpdate?.();
  }

  setData(data) {
    this._data = data;
    this._requestUpdate?.();
  }

  /** El umbral como percentil (0–1) de lo visible. */
  setUmbral(q) {
    this._umbralQ = q;
    this._requestUpdate?.();
  }

  setOpacity(o) {
    this._opacity = o;
    this._requestUpdate?.();
  }

  /** Integra los pools entre filas vecinas (degradé continuo en vez de rayas). Apagado por defecto: los otros mapas no cambian. */
  setSuave(v) {
    this._suave = v === true;
    this._requestUpdate?.();
  }

  /** 'clasico' (la paleta de siempre, por defecto) o 'limpio' (rampa continua verde→oro→violeta). */
  setEstilo(e) {
    this._estilo = e === 'limpio' ? 'limpio' : 'clasico';
    this._requestUpdate?.();
  }

  /**
   * La escala de color: 'abs' (default), 'apal' o 'global'. Ver el
   * comentario de cabecera.
   */
  setEscala(modo) {
    this._escala = modo;
    this._requestUpdate?.();
  }

  /**
   * La curva de percentiles absolutos del timeframe activo, tal como la
   * publica el servidor: `{ qs: [...], v: [...], dias }`. Sin ella, la
   * escala 'abs' se cae a 'apal'.
   */
  setEscalaAbs(curva) {
    this._escalaAbs = curva || null;
    this._requestUpdate?.();
  }

  /** Los percentiles del último frame, para mostrarlos en la UI. */
  percentiles() {
    return this._percentilesVisibles;
  }
}
