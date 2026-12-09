/**
 * Geometría pura de las series: trazos rectos y curvas MONÓTONAS (Fritsch–Carlson).
 *
 * Por qué monótonas y no Catmull-Rom/cardinales: pasan por cada dato y NUNCA se pasan de los extremos entre dos puntos vecinos,
 * así que no inventan máximos, mínimos ni cruces por cero que el dato no tiene. En un gráfico financiero eso es obligatorio.
 *
 * Los puntos son { x, y } en píxeles. Un `y` null/NaN corta la línea (hueco), no se interpola a través de él.
 */
const f = (v) => Math.round(v * 100) / 100;
const valido = (p) => p && Number.isFinite(p.x) && Number.isFinite(p.y);

/** Parte la serie en tramos continuos, cortando en los huecos. */
export function tramos(pts) {
  const out = [];
  let cur = [];
  for (const p of pts) {
    if (valido(p)) cur.push(p);
    else if (cur.length) { out.push(cur); cur = []; }
  }
  if (cur.length) out.push(cur);
  return out;
}

export function trazoRecto(pts) {
  return tramos(pts).filter((t) => t.length > 1)
    .map((t) => t.map((p, i) => `${i ? 'L' : 'M'}${f(p.x)},${f(p.y)}`).join(' ')).join(' ');
}

/** Pendientes de Fritsch–Carlson para un tramo con x creciente. */
export function pendientesMonotonas(t) {
  const n = t.length;
  const d = [];
  for (let k = 0; k < n - 1; k++) {
    const dx = t[k + 1].x - t[k].x;
    d.push(dx > 0 ? (t[k + 1].y - t[k].y) / dx : 0);
  }
  const m = new Array(n).fill(0);
  if (n < 2) return m;
  m[0] = d[0];
  m[n - 1] = d[n - 2];
  for (let k = 1; k < n - 1; k++) m[k] = d[k - 1] * d[k] <= 0 ? 0 : (d[k - 1] + d[k]) / 2;
  for (let k = 0; k < n - 1; k++) {
    if (d[k] === 0) { m[k] = 0; m[k + 1] = 0; continue; }
    const a = m[k] / d[k];
    const b = m[k + 1] / d[k];
    const s = a * a + b * b;
    if (s > 9) {
      const tau = 3 / Math.sqrt(s);
      m[k] = tau * a * d[k];
      m[k + 1] = tau * b * d[k];
    }
  }
  return m;
}

/** Segmentos de Bézier cúbica de un tramo: [{ p0, c1, c2, p1 }]. */
export function segmentosMonotonos(t) {
  const m = pendientesMonotonas(t);
  const out = [];
  for (let k = 0; k < t.length - 1; k++) {
    const p0 = t[k];
    const p1 = t[k + 1];
    const dx = p1.x - p0.x;
    out.push(dx > 0
      ? { p0, c1: { x: p0.x + dx / 3, y: p0.y + (m[k] * dx) / 3 }, c2: { x: p1.x - dx / 3, y: p1.y - (m[k + 1] * dx) / 3 }, p1 }
      : { p0, c1: p0, c2: p1, p1 });
  }
  return out;
}

const trazoTramoMonotono = (t) => {
  const seg = segmentosMonotonos(t);
  return `M${f(t[0].x)},${f(t[0].y)} ${seg.map((s) => `C${f(s.c1.x)},${f(s.c1.y)} ${f(s.c2.x)},${f(s.c2.y)} ${f(s.p1.x)},${f(s.p1.y)}`).join(' ')}`;
};

export function trazoMonotono(pts) {
  return tramos(pts).filter((t) => t.length > 1).map(trazoTramoMonotono).join(' ');
}

/** Relleno bajo la línea, hasta `yBase`, un polígono cerrado por tramo. */
export function area(pts, yBase, suave = false) {
  return tramos(pts).filter((t) => t.length > 1).map((t) => {
    const arriba = suave ? trazoTramoMonotono(t) : `M${f(t[0].x)},${f(t[0].y)} ${t.slice(1).map((p) => `L${f(p.x)},${f(p.y)}`).join(' ')}`;
    return `${arriba} L${f(t[t.length - 1].x)},${f(yBase)} L${f(t[0].x)},${f(yBase)} Z`;
  }).join(' ');
}

/** Con menos de `minPx` por punto el suavizado no se ve y sólo esconde extremos: se queda recto. */
export const usarSuave = (n, ancho, minPx = 6) => n > 1 && ancho / (n - 1) >= minPx;

/** Mezcla elemento a elemento. Si el destino es null devuelve null (un hueco no se anima); p === 1 devuelve el destino exacto. */
export function interpolar(desde, hasta, p) {
  if (p >= 1) return hasta;
  return hasta.map((h, i) => {
    const d = desde[i];
    return h == null || d == null ? h : d + (h - d) * p;
  });
}
