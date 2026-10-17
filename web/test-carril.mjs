/**
 * Verifica que ninguna capa del mapa de COHORTES entre al carril del perfil.
 *
 * Sólo cohortes. El modelo por EVENTOS ya no reserva el carril: su perfil
 * se dibuja con alfa encima del mapa, así que el mapa llega hasta el eje de
 * precios a propósito. Ver `layoutDerecha.js`, que tiene los dos contratos
 * escritos y por qué son dos. Que el de eventos se vea debajo del perfil lo
 * mide `qa/carril_perfil.py` sobre la captura, que es donde se puede
 * comprobar que las dos capas se leen.
 *
 * POR QUÉ ESTO Y NO UNA CAPTURA
 * -----------------------------
 * Una captura muestra un caso: un ancho, un zoom, un símbolo. La invariante
 * que hay que garantizar es "ninguna capa dibuja dentro del carril, nunca", y
 * eso no se prueba mirando. Acá se corre el `draw()` de verdad contra un
 * contexto de canvas que ANOTA cada operación, y después se revisa si alguna
 * cruzó la frontera — a seis anchos distintos, cuatro timeframes y con zoom
 * de 2px a 40px por columna.
 *
 * El contexto falso implementa el clip porque es justo el mecanismo que se
 * está probando: si `rect()` + `clip()` no acotaran, los rectángulos de más
 * allá del límite aparecerían en la lista.
 *
 *     node test-carril.mjs
 */
import { readFileSync } from 'node:fs';
import {
  carrilPerfil,
  limiteDibujo,
  limiteDibujoCompartido,
  zonaExtension,
  offsetDerechoSugerido,
  COLUMNAS_EXTENSION,
  COLUMNAS_SEPARACION,
  PERFIL_PX,
} from './src/lib/layoutDerecha.js';

const ANCHOS = [360, 640, 900, 1280, 1600, 1920];
const PASOS = [2, 4, 6, 12, 24, 40];
const TIMEFRAMES = ['5m', '15m', '1h', '4h'];

let fallas = 0;

function check(cond, msg) {
  if (!cond) {
    console.log(`  FALLA ${msg}`);
    fallas++;
  }
  return cond;
}

// ── 1. Geometría: las zonas no se superponen ──────────────────────────────
console.log('GEOMETRÍA DE LAS ZONAS');
console.log('');
console.log('ancho  carril       extensión(paso=6)   hueco   offset sugerido');
for (const W of ANCHOS) {
  const carril = carrilPerfil(W);
  const limite = limiteDibujo(W);
  const offset = offsetDerechoSugerido(W, 6);
  // La última vela queda a `offset` columnas del borde.
  const xFin = W - offset * 6;
  const zona = zonaExtension(W, xFin, 6);

  const hueco = carril.inicio - zona.hasta;

  console.log(
    `${String(W).padStart(5)}  ` +
      `${carril.inicio.toFixed(0).padStart(4)}..${W} (${carril.ancho.toFixed(0)}px)  ` +
      `${zona.desde.toFixed(0).padStart(5)}..${zona.hasta.toFixed(0).padEnd(5)} (${zona.ancho.toFixed(0)}px)  ` +
      `${hueco.toFixed(0).padStart(5)}px  ` +
      `${String(offset).padStart(3)} cols`
  );

  check(limite === carril.inicio, `W=${W}: el límite no coincide con el carril`);
  check(zona.hasta <= carril.inicio, `W=${W}: la extensión entra al carril`);
  // Y el contrato del otro modelo: eventos llega hasta el eje. Está acá
  // para que los dos se lean juntos — si alguien unifica las funciones, una
  // de las dos líneas falla.
  check(limiteDibujoCompartido(W) === W,
    `W=${W}: el límite compartido no llega al eje`);
  check(carril.ancho <= W * 0.25 + 0.01, `W=${W}: el carril pasa del 25%`);
  check(carril.ancho >= 40, `W=${W}: carril de ${carril.ancho}px, ilegible`);
}

