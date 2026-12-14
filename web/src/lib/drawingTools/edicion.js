/**
 * Edición de dibujos: manijas (anclas), hit-test y mover/estirar. Todo puro.
 *
 * Mismo criterio que `geometria.js`: acá sólo hay matemática sobre
 * coordenadas de pantalla y sobre la lista de puntos {time, price}. Quién
 * convierte pantalla <-> tiempo/precio (el chart) y quién escucha el mouse
 * viven afuera, así esto se prueba en node sin navegador.
 *
 * MODELO DE UN DIBUJO
 *   { id, type, points:[{time,price}...], side?, intervaloSeg?,
 *     color?, width?, dash?('solid'|'dash'|'dot'), locked? }
 *
 * ANCLAS (las manijas que aparecen en el dibujo seleccionado):
 *   { id, x, y, ejes: 'xy' | 'y' }
 *   `ejes` dice qué se mueve al arrastrarla: 'y' = sólo el precio.
 */
import { distPuntoSegmento, lineaParalela, abanicoGann } from './geometria.js';
import { cuerpoNuevoEn, esTipoNuevo } from './nuevas.js';

export const RADIO_ANCLA = 7;
const DESPLAZAMIENTO_POSICION = 36; // px a la derecha de la entrada, donde viven las manijas de objetivo y stop

/** Manijas del dibujo, en pantalla. `pts` son sus puntos ya convertidos a {x,y}. */
export function anclas(d, pts) {
  if (!pts || pts.some((p) => !p)) return [];
  switch (d.type) {
    case 'linea':
    case 'regla':
    case 'gann':
    case 'canal':
      return pts.map((p, i) => ({ id: `p${i}`, x: p.x, y: p.y, ejes: 'xy' }));
    case 'rayoH':
      return [{ id: 'p0', x: pts[0].x, y: pts[0].y, ejes: 'xy' }];
    case 'rectangulo': {
      if (pts.length < 2) return [];
      const [a, b] = pts;
      return [
        { id: 'c0', x: a.x, y: a.y, ejes: 'xy' },
        { id: 'c1', x: b.x, y: b.y, ejes: 'xy' },
        { id: 'c2', x: a.x, y: b.y, ejes: 'xy' },
        { id: 'c3', x: b.x, y: a.y, ejes: 'xy' },
      ];
    }
    case 'posicion': {
      if (pts.length < 3) return [];
      const x = pts[0].x + DESPLAZAMIENTO_POSICION;
      return [
        { id: 'p0', x: pts[0].x, y: pts[0].y, ejes: 'xy' },
        { id: 'p1', x, y: pts[1].y, ejes: 'y' },
        { id: 'p2', x, y: pts[2].y, ejes: 'y' },
      ];
    }
    default:
      // Herramientas nuevas (líneas y Fibonacci): una manija por punto.
      return esTipoNuevo(d.type) ? pts.map((p, i) => ({ id: `p${i}`, x: p.x, y: p.y, ejes: 'xy' })) : [];
  }
}

/** ¿Hay una manija bajo (x,y)? Devuelve la manija o null. */
export function anclaEn(d, pts, x, y, radio = RADIO_ANCLA) {
  const lista = anclas(d, pts);
  // La última primero: si dos coinciden (rectángulo aplastado) gana la dibujada encima.
  for (let i = lista.length - 1; i >= 0; i--) {
    if (Math.hypot(x - lista[i].x, y - lista[i].y) <= radio + 2) return lista[i];
  }
  return null;
}

/**
 * Mueve una manija a `punto` ({time, price}) y devuelve el dibujo nuevo
 * (no muta). Si la manija es de eje 'y', el tiempo del punto se ignora.
 */
