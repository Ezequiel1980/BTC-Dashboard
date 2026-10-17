import { carrilPerfil } from './layoutDerecha.js';

/**
 * PerfilEventosPrimitive — el perfil del modelo por eventos, como el de
 * Trading Different.
 *
 * Dos capas sobre el mismo carril:
 *
 *   BARRAS     la última foto del mapa, sumada por nivel de precio y
 *              APILADA por tier de apalancamiento, en violeta. Responden
 *              "cuánta liquidez hay exactamente en este precio".
 *
 *   CURVAS     el acumulado desde el precio actual: roja hacia arriba
 *              (shorts que se liquidan si el precio sube hasta ahí), verde
 *              hacia abajo. Responden "cuánto se liquida si el precio llega
 *              hasta acá", que es una pregunta distinta.
 *
 * LAS DOS, PORQUE MIDEN COSAS DISTINTAS
 * -------------------------------------
 * Un nivel puede tener poca liquidez propia y estar arriba de una pila
 * enorme: la barra sale corta y la curva ya viene alta. Al revés, el primer
 * nivel grande arriba del precio tiene barra larga y curva todavía baja.
 *
 * Esa diferencia es exactamente la que hizo que el bloque de 82.650-83.000
 * pareciera mediano en el mapa por nivel y fuera la primera pared en el
 * acumulado. Mostrar sólo una de las dos esconde la mitad del dato.
 *
 * APILADO Y NO SUPERPUESTO
 * ------------------------
 * Los cuatro tiers se dibujan uno a continuación del otro, no encimados: la
 * longitud total de la barra es el notional del nivel y cada tramo de color
 * dice de qué apalancamiento viene. Superpuestos, el más grande taparía a
 * los otros tres y la barra mediría el máximo en vez del total.
 */

// Violeta por tier, de claro a oscuro. Es la escala de Trading Different y
// funciona porque no compite con el rojo y el verde de las velas ni con la
// rampa del heatmap: el perfil se lee como una capa aparte.
const COLOR_TIER = {
  x10: '#e9d5ff',
  x25: '#c084fc',
  x50: '#a855f7',
  x100: '#7e22ce',
};

const ORDEN_TIER = ['x10', 'x25', 'x50', 'x100'];

const COLOR_ACUM_ARRIBA = 'rgba(239,68,68,0.85)';   // shorts, hacia arriba
const COLOR_ACUM_ABAJO = 'rgba(34,197,94,0.85)';    // longs, hacia abajo

/** Parte del carril que ocupan las barras; el resto queda para las curvas. */
const RATIO_BARRAS = 0.62;

const MIN_ALTO_BARRA = 1.5;

class PerfilEventosRenderer {
  constructor(source) {
    this._source = source;
  }

  draw(target) {
    const src = this._source;
    const d = src._data;
    if (!d || !src._series) return;

    const { niveles, acumulados, bucket } = d;
    if (!niveles?.length) return;

    const series = src._series;

    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const carril = carrilPerfil(mediaSize.width);
      const H = mediaSize.height;
      const xAncla = carril.inicio + carril.ancho;
      const anchoBarras = carril.ancho * RATIO_BARRAS;

      ctx.save();

      // Fondo del carril y su frontera, igual que el perfil de cohortes:
      // marca que ese espacio es del perfil y no gráfico vacío.
      ctx.fillStyle = 'rgba(255,255,255,0.02)';
      ctx.fillRect(carril.inicio, 0, carril.ancho, H);
      ctx.fillStyle = 'rgba(255,255,255,0.06)';
      ctx.fillRect(carril.inicio, 0, 1, H);

      // Alto de una barra: el bucket en pixeles, medido en el CENTRO de la
      // banda. En el borde, `priceToCoordinate` clampea y devuelve el mismo
      // valor para dos precios distintos — el bug que dejó el heatmap sin
      // dibujar durante varias iteraciones.
      const medio = niveles[Math.floor(niveles.length / 2)];
      const yA = series.priceToCoordinate(medio.precio);
      const yB = series.priceToCoordinate(medio.precio + bucket);
      if (yA === null || yB === null) { ctx.restore(); return; }
      const altoBarra = Math.max(Math.abs(yA - yB), MIN_ALTO_BARRA);

      // La escala sale del percentil 95 DE LO VISIBLE.
      //
      // Dos correcciones sobre la versión que usaba el máximo de todos los
      // niveles. El máximo, porque la distribución quedó muy sesgada con el
      // mapa denso —un nivel de x10 con 999M al lado de decenas de 1M— y
      // todo lo demás medía menos de un píxel. Y "de lo visible", porque
      // los niveles más gordos están lejos del precio: normalizando contra
      // ellos, el tramo que uno está mirando salía plano aunque tuviera
      // estructura. Es el mismo criterio que usa el heatmap, que escala por
      // los percentiles del viewport y no del dataset entero.
      const visibles = [];
      for (const n of niveles) {
        const y = series.priceToCoordinate(n.precio);
        if (y === null) continue;
        const yTop = y - altoBarra / 2;
        if (yTop + altoBarra < 0 || yTop > H) continue;
        visibles.push({ n, yTop });
      }
      if (!visibles.length) { ctx.restore(); return; }

      const ordenados = visibles.map((v) => v.n.total).sort((a, b) => a - b);
      const maxNivel = ordenados[Math.floor(ordenados.length * 0.95)]
        || ordenados[ordenados.length - 1] || 0;
      if (maxNivel <= 0) { ctx.restore(); return; }

      // ── Barras apiladas por tier ──────────────────────────────────────
      const cajas = [];
      for (const { n, yTop } of visibles) {
        let x = xAncla;
        for (const tier of ORDEN_TIER) {
          const v = n.porTier?.[tier];
          if (!v) continue;
          const w = Math.min((v / maxNivel) * anchoBarras, anchoBarras);
          if (w < 0.3) continue;
          ctx.fillStyle = COLOR_TIER[tier];
          const wReal = Math.min(w, x - (xAncla - anchoBarras));
          if (wReal <= 0) break;
          ctx.fillRect(x - wReal, yTop, wReal, altoBarra);
          x -= wReal;
        }

        cajas.push({
          y0: yTop, y1: yTop + altoBarra,
          precio: n.precio, total: n.total, porTier: n.porTier,
          acumulado: n.acumulado, lado: n.lado,
        });
      }

      // ── Curvas acumuladas ─────────────────────────────────────────────
      //
      // Se dibujan sobre el ancho COMPLETO del carril, no sobre el de las
      // barras: así cruzan por encima y se leen como una envolvente, que es
      // como se ven en la referencia.
      const dibujarCurva = (lista, color) => {
        if (!lista?.length) return;

        // La escala es el máximo acumulado DENTRO de la vista.
        //
        // Con el máximo de la curva entera, la curva se veía como una línea
        // vertical pegada al borde derecho: el acumulado arranca en cero en
        // el precio y recién llega a su máximo en el extremo del rango de
        // datos, que es ±10%, mientras la vista muestra ±4% o menos. Todo
        // lo visible valía una fracción del máximo y quedaba aplastado
        // contra el borde. Escalando por lo visible, la curva recorre el
        // carril en el tramo que uno está mirando, que es donde tiene que
        // leerse.
        const puntos = [];
        let max = 0;
        for (const p of lista) {
          const y = series.priceToCoordinate(p.precio);
          if (y === null || y < -5 || y > H + 5) continue;
          puntos.push({ y, acumulado: p.acumulado });
          if (p.acumulado > max) max = p.acumulado;
        }
        if (puntos.length < 2 || max <= 0) return;

        ctx.beginPath();
        let primero = true;
        for (const p of puntos) {
          const x = xAncla - (p.acumulado / max) * carril.ancho;
          if (primero) { ctx.moveTo(x, p.y); primero = false; }
          else ctx.lineTo(x, p.y);
        }
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.5;
        ctx.stroke();
      };

      dibujarCurva(acumulados?.short, COLOR_ACUM_ARRIBA);
      dibujarCurva(acumulados?.long, COLOR_ACUM_ABAJO);

      src._cajas = cajas;
      src._carril = carril;

      ctx.restore();
    });
  }
}

