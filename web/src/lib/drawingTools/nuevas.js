/**
 * Herramientas nuevas de Mapa Pro (líneas y Fibonacci): definiciones, opciones por defecto y geometría PURA.
 *
 * Viven acá y no en `HERRAMIENTAS` (herramientas.js) a propósito: esa lista es la que arma la botonera del mapa principal, que no debe cambiar. Los dibujos de estos
 * tipos se guardan igual que los demás (misma clave de almacenamiento) pero sólo Mapa Pro ofrece crearlos.
 *
 * MODELO: { id, type, points:[{time,price}], color?, width?, dash?, locked?, opciones? }. `opciones` trae lo propio de cada herramienta (niveles, extender, etiquetas…).
 *
 * `construir(d, pts, W, H, fmt)` convierte un dibujo en primitivas de pantalla (líneas, rellenos, círculos, textos); el renderer sólo las pinta y el hit-test las reusa,
 * así lo que se ve y lo que se puede seleccionar es lo mismo.
 */
import { distPuntoSegmento } from './geometria.js';

// ───────── niveles de Fibonacci ─────────
const C = { gris: '#787b86', rojo: '#f23645', naranja: '#ff9800', verde: '#4caf50', turquesa: '#089981', cian: '#00bcd4', azul: '#2962ff', violeta: '#9c27b0', rosa: '#e91e63' };
const nivel = (v, color, on = true) => ({ v, on, color });

export const NIVELES_RETROCESO = [nivel(0, C.gris), nivel(0.236, C.rojo), nivel(0.382, C.naranja), nivel(0.5, C.verde), nivel(0.618, C.turquesa), nivel(0.786, C.cian), nivel(1, C.gris),
  nivel(1.618, C.azul, false), nivel(2.618, C.rojo, false), nivel(3.618, C.violeta, false), nivel(4.236, C.rosa, false)];
export const NIVELES_EXTENSION = [nivel(0, C.gris), nivel(0.236, C.rojo, false), nivel(0.382, C.naranja, false), nivel(0.5, C.verde, false), nivel(0.618, C.turquesa), nivel(0.786, C.cian, false),
  nivel(1, C.gris), nivel(1.272, C.naranja, false), nivel(1.618, C.azul), nivel(2, C.verde, false), nivel(2.618, C.rojo), nivel(3.618, C.violeta, false), nivel(4.236, C.rosa, false)];
export const NIVELES_CANAL = [nivel(0, C.gris), nivel(0.236, C.rojo, false), nivel(0.382, C.naranja), nivel(0.5, C.verde), nivel(0.618, C.turquesa), nivel(0.786, C.cian, false), nivel(1, C.gris),
  nivel(1.618, C.azul, false), nivel(2.618, C.rojo, false)];
export const NIVELES_CIRCULOS = [nivel(0.236, C.rojo), nivel(0.382, C.naranja), nivel(0.5, C.verde), nivel(0.618, C.turquesa), nivel(0.786, C.cian), nivel(1, C.gris),
  nivel(1.618, C.azul, false), nivel(2.618, C.rojo, false), nivel(4.236, C.rosa, false)];
export const NIVELES_ABANICO = [nivel(0.236, C.rojo, false), nivel(0.382, C.naranja), nivel(0.5, C.verde), nivel(0.618, C.turquesa), nivel(0.786, C.cian, false), nivel(1, C.gris)];
export const NUMEROS_FIB = [0, 1, 2, 3, 5, 8, 13, 21, 34, 55, 89];

const AJ_EXT = [{ k: 'extIzq', t: 'bool', l: 'Extender a la izquierda' }, { k: 'extDer', t: 'bool', l: 'Extender a la derecha' }];
const AJ_FIB = [{ k: 'niveles', t: 'niveles' }, ...AJ_EXT,
  { k: 'nivel', t: 'bool', l: 'Mostrar el valor del nivel' }, { k: 'precio', t: 'bool', l: 'Mostrar el precio' }, { k: 'fondo', t: 'bool', l: 'Relleno entre niveles' }, { k: 'tendencia', t: 'bool', l: 'Línea de tendencia punteada' }];