// ── 2. A cualquier zoom, la extensión nunca cruza ─────────────────────────
console.log('');
console.log('EXTENSIÓN A DISTINTOS ZOOM (ancho 1280)');
console.log('');
console.log('paso/col  columnas reales  ancho   recortada  fin vs carril');
{
  const W = 1280;
  const carril = carrilPerfil(W);
  for (const paso of PASOS) {
    const offset = offsetDerechoSugerido(W, paso);
    const xFin = W - offset * paso;
    const zona = zonaExtension(W, xFin, paso);
    const cols = zona.ancho / paso;

    console.log(
      `${String(paso).padStart(8)}  ${cols.toFixed(1).padStart(15)}  ` +
        `${zona.ancho.toFixed(0).padStart(5)}px  ${String(zona.recortada).padStart(9)}  ` +
        `${zona.hasta.toFixed(0)} <= ${carril.inicio.toFixed(0)}`
    );
    check(zona.hasta <= carril.inicio + 0.01,
      `paso=${paso}: la extensión cruza el carril`);
    check(cols <= COLUMNAS_EXTENSION + 0.01,
      `paso=${paso}: ${cols.toFixed(1)} columnas, más de ${COLUMNAS_EXTENSION}`);
  }
}

// ── 3. El caso patológico: zoom tan grande que no entran 6 columnas ───────
console.log('');
console.log('CASO PATOLÓGICO: zoom extremo, la última vela dentro del carril');
{
  const W = 640;
  const carril = carrilPerfil(W);
  // La vela queda a la derecha del inicio del carril: la extensión tendría
  // que ser cero, no negativa ni invadir.
  const zona = zonaExtension(W, carril.inicio + 20, 30);
  console.log(`  xFin=${(carril.inicio + 20).toFixed(0)} carril=${carril.inicio.toFixed(0)}` +
    ` -> ancho ${zona.ancho}px (debe ser 0)`);
  check(zona.ancho === 0, 'con la vela dentro del carril la extensión debe ser 0');
}

// ── 4. El draw() real, con un canvas que anota ────────────────────────────
console.log('');
console.log('DRAW REAL: ningún rectángulo del heatmap entra al carril');
console.log('');

const { HeatmapPrimitive } = await import('./src/lib/heatmapPrimitive.js');
const { expandDenseHeatmap } = await import('./src/lib/denseHeatmap.js');

// El ANTES, traído de git, para que la comparación sea una medición y no una
// descripción. Se importa si existe; si no, sólo se reporta el después.
let HeatmapAntes = null;
try {
  ({ HeatmapPrimitive: HeatmapAntes } = await import('./src/lib/_antes_heatmap.js'));
} catch {
  // sin archivo del antes: se omite la columna de comparación
}

/** Contexto de canvas que anota los fillRect y aplica el clip. */
function ctxGrabador() {
  const rects = [];
  let clip = null;
  const pathRect = { x: 0, y: 0, w: 0, h: 0 };
  return {
    rects,
    get clip() { return clip; },
    save() {}, restore() {}, beginPath() {},
    rect(x, y, w, h) { pathRect.x = x; pathRect.y = y; pathRect.w = w; pathRect.h = h; },
    clip() { clip = { ...pathRect }; },
    fillRect(x, y, w, h) {
      // Se aplica el clip como lo haría el canvas: lo que queda fuera no se
      // pinta. Si el clip no estuviera, acá aparecerían los rectángulos que
      // invaden el carril — que es el bug que se está probando.
      if (clip) {
        const x0 = Math.max(x, clip.x);
        const x1 = Math.min(x + w, clip.x + clip.w);
        if (x1 <= x0) return;
        rects.push({ x: x0, w: x1 - x0 });
        return;
      }
      rects.push({ x, w });
    },
    measureText() { return { width: 10 }; },
    fillText() {},
    // La frontera medido/estimado usa trazos: sólo aparece en 4h a anchos
    // grandes, así que faltaban estos métodos y el draw tiraba justo en los
    // dos casos donde había algo más que celdas para dibujar.
    setLineDash() {},
    moveTo() {}, lineTo() {},
    stroke() {
      // Un stroke después de moveTo/lineTo pinta una línea vertical o
      // horizontal. No se puede acotar sin seguir el path, así que se anota
      // el rect del path actual para que el chequeo del carril lo cubra.
      if (pathRect.w || pathRect.h) {
        this.fillRect(pathRect.x, pathRect.y, pathRect.w, pathRect.h);
      }
    },
    strokeRect(x, y, w, h) { this.fillRect(x, y, w, h); },
    createLinearGradient() { return { addColorStop() {} }; },
    closePath() {}, arc() {}, fill() {}, translate() {}, scale() {},
    set strokeStyle(_v) {}, get strokeStyle() { return ''; },
    set lineWidth(_v) {}, get lineWidth() { return 1; },
    set textAlign(_v) {}, get textAlign() { return ''; },
    set fillStyle(_v) {}, get fillStyle() { return ''; },
    set globalAlpha(_v) {}, get globalAlpha() { return 1; },
    set font(_v) {}, get font() { return ''; },
    set textBaseline(_v) {}, get textBaseline() { return ''; },
  };
}

