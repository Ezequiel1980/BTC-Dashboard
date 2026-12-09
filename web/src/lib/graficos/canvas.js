import { TIPO } from './tema.js';
import { segmentosMonotonos, tramos } from './curvas.js';

/** Fuente para canvas con la tipografía de los tokens. */
export const fuenteCanvas = (px = TIPO.eje) => `${px}px ${TIPO.mono}`;

/** '#RRGGBB' + alfa → 'rgba(r,g,b,a)'. Canvas no lee variables CSS ni acepta alfa en hex de 6 dígitos. */
export function conAlfa(hex, a) {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

/** Traza (sin stroke) los tramos de `pts` en un contexto 2D: recto o con curva monótona. Un hueco corta la línea. */
export function trazarEnCanvas(ctx, pts, suave = false) {
  for (const t of tramos(pts)) {
    if (t.length < 2) continue;
    ctx.moveTo(t[0].x, t[0].y);
    if (suave) {
      for (const s of segmentosMonotonos(t)) ctx.bezierCurveTo(s.c1.x, s.c1.y, s.c2.x, s.c2.y, s.p1.x, s.p1.y);
    } else {
      for (let i = 1; i < t.length; i++) ctx.lineTo(t[i].x, t[i].y);
    }
  }
}

/** Repinta cuando termina de cargar la tipografía (el primer dibujo puede salir con la de reemplazo). */
export function alCargarFuentes(fn) {
  try { document.fonts?.ready?.then(fn); } catch { /* sin Font Loading API */ }
}