/** Cada herramienta: id (el del botón), type (el del dibujo), puntos, familia/nombre para el menú, opciones por defecto y esquema del panel de ajustes. */
export const HERRAMIENTAS_EXTRA = [
  // líneas
  { id: 'lineaH', type: 'lineaH', label: 'Línea horizontal', puntos: 1, familia: 'lineas', seccion: 'Líneas', titulo: 'línea horizontal a todo el ancho: un clic fija el precio', defecto: { precio: true }, ajustes: [{ k: 'precio', t: 'bool', l: 'Mostrar el precio' }] },
  { id: 'lineaV', type: 'lineaV', label: 'Línea vertical', puntos: 1, familia: 'lineas', seccion: 'Líneas', titulo: 'línea vertical: un clic fija el momento', defecto: {}, ajustes: [] },
  { id: 'cruz', type: 'cruz', label: 'Línea cruzada', puntos: 1, familia: 'lineas', seccion: 'Líneas', titulo: 'línea horizontal y vertical que se cruzan en un punto', defecto: {}, ajustes: [] },
  { id: 'rayo', type: 'rayo', label: 'Rayo', puntos: 2, familia: 'lineas', seccion: 'Líneas', titulo: 'parte del primer punto, pasa por el segundo y sigue', defecto: {}, ajustes: [] },
  { id: 'lineaExt', type: 'lineaExt', label: 'Línea extendida', puntos: 2, familia: 'lineas', seccion: 'Líneas', titulo: 'recta que pasa por los dos puntos y se extiende hacia los dos lados', defecto: {}, ajustes: [] },
  { id: 'angulo', type: 'angulo', label: 'Ángulo de tendencia', puntos: 2, familia: 'lineas', seccion: 'Líneas', titulo: 'línea con su ángulo respecto de la horizontal', defecto: { texto: true }, ajustes: [{ k: 'texto', t: 'bool', l: 'Mostrar el ángulo' }] },
  { id: 'lineaInfo', type: 'lineaInfo', label: 'Línea de información', puntos: 2, familia: 'lineas', seccion: 'Líneas', titulo: 'línea con cartel: variación de precio, %, velas y ángulo', intervalo: true, defecto: { texto: true }, ajustes: [{ k: 'texto', t: 'bool', l: 'Mostrar el cartel' }] },
  // fibonacci
  { id: 'fibRetroceso', type: 'fibRetroceso', label: 'Retroceso de Fibonacci', puntos: 2, familia: 'fib', seccion: 'Fibonacci', titulo: 'niveles de retroceso entre dos puntos (0 en el segundo, 1 en el primero)', defecto: { niveles: NIVELES_RETROCESO, extIzq: false, extDer: false, nivel: true, precio: true, fondo: true, tendencia: true }, ajustes: AJ_FIB },
  { id: 'fibExtension', type: 'fibExtension', label: 'Extensión de Fibonacci (3 puntos)', puntos: 3, familia: 'fib', seccion: 'Fibonacci', titulo: 'proyecta el movimiento A→B desde el punto C: objetivos en 0,618 / 1 / 1,618…', defecto: { niveles: NIVELES_EXTENSION, extIzq: false, extDer: true, nivel: true, precio: true, fondo: true, tendencia: true }, ajustes: AJ_FIB },
  { id: 'fibCanal', type: 'fibCanal', label: 'Canal de Fibonacci', puntos: 3, familia: 'fib', seccion: 'Fibonacci', titulo: 'líneas paralelas a la tendencia A→B, separadas según el ancho que fija el tercer punto', defecto: { niveles: NIVELES_CANAL, extIzq: false, extDer: false, nivel: true, precio: false, fondo: true, tendencia: true }, ajustes: AJ_FIB },
  { id: 'fibTiempo', type: 'fibTiempo', label: 'Zona temporal de Fibonacci', puntos: 2, familia: 'fib', seccion: 'Fibonacci', titulo: 'líneas verticales en la sucesión de Fibonacci (1,2,3,5,8,13…) a partir de la distancia entre dos puntos', defecto: { numeros: true, fondo: true }, ajustes: [{ k: 'numeros', t: 'bool', l: 'Mostrar los números' }, { k: 'fondo', t: 'bool', l: 'Relleno alternado' }] },
  { id: 'fibCirculos', type: 'fibCirculos', label: 'Círculos de Fibonacci', puntos: 2, familia: 'fib', seccion: 'Fibonacci', titulo: 'círculos concéntricos centrados en el medio de los dos puntos', defecto: { niveles: NIVELES_CIRCULOS, nivel: true, fondo: false }, ajustes: [{ k: 'niveles', t: 'niveles' }, { k: 'nivel', t: 'bool', l: 'Mostrar el valor del nivel' }, { k: 'fondo', t: 'bool', l: 'Relleno' }] },
  { id: 'fibAbanico', type: 'fibAbanico', label: 'Abanico de Fibonacci', puntos: 2, familia: 'fib', seccion: 'Fibonacci', titulo: 'rayos desde el primer punto que pasan por los niveles del segundo', defecto: { niveles: NIVELES_ABANICO, nivel: true, fondo: false }, ajustes: [{ k: 'niveles', t: 'niveles' }, { k: 'nivel', t: 'bool', l: 'Mostrar el valor del nivel' }, { k: 'fondo', t: 'bool', l: 'Relleno entre rayos' }] },
];

