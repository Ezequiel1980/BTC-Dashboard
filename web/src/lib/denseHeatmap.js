/**
 * Heatmap denso: expande los segmentos que escribe liq_heatmap.py a la grilla
 * que dibuja HeatmapPrimitive.
 *
 * El backend manda segmentos y no una grilla porque una cohorte de liquidación
 * es, literalmente, un segmento horizontal: vive en una sola fila de precio,
 * desde la vela en que se abrió hasta la vela en que el precio cruzó su nivel.
 * La grilla densa equivalente serían ~480.000 números por timeframe; los
 * segmentos son ~1.800 tuplas. Expandirlos acá cuesta un loop de 1.800 pasos.
 *
 * Dos cosas que pasan acá y no en el backend:
 *
 *  - El DECAY. El valor del segmento es constante a propósito (si no, no sería
 *    un segmento). El peso por antigüedad se aplica columna a columna al
 *    expandir, con la media vida que viaja en el JSON.
 *
 *  - La NORMALIZACIÓN por percentil. Dividir por el máximo absoluto deja todo
 *    el mapa apagado cuando hay un solo nivel gigante: ese nivel se lleva el
 *    color blanco y el resto queda en el piso de la rampa. Normalizando por el
 *    percentil 99 de las celdas con dato, el gradiente usa todo su rango y los
 *    niveles medianos se ven. Es la diferencia entre un mapa legible y uno que
 *    parece vacío.
 */

/** Percentil que se toma como "intensidad máxima" de la rampa de color. */
const NORM_PERCENTILE = 0.99;

/**
 * Dónde queremos que caiga la MEDIANA de las celdas con liquidez dentro de la
 * rampa de color: 0.15 es azul tenue, apenas por encima del fondo.
 *
 * De acá sale la curva. Un exponente fijo no sirve porque la forma de la
 * distribución cambia por timeframe: medido en BTCUSDT, la mediana normalizada
 * es 0.29 en 15m y 0.098 en 4h. Con un exponente único, o 15m queda como una
 * mancha uniforme (todo en el medio de la rampa) o 4h queda casi negro.
 *
 * Resolviendo mediana^gamma = 0.15 para cada mapa, los dos quedan legibles y
 * comparables entre sí: el mismo color significa "la misma posición relativa
 * dentro de este mapa", sea la moneda que sea y el timeframe que sea.
 */
const TARGET_MEDIAN = 0.15;

/** Límites del exponente, para que ningún mapa raro genere algo absurdo. */
const GAMMA_MIN = 0.6;
const GAMMA_MAX = 2.6;

/**
 * Pesos del decay por distancia en columnas: decay[k] es cuánto pesa una
 * cohorte k columnas después de haberse abierto. Devuelve null cuando no hay
 * decay que aplicar, para que el llamador use el camino corto.
 */
function buildDecayLUT(times, halfLifeDays, nCols) {
  const halfLifeSec = (halfLifeDays || 0) * 86400;
  if (!(halfLifeSec > 0) || times.length < 2) return null;

  const dt = times[1] - times[0];
  if (!(dt > 0)) return null;

  const lut = new Float64Array(nCols);
  for (let k = 0; k < nCols; k++) lut[k] = Math.pow(0.5, (k * dt) / halfLifeSec);
  return lut;
}

/**
 * Normaliza el filtro de apalancamiento a una lista de claves que existen en
 * este timeframe. Acepta 'all', un string suelto o un array, porque los tres
 * llegaron a usarse mientras el selector pasó de uno a varios.
 */
function resolveLevels(tf, leverage) {
  const disponibles = Object.keys(tf.segments);
  if (!leverage || leverage === 'all') return disponibles;
  const pedidos = Array.isArray(leverage) ? leverage : [leverage];
  return pedidos.filter((l) => disponibles.includes(l));
}

