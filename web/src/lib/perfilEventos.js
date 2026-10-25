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
//
// OPACO, SOBRE FONDO OSCURO
// -------------------------
// Se probó translúcido —alfa 0,45 con el mapa llegando hasta el eje— para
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

// Las paredes van en NARANJA, un color que ninguna otra capa del carril usa
// (las barras son violeta, las curvas rojo/verde): tienen que leerse como
// "esto es distinto de lo demás", que es justo lo que son —no el nivel más
// grande, sino el primer salto brusco del acumulado (ver `_detectar_paredes`
// en liq_pools_eventos_render.py)— y Trading Different las resalta con el
// mismo criterio: un color aparte, no un violeta más oscuro.
const COLOR_PARED = '#fb923c';

/**
 * Qué parte del carril ocupa la barra MÁS LARGA visible.
 *
 * 90% y no 100%: deja un margen para que la barra más grande no toque el
 * borde izquierdo del carril, donde se confundiría con el mapa que sigue.
 */
const RATIO_BARRA_MAX = 0.90;

/**
 * El fondo del carril. El mismo `THEME.bg` del gráfico, opaco: el carril
 * tiene que leerse como una continuación del panel y no como una caja
 * pegada encima.
 */
const FONDO_CARRIL = '#12141c';

const MIN_ALTO_BARRA = 1.5;

class PerfilEventosRenderer {
  constructor(source) {
    this._source = source;
  }

  draw(target) {
    const src = this._source;
    const d = src._data;
    if (!d || !src._series) return;

    const { niveles, acumulados, bucket, paredes } = d;
    if (!niveles?.length) return;

    const series = src._series;

    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const carril = carrilPerfil(mediaSize.width);
      const H = mediaSize.height;
      const xAncla = carril.inicio + carril.ancho;
      const anchoBarras = carril.ancho * RATIO_BARRA_MAX;

      ctx.save();

      // Fondo opaco del carril y su frontera. Opaco y no un velo: debajo
      // ya no hay mapa —el heatmap se corta en `limiteDibujo()`— y un
      // fondo propio hace que las barras se lean contra algo parejo en vez
      // de contra lo que haya quedado.
      ctx.fillStyle = FONDO_CARRIL;
      ctx.fillRect(carril.inicio, 0, carril.ancho, H);
      ctx.fillStyle = 'rgba(255,255,255,0.10)';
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
        ctx.strokeStyle = color;
        ctx.lineWidth = 1.5;
        ctx.globalAlpha = 1;
        ctx.stroke();
      };

      dibujarCurva(acumulados?.short, COLOR_ACUM_ARRIBA);
      dibujarCurva(acumulados?.long, COLOR_ACUM_ABAJO);

      // ── Paredes ─────────────────────────────────────────────────────
      //
      // Van AL FRENTE de todo —después de las barras y las curvas— y a un
      // largo fijo, casi el ancho entero del carril. No se escalan contra
      // el máximo como las barras: son como máximo dos por lado, ya
      // filtradas por `_detectar_paredes` como "la zona que importa", así
      // que competir por altura con una barra vecina más grande es
      // exactamente el problema que vienen a resolver. Si se escalaran
      // igual que las barras, una pared angosta pero con salto brusco
      // podría perderse al lado de una banda ancha y mediocre.
      const dibujarParedes = (lista) => {
        if (!lista?.length) return;
        const anchoPared = carril.ancho * 0.94;
        for (const p of lista) {
          const y0 = series.priceToCoordinate(p.hasta);
          const y1 = series.priceToCoordinate(p.desde);
          if (y0 === null || y1 === null) continue;
          const yTop = Math.min(y0, y1);
          const alto = Math.max(Math.abs(y1 - y0), MIN_ALTO_BARRA);
          if (yTop + alto < 0 || yTop > H) continue;

          ctx.fillStyle = COLOR_PARED;
          ctx.fillRect(xAncla - anchoPared, yTop, anchoPared, alto);

          // La etiqueta sólo si la pared mide más de unos pocos píxeles:
          // con el alto mínimo el texto no entra y se superpone con la
          // próxima pared en vez de identificarla.
          if (alto >= 11) {
            ctx.fillStyle = '#1a0f02';
            ctx.font = 'bold 10px ui-sans-serif, system-ui, sans-serif';
            ctx.fillText(
              `${(p.notional / 1e6).toFixed(1)}M · ${p.niveles.join('/')}`,
              xAncla - anchoPared + 4, yTop + alto / 2 + 3,
            );
          }
        }
      };

      dibujarParedes(paredes?.arriba);
      dibujarParedes(paredes?.abajo);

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

  // Las paredes: `liq_pools_eventos_render.py` ya las calcula —son las
  // zonas donde el ACUMULADO salta de golpe, no el nivel más grande suelto,
  // que es justo la diferencia que hace que Trading Different marque una
  // pared donde el mapa por nivel mostraba una banda del medio (ver
  // `_detectar_paredes`)— pero hasta ahora se quedaban en el JSON sin que
  // nada del front las leyera. Se pasan tal cual: `PerfilEventosPrimitive`
  // decide cómo dibujarlas.
  return {
    niveles: lista, acumulados, bucket: tf.bucket, precio,
    paredes: tf.paredes || null,
  };
}