class PerfilEventosPaneView {
  constructor(source) {
    this._renderer = new PerfilEventosRenderer(source);
  }
  zOrder() { return 'top'; }
  renderer() { return this._renderer; }
}

export class PerfilEventosPrimitive {
  constructor() {
    this._data = null;
    this._series = null;
    this._paneViews = [new PerfilEventosPaneView(this)];
    this._cajas = null;
    this._carril = null;
  }

  attached({ series, requestUpdate }) {
    this._series = series;
    this._requestUpdate = requestUpdate;
  }

  detached() {
    this._series = null;
    this._requestUpdate = null;
  }

  paneViews() {
    return this._paneViews;
  }

  /**
   * @param {object} data { niveles: [{precio,total,porTier,acumulado,lado}],
   *                        acumulados: {long:[],short:[]}, bucket }
   */
  setData(data) {
    this._data = data;
    if (!data) { this._cajas = null; this._carril = null; }
    this._requestUpdate?.();
  }
}


/**
 * Arma los datos del perfil desde un timeframe del JSON de eventos.
 *
 * Usa la ÚLTIMA columna de cada segmento vivo: el perfil contesta "cuánta
 * liquidez hay ahora", no "cuánta hubo en la ventana". Sumar todas las
 * columnas contaría cien veces un pool que estuvo cien velas.
 */
export function perfilDesde(tf, { niveles: filtro = null,
                                  sides = ['long', 'short'] } = {}) {
  if (!tf?.segments || !tf.prices?.length) return null;

  const nCols = tf.times.length;
  const ultima = nCols - 1;
  const porFila = new Map();

  for (const tier of Object.keys(tf.segments)) {
    if (filtro && filtro.length && !filtro.includes(tier)) continue;
    const porLado = tf.segments[tier];
    for (const lado of sides) {
      for (const [fila, c0, c1, valor] of (porLado[lado] || [])) {
        // Sólo los segmentos que llegan al presente: lo que sigue vivo.
        if (c1 < ultima) continue;
        if (c0 > ultima) continue;
        const k = `${fila}|${lado}`;
        const prev = porFila.get(k) || {
          fila, lado, precio: tf.prices[fila], total: 0, porTier: {},
        };
        prev.total += valor;
        prev.porTier[tier] = (prev.porTier[tier] || 0) + valor;
        porFila.set(k, prev);
      }
    }
  }

  const lista = [...porFila.values()].sort((a, b) => a.precio - b.precio);
  if (!lista.length) return null;

  // Acumulados desde el precio: shorts hacia arriba, longs hacia abajo.
  const precio = tf.price;
  const acumulados = { long: [], short: [] };

  let acum = 0;
  for (const n of lista) {
    if (n.lado !== 'short' || n.precio < precio) continue;
    acum += n.total;
    n.acumulado = acum;
    acumulados.short.push({ precio: n.precio, acumulado: acum });
  }

  acum = 0;
  for (let i = lista.length - 1; i >= 0; i--) {
    const n = lista[i];
    if (n.lado !== 'long' || n.precio > precio) continue;
    acum += n.total;
    n.acumulado = acum;
    acumulados.long.push({ precio: n.precio, acumulado: acum });
  }

  return { niveles: lista, acumulados, bucket: tf.bucket, precio };
}