// ───────── canales, tridentes, formas y flechas ─────────
const AJ_FONDO = [{ k: 'fondo', t: 'bool', l: 'Relleno' }, { k: 'alfa', t: 'num', l: 'Opacidad del relleno', min: 0.05, max: 0.6, step: 0.05 }];
HERRAMIENTAS_EXTRA.push(
  { id: 'regresion', type: 'regresion', label: 'Tendencia de regresión', puntos: 2, familia: 'lineas', seccion: 'Canales', titulo: 'recta de regresión lineal de los cierres entre dos momentos, con bandas de ± desvíos',
    defecto: { mult: 2, base: true, fondo: true, alfa: 0.1, extIzq: false, extDer: false },
    ajustes: [{ k: 'mult', t: 'num', l: 'Desvíos estándar de las bandas', min: 0.5, max: 5, step: 0.5 }, { k: 'base', t: 'bool', l: 'Línea central' }, ...AJ_FONDO, ...AJ_EXT] },
  { id: 'canalPlano', type: 'canalPlano', label: 'Canal de techo/suelo plano', puntos: 3, familia: 'lineas', seccion: 'Canales', titulo: 'línea de tendencia y una horizontal que la cierra (techo o suelo)', defecto: { fondo: true, alfa: 0.1, extDer: false }, ajustes: [...AJ_FONDO, { k: 'extDer', t: 'bool', l: 'Extender a la derecha' }] },
  { id: 'tridente', type: 'tridente', label: 'Tridente (pitchfork)', puntos: 3, familia: 'lineas', seccion: 'Tridentes', titulo: 'mediana desde el primer punto hacia el medio de los otros dos, y dos paralelas', defecto: { fondo: true, alfa: 0.08, mediana: true }, ajustes: [{ k: 'mediana', t: 'bool', l: 'Mostrar la mediana' }, ...AJ_FONDO] },
  { id: 'tridenteSchiff', type: 'tridenteSchiff', label: 'Tridente de Schiff', puntos: 3, familia: 'lineas', seccion: 'Tridentes', titulo: 'como el tridente, pero la mediana parte del medio de los dos primeros puntos', defecto: { fondo: true, alfa: 0.08, mediana: true }, ajustes: [{ k: 'mediana', t: 'bool', l: 'Mostrar la mediana' }, ...AJ_FONDO] },
  { id: 'rectRotado', type: 'rectRotado', label: 'Rectángulo rotado', puntos: 3, familia: 'formas', seccion: 'Formas', titulo: 'dos puntos fijan un lado y el tercero el ancho', defecto: { fondo: true, alfa: 0.15 }, ajustes: AJ_FONDO },
  { id: 'circulo', type: 'circulo', label: 'Círculo', puntos: 2, familia: 'formas', seccion: 'Formas', titulo: 'primer punto: centro; segundo: borde', defecto: { fondo: true, alfa: 0.15 }, ajustes: AJ_FONDO },
  { id: 'elipse', type: 'elipse', label: 'Elipse', puntos: 2, familia: 'formas', seccion: 'Formas', titulo: 'dos esquinas del recuadro que la contiene', defecto: { fondo: true, alfa: 0.15 }, ajustes: AJ_FONDO },
  { id: 'triangulo', type: 'triangulo', label: 'Triángulo', puntos: 3, familia: 'formas', seccion: 'Formas', titulo: 'tres vértices', defecto: { fondo: true, alfa: 0.15 }, ajustes: AJ_FONDO },
  { id: 'polilinea', type: 'polilinea', label: 'Polilínea (Enter para terminar)', puntos: Infinity, familia: 'formas', seccion: 'Formas', titulo: 'un clic por vértice; Enter termina', defecto: { fondo: false, alfa: 0.15, cerrar: false }, ajustes: [{ k: 'cerrar', t: 'bool', l: 'Cerrar la figura' }, ...AJ_FONDO] },
  { id: 'trayectoria', type: 'trayectoria', label: 'Trayectoria (Enter para terminar)', puntos: Infinity, familia: 'formas', seccion: 'Formas', titulo: 'recorrido con flecha al final; un clic por punto, Enter termina', defecto: {}, ajustes: [] },
  { id: 'flecha', type: 'flecha', label: 'Flecha', puntos: 2, familia: 'flechas', seccion: 'Flechas', titulo: 'línea con punta de flecha en el segundo punto', defecto: {}, ajustes: [] },
  { id: 'marcadorFlecha', type: 'marcadorFlecha', label: 'Marcador de flecha', puntos: 2, familia: 'flechas', seccion: 'Flechas', titulo: 'flecha gruesa rellena', defecto: {}, ajustes: [] },
  { id: 'flechaArriba', type: 'flechaArriba', label: 'Marca de flecha hacia arriba', puntos: 1, familia: 'flechas', seccion: 'Flechas', titulo: 'flecha hacia arriba apuntando al precio', defecto: {}, ajustes: [] },
  { id: 'flechaAbajo', type: 'flechaAbajo', label: 'Marca de flecha hacia abajo', puntos: 1, familia: 'flechas', seccion: 'Flechas', titulo: 'flecha hacia abajo apuntando al precio', defecto: {}, ajustes: [] },
);