/**
 * @param {object} tf        un timeframe del JSON (times, prices, bucket, segments)
 * @param {object} opts
 * @param {string[]|string} opts.leverage  lista de niveles ('x10', 'x50', …),
 *   o 'all' para todos. Se aceptan varios a la vez: x25+x100 es una pregunta
 *   legítima ("dónde coinciden el retail moderado y el apalancado al máximo")
 *   que con un solo nivel por vez no se puede hacer.
 * @param {string[]} opts.sides       ['long', 'short'] o uno solo
 * @param {number} opts.halfLifeDays  media vida del decay, en días
 * @returns {object|null} datos listos para HeatmapPrimitive
 *
 * El umbral de intensidad NO se aplica acá: lo hace el renderer, porque es un
 * filtro de visualización y reconstruir 180.000 celdas cada vez que el slider
 * se mueve un píxel congelaba la página.
 */
export function expandDenseHeatmap(tf, { leverage, sides, halfLifeDays, soloReal = false }) {
  if (!tf?.segments || !tf.times?.length || !tf.prices?.length) return null;

  const nCols = tf.times.length;
  const nRows = tf.prices.length;
  const levels = resolveLevels(tf, leverage);
  if (!levels.length) return null;

  // `soloReal` descarta el tramo estimado desde el volumen y deja únicamente
  // las columnas con interés abierto medido. El mapa queda más corto —en 4h,
  // 30 días en vez de 250— y todo lo que muestra es dato, no supuesto.
  const desde = soloReal ? (tf.oi_from_col ?? 0) : 0;

  // Tiempos en segundos: los usa el primitive para ubicar cada columna, y acá
  // para calcular la edad de cada celda.
  const times = tf.times.map((t) => Date.parse(t) / 1000);

  const z = Array.from({ length: nRows }, () => new Float64Array(nCols));

  // Tabla de decay por DISTANCIA en columnas.
  //
  // El peso depende de cuánto tiempo pasó desde que nació el segmento, y las
  // columnas están igualmente espaciadas: el decay a k columnas de distancia
  // es siempre el mismo, sea cual sea el segmento. Calcularlo con Math.pow
  // dentro del loop costaba 8,8 millones de llamadas por recálculo (159 ms en
  // 15m); con la tabla es un acceso a un array.
  const decay = buildDecayLUT(times, halfLifeDays, nCols);

  for (const lev of levels) {
    const bySide = tf.segments[lev];
    if (!bySide) continue;

    for (const side of sides) {
      const segs = bySide[side];
      if (!segs) continue;

      for (const [r, c0, c1, v] of segs) {
        if (r < 0 || r >= nRows) continue;
        if (c1 <= desde) continue; // segmento enteramente en el tramo estimado
        const row = z[r];
        const hasta = c1 < nCols ? c1 : nCols;
        const inicio = c0 > desde ? c0 : desde;

        if (decay) {
          for (let c = inicio; c < hasta; c++) row[c] += v * decay[c - c0];
        } else {
          for (let c = inicio; c < hasta; c++) row[c] += v;
        }
      }
    }
  }

  // Normalización: percentil de las celdas CON dato. Incluir los ceros movería
  // el percentil al piso (la mayoría de la grilla puede estar vacía) y volvería
  // blanco a casi todo.
  const values = [];
  for (const row of z) {
    for (const v of row) if (v > 0) values.push(v);
  }
  if (!values.length) return null;

  values.sort((a, b) => a - b);
  const max = values[Math.min(values.length - 1, Math.floor(values.length * NORM_PERCENTILE))];
  if (!max) return null;

  // Exponente que lleva la mediana de este mapa a TARGET_MEDIAN.
  const median = values[Math.floor(values.length * 0.5)];
  const ratio = Math.min(0.999, Math.max(0.001, median / max));
  const gamma = Math.min(
    GAMMA_MAX,
    Math.max(GAMMA_MIN, Math.log(TARGET_MEDIAN) / Math.log(ratio))
  );

  return {
    times,
    prices: tf.prices,
    bucket: tf.bucket,
    // Se devuelven los Float64Array tal cual: copiarlos a arrays comunes eran
    // otros 180.000 valores por recálculo, y el renderer sólo los indexa.
    z,
    max,
    // El renderer lo aplica antes de buscar el color (ver heatmapPrimitive).
    gamma,
    // Columna donde termina la estimación por volumen: el renderer la marca.
    // En modo sólo-real no hay frontera que marcar: todo es real.
    oiFromCol: soloReal ? 0 : (tf.oi_from_col ?? 0),
  };
}

