import { carrilPerfil } from './layoutDerecha.js';
import { columnaMinimaPorEdad } from './eventosMapa.js';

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
//
// OPACO, ENCIMA DEL MAPA (desde 2026-11-22)
// -----------------------------------------
// Las barras son opacas y el perfil no tiene fondo de carril: se ve el mapa
// entre barra y barra, igual que en Trading Different, y nunca una mezcla.
// Antes el carril era exclusivo y el mapa se cortaba antes del eje.
//
// Historia: se probó translúcido —alfa 0,45 con el mapa llegando hasta el eje— para
// no perder el 15% derecho del gráfico. En vivo no funciona: el violeta
// sobre una celda amarilla da beige y sobre una roja da rosa sucio, y se
// arruinan las dos lecturas. No se sabe si una barra es grande o si abajo
// hay una pared.
//
// El alfa funciona cuando la capa de abajo es tranquila, y la rampa del
// heatmap no lo es: tiene amarillo y rojo saturados por diseño, porque son
// las zonas que hay que ver desde lejos.
const COLOR_TIER = {
  x10: '#e9d5ff',
  x25: '#c084fc',
  x50: '#a855f7',
  x100: '#7e22ce',
};

const ORDEN_TIER = ['x10', 'x25', 'x50', 'x100'];

// Las curvas van OPACAS. Son la lectura principal del carril —"cuánto se
// liquida si el precio llega hasta acá"— y tienen que leerse por encima de
// las barras y del mapa.
const COLOR_ACUM_ARRIBA = 'rgb(239,68,68)';   // shorts, hacia arriba
const COLOR_ACUM_ABAJO = 'rgb(34,197,94)';    // longs, hacia abajo

/**
 * Qué parte del carril ocupa la barra MÁS LARGA visible.
 *
 * 90% y no 100%: deja un margen para que la barra más grande no toque el
 * borde izquierdo del carril, donde se confundiría con el mapa que sigue.
 */