export const AJUSTES_LINEA_EXT = AJ_EXT;
export const esTipoNuevo = (type) => HERRAMIENTAS_EXTRA.some((h) => h.type === type);
export const defExtra = (id) => HERRAMIENTAS_EXTRA.find((h) => h.id === id) ?? null;
/** El esquema del panel de ajustes de un dibujo (nuevas herramientas y la tendencia con extensiones). */
export function ajustesDe(type) {
  if (type === 'linea') return AJ_EXT;
  return HERRAMIENTAS_EXTRA.find((h) => h.type === type)?.ajustes ?? [];
}
/** Las opciones con que nace un dibujo (copia: cada dibujo tiene las suyas). */
export function opcionesPorDefecto(def) {
  return def?.defecto ? JSON.parse(JSON.stringify(def.defecto)) : undefined;
}

// ───────── geometría ─────────
const hex = (c) => c;
const fmtDef = (p) => p.toLocaleString('es-AR', { maximumFractionDigits: p >= 100 ? 2 : 6 });
const nivelTxt = (v) => String(Number(v.toFixed(3)));

/** Extiende la recta (a→b) hasta x=xLim (en el sentido de b), o null si es vertical. */
function hastaX(a, b, xLim) {
  if (b.x === a.x) return null;
  const m = (b.y - a.y) / (b.x - a.x);
  return { x: xLim, y: a.y + m * (xLim - a.x) };
}

/**
 * Convierte un dibujo de tipo nuevo en primitivas de pantalla.
 * @param {object} d    el dibujo ({type, points, opciones, color…})
 * @param {{x:number,y:number}[]} pts  sus puntos en píxeles
 * @param {number} W  borde derecho del área de dibujo;  @param {number} H  alto
 * @param {(p:number)=>string} fmt  formato de precios
 * @param {{x:(t:number)=>number|null, y:(p:number)=>number|null, velas:object[]}|null} conv  de tiempo/precio a pantalla y las velas (la regresión las necesita)
 * @returns {{lineas:object[], rellenos:object[], circulos:object[], textos:object[]}}
 */
