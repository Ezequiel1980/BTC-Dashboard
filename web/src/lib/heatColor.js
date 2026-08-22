/**
 * Rampa de color del heatmap de liquidaciones.
 *
 * Va de transparente (sin pool) a blanco caliente (concentración máxima),
 * pasando por índigo, magenta y ámbar. Está pensada para fondo oscuro: el
 * extremo frío es transparente, así que las zonas vacías dejan ver la grilla
 * en vez de pintarse con un color que sugiera liquidez donde no hay.
 */

const STOPS = [
  { at: 0.0, c: [46, 26, 84], a: 0.0 },
  { at: 0.12, c: [61, 42, 107], a: 0.55 },
  { at: 0.35, c: [142, 45, 124], a: 0.78 },
  { at: 0.6, c: [224, 65, 125], a: 0.86 },
  { at: 0.82, c: [255, 158, 44], a: 0.92 },
  { at: 1.0, c: [255, 233, 168], a: 0.97 },
];

const lerp = (a, b, t) => a + (b - a) * t;

/**
 * @param {number} t intensidad normalizada 0..1
 * @returns {string} color rgba() listo para canvas
 */
export function heatColor(t) {
  const x = Math.max(0, Math.min(1, t));

  let lo = STOPS[0];
  let hi = STOPS[STOPS.length - 1];
  for (let i = 0; i < STOPS.length - 1; i++) {
    if (x >= STOPS[i].at && x <= STOPS[i + 1].at) {
      lo = STOPS[i];
      hi = STOPS[i + 1];
      break;
    }
  }

  const span = hi.at - lo.at;
  const k = span === 0 ? 0 : (x - lo.at) / span;

  const r = Math.round(lerp(lo.c[0], hi.c[0], k));
  const g = Math.round(lerp(lo.c[1], hi.c[1], k));
  const b = Math.round(lerp(lo.c[2], hi.c[2], k));
  const a = lerp(lo.a, hi.a, k);

  return `rgba(${r},${g},${b},${a.toFixed(3)})`;
}

/** Muestras de la rampa, para dibujar la leyenda. */
export function heatRampCss(steps = 24) {
  return Array.from({ length: steps }, (_, i) => heatColor(i / (steps - 1))).join(', ');
}
