/**
 * Integración visual de los pools entre filas de precio vecinas (sólo la vista; el dato del modelo no cambia).
 *
 * POR QUÉ
 * -------
 * Cada fila de precio se colorea sola, con su propio percentil. Un pool real se reparte en varias filas y esas filas no valen lo
 * mismo, así que una zona cargada sale como rayas de colores distintos separadas por huecos negros (las filas que quedan por debajo
 * del umbral). La referencia que mostró Ezequiel (2026-12-05) hace lo contrario: las filas vecinas se funden en un degradé continuo
 * y la zona se lee como UNA cosa.
 *
 * QUÉ HACE
 * --------
 * Convolución normalizada a lo largo de las filas, por columna de tiempo, con un núcleo gaussiano. Sólo cuentan las celdas con valor
 * (t > 0): el promedio ponderado de los vecinos CON dato es un valor entre el de los vecinos, nunca uno inventado más alto.
 *   - Una celda con dato sube al promedio de su entorno si éste es mayor (los valles entre rayas suben; los picos NO bajan).
 *   - Una celda vacía se rellena sólo si está RODEADA (cobertura >= COBERTURA_MINIMA): une las rayas de una misma zona, pero un borde
 *     o un pool aislado no se agranda. Sin esto el halo se comería el aire y "dónde no hay liquidez" dejaría de verse.
 *   - Las celdas enmascaradas (las que toca una vela, el "aire" de las velas) siguen vacías.
 *
 * @param {Float32Array} t        intensidad por celda, fila * nCols + col (se modifica)
 * @param {Uint8Array|null} mascara  1 = celda que debe quedar vacía
 * @param {number} nRows
 * @param {number} nCols
 * @param {number} altoPx         alto de una fila en píxeles (define cuánto suavizar)
 */
export const COBERTURA_MINIMA = 0.25;

export function suavizarFilas(t, mascara, nRows, nCols, altoPx) {
  if (!nRows || !nCols) return t;
  // Sigma en filas: ~3,5 px de desenfoque vertical, entre 0,8 y 4 filas.
  const sigma = Math.max(0.8, Math.min(6, 7 / Math.max(altoPx || 1, 0.5)));
  const r = Math.min(12, Math.ceil(sigma * 2));
  const k = new Float32Array(2 * r + 1);
  for (let i = -r; i <= r; i++) k[i + r] = Math.exp(-(i * i) / (2 * sigma * sigma));
  let suma = 0;
  for (let i = 0; i < k.length; i++) suma += k[i];
  for (let i = 0; i < k.length; i++) k[i] /= suma;

  const salida = new Float32Array(t.length);
  for (let f = 0; f < nRows; f++) {
    const d0 = Math.max(-r, -f);
    const d1 = Math.min(r, nRows - 1 - f);
    for (let c = 0; c < nCols; c++) {
      let num = 0;
      let cob = 0;
      for (let d = d0; d <= d1; d++) {
        const v = t[(f + d) * nCols + c];
        if (v > 0) {
          const w = k[d + r];
          num += v * w;
          cob += w;
        }
      }
      // `cob` es la parte del núcleo que cae sobre celdas con dato (el núcleo suma 1, salvo en los bordes del mapa).
      salida[f * nCols + c] = cob >= COBERTURA_MINIMA * 0.999 || (t[f * nCols + c] > 0 && cob > 0) ? num / cob : 0;
    }
  }

  for (let i = 0; i < t.length; i++) {
    if (mascara && mascara[i]) { t[i] = 0; continue; }
    const s = salida[i];
    if (s > t[i]) t[i] = s;
  }
  return t;
}

/**
 * El mismo suavizado a lo largo del TIEMPO (entre columnas vecinas), por fila. La referencia de Ezequiel cambia de color de forma
 * gradual también de izquierda a derecha: un pool que se carga con las velas no salta de un escalón al siguiente. Mismas reglas que
 * `suavizarFilas` (los valles suben, los picos no bajan, sólo se rellena lo rodeado), pero con una cobertura mínima MÁS ALTA: en un
 * borde recto del pool la cobertura es justo 0,5, y así el borde no avanza ni una columna.
 */
export const COBERTURA_MINIMA_TIEMPO = 0.6;

export function suavizarColumnas(t, mascara, nRows, nCols, anchoPx) {
  if (!nRows || !nCols) return t;
  const sigma = Math.max(0.8, Math.min(4, 6 / Math.max(anchoPx || 1, 0.5)));
  const r = Math.min(8, Math.ceil(sigma * 2));
  const k = new Float32Array(2 * r + 1);
  for (let i = -r; i <= r; i++) k[i + r] = Math.exp(-(i * i) / (2 * sigma * sigma));
  let suma = 0;
  for (let i = 0; i < k.length; i++) suma += k[i];
  for (let i = 0; i < k.length; i++) k[i] /= suma;

  const salida = new Float32Array(t.length);
  for (let f = 0; f < nRows; f++) {
    const base = f * nCols;
    for (let c = 0; c < nCols; c++) {
      const d0 = Math.max(-r, -c);
      const d1 = Math.min(r, nCols - 1 - c);
      let num = 0;
      let cob = 0;
      for (let d = d0; d <= d1; d++) {
        const v = t[base + c + d];
        if (v > 0) { const w = k[d + r]; num += v * w; cob += w; }
      }
      salida[base + c] = cob >= COBERTURA_MINIMA_TIEMPO * 0.999 || (t[base + c] > 0 && cob > 0) ? num / cob : 0;
    }
  }
  for (let i = 0; i < t.length; i++) {
    if (mascara && mascara[i]) { t[i] = 0; continue; }
    const s2 = salida[i];
    if (s2 > t[i]) t[i] = s2;
  }
  return t;
}

/**
 * Cuantiza la intensidad a `niveles` escalones: con un degradé continuo casi cada celda tendría un valor propio y el dibujo
 * (que agrupa celdas contiguas del mismo valor en un solo rectángulo) pasaría de decenas de miles de rectángulos a cientos de miles.
 * 96 escalones no se distinguen a simple vista y mantienen el dibujo rápido.
 */
export function cuantizar(t, niveles = 96) {
  const n = niveles - 1;
  for (let i = 0; i < t.length; i++) if (t[i] > 0) t[i] = Math.max(1 / n, Math.round(t[i] * n) / n);
  return t;
}
