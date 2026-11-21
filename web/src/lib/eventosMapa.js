/**
 * De los segmentos del JSON a las celdas que dibuja EventosPrimitive.
 *
 * Un segmento es `[fila, col_inicio, col_fin, notional]`: la vida de un pool
 * en una celda de precio. Varios pools del MISMO apalancamiento pueden caer
 * en la misma fila y solaparse en el tiempo, así que se suman columna por
 * columna.
 *
 * LOS APALANCAMIENTOS SE MANTIENEN SEPARADOS
 * ------------------------------------------
 * La primera versión los sumaba en una sola grilla, y eso hacía que el mapa
 * quedara dominado por bandas de x25 en el BORDE del rango: x25 se liquida a
 * ~4% de la entrada, así que se acumula justo ahí, y con el máximo global a
 * +3,8% del precio toda la rampa de color se la comen pools lejanos.
 *
 * Medido en BTC 5m: el bloque de x100 a +0,8% quedaba 17° de 48 celdas y
 * salía azul; entre x100 solos es 2° de 9 y sale amarillo. El mismo bloque,
 * dos colores, según con qué se lo compare.
 *
 * Separados, cada apalancamiento se normaliza contra SUS propias celdas y un
 * x100 grande para x100 se ve grande aunque haya x25 con más notional
 * absoluto. La intensidad final de una celda es el máximo de las intensidades
 * normalizadas de los apalancamientos que la ocupan — eso lo hace el
 * primitive, que es el que conoce el viewport.
 *
 * CLUSTERS
 * --------
 * Las filas contiguas por encima de p50 que se solapan en el tiempo se
 * agrupan y toman el valor máximo del grupo, para que una zona se lea como
 * una unidad.
 *
 * El piso de p50 no es decorativo: sin él, como casi todas las filas abarcan
 * la ventana entera, cada fila toca a su vecina, el grafo queda conectado y
 * sale UN cluster con el máximo global. Medido: el p50 subía de 6,5M a 24,6M
 * y el bloque de la prueba caía por debajo del umbral.
 *
 * Se usa el máximo del grupo y no la suma: sumar haría que diez celdas chicas
 * contiguas superen a una enorme, y el color pasaría a decir "cuántas celdas
 * contiguas hay" en vez de "cuánta liquidez hay acá".
 */

/**
 * Primera columna que entra en el filtro de antigüedad "nacidos en las últimas N horas".
 *
 * El "ahora" es la última columna del propio timeframe (la del borde derecho, donde viven los pools vivos), no el reloj
 * del navegador: así el filtro significa lo mismo con datos de hace una hora que con datos en vivo.
 *
 * @returns {number} 0 = sin filtro (todas las columnas); nCols = ninguna columna alcanza
 */
export function columnaMinimaPorEdad(tf, edadMaxHoras) {
  if (!(edadMaxHoras > 0) || !tf?.times?.length) return 0;
  const t = tf.times;
  const ref = Date.parse(t[t.length - 1]);
  if (!Number.isFinite(ref)) return 0;
  const corte = ref - edadMaxHoras * 3600000;
  for (let c = 0; c < t.length; c++) {
    if (Date.parse(t[c]) >= corte) return c;
  }
  return t.length;
}

/**
 * @param {object} tf        un timeframe del JSON de eventos
 * @param {object} opts
 * @param {string[]} opts.niveles   apalancamientos a incluir ('x25', …)
 * @param {string[]} opts.sides     ['long','short'] o uno
 * @param {boolean} opts.clusters   agrupar filas contiguas
 * @param {number} opts.edadMaxHoras  sólo pools nacidos en las últimas N horas (0 = todos)
 * @returns {object|null} { times, prices, bucket, nCols, nRows, porNivel }
 */