const RATIO_BARRA_MAX = 0.90;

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
      const anchoBarras = carril.ancho * RATIO_BARRA_MAX;

      ctx.save();

      // SIN fondo ni frontera de carril (2026-11-22): el perfil va encima del
      // gráfico y sólo se ven sus barras y sus curvas. El mapa pasa por
      // debajo hasta el eje. Las barras son opacas, así que no se mezclan
      // con el color de abajo (que era el problema de la versión con alfa).

      // Alto de una barra: el bucket en pixeles, medido en el CENTRO de la
      // banda. En el borde, `priceToCoordinate` clampea y devuelve el mismo
      // valor para dos precios distintos — el bug que dejó el heatmap sin
      // dibujar durante varias iteraciones.
      const medio = niveles[Math.floor(niveles.length / 2)];
      const yA = series.priceToCoordinate(medio.precio);
      const yB = series.priceToCoordinate(medio.precio + bucket);
      if (yA === null || yB === null) { ctx.restore(); return; }
      const altoBarra = Math.max(Math.abs(yA - yB), MIN_ALTO_BARRA);

      // La escala sale del MÁXIMO visible, no de un percentil.
      //
      // Con el p95 de lo visible, el 5% de las barras pasaba del 100% del
      // carril y se cortaba contra el eje: justo las paredes grandes, que
      // son las que uno busca, salían todas del mismo largo y no se podía
      // decir cuál era mayor. El recorte también mentía sobre el total.
      //
      // 2026-10-25: el largo total YA NO se comprime con raíz cuadrada.
      // Esa compresión boosteaba las barras chicas —sqrt(0,05) = 0,22, un
      // nivel con 5% del máximo se veía con 22% del largo— y el perfil
      // entero se leía parejo, "chato", sin que las zonas de verdad
      // concentradas se distinguieran del resto. Es exactamente lo
      // contrario de la referencia (Trading Different): ahí la mayoría del
      // carril es casi invisible y sólo las zonas de concentración real
      // salen como puntas. Esa diferencia entre "casi nada" y "una pared"
      // ES la lectura — suavizarla es borrar el dato, no mejorarlo.
      const visibles = [];
      for (const n of niveles) {
        const y = series.priceToCoordinate(n.precio);
        if (y === null) continue;
        const yTop = y - altoBarra / 2;
        if (yTop + altoBarra < 0 || yTop > H) continue;
        visibles.push({ n, yTop });
      }
      if (!visibles.length) { ctx.restore(); return; }

      let maxNivel = 0;
      for (const v of visibles) if (v.n.total > maxNivel) maxNivel = v.n.total;
      if (maxNivel <= 0) { ctx.restore(); return; }

      // ── Barras apiladas por tier ──────────────────────────────────────
      //
      // El LARGO TOTAL es lineal contra el máximo y los tramos se reparten
      // dentro de ese largo en proporción a su notional. Si se comprimiera
      // cada tramo por separado, la suma de los tramos no daría el largo
      // del total y la barra mediría cualquier cosa.
      const cajas = [];
      for (const { n, yTop } of visibles) {
        const largo = (n.total / maxNivel) * anchoBarras;
        let x = xAncla;
        for (const tier of ORDEN_TIER) {
          const v = n.porTier?.[tier];
          if (!v) continue;
          const w = largo * (v / n.total);
          if (w < 0.3) continue;
          ctx.fillStyle = COLOR_TIER[tier];
          const wReal = Math.min(w, x - (xAncla - largo));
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
        // Opacas y encima de las barras: son la lectura principal del
        // carril. El borde oscuro que llevaban cuando cruzaban el mapa ya
        // no hace falta — el fondo del carril es parejo.
        // Contorno oscuro debajo: sin fondo de carril la curva cruza el mapa
        // y un rojo sobre una celda roja desaparece.
        ctx.globalAlpha = 1;
        ctx.strokeStyle = 'rgba(8,10,16,0.75)';
        ctx.lineWidth = 3.5;
        ctx.stroke();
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
                                  sides = ['long', 'short'], edadMaxHoras = 0 } = {}) {
  if (!tf?.segments || !tf.prices?.length) return null;
  const cMin = columnaMinimaPorEdad(tf, edadMaxHoras);   // mismo filtro de antigüedad que el heatmap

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
        if (cMin > 0 && c0 < cMin) continue;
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


/** 1.234.567 → "1,23M", 12.345 → "12,3k". */
export function fmtCompacto(v) {
  if (!Number.isFinite(v)) return '—';
  const a = Math.abs(v);
  if (a >= 1e9) return `${(v / 1e9).toFixed(2).replace('.', ',')}B`;
  if (a >= 1e6) return `${(v / 1e6).toFixed(2).replace('.', ',')}M`;
  if (a >= 1e3) return `${(v / 1e3).toFixed(1).replace('.', ',')}k`;
  return v.toFixed(0);
}

/**
 * Qué dice el perfil a un precio dado (para el tooltip del carril).
 *
 *   distPct     distancia al precio actual, con signo
 *   lado        'short' si el precio está arriba del spot, 'long' si abajo
 *   acumulado   lo que se liquida si el precio llega hasta ahí (curva)
 *   nivel       lo que hay EN ese nivel ({ total, porTier }) o null
 */
export function lecturaEnPrecio(data, precio) {
  if (!data || !Number.isFinite(precio) || !Number.isFinite(data.precio) || !data.precio) return null;
  const ref = data.precio;
  const arriba = precio >= ref;
  const lista = (arriba ? data.acumulados?.short : data.acumulados?.long) || [];
  let acumulado = 0;
  if (arriba) {
    // ascendente: el último punto con precio <= el pedido
    for (const p of lista) { if (p.precio <= precio) acumulado = p.acumulado; else break; }
  } else {
    // descendente (del spot hacia abajo): el último punto con precio >= el pedido
    for (const p of lista) { if (p.precio >= precio) acumulado = p.acumulado; else break; }
  }
  const mitad = (data.bucket || 0) / 2;
  let total = 0;
  const porTier = {};
  for (const n of data.niveles || []) {
    if (Math.abs(n.precio - precio) > mitad) continue;
    total += n.total;
    for (const [t, v] of Object.entries(n.porTier || {})) porTier[t] = (porTier[t] || 0) + v;
  }
  return {
    precio,
    distPct: (precio / ref - 1) * 100,
    lado: arriba ? 'short' : 'long',
    acumulado,
    nivel: total > 0 ? { total, porTier } : null,
  };
}

/**
 * Los pools más grandes, para marcarlos con una línea y su etiqueta en el eje.
 * Se eligen de mayor a menor y a más de `sepPct` entre sí: un muro de varias
 * filas contiguas es UN nivel, no cinco líneas apiladas.
 */
export function nivelesClave(data, { n = 5, sepPct = 0.01, porLado = Infinity } = {}) {
  if (!data?.niveles?.length || !data.precio) return [];
  const orden = [...data.niveles].sort((a, b) => b.total - a.total);
  const elegidos = [];
  const porLadoN = { short: 0, long: 0 };
  for (const nv of orden) {
    if (elegidos.length >= n) break;
    if (!(nv.total > 0)) break;
    if (porLadoN[nv.precio >= data.precio ? 'short' : 'long'] >= porLado) continue;
    if (elegidos.some((e) => Math.abs(e.precio - nv.precio) / data.precio < sepPct)) continue;
    const lado = nv.precio >= data.precio ? 'short' : 'long';
    porLadoN[lado]++;
    elegidos.push({ precio: nv.precio, total: nv.total, lado });
  }
  return elegidos;
}