/**
 * Perfil lateral derivado del MISMO mapa denso, en vez de los pools del
 * collector.
 *
 * Dos problemas resolvía esto, los dos visibles en pantalla:
 *
 *  - RESOLUCIÓN. Los pools vienen en buckets adaptativos por ATR (medido en
 *    producción: $650) mientras el mapa denso en 5m tiene filas de $82. El
 *    perfil se veía ocho veces más grueso que el heatmap que acompaña.
 *  - COHERENCIA. Son universos distintos: los pools son x3-x25 y sólo con las
 *    aperturas de OI del top 30%; el mapa denso es x10-x100 con todas. El
 *    perfil dibujaba barras en precios donde el heatmap no mostraba nada.
 *
 * Se toma la ÚLTIMA columna, no la suma de todas: el perfil contesta "cuánta
 * liquidez sigue viva en este nivel AHORA". Sumando a lo largo del tiempo, una
 * cohorte que sobrevivió 300 velas pesaría 300 veces y los niveles viejos
 * aplastarían a los recientes.
 *
 * Un segmento está vivo si llega hasta el final (`c1 >= nCols`); si terminó
 * antes, el precio ya cruzó ese nivel y esa liquidez se ejecutó.
 */
export function denseProfile(tf, { leverage, sides, halfLifeDays }) {
  if (!tf?.segments || !tf.times?.length) return null;

  const nCols = tf.times.length;
  const levels = resolveLevels(tf, leverage);
  if (!levels.length) return null;
  const halfLifeSec = (halfLifeDays || 0) * 86400;
  const tLast = Date.parse(tf.times[nCols - 1]) / 1000;

  // Un acumulador por (fila, lado): el perfil los dibuja con colores distintos.
  const acc = new Map();

  for (const lev of levels) {
    const bySide = tf.segments[lev];
    if (!bySide) continue;

    for (const side of sides) {
      for (const [r, c0, c1, v] of bySide[side] ?? []) {
        if (c1 < nCols) continue; // ya barrido por el precio

        let w = v;
        if (halfLifeSec > 0) {
          const t0 = Date.parse(tf.times[c0]) / 1000;
          w = v * Math.pow(0.5, (tLast - t0) / halfLifeSec);
        }

        const key = r + '|' + side;
        acc.set(key, (acc.get(key) ?? 0) + w);
      }
    }
  }

  if (!acc.size) return null;

  const out = [];
  let max = 0;
  for (const [key, volume] of acc) {
    const [r, side] = key.split('|');
    const price = tf.prices[Number(r)];
    if (price == null) continue;
    out.push({ price, volume, side });
    if (volume > max) max = volume;
  }

  return out.length ? { levels: out, max, bucket: tf.bucket } : null;
}


/**
 * Cuánta liquidez sigue VIVA en cada nivel de apalancamiento, hacia arriba y
 * hacia abajo del precio.
 *
 * Es el resumen que contesta "¿qué falta barrer?" sin tener que leer el mapa:
 * un número por nivel, separado por lado. Sólo cuenta segmentos que llegan
 * hasta la última columna — lo que el precio ya cruzó se ejecutó y no espera
 * a nadie.
 */
export function totalesVivos(tf, { sides = ['long', 'short'], halfLifeDays = 0 } = {}) {
  if (!tf?.segments || !tf.times?.length) return null;

  const nCols = tf.times.length;
  const halfLifeSec = (halfLifeDays || 0) * 86400;
  const tLast = Date.parse(tf.times[nCols - 1]) / 1000;

  const out = {};
  let total = 0;

  for (const [lev, bySide] of Object.entries(tf.segments)) {
    let suma = 0;
    for (const side of sides) {
      for (const [, c0, c1, v] of bySide[side] ?? []) {
        if (c1 < nCols) continue;
        let w = v;
        if (halfLifeSec > 0) {
          const t0 = Date.parse(tf.times[c0]) / 1000;
          w = v * Math.pow(0.5, (tLast - t0) / halfLifeSec);
        }
        suma += w;
      }
    }
    out[lev] = suma;
    total += suma;
  }

  return { porNivel: out, total };
}