export function expandirEventos(tf, {
  niveles = null, sides = ['long', 'short'], clusters = true, fusion = 1, edadMaxHoras = 0,
} = {}) {
  if (!tf?.segments || !tf.times?.length || !tf.prices?.length) return null;
  // FUSIÓN DE FILAS (sólo vista): suma `fusion` filas vecinas en una. El dato del modelo no cambia; en 5m las filas de 0,03% miden ~1,5 px
  // y un pool queda partido en rayas finas. Con filas más gruesas el pool se lee como una zona.
  const k = Math.max(1, Math.floor(fusion));
  if (k > 1) {
    const nF = Math.ceil(tf.prices.length / k);
    const precios = Array.from({ length: nF }, (_, g) => {
      const grupo = tf.prices.slice(g * k, g * k + k);
      return grupo.reduce((a, b) => a + b, 0) / grupo.length;
    });
    const segments = {};
    for (const [lev, lados] of Object.entries(tf.segments)) {
      segments[lev] = {};
      for (const [lado, segs] of Object.entries(lados || {})) segments[lev][lado] = (segs || []).map(([f, c0, c1, v]) => [Math.floor(f / k), c0, c1, v]);
    }
    tf = { ...tf, prices: precios, segments, bucket: tf.bucket * k };
  }

  // FILTRO DE ANTIGÜEDAD (sólo vista, como el "Custom" de Trading Different): con N > 0 sólo se dibujan los pools NACIDOS en las
  // últimas N horas. 0 = todos, que es el comportamiento de siempre.
  const cMin = columnaMinimaPorEdad(tf, edadMaxHoras);

  const disponibles = Object.keys(tf.segments);
  const usar = niveles && niveles.length
    ? disponibles.filter((l) => niveles.includes(l))
    : disponibles;
  if (!usar.length) return null;

  const nCols = tf.times.length;
  const nRows = tf.prices.length;
  const porNivel = {};

  for (const lev of usar) {
    const porLado = tf.segments[lev];
    if (!porLado) continue;

    // Grilla densa por nivel. Con 81 filas × 480 columnas son 39.000 floats
    // por apalancamiento: el acceso indexado es mucho más rápido que un Map y
    // la memoria es irrelevante a esta escala.
    const grid = new Float64Array(nRows * nCols);
    const vivoFila = new Uint8Array(nRows);
    let hay = false;

    for (const side of sides) {
      const segs = porLado[side];
      if (!segs) continue;
      for (let i = 0; i < segs.length; i++) {
        const [fila, c0, c1, valor] = segs[i];
        if (fila < 0 || fila >= nRows) continue;
        if (cMin > 0 && c0 < cMin) continue;      // nació antes del corte de antigüedad
        const desde = Math.max(0, c0);
        const hasta = Math.min(nCols - 1, c1);
        if (hasta < desde) continue;
        const base = fila * nCols;
        for (let c = desde; c <= hasta; c++) grid[base + c] += valor;
        // Un segmento que llega a la última columna es de un pool vivo: su
        // nivel sigue en pie y se proyecta hacia la derecha.
        if (c1 >= nCols - 1) vivoFila[fila] = 1;
        hay = true;
      }
    }
    if (!hay) continue;

    // Run-length: un bloque continuo con el mismo valor es UNA celda con su
    // rango de columnas, no 150 rectángulos de un pixel.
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
          precio: tf.prices[f], fila: f, c0: c, c1, v,
          nivel: lev,
          vivo: vivoFila[f] === 1 && c1 >= nCols - 1,
        });
        c = c1 + 1;
      }
    }

    porNivel[lev] = clusters ? agrupar(celdas) : celdas;
  }

  if (!Object.keys(porNivel).length) return null;

  return {
    // SEGUNDOS, no los strings ISO del JSON.
    //
    // `timeScale.timeToCoordinate()` compara contra el tipo con el que se
    // alimentó la serie, que son segundos. Pasarle "2026-10-16T01:50:00Z"
    // devuelve null para TODAS las columnas, y el mapa se dibuja vacío sin
    // un solo error en consola — el primitive recorre sus celdas, descarta
    // cada una por coordenada NaN y termina sin pintar nada.
    //
    // Es el mismo paso que hace denseHeatmap.js en su línea 106; acá
    // faltaba.
    times: tf.times.map((t) => Date.parse(t) / 1000),
    prices: tf.prices,
    bucket: tf.bucket,
    nCols, nRows, porNivel,
    // El rango temporal del mapa, para que el gráfico se encuadre en la
    // ventana del modelo en vez de quedarse en los 30 días de cohortes.
    desde: Date.parse(tf.times[0]) / 1000,
    hasta: Date.parse(tf.times[tf.times.length - 1]) / 1000,
    precio: tf.price,
    rangoPct: tf.rango_pct,
  };
}


/** El piso para entrar a un cluster: el p50 de los valores del nivel. */
function pisoCluster(celdas) {
  if (!celdas.length) return 0;
  const vals = celdas.map((c) => c.v).sort((a, b) => a - b);
  return vals[Math.floor(vals.length * 0.5)] ?? 0;
}

/**
 * Agrupa filas contiguas que se solapan en el tiempo, igualándolas al máximo
 * del grupo. Sólo entran y propagan las celdas por encima de p50.
 */
function agrupar(celdas) {
  if (celdas.length < 2) return celdas;
  const piso = pisoCluster(celdas);

  const porFila = new Map();
  for (const cel of celdas) {
    if (!porFila.has(cel.fila)) porFila.set(cel.fila, []);
    porFila.get(cel.fila).push(cel);
  }

  const visto = new Set();
  const salida = [];

  for (const cel of celdas) {
    if (visto.has(cel)) continue;
    if (cel.v < piso) { salida.push(cel); visto.add(cel); continue; }

    const grupo = [cel];
    visto.add(cel);
    const cola = [cel];

    while (cola.length) {
      const actual = cola.pop();
      for (const df of [-1, 1]) {
        const vecinos = porFila.get(actual.fila + df);
        if (!vecinos) continue;
        for (const v of vecinos) {
          if (visto.has(v) || v.v < piso) continue;
          if (v.c1 < actual.c0 || v.c0 > actual.c1) continue;
          visto.add(v);
          grupo.push(v);
          cola.push(v);
        }
      }
    }

    if (grupo.length === 1) { salida.push(cel); continue; }
    const max = grupo.reduce((m, g) => Math.max(m, g.v), 0);
    for (const g of grupo) salida.push({ ...g, v: max, cluster: grupo.length });
  }

  return salida;
}


/**
 * La celda de mayor notional en un punto, para el tooltip.
 *
 * Con cuatro apalancamientos en la misma celda, listarlos todos no entra en
 * un tooltip, y el mayor es el que explica por qué está encendida.
 */
export function celdaEn(mapa, precio, tiempoSeg) {
  if (!mapa?.porNivel) return null;
  const { bucket, times } = mapa;

  let col = times.length - 1;
  for (let i = 0; i < times.length; i++) {
    if (times[i] >= tiempoSeg) { col = i; break; }
  }

  let mejor = null;
  for (const lev of Object.keys(mapa.porNivel)) {
    for (const cel of mapa.porNivel[lev]) {
      if (Math.abs(cel.precio - precio) > bucket / 2) continue;
      if (col < cel.c0 || col > cel.c1) continue;
      if (!mejor || cel.v > mejor.v) mejor = cel;
    }
  }
  return mejor;
}