for (const sym of ['BTCUSDT', 'ETHUSDT']) {
  let crudo;
  try {
    crudo = JSON.parse(
      readFileSync(`dev-data/liq-heatmap-${sym}.json`, 'utf8')
    );
  } catch {
    console.log(`  (sin fixture de ${sym}, se saltea)`);
    continue;
  }

  for (const tf of TIMEFRAMES) {
    if (!crudo.timeframes?.[tf]) continue;

    // La firma recibe el TIMEFRAME, no el archivo entero, y `leverage` en
    // singular: 'all' junta los cuatro apalancamientos, que es lo que muestra
    // el mapa por defecto.
    const prepared = expandDenseHeatmap(crudo.timeframes[tf], {
      leverage: 'all',
      sides: ['long', 'short'],
      halfLifeDays: crudo.half_life_days ?? 0,
    });
    if (!prepared) {
      console.log(`  (${sym} ${tf}: expandDenseHeatmap devolvió null)`);
      continue;
    }

    for (const W of [640, 1280, 1920]) {
      const H = 400;
      const carril = carrilPerfil(W);
      const paso = 6;
      const offset = offsetDerechoSugerido(W, paso);

      const correr = (Clase) => {
        const prim = new Clase();
        prim.setData(prepared);
        prim._opacity = 1;
        return prim;
      };
      const primitive = correr(HeatmapPrimitive);

      const n = prepared.times.length;
      const xFin = W - offset * paso;

      // priceToCoordinate LINEAL, no por índice.
      //
      // La primera versión buscaba el precio en el array con indexOf, y el
      // draw() calcula bandH con `prices[0] + bucket/2` — un precio que no
      // está en el array. indexOf devolvía -1, las dos coordenadas salían
      // iguales, bandH quedaba en 0 y el draw() retornaba antes de dibujar
      // nada. El test daba OK con 0 rectángulos: pasaba sin probar nada.
      const pmin = Math.min(...prepared.prices);
      const pmax = Math.max(...prepared.prices);
      const series = {
        priceToCoordinate: (pr) => {
          if (!Number.isFinite(pr) || pmax === pmin) return null;
          return H - ((pr - pmin) / (pmax - pmin)) * H;
        },
      };
      const timeScale = {
        timeToCoordinate: (t) => {
          const i = prepared.times.indexOf(t);
          if (i < 0) return null;
          return xFin - (n - 1 - i) * paso;
        },
        options: () => ({ barSpacing: paso }),
      };

      const ctx = ctxGrabador();
      const target = {
        useMediaCoordinateSpace: (fn) =>
          fn({ context: ctx, mediaSize: { width: W, height: H } }),
        useBitmapCoordinateSpace: (fn) =>
          fn({
            context: ctx,
            bitmapSize: { width: W, height: H },
            mediaSize: { width: W, height: H },
            horizontalPixelRatio: 1,
            verticalPixelRatio: 1,
          }),
      };

      // attached() PRIMERO: el renderer lee src._series y src._chart, y
      // pedirlo antes de attachear daba un renderer que retornaba temprano.
      primitive.attached?.({
        series,
        chart: { timeScale: () => timeScale },
        requestUpdate: () => {},
      });

      const renderer = primitive.paneViews?.()[0]?.renderer?.();
      if (!renderer) {
        console.log('  no se pudo obtener el renderer');
        fallas++;
        continue;
      }

      try {
        renderer.draw(target);
      } catch (e) {
        console.log(`  ${sym} ${tf} W=${W}: draw tiró ${e.message}`);
        fallas++;
        continue;
      }

      // La misma corrida con el código de antes, para medir cuánto invadía.
      let invasoresAntes = null;
      let maxXAntes = null;
      if (HeatmapAntes) {
        const pa = correr(HeatmapAntes);
        pa.attached?.({ series, chart: { timeScale: () => timeScale }, requestUpdate: () => {} });
        const ra = pa.paneViews?.()[0]?.renderer?.();
        const ca = ctxGrabador();
        const ta = {
          useMediaCoordinateSpace: (fn) => fn({ context: ca, mediaSize: { width: W, height: H } }),
          useBitmapCoordinateSpace: (fn) => fn({
            context: ca, bitmapSize: { width: W, height: H },
            mediaSize: { width: W, height: H },
            horizontalPixelRatio: 1, verticalPixelRatio: 1,
          }),
        };
        try {
          ra?.draw(ta);
          invasoresAntes = ca.rects.filter((r) => r.x + r.w > carril.inicio + 0.01).length;
          maxXAntes = ca.rects.length ? Math.max(...ca.rects.map((r) => r.x + r.w)) : 0;
        } catch {
          invasoresAntes = -1;
        }
      }

      const invasores = ctx.rects.filter((r) => r.x + r.w > carril.inicio + 0.01);
      const maxX = ctx.rects.length
        ? Math.max(...ctx.rects.map((r) => r.x + r.w))
        : 0;

      // Un draw que no dibujó nada FALLA. Sin esto el test daba verde
      // mientras el renderer retornaba temprano por un stub mal armado:
      // "ningún rectángulo invadió el carril" es trivialmente cierto si no
      // hay rectángulos. Un test que puede pasar sin ejercitar el código no
      // prueba nada.
      const dibujo = ctx.rects.length >= 100;
      const ok = invasores.length === 0 && dibujo;
      if (!ok) fallas++;
      console.log(
        `  ${ok ? 'OK  ' : 'FALLA'} ${sym.padEnd(8)} ${tf.padEnd(4)} W=${String(W).padStart(4)}  ` +
          `${String(ctx.rects.length).padStart(6)} rects${dibujo ? ' ' : '!'} ` +
          `x máx ${maxX.toFixed(1).padStart(7)}  carril en ${carril.inicio.toFixed(0)}  ` +
          `invasores: ${String(invasores.length).padStart(4)}` +
          (invasoresAntes !== null
            ? `   ANTES: ${String(invasoresAntes).padStart(4)} invasores, x máx ${maxXAntes.toFixed(0)}`
            : '')
      );
    }
  }
}

