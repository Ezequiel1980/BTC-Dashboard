/**
 * Rampa de color del heatmap de liquidaciones.
 *
 * Va de transparente (sin liquidez) a rojo (concentración máxima), pasando por
 * azul, turquesa, verde y amarillo. Está pensada para fondo oscuro: el extremo
 * frío es transparente, así que las zonas vacías dejan ver la grilla en vez de
 * pintarse con un color que sugiera liquidez donde no hay.
 *
 * POR QUÉ NO ES UN DEGRADÉ DE UN SOLO TONO
 * ----------------------------------------
 * La anterior iba de violeta a ámbar, todo dentro de la misma familia. Con una
 * distribución de liquidez plana — en 15m la mediana y el percentil 90 se
 * separan por menos de un factor 3 — la mayoría de las celdas caía en el mismo
 * rosa y el mapa se leía como una mancha uniforme: imposible distinguir un
 * nivel cargado de uno cualquiera.
 *
 * Esta rampa cambia de TONO, no sólo de brillo: azul, verde, amarillo y rojo
 * se distinguen entre sí aunque estén al lado, que es lo que hace legible un
 * mapa denso. Es la familia que usan los mapas de liquidez conocidos y la
 * razón por la que funcionan.
 */

const STOPS = [
  { at: 0.0, c: [20, 30, 70], a: 0.0 },
  { at: 0.08, c: [28, 62, 140], a: 0.42 },
  { at: 0.28, c: [0, 135, 200], a: 0.68 },
  { at: 0.45, c: [0, 185, 165], a: 0.78 },
  { at: 0.6, c: [70, 205, 70], a: 0.84 },
  { at: 0.76, c: [215, 225, 45], a: 0.9 },
  { at: 0.88, c: [250, 150, 25], a: 0.93 },
  { at: 1.0, c: [240, 45, 45], a: 0.97 },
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