export function construir(d, pts, W, H, fmt = fmtDef, conv = null) {
  const out = { lineas: [], rellenos: [], circulos: [], textos: [] };
  const o = d.opciones ?? {};
  const col = d.color || '#f0b90b';
  const L = (x1, y1, x2, y2, extra = {}) => out.lineas.push({ x1, y1, x2, y2, ...extra });
  const [a, b, c] = pts;
  const P = d.points;

  switch (d.type) {
    case 'linea': {                       // la tendencia de siempre, con extensiones opcionales
      if (!b) break;
      let p1 = a; let p2 = b;
      if (o.extIzq) { const e = hastaX(b, a, a.x <= b.x ? 0 : W); if (e) p1 = e; }
      if (o.extDer) { const e = hastaX(a, b, b.x >= a.x ? W : 0); if (e) p2 = e; }
      L(p1.x, p1.y, p2.x, p2.y);
      break;
    }
    case 'lineaH':
      L(0, a.y, W, a.y);
      if (o.precio !== false) out.textos.push({ x: W - 6, y: a.y - 4, t: fmt(P[0].price), color: col, align: 'right' });
      break;
    case 'lineaV':
      L(a.x, 0, a.x, H);
      break;
    case 'cruz':
      L(0, a.y, W, a.y); L(a.x, 0, a.x, H);
      break;
    case 'rayo': {
      if (!b) break;
      const e = hastaX(a, b, b.x >= a.x ? W : 0);
      L(a.x, a.y, e ? e.x : b.x, e ? e.y : (b.y >= a.y ? H : 0));
      break;
    }
    case 'lineaExt': {
      if (!b) break;
      const e1 = hastaX(a, b, 0); const e2 = hastaX(a, b, W);
      if (e1 && e2) L(e1.x, e1.y, e2.x, e2.y); else L(a.x, 0, a.x, H);
      break;
    }
    case 'angulo': case 'lineaInfo': {
      if (!b) break;
      L(a.x, a.y, b.x, b.y);
      if (d.type === 'angulo') L(a.x, a.y, a.x + Math.max(60, Math.abs(b.x - a.x)), a.y, { dash: [4, 4], alfa: 0.6 });
      const grados = (Math.atan2(-(b.y - a.y), b.x - a.x) * 180) / Math.PI;
      if (o.texto !== false) {
        if (d.type === 'angulo') {
          out.textos.push({ x: a.x + 12, y: a.y + (b.y < a.y ? 16 : -6), t: `${grados.toFixed(1)}°`, color: col });
        } else {
          const dp = P[1].price - P[0].price;
          const pc = P[0].price !== 0 ? (dp / P[0].price) * 100 : 0;
          const velas = d.intervaloSeg ? Math.round(Math.abs(P[1].time - P[0].time) / d.intervaloSeg) : null;
          const s = dp >= 0 ? '+' : '';
          out.textos.push({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 - 8, caja: true, color: col,
            t: `${s}${fmt(dp)} (${s}${pc.toFixed(2)}%)${velas != null ? ` · ${velas} velas` : ''} · ${grados.toFixed(1)}°` });
        }
      }
      break;
    }

    case 'fibRetroceso': {
      if (!b) break;
      let xa = Math.min(a.x, b.x); let xb = Math.max(a.x, b.x);
      if (o.extIzq) xa = 0;
      if (o.extDer) xb = W;
      const niv = (o.niveles ?? NIVELES_RETROCESO).filter((n) => n.on);
      const ys = niv.map((n) => ({ ...n, y: b.y + (a.y - b.y) * n.v, precio: P[1].price + (P[0].price - P[1].price) * n.v }));
      fibNiveles(out, ys, xa, xb, o, fmt);
      if (o.tendencia !== false) L(a.x, a.y, b.x, b.y, { dash: [4, 4], alfa: 0.7, color: '#787b86' });
      break;
    }
    case 'fibExtension': {
      if (!b) break;
      if (!c) { L(a.x, a.y, b.x, b.y, { dash: [4, 4], alfa: 0.7, color: '#787b86' }); break; }
      let xa = Math.min(b.x, c.x); let xb = Math.max(b.x, c.x);
      if (o.extIzq) xa = 0;
      if (o.extDer !== false) xb = W;
      const dy = b.y - a.y; const dp = P[1].price - P[0].price;
      const niv = (o.niveles ?? NIVELES_EXTENSION).filter((n) => n.on);
      const ys = niv.map((n) => ({ ...n, y: c.y + dy * n.v, precio: P[2].price + dp * n.v }));
      fibNiveles(out, ys, xa, xb, o, fmt);
      if (o.tendencia !== false) { L(a.x, a.y, b.x, b.y, { dash: [4, 4], alfa: 0.7, color: '#787b86' }); L(b.x, b.y, c.x, c.y, { dash: [4, 4], alfa: 0.7, color: '#787b86' }); }
      break;
    }
    case 'fibCanal': {
      if (!b) break;
      if (!c) { L(a.x, a.y, b.x, b.y); break; }
      const m = b.x !== a.x ? (b.y - a.y) / (b.x - a.x) : 0;
      const yBase = a.y + m * (c.x - a.x);
      const ancho = c.y - yBase;                              // desplazamiento vertical que fija el tercer punto
      const dpBase = P[0].price + ((P[1].price - P[0].price) / (b.x !== a.x ? b.x - a.x : 1)) * (c.x - a.x);
      const anchoPrecio = P[2].price - dpBase;
      const niv = (o.niveles ?? NIVELES_CANAL).filter((n) => n.on);
      let x1 = Math.min(a.x, b.x); let x2 = Math.max(a.x, b.x);
      if (o.extIzq) x1 = 0;
      if (o.extDer) x2 = W;
      const yEn = (x, v) => a.y + m * (x - a.x) + ancho * v;
      const ls = niv.map((n) => ({ ...n, y1: yEn(x1, n.v), y2: yEn(x2, n.v), precio: ((P[0].price + ((P[1].price - P[0].price) / (b.x !== a.x ? b.x - a.x : 1)) * (x2 - a.x)) + anchoPrecio * n.v) }));
      ls.forEach((n, i) => {
        L(x1, n.y1, x2, n.y2, { color: n.color });
        if (o.nivel !== false || o.precio) out.textos.push({ x: x1 + 4, y: n.y1 - 3, t: textoNivel(n, o, fmt), color: n.color });
        if (o.fondo !== false && i > 0) out.rellenos.push({ poli: [[x1, ls[i - 1].y1], [x2, ls[i - 1].y2], [x2, n.y2], [x1, n.y1]], color: n.color, alfa: 0.1 });
      });
      if (o.tendencia !== false) L(a.x, a.y, b.x, b.y, { dash: [4, 4], alfa: 0.7, color: '#787b86' });
      break;
    }
    case 'fibTiempo': {
      if (!b) break;
      const dx = b.x - a.x;
      const xs = NUMEROS_FIB.map((n) => ({ n, x: a.x + dx * n }));
      xs.forEach((q, i) => {
        L(q.x, 0, q.x, H, { color: '#787b86', alfa: 0.8 });
        if (o.numeros !== false) out.textos.push({ x: q.x + 3, y: 14, t: String(q.n), color: '#787b86' });
        if (o.fondo !== false && i > 0 && i % 2 === 1) out.rellenos.push({ rect: [Math.min(xs[i - 1].x, q.x), 0, Math.abs(q.x - xs[i - 1].x), H], color: '#787b86', alfa: 0.06 });
      });
      L(a.x, a.y, b.x, b.y, { dash: [4, 4], alfa: 0.7, color: '#787b86' });
      break;
    }
    case 'fibCirculos': {
      if (!b) break;
      const cx = (a.x + b.x) / 2; const cy = (a.y + b.y) / 2;
      const base = Math.hypot(b.x - a.x, b.y - a.y) / 2;
      const niv = (o.niveles ?? NIVELES_CIRCULOS).filter((n) => n.on);
      niv.forEach((n) => {
        out.circulos.push({ cx, cy, r: base * n.v, color: n.color, rellenar: !!o.fondo });
        if (o.nivel !== false) out.textos.push({ x: cx + base * n.v + 3, y: cy - 3, t: nivelTxt(n.v), color: n.color });
      });
      L(a.x, a.y, b.x, b.y, { dash: [4, 4], alfa: 0.7, color: '#787b86' });
      break;
    }
    case 'fibAbanico': {
      if (!b) break;
      const niv = (o.niveles ?? NIVELES_ABANICO).filter((n) => n.on);
      const rayos = niv.map((n) => {
        const t = { x: b.x, y: a.y + (b.y - a.y) * n.v };
        const e = hastaX(a, t, t.x >= a.x ? W : 0);
        return { n, fin: e ?? t, t };
      });
      rayos.forEach((r, i) => {
        L(a.x, a.y, r.fin.x, r.fin.y, { color: r.n.color });
        if (o.nivel !== false) out.textos.push({ x: Math.min(r.t.x + 4, W - 30), y: r.t.y - 3, t: nivelTxt(r.n.v), color: r.n.color });
        if (o.fondo && i > 0) out.rellenos.push({ poli: [[a.x, a.y], [rayos[i - 1].fin.x, rayos[i - 1].fin.y], [r.fin.x, r.fin.y]], color: r.n.color, alfa: 0.08 });
      });
      break;
    }
    case 'regresion': {
      if (!b) break;
      const t0 = Math.min(P[0].time, P[1].time); const t1 = Math.max(P[0].time, P[1].time);
      const arr = (conv?.velas ?? []).filter((v) => v.time >= t0 && v.time <= t1);
      const n = arr.length;
      if (n < 3 || !conv) { L(a.x, a.y, b.x, b.y, { dash: [4, 4], alfa: 0.7 }); break; }
      let sx = 0; let sy = 0; let sxx = 0; let sxy = 0;
      arr.forEach((v, k) => { sx += k; sy += v.close; sxx += k * k; sxy += k * v.close; });
      const den = n * sxx - sx * sx;
      const pend = den !== 0 ? (n * sxy - sx * sy) / den : 0;
      const ord = (sy - pend * sx) / n;
      let ss = 0;
      arr.forEach((v, k) => { ss += (v.close - (ord + pend * k)) ** 2; });
      const desv = Math.sqrt(ss / n) * (o.mult ?? 2);
      const pF = ord; const pL = ord + pend * (n - 1);
      const xF = conv.x(arr[0].time); const xL = conv.x(arr[n - 1].time);
      const y = (p) => conv.y(p);
      const ys = [y(pF), y(pL), y(pF + desv), y(pL + desv), y(pF - desv), y(pL - desv)];
      if ([xF, xL, ...ys].some((q) => q == null)) break;
      let [yF, yL, uF, uL, lF, lL] = ys; let x1 = xF; let x2 = xL;
      const alargar = (xt, yA, yB) => (xL !== xF ? yA + ((yB - yA) / (xL - xF)) * (xt - xF) : yA);
      if (o.extDer) { yL = alargar(W, yF, yL); uL = alargar(W, uF, uL); lL = alargar(W, lF, lL); x2 = W; }
      if (o.extIzq) { const yF2 = alargar(0, yF, ys[1]); const uF2 = alargar(0, uF, ys[3]); const lF2 = alargar(0, lF, ys[5]); yF = yF2; uF = uF2; lF = lF2; x1 = 0; }
      if (o.base !== false) L(x1, yF, x2, yL, { dash: [4, 4], alfa: 0.8 });
      L(x1, uF, x2, uL); L(x1, lF, x2, lL);
      if (o.fondo !== false) out.rellenos.push({ poli: [[x1, uF], [x2, uL], [x2, lL], [x1, lF]], color: col, alfa: o.alfa ?? 0.1 });
      out.textos.push({ x: x2 - 4, y: uL - 4, t: `+${o.mult ?? 2}σ`, color: col, align: 'right' });
      out.textos.push({ x: x2 - 4, y: lL + 12, t: `−${o.mult ?? 2}σ`, color: col, align: 'right' });
      break;
    }
    case 'canalPlano': {
      if (!b) break;
      L(a.x, a.y, b.x, b.y);
      if (!c) break;
      let xs1 = Math.min(a.x, b.x); let xs2 = Math.max(a.x, b.x);
      const m = b.x !== a.x ? (b.y - a.y) / (b.x - a.x) : 0;
      if (o.extDer) { xs2 = W; L(b.x, b.y, W, b.y + m * (W - b.x)); }
      L(xs1, c.y, xs2, c.y);
      if (o.fondo !== false) out.rellenos.push({ poli: [[a.x, a.y], [xs2 === W ? W : b.x, xs2 === W ? b.y + m * (W - b.x) : b.y], [xs2, c.y], [xs1, c.y]], color: col, alfa: o.alfa ?? 0.1 });
      break;
    }
    case 'tridente': case 'tridenteSchiff': {
      if (!b) break;
      if (!c) { L(a.x, a.y, b.x, b.y); break; }
      const O = d.type === 'tridenteSchiff' ? { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 } : a;
      const M = { x: (b.x + c.x) / 2, y: (b.y + c.y) / 2 };
      const v = { x: M.x - O.x, y: M.y - O.y };
      if (v.x === 0) { L(O.x, O.y, O.x, v.y >= 0 ? H : 0); break; }
      const xFin = v.x > 0 ? W : 0;
      const desde = (P0) => ({ x: xFin, y: P0.y + (v.y / v.x) * (xFin - P0.x) });
      const eO = desde(O); const eB = desde(b); const eC = desde(c);
      if (o.mediana !== false) L(O.x, O.y, eO.x, eO.y);
      L(b.x, b.y, eB.x, eB.y); L(c.x, c.y, eC.x, eC.y);
      L(b.x, b.y, c.x, c.y, { dash: [4, 4], alfa: 0.7 });
      L(a.x, a.y, b.x, b.y, { dash: [2, 4], alfa: 0.5 });
      if (o.fondo !== false) out.rellenos.push({ poli: [[b.x, b.y], [eB.x, eB.y], [eC.x, eC.y], [c.x, c.y]], color: col, alfa: o.alfa ?? 0.08 });
      break;
    }
    case 'rectRotado': {
      if (!b) break;
      if (!c) { L(a.x, a.y, b.x, b.y); break; }
      const len = Math.hypot(b.x - a.x, b.y - a.y) || 1;
      const u = { x: (b.x - a.x) / len, y: (b.y - a.y) / len };
      const nrm = { x: -u.y, y: u.x };
      const h = (c.x - a.x) * nrm.x + (c.y - a.y) * nrm.y;
      const p3 = { x: b.x + nrm.x * h, y: b.y + nrm.y * h }; const p4 = { x: a.x + nrm.x * h, y: a.y + nrm.y * h };
      L(a.x, a.y, b.x, b.y); L(b.x, b.y, p3.x, p3.y); L(p3.x, p3.y, p4.x, p4.y); L(p4.x, p4.y, a.x, a.y);
      if (o.fondo !== false) out.rellenos.push({ poli: [[a.x, a.y], [b.x, b.y], [p3.x, p3.y], [p4.x, p4.y]], color: col, alfa: o.alfa ?? 0.15 });
      break;
    }
    case 'circulo': {
      if (!b) break;
      out.circulos.push({ cx: a.x, cy: a.y, r: Math.hypot(b.x - a.x, b.y - a.y), color: col, rellenar: o.fondo !== false, alfaRelleno: o.alfa ?? 0.15 });
      break;
    }
    case 'elipse': {
      if (!b) break;
      out.circulos.push({ cx: (a.x + b.x) / 2, cy: (a.y + b.y) / 2, r: Math.abs(b.x - a.x) / 2, ry: Math.abs(b.y - a.y) / 2, color: col, rellenar: o.fondo !== false, alfaRelleno: o.alfa ?? 0.15 });
      break;
    }
    case 'triangulo': {
      if (!b) break;
      L(a.x, a.y, b.x, b.y);
      if (!c) break;
      L(b.x, b.y, c.x, c.y); L(c.x, c.y, a.x, a.y);
      if (o.fondo !== false) out.rellenos.push({ poli: [[a.x, a.y], [b.x, b.y], [c.x, c.y]], color: col, alfa: o.alfa ?? 0.15 });
      break;
    }
    case 'polilinea': case 'trayectoria': {
      for (let i = 0; i < pts.length - 1; i++) L(pts[i].x, pts[i].y, pts[i + 1].x, pts[i + 1].y);
      if (d.type === 'polilinea' && o.cerrar && pts.length > 2) L(pts[pts.length - 1].x, pts[pts.length - 1].y, pts[0].x, pts[0].y);
      if (d.type === 'polilinea' && o.fondo && pts.length > 2) out.rellenos.push({ poli: pts.map((q) => [q.x, q.y]), color: col, alfa: o.alfa ?? 0.15 });
      if (d.type === 'trayectoria' && pts.length >= 2) cabezaFlecha(out, pts[pts.length - 2], pts[pts.length - 1], col, 10);
      break;
    }
    case 'flecha': {
      if (!b) break;
      L(a.x, a.y, b.x, b.y);
      cabezaFlecha(out, a, b, col, 10);
      break;
    }
    case 'marcadorFlecha': {
      if (!b) break;
      const len = Math.hypot(b.x - a.x, b.y - a.y);
      if (len < 2) break;
      const u = { x: (b.x - a.x) / len, y: (b.y - a.y) / len }; const nrm = { x: -u.y, y: u.x };
      const cab = Math.min(len * 0.6, 22); const ala = 9; const eje = 3;
      const base = { x: b.x - u.x * cab, y: b.y - u.y * cab };
      out.rellenos.push({ poli: [[a.x + nrm.x * eje, a.y + nrm.y * eje], [base.x + nrm.x * eje, base.y + nrm.y * eje], [base.x + nrm.x * ala, base.y + nrm.y * ala], [b.x, b.y],
        [base.x - nrm.x * ala, base.y - nrm.y * ala], [base.x - nrm.x * eje, base.y - nrm.y * eje], [a.x - nrm.x * eje, a.y - nrm.y * eje]], color: col, alfa: 1 });
      L(a.x, a.y, b.x, b.y, { oculta: true });
      break;
    }
    case 'flechaArriba': case 'flechaAbajo': {
      const sg = d.type === 'flechaArriba' ? 1 : -1;        // 1: la punta mira hacia arriba (y de pantalla menor)
      const s2 = 11;
      const tip = { x: a.x, y: a.y }; const base = { x: a.x, y: a.y + sg * 2 * s2 };
      out.rellenos.push({ poli: [[tip.x, tip.y], [tip.x + s2, tip.y + sg * s2], [tip.x + s2 / 2.5, tip.y + sg * s2], [base.x + s2 / 2.5, base.y], [base.x - s2 / 2.5, base.y],
        [tip.x - s2 / 2.5, tip.y + sg * s2], [tip.x - s2, tip.y + sg * s2]], color: col, alfa: 1 });
      L(a.x, a.y, a.x, a.y + sg * 2 * s2, { oculta: true });
      break;
    }
    default:
      break;
  }
  void hex(col);
  return out;
}

