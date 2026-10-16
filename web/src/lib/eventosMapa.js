/**
 * De los segmentos del JSON a las celdas que dibuja EventosPrimitive.
 *
 * Un segmento es `[fila, col_inicio, col_fin, notional]`: la vida de un pool
 * en una celda de precio. Varios pools pueden caer en la misma fila y
 * solaparse en el tiempo, así que hay que SUMARLOS columna por columna — eso
 * es lo que convierte cuatro apalancamientos distintos en una pared.
 *
 * CLUSTERS
 * --------
 * Después de sumar, las filas contiguas que pasan el umbral se agrupan y se
 * pintan con el valor del grupo. Sin eso, un bloque de cuatro celdas con
 * 12M, 11M, 3M y 1M se ve como dos celdas fuertes y dos débiles, cuando lo
 * que hay es una sola zona de 27M. El cluster es lo que hace que la zona se
 * lea como una unidad, que es la diferencia que Ezequiel marcó contra
 * Trading Different.
 *
 * El agrupado NO suma los valores de las filas: usa el máximo. Sumar haría
 * que un cluster de diez celdas chicas superara a una celda enorme, y el
 * color dejaría de decir "cuánta liquidez hay en este nivel" para decir
 * "cuántas celdas contiguas hay".
 */

/**
 * @param {object} tf        un timeframe del JSON de eventos
 * @param {object} opts
 * @param {string[]|string} opts.leverage  niveles a incluir, o 'all'
 * @param {string[]} opts.sides            ['long','short'] o uno
 * @param {boolean} opts.clusters          agrupar filas contiguas
 * @returns {object|null} { times, prices, bucket, celdas }
 */
export function expandirEventos(tf, { leverage = 'all', sides = ['long', 'short'],
                                      clusters = true } = {}) {
  if (!tf?.segments || !tf.times?.length || !tf.prices?.length) return null;

  const niveles = Object.keys(tf.segments).filter((lev) => {
    if (!leverage || leverage === 'all') return true;
    const pedidos = Array.isArray(leverage) ? leverage : [leverage];
    return pedidos.includes(lev);
  });
  if (!niveles.length) return null;

  const nCols = tf.times.length;
  const nRows = tf.prices.length;

  // Acumulador denso por (fila, columna). Denso y no un Map: con 80 filas ×
  // 480 columnas son 38.400 floats, y el acceso indexado es mucho más rápido
  // que el hash para el loop de suma.
  const grid = new Float64Array(nRows * nCols);
  // Hasta qué columna llega cada fila, y si el pool más lejano sigue vivo.
  const finFila = new Int32Array(nRows).fill(-1);
  const vivoFila = new Uint8Array(nRows);

  for (const lev of niveles) {
    const porLado = tf.segments[lev];
    if (!porLado) continue;
    for (const side of sides) {
      const segs = porLado[side];
      if (!segs) continue;
      for (let i = 0; i < segs.length; i++) {
        const [fila, c0, c1, valor] = segs[i];
        if (fila < 0 || fila >= nRows) continue;
        const desde = Math.max(0, c0);
        const hasta = Math.min(nCols - 1, c1);
        const base = fila * nCols;
        for (let c = desde; c <= hasta; c++) grid[base + c] += valor;

        if (c1 > finFila[fila]) finFila[fila] = c1;
        // Un segmento que llega a la última columna es de un pool vivo: su
        // nivel sigue en pie y se proyecta hacia la derecha.
        if (c1 >= nCols - 1) vivoFila[fila] = 1;
      }
    }
  }

  // ── De grid a celdas con run-length ───────────────────────────────────
  // Un bloque continuo con el mismo valor se emite como UNA celda con su
  // rango de columnas, no como 150 rectángulos de un pixel.
  const celdas = [];
  for (let f = 0; f < nRows; f++) {
    const base = f * nCols;
    let c = 0;
    while (c < nCols) {
      const v = grid[base + c];
      if (v <= 0) { c++; continue; }
      let c1 = c;
      while (c1 + 1 < nCols && grid[base + c1 + 1] === v) c1++;
      celdas.push({
        precio: tf.prices[f],
        fila: f,
        c0: c,
        c1,
        v,
        vivo: vivoFila[f] === 1 && c1 >= nCols - 1,
      });
      c = c1 + 1;
    }
  }

  if (!clusters || !celdas.length) {
    return { times: tf.times, prices: tf.prices, bucket: tf.bucket, celdas };
  }

  return {
    times: tf.times,
    prices: tf.prices,
    bucket: tf.bucket,
    celdas: agrupar(celdas, nRows, umbralCluster(celdas)),
  };
}