// ── 5. El perfil: anclado a la derecha, creciendo hacia la izquierda ─────
console.log('');
console.log('PERFIL: anclaje y direccion de crecimiento');
console.log('');

const { ProfilePrimitive } = await import('./src/lib/profilePrimitive.js');
const { denseProfile } = await import('./src/lib/denseHeatmap.js');

for (const sym of ['BTCUSDT', 'ETHUSDT']) {
  let crudo;
  try {
    crudo = JSON.parse(readFileSync(`dev-data/liq-heatmap-${sym}.json`, 'utf8'));
  } catch {
    continue;
  }

  for (const tf of ['5m', '1h']) {
    if (!crudo.timeframes?.[tf]) continue;

    const perfil = denseProfile(crudo.timeframes[tf], {
      leverage: 'all',
      sides: ['long', 'short'],
      halfLifeDays: crudo.half_life_days ?? 0,
    });
    if (!perfil?.levels?.length) {
      console.log(`  (${sym} ${tf}: denseProfile sin niveles)`);
      continue;
    }

    for (const W of [640, 1280]) {
      const H = 400;
      const carril = carrilPerfil(W);
      const xAncla = carril.inicio + carril.ancho;

      const prim = new ProfilePrimitive();
      prim.setData(perfil);

      const precios = perfil.levels.map((l) => l.price);
      const pmin = Math.min(...precios);
      const pmax = Math.max(...precios);
      const series = {
        priceToCoordinate: (pr) =>
          pmax === pmin ? H / 2 : H - ((pr - pmin) / (pmax - pmin)) * H,
      };
      prim.attached?.({
        series,
        chart: { timeScale: () => ({ timeToCoordinate: () => 0 }) },
        requestUpdate: () => {},
      });

      const ctx = ctxGrabador();
      const target = {
        useMediaCoordinateSpace: (fn) =>
          fn({ context: ctx, mediaSize: { width: W, height: H } }),
        useBitmapCoordinateSpace: (fn) =>
          fn({
            context: ctx,
            bitmapSize: { width: W, height: H },
            mediaSize: { width: W, height: H },
            horizontalPixelRatio: 1,
            verticalPixelRatio: 1,
          }),
      };

      const renderer = prim.paneViews?.()[0]?.renderer?.();
      try {
        renderer.draw(target);
      } catch (e) {
        console.log(`  ${sym} ${tf} W=${W}: draw tiro ${e.message}`);
        fallas++;
        continue;
      }

      const cajas = prim._cajas || [];

      // El fondo del carril y su borde también son fillRect, así que para
      // medir las BARRAS se usan las cajas que la primitive dejó para el
      // tooltip: son exactamente las barras y nada más.
      const derechas = cajas.filter((c) => Math.abs(c.x1 - xAncla) < 0.01);
      const largos = cajas.map((c) => c.x1 - c.x0);
      const maxLargo = largos.length ? Math.max(...largos) : 0;
      const minX = cajas.length ? Math.min(...cajas.map((c) => c.x0)) : xAncla;

      const todasAncladas = derechas.length === cajas.length;
      const crecenIzquierda = cajas.every((c) => c.x0 < c.x1);
      const dentroDelCarril = minX >= carril.inicio - 0.01;
      const tope = maxLargo <= carril.ancho * 0.9 + 0.01;
      // El 90% tiene que alcanzarse, no sólo respetarse: si la barra más
      // larga midiera el 10% del carril, el perfil estaria desaprovechando
      // el espacio y el bug seria otro.
      const usaElEspacio = maxLargo >= carril.ancho * 0.85;

      const ok = cajas.length > 0 && todasAncladas && crecenIzquierda
        && dentroDelCarril && tope && usaElEspacio;
      if (!ok) fallas++;

      console.log(
        `  ${ok ? 'OK  ' : 'FALLA'} ${sym.padEnd(8)} ${tf.padEnd(4)} W=${String(W).padStart(4)}  ` +
          `${String(cajas.length).padStart(4)} barras  ` +
          `ancladas en x=${xAncla.toFixed(0)}: ${derechas.length}/${cajas.length}  ` +
          `largo max ${maxLargo.toFixed(1)}px de ${(carril.ancho * 0.9).toFixed(1)} (90%)  ` +
          `x min ${minX.toFixed(0)} >= ${carril.inicio.toFixed(0)}`
      );

      if (!todasAncladas) {
        console.log('    FALLA el anclaje: hay barras que no terminan en el borde derecho');
      }
      if (!crecenIzquierda) {
        console.log('    FALLA la direccion: alguna barra crece hacia la derecha');
      }
      if (!usaElEspacio) {
        console.log(`    FALLA el aprovechamiento: la barra mas larga mide ${maxLargo.toFixed(1)}px`);
      }
    }
  }
}

console.log('');
console.log(`Constantes: extensión ${COLUMNAS_EXTENSION} cols · separación ` +
  `${COLUMNAS_SEPARACION} cols · carril ${PERFIL_PX}px fijos ` +
  `(mín 48px, tope 25% del ancho)`);
console.log(fallas ? `\nHAY ${fallas} FALLAS` : '\nTodo OK: nada del heatmap entra al carril');
process.exit(fallas ? 1 : 0);