/** Punta de flecha rellena en `fin`, mirando en el sentido de `desde` → `fin`. */
function cabezaFlecha(out, desde, fin, color, tam) {
  const ang = Math.atan2(fin.y - desde.y, fin.x - desde.x);
  const al = Math.PI / 7;
  out.rellenos.push({ poli: [[fin.x, fin.y], [fin.x - tam * Math.cos(ang - al), fin.y - tam * Math.sin(ang - al)], [fin.x - tam * Math.cos(ang + al), fin.y - tam * Math.sin(ang + al)]], color, alfa: 1 });
}

const textoNivel = (n, o, fmt) => {
  const partes = [];
  if (o.nivel !== false) partes.push(nivelTxt(n.v));
  if (o.precio !== false && n.precio != null) partes.push(`(${fmt(n.precio)})`);
  return partes.join(' ');
};

/** Líneas horizontales con etiqueta y relleno entre niveles consecutivos (retroceso y extensión). */
function fibNiveles(out, ys, xa, xb, o, fmt) {
  ys.forEach((n, i) => {
    out.lineas.push({ x1: xa, y1: n.y, x2: xb, y2: n.y, color: n.color });
    if (o.nivel !== false || o.precio !== false) out.textos.push({ x: xa + 4, y: n.y - 3, t: textoNivel(n, o, fmt), color: n.color });
    if (o.fondo !== false && i > 0) {
      const y0 = Math.min(ys[i - 1].y, n.y);
      out.rellenos.push({ rect: [xa, y0, xb - xa, Math.abs(n.y - ys[i - 1].y)], color: n.color, alfa: 0.1 });
    }
  });
}

