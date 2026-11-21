// Repetición (replay) del mapa de liquidaciones de largo plazo (1D): "cómo estaba el mapa al cierre del día t".
//
// POR QUÉ SE PUEDE, Y SÓLO EN 1D
// El mapa largo guarda, por celda, un valor que cambia día a día: la columna c usa el interés abierto y los cierres hasta el FINAL del día c
// (mapa_largo_prototipo.py: `fin_dia`), y un pool que muere en el día c termina su segmento en c. Cortar el JSON en la columna t da, entonces,
// el estado que había al cierre de t, sin saber lo que viene después. (El mapa de 5m/15m/1h/4h NO sirve para esto: pinta cada pool con su valor
// FINAL y descarta los cerrados; cortarlo mostraría el futuro.)
//
// QUÉ NO ES: una reconstrucción exacta de lo que se habría visto ese día. El exponente `f` de la caída por cierres se calibra una vez con el
// interés abierto de HOY, y la grilla de precios está centrada en el precio de hoy (acá se recorta alrededor del precio de ese día, sólo para
// poder dibujarla). Sirve para estudiar la forma del mapa, no para medir una estrategia.
//
// Esta función NO modifica eventosMapa.js ni perfilEventos.js: devuelve un `tf` más corto y esos módulos lo consumen igual que siempre,
// así que el mapa en vivo no cambia por construcción.

/** Campos que se copian al corte: sólo los que describen la grilla y los segmentos. Todo agregado (acumulados, paredes, percentiles,
 *  totales, escala absoluta, ratio de largos) se calculó con la ventana completa y delataría el futuro: NO se copia. */
const CAMPOS_SEGUROS = ['timeframe', 'bucket', 'bucket_pct', 'unidad', 'decay'];

/**
 * @param {object} tf        timeframe 1D del JSON del mapa largo
 * @param {number} col       columna (día) del corte, inclusive
 * @param {object} opts
 * @param {number} opts.precioRef  cierre de ese día (de las velas): centra y fija `price`
 * @param {number} opts.rangoPct   mitad del rango de precios que se conserva alrededor de precioRef (0,25 = ±25%)
 * @returns {object|null} un tf con columnas 0..col, o null si no hay nada que mostrar
 */
export function cortarEnColumna(tf, col, { precioRef = null, rangoPct = 0.25 } = {}) {
  if (!tf?.segments || !tf.times?.length || !tf.prices?.length) return null;
  const n = tf.times.length;
  const cut = Math.min(Math.max(0, Math.floor(col)), n - 1);

  let f0 = 0;
  let f1 = tf.prices.length - 1;
  if (precioRef > 0 && rangoPct > 0) {
    const lo = precioRef * (1 - rangoPct);
    const hi = precioRef * (1 + rangoPct);
    f0 = tf.prices.findIndex((p) => p >= lo);
    f1 = -1;
    for (let i = tf.prices.length - 1; i >= 0; i--) if (tf.prices[i] <= hi) { f1 = i; break; }
    if (f0 < 0 || f1 < f0) return null;
  }

  const segments = {};
  for (const [lev, lados] of Object.entries(tf.segments)) {
    segments[lev] = {};
    for (const [lado, segs] of Object.entries(lados || {})) {
      const out = [];
      for (const [f, c0, c1, v] of segs || []) {
        if (c0 > cut || f < f0 || f > f1) continue;          // nació después del corte, o fuera del rango dibujado
        out.push([f - f0, c0, Math.min(c1, cut), v]);        // lo que seguía en pie al corte llega a la última columna = "vivo"
      }
      segments[lev][lado] = out;
    }
  }

  const res = { segments, times: tf.times.slice(0, cut + 1), prices: tf.prices.slice(f0, f1 + 1) };
  for (const k of CAMPOS_SEGUROS) if (tf[k] !== undefined) res[k] = tf[k];
  if (precioRef > 0) res.price = precioRef;
  res.rango_pct = precioRef > 0 ? rangoPct * 100 : tf.rango_pct;
  return res;
}

/** Velas de Binance (arreglos crudos de /api/velas-<SIM>-1d.json) a {time (s), open, high, low, close}. */
export function velasDiarias(crudas) {
  if (!Array.isArray(crudas)) return [];
  return crudas.map((k) => ({
    time: Math.floor(Number(k[0]) / 1000), open: +k[1], high: +k[2], low: +k[3], close: +k[4],
  })).filter((v) => Number.isFinite(v.time) && Number.isFinite(v.close));
}

/** Índice de la columna cuyo día (UTC) es `YYYY-MM-DD`; -1 si no está. */
export function columnaDeFecha(times, fecha) {
  if (!times?.length || !fecha) return -1;
  return times.findIndex((t) => String(t).slice(0, 10) === fecha);
}

/** `YYYY-MM-DD` de una columna. */
export function fechaDeColumna(times, col) {
  const t = times?.[col];
  return t ? String(t).slice(0, 10) : null;
}

/**
 * El precio de cierre del día de cada columna, o null donde no hay vela. La vela del día c abre en times[c] (00:00 UTC).
 * Las velas que NO llegan a cerrar (la de hoy) igual cuentan como el último estado conocido.
 */
export function cierresPorColumna(times, velas) {
  const porTiempo = new Map(velas.map((v) => [v.time, v.close]));
  return times.map((t) => porTiempo.get(Math.floor(Date.parse(t) / 1000)) ?? null);
}

/**
 * Las paredes más cercanas al precio, arriba y abajo, para el panel lateral. `perfil` es lo que devuelve perfilDesde().
 * Una pared = una fila de precio (sumados los apalancamientos), con su distancia al precio de ese día.
 */
export function paredesCercanas(perfil, { n = 5, maxDistPct = 0.15 } = {}) {
  if (!perfil?.niveles?.length || !(perfil.precio > 0)) return { arriba: [], abajo: [] };
  const p = perfil.precio;
  const porFila = new Map();
  for (const nv of perfil.niveles) {
    const dist = nv.precio / p - 1;
    if (Math.abs(dist) > maxDistPct) continue;
    const k = nv.fila;
    const prev = porFila.get(k) || { fila: k, precio: nv.precio, dist, total: 0, long: 0, short: 0 };
    prev.total += nv.total;
    prev[nv.lado] += nv.total;
    porFila.set(k, prev);
  }
  const todas = [...porFila.values()];
  const fuertes = (lista) => lista.sort((a, b) => b.total - a.total).slice(0, n);
  return {
    arriba: fuertes(todas.filter((w) => w.dist > 0)),
    abajo: fuertes(todas.filter((w) => w.dist < 0)),
  };
}