export function moverAncla(d, anclaId, punto) {
  const pts = d.points.map((p) => ({ ...p }));
  const poner = (i, { time, price }) => {
    if (pts[i]) {
      if (time !== undefined) pts[i].time = time;
      if (price !== undefined) pts[i].price = price;
    }
  };
  if (d.type === 'rectangulo') {
    if (anclaId === 'c0') poner(0, punto);
    else if (anclaId === 'c1') poner(1, punto);
    else if (anclaId === 'c2') { poner(0, { time: punto.time }); poner(1, { price: punto.price }); }
    else if (anclaId === 'c3') { poner(1, { time: punto.time }); poner(0, { price: punto.price }); }
    return { ...d, points: pts };
  }
  const i = Number(anclaId.slice(1));
  if (d.type === 'posicion' && i > 0) {
    poner(i, { price: punto.price });
  } else {
    poner(i, punto);
  }
  // Una posición sólo tiene sentido con el orden stop < entrada < objetivo (long) o al revés (short): arrastrando una
  // manija al otro lado de la entrada el R:R seguía pareciendo válido (usa valores absolutos). Si el arrastre rompe
  // el orden, el precio de esa manija no se mueve (el tiempo sí).
  if (d.type === 'posicion' && pts.length >= 3 && !ordenValido(d.side, pts[0].price, pts[1].price, pts[2].price)) {
    pts[i].price = d.points[i].price;
  }
  return { ...d, points: pts };
}

/**
 * ¿Es un dibujo guardado utilizable? Lo que viene de localStorage puede estar viejo, a medio escribir o editado a mano:
 * un elemento sin `points` (o con un punto sin tiempo/precio) tiraba un TypeError dentro del pintado de lightweight-charts
 * y dejaba el gráfico roto también después de recargar. Sólo se mira la forma; el tipo lo resuelve el dibujo.
 */
export function dibujoValido(d) {
  if (!d || typeof d !== 'object' || typeof d.id !== 'string' || !d.id || typeof d.type !== 'string' || !d.type) return false;
  if (!Array.isArray(d.points) || d.points.length === 0) return false;
  return d.points.every((p) => p && typeof p === 'object'
    && Number.isFinite(p.price)
    && ((typeof p.time === 'number' && Number.isFinite(p.time)) || (typeof p.time === 'string' && p.time !== '')));
}

/** ¿Es coherente el orden de precios de una posición? `side` 'short' invierte el de 'long'. */
export function ordenValido(side, entrada, objetivo, stop) {
  if (![entrada, objetivo, stop].every(Number.isFinite)) return false;
  return side === 'short' ? objetivo < entrada && entrada < stop : stop < entrada && entrada < objetivo;
}

/**
 * Traslada el dibujo entero `dx,dy` píxeles. `aTP(x,y)` convierte pantalla a
 * {time,price} (o null fuera del rango de velas). Devuelve null si algún
 * punto no se puede convertir: es mejor no mover que deformar el dibujo.
 */
export function trasladar(d, ptsOrigen, dx, dy, aTP) {
  const nuevos = [];
  for (const p of ptsOrigen) {
    if (!p) return null;
    const q = aTP(p.x + dx, p.y + dy);
    if (!q) return null;
    nuevos.push({ time: q.time, price: q.price });
  }
  return { ...d, points: nuevos };
}

/**
 * ¿(x,y) cae sobre el cuerpo del dibujo? `W` es el borde derecho del área de
 * dibujo (los rayos y la posición llegan hasta ahí).
 */