/**
 * Agrupa filas contiguas que se solapan en el tiempo, igualándolas al valor
 * máximo del grupo.
 *
 * Dos celdas son del mismo cluster si sus filas son adyacentes y sus rangos
 * de columnas se tocan. Se usa el MÁXIMO del grupo y no la suma: ver la nota
 * del encabezado.
 */
/**
 * El piso para entrar a un cluster: el p50 de los valores.
 *
 * La primera versión agrupaba TODA celda adyacente que se solapara en el
 * tiempo, y como en este modelo casi todas las filas abarcan la ventana
 * entera, cada fila toca a su vecina y el grafo quedaba conectado: un solo
 * cluster con el máximo global, que subía el p50 de 6,5M a 24,6M y hundía
 * todo lo demás por debajo del umbral.
 *
 * La consigna decía "celdas contiguas POR ENCIMA DE p50 se suman". Ese
 * "por encima de p50" es justamente lo que impide que el cluster se coma el
 * mapa.
 */
function umbralCluster(celdas) {
  const vals = celdas.map((c) => c.v).sort((a, b) => a - b);
  return vals[Math.floor(vals.length * 0.5)] ?? 0;
}

function agrupar(celdas, nRows, piso) {
  // Índice por fila para buscar vecinos sin recorrer todo.
  const porFila = new Map();
  for (const cel of celdas) {
    if (!porFila.has(cel.fila)) porFila.set(cel.fila, []);
    porFila.get(cel.fila).push(cel);
  }

  const visto = new Set();
  const salida = [];

  for (const cel of celdas) {
    if (visto.has(cel)) continue;
    // Las celdas por debajo del piso no forman cluster ni lo propagan: son
    // el ruido que el umbral va a esconder igual.
    if (cel.v < piso) { salida.push(cel); visto.add(cel); continue; }

    // Búsqueda en anchura sobre vecinos verticales que se solapan.
    const grupo = [cel];
    visto.add(cel);
    const cola = [cel];

    while (cola.length) {
      const actual = cola.pop();
      for (const df of [-1, 1]) {
        const vecinos = porFila.get(actual.fila + df);
        if (!vecinos) continue;
        for (const v of vecinos) {
          if (visto.has(v)) continue;
          if (v.v < piso) continue;
          // Se solapan en el tiempo?
          if (v.c1 < actual.c0 || v.c0 > actual.c1) continue;
          visto.add(v);
          grupo.push(v);
          cola.push(v);
        }
      }
    }

    if (grupo.length === 1) {
      salida.push(cel);
      continue;
    }

    const max = grupo.reduce((m, g) => Math.max(m, g.v), 0);
    for (const g of grupo) {
      salida.push({ ...g, v: max, cluster: grupo.length });
    }
  }

  return salida;
}

/**
 * Las celdas que caen en un punto del gráfico, para el tooltip.
 *
 * Devuelve la de mayor valor: con cuatro apalancamientos en la misma celda,
 * mostrar las cuatro no entra en un tooltip y la mayor es la que explica por
 * qué la celda está encendida.
 */
export function celdaEn(mapa, precio, tiempoSeg) {
  if (!mapa?.celdas?.length) return null;
  const { bucket, times } = mapa;

  let col = -1;
  for (let i = 0; i < times.length; i++) {
    if (times[i] >= tiempoSeg) { col = i; break; }
  }
  if (col < 0) col = times.length - 1;

  let mejor = null;
  for (const cel of mapa.celdas) {
    if (Math.abs(cel.precio - precio) > bucket / 2) continue;
    if (col < cel.c0 || col > cel.c1) continue;
    if (!mejor || cel.v > mejor.v) mejor = cel;
  }
  return mejor;
}