/** ¿(x,y) cae sobre el dibujo? Reusa las mismas primitivas que se pintan. */
export function cuerpoNuevoEn(d, pts, x, y, W, H, umbral = 6, conv = null) {
  const g = construir(d, pts, W, H, fmtDef, conv);
  for (const l of g.lineas) if (distPuntoSegmento(x, y, l.x1, l.y1, l.x2, l.y2) <= umbral) return true;
  for (const c of g.circulos) {
    if (c.ry != null) {                                         // elipse: distancia normalizada al borde
      if (c.r < 1 || c.ry < 1) continue;
      const k = Math.hypot((x - c.cx) / c.r, (y - c.cy) / c.ry);
      if (Math.abs(k - 1) * Math.min(c.r, c.ry) <= umbral) return true;
    } else if (Math.abs(Math.hypot(x - c.cx, y - c.cy) - c.r) <= umbral) return true;
  }
  for (const r of g.rellenos) if (r.alfa === 1 && r.poli && puntoEnPoligono(x, y, r.poli)) return true;   // flechas rellenas
  return false;
}

function puntoEnPoligono(x, y, poli) {
  let dentro = false;
  for (let i = 0, j = poli.length - 1; i < poli.length; j = i++) {
    const [xi, yi] = poli[i]; const [xj, yj] = poli[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) dentro = !dentro;
  }
  return dentro;
}