export function cuerpoEn(d, pts, x, y, W, umbral = 6, H = 2000, conv = null) {
  if (!pts || pts.length === 0 || pts.some((p) => !p)) return false;
  if (esTipoNuevo(d.type) || (d.type === 'linea' && (d.opciones?.extIzq || d.opciones?.extDer))) return cuerpoNuevoEn(d, pts, x, y, W, H, umbral, conv);
  switch (d.type) {
    case 'rayoH':
      return Math.abs(y - pts[0].y) <= umbral && x >= pts[0].x - umbral && x <= W;
    case 'rectangulo': {
      if (pts.length < 2) return false;
      const [a, b] = pts;
      const x0 = Math.min(a.x, b.x), x1 = Math.max(a.x, b.x);
      const y0 = Math.min(a.y, b.y), y1 = Math.max(a.y, b.y);
      return x >= x0 - umbral && x <= x1 + umbral && y >= y0 - umbral && y <= y1 + umbral;
    }
    case 'posicion': {
      if (pts.length < 3) return Math.abs(y - pts[0].y) <= umbral && x >= pts[0].x - umbral;
      const y0 = Math.min(pts[0].y, pts[1].y, pts[2].y);
      const y1 = Math.max(pts[0].y, pts[1].y, pts[2].y);
      return x >= pts[0].x - umbral && x <= W && y >= y0 - umbral && y <= y1 + umbral;
    }
    case 'gann': {
      if (pts.length < 2) return false;
      return abanicoGann(pts[0].x, pts[0].y, pts[1].x, pts[1].y, W)
        .some((l) => distPuntoSegmento(x, y, l.x1, l.y1, l.x2, l.y2) <= umbral);
    }
    case 'canal': {
      if (pts.length < 2) return false;
      if (distPuntoSegmento(x, y, pts[0].x, pts[0].y, pts[1].x, pts[1].y) <= umbral) return true;
      if (pts.length < 3) return false;
      const par = lineaParalela(pts[0].x, pts[0].y, pts[1].x, pts[1].y, pts[2].x, pts[2].y);
      return distPuntoSegmento(x, y, par.x1, par.y1, par.x2, par.y2) <= umbral;
    }
    default: // linea, regla
      for (let j = 0; j < pts.length - 1; j++) {
        if (distPuntoSegmento(x, y, pts[j].x, pts[j].y, pts[j + 1].x, pts[j + 1].y) <= umbral) return true;
      }
      return false;
  }
}

/**
 * Imán a velas: devuelve el precio de apertura/máximo/mínimo/cierre de la
 * vela más cercano a `price` si cae a menos de `umbralPx` (medido en
 * pantalla con `aY`), o el mismo precio si ninguno está cerca.
 */
export function imanPrecio(vela, price, aY, umbralPx = 14) {
  if (!vela) return price;
  const yMouse = aY(price);
  if (yMouse === null || yMouse === undefined) return price;
  let mejor = price;
  let dMejor = umbralPx;
  for (const v of [vela.open, vela.high, vela.low, vela.close]) {
    const y = aY(v);
    if (y === null || y === undefined) continue;
    const dist = Math.abs(y - yMouse);
    if (dist <= dMejor) { dMejor = dist; mejor = v; }
  }
  return mejor;
}

/** Vela cuyo `time` es el más cercano (búsqueda binaria; las velas vienen ordenadas). */
export function velaMasCercana(velas, time) {
  if (!velas?.length) return null;
  let lo = 0, hi = velas.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (velas[mid].time <= time) lo = mid; else hi = mid;
  }
  return Math.abs(velas[lo].time - time) <= Math.abs(velas[hi].time - time) ? velas[lo] : velas[hi];
}

export const COLORES = ['#f0b90b', '#26a69a', '#ef5350', '#42a5f5', '#ab47bc', '#eaecef'];
export const GROSORES = [1, 2, 3, 4];
export const ESTILOS = [
  { id: 'solid', label: '——', dash: [] },
  { id: 'dash', label: '– –', dash: [8, 5] },
  { id: 'dot', label: '···', dash: [2, 4] },
];
export function dashDe(id) {
  return ESTILOS.find((e) => e.id === id)?.dash ?? [];
}

/**
 * Id para un dibujo nuevo. `crypto.randomUUID` sólo existe en contextos
 * seguros (HTTPS o localhost): en la VM, servida por HTTP, no está definido y
 * crear un dibujo tiraba un TypeError en silencio —el dibujo nunca se
 * guardaba—, mientras que en desarrollo (localhost) andaba perfecto.
 */
export function nuevoId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  return `d${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`;
}
