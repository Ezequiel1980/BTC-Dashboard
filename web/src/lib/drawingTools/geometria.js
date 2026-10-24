/**
 * Geometría de las herramientas de dibujo, en coordenadas de pantalla (x, y).
 *
 * Todo lo que es matemática pura vive acá, separado de `DrawingToolsPrimitive`
 * (que sólo convierte tiempo/precio a pantalla y dibuja) y del manejo de mouse
 * en `useDrawingTools` (que sólo decide qué punto va a qué dibujo). Así cada
 * herramienta nueva es una función de geometría + una entrada en el `switch`
 * del renderer, no un archivo aparte con su propio manejo de eventos.
 */

/** Distancia de un punto a un segmento, para hit-testing al seleccionar. */
export function distPuntoSegmento(px, py, x1, y1, x2, y2) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const largo2 = dx * dx + dy * dy;
  if (largo2 === 0) return Math.hypot(px - x1, py - y1);
  let t = ((px - x1) * dx + (py - y1) * dy) / largo2;
  t = Math.max(0, Math.min(1, t));
  const cx = x1 + t * dx;
  const cy = y1 + t * dy;
  return Math.hypot(px - cx, py - cy);
}

/** Punto proyectado al borde derecho del área de dibujo (para el abanico de Gann). */
export function extenderHastaX(x1, y1, x2, y2, xLimite) {
  if (x2 === x1) return { x: x1, y: y2 }; // vertical, no se extiende
  const m = (y2 - y1) / (x2 - x1);
  const y = y1 + m * (xLimite - x1);
  return { x: xLimite, y };
}

/**
 * La paralela a (p0,p1) que pasa por p2. Devuelve los dos extremos de esa
 * segunda línea, con el mismo delta x/y que la primera para que el canal
 * quede realmente paralelo visto en pantalla (no en precio/tiempo, que con
 * escala logarítmica no sería una recta).
 */
export function lineaParalela(x1, y1, x2, y2, px, py) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  return { x1: px, y1: py, x2: px + dx, y2: py + dy };
}

/**
 * Los ángulos clásicos del abanico de Gann, como fracción de la pendiente
 * de la línea 1x1 (p0 -> p1). 1x1 es la propia línea; el resto son más
 * empinadas (1x2, 1x4, 1x8) o más planas (2x1, 4x1, 8x1), todas desde el
 * mismo pivote p0.
 */
export const RATIOS_GANN = [8, 4, 3, 2, 1, 1 / 2, 1 / 3, 1 / 4, 1 / 8];

export function abanicoGann(x0, y0, x1, y1, xLimite) {
  const dx = x1 - x0;
  const dy = y1 - y0;
  if (dx === 0) return [];
  const pendiente = dy / dx;
  return RATIOS_GANN.map((r) => {
    const m = pendiente * r;
    const yLim = y0 + m * (xLimite - x0);
    return { ratio: r, x1: x0, y1: y0, x2: xLimite, y2: yLim };
  });
}
