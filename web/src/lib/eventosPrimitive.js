import { limiteDibujo, zonaExtension } from './layoutDerecha.js';

/**
 * EventosPrimitive — el mapa de pools por eventos, como bloques sólidos.
 *
 * POR QUÉ NO REUSA heatmapPrimitive
 * ---------------------------------
 * El de cohortes normaliza con gamma adaptativa sobre TODO el mapa y deja un
 * pixel de separación entre filas para que se distingan las bandas. Las dos
 * decisiones son correctas ahí y las dos están mal acá:
 *
 *   - La gamma adaptativa busca que la mediana de cada mapa caiga en el mismo
 *     punto de la rampa. Eso hace comparables dos símbolos, y es justo lo que
 *     NO se quiere cuando la pregunta es "cuál de estos pools es grande": el
 *     color tiene que salir de los percentiles de lo que se está mirando.
 *
 *   - La separación entre filas convierte un bloque de cuatro celdas
 *     contiguas en cuatro líneas finas. Es exactamente lo que Ezequiel
 *     señaló comparando contra Trading Different.
 *
 * Cambiar el de cohortes para arreglar esto rompería el mapa de cohortes, que
 * funciona. Dos primitivas con dos modelos de color es lo honesto cuando los
 * modelos de color son dos.
 *
 * EL COLOR SALE DEL VIEWPORT, NO DEL MAPA
 * ---------------------------------------
 * En cada frame se juntan los valores de las celdas VISIBLES y se calculan
 * sus percentiles. p50 es el piso de la rampa, p97 el techo. Un pool enorme
 * fuera de la pantalla no participa, así que al hacer zoom sobre una zona los
 * pools de esa zona se reparten toda la rampa.
 *
 * Es más caro que una LUT fija —hay que ordenar los valores visibles— pero el
 * costo real es de milisegundos: después del recorte quedan cientos de celdas,
 * no cientos de miles.
 */

// La rampa pedida: p50 azul → p75 verde → p90 amarillo → p97+ rojo. Debajo de
// p50 no se dibuja nada (el umbral), así que no hace falta color para eso.
const RAMPA = [
  { q: 0.50, color: [30, 64, 175] },     // azul
  { q: 0.75, color: [16, 185, 129] },    // verde
  { q: 0.90, color: [250, 204, 21] },    // amarillo
  { q: 0.97, color: [239, 68, 68] },     // rojo
  { q: 1.00, color: [255, 60, 60] },     // rojo saturado
];

/** Cuántos niveles discretos de color. Suficientes para que no se vean
 *  escalones y pocos para cachear la LUT por frame. */
const NIVELES = 32;

function interpolar(a, b, t) {
  return [
    Math.round(a[0] + (b[0] - a[0]) * t),
    Math.round(a[1] + (b[1] - a[1]) * t),
    Math.round(a[2] + (b[2] - a[2]) * t),
  ];
}

/**
 * La LUT de color para un frame, dados los cortes de percentil.
 *
 * Se construye una vez por frame y se indexa por nivel: pintar cada celda con
 * un `rgba()` armado en el momento cuesta una asignación de string por celda,
 * y con miles de celdas eso sí se nota.
 */
function construirLUT(opacidad) {
  const lut = new Array(NIVELES + 1);
  for (let i = 0; i <= NIVELES; i++) {
    const q = 0.5 + (i / NIVELES) * 0.5;   // de p50 a p100
    let c = RAMPA[RAMPA.length - 1].color;
    for (let k = 0; k < RAMPA.length - 1; k++) {
      if (q <= RAMPA[k + 1].q) {
        const t = (q - RAMPA[k].q) / (RAMPA[k + 1].q - RAMPA[k].q);
        c = interpolar(RAMPA[k].color, RAMPA[k + 1].color, Math.max(0, t));
        break;
      }
    }
    // La opacidad sube con la intensidad: los pools chicos se desvanecen
    // sobre el fondo negro en vez de ensuciarlo con azul plano.
    const alfa = (0.35 + 0.65 * (i / NIVELES)) * opacidad;
    lut[i] = `rgba(${c[0]},${c[1]},${c[2]},${alfa.toFixed(3)})`;
  }
  return lut;
}

class EventosRenderer {
  constructor(source) {
    this._source = source;
  }

  draw(target) {
    const src = this._source;
    const data = src._data;
    if (!data || !src._series || !src._chart) return;

    const { times, prices, celdas, bucket } = data;
    if (!celdas?.length || !prices?.length) return;

    const series = src._series;
    const timeScale = src._chart.timeScale();

    // Alto de una celda en pixeles. Se mide una vez: la escala puede ser
    // logarítmica, pero en un rango de ±4% la diferencia es despreciable.
    const yA = series.priceToCoordinate(prices[0]);
    const yB = series.priceToCoordinate(prices[0] + bucket);
    if (yA === null || yB === null) return;
    const altoCelda = Math.abs(yA - yB);
    if (!altoCelda) return;

    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const W = limiteDibujo(mediaSize.width);
      const H = mediaSize.height;

      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, W, H);
      ctx.clip();

      // ── Coordenadas de columna, con recorte ──────────────────────────
      const xs = new Float64Array(times.length);
      for (let c = 0; c < times.length; c++) {
        const x = timeScale.timeToCoordinate(times[c]);
        xs[c] = x === null ? NaN : x;
      }

      // Ancho de columna: se mide con dos columnas válidas consecutivas.
      let anchoCol = 0;
      for (let c = 0; c < times.length - 1; c++) {
        if (!Number.isNaN(xs[c]) && !Number.isNaN(xs[c + 1])) {
          anchoCol = xs[c + 1] - xs[c];
          if (anchoCol > 0) break;
        }
      }
      if (!anchoCol) anchoCol = 4;

      // La extensión de los pools vivos más allá de la última vela.
      const ultima = times.length - 1;
      const zona = zonaExtension(mediaSize.width, xs[ultima] || W, anchoCol);

      // ── Celdas visibles ──────────────────────────────────────────────
      // Se recorren las celdas una vez para quedarse con las que entran en
      // pantalla, y de esas se sacan los percentiles. El orden importa: si
      // los percentiles salieran de TODAS las celdas, un pool enorme fuera
      // del viewport seguiría definiendo la escala y apagaría a los de
      // adentro — que es justo lo que hay que evitar.
      const visibles = [];
      const valores = [];

      for (const cel of celdas) {
        const x0 = xs[cel.c0];
        if (Number.isNaN(x0)) continue;

        const xFin = cel.vivo
          ? Math.max(xs[Math.min(cel.c1, ultima)] || x0, zona.hasta)
          : xs[Math.min(cel.c1, ultima)];
        if (Number.isNaN(xFin)) continue;
        if (xFin < 0 || x0 > W) continue;

        const yc = series.priceToCoordinate(cel.precio);
        if (yc === null) continue;
        const y = yc - altoCelda / 2;
        if (y + altoCelda < 0 || y > H) continue;

        visibles.push({ x0, xFin, y, v: cel.v });
        valores.push(cel.v);
      }

      if (!valores.length) {
        ctx.restore();
        return;
      }

      valores.sort((a, b) => a - b);
      const q = (p) => valores[Math.min(
        Math.floor(valores.length * p), valores.length - 1)];

      const piso = q(src._umbralQ ?? 0.50);
      const techo = q(0.97);
      // Si el rango visible es casi plano, `techo - piso` tiende a cero y
      // todo saldría del mismo color. Ahí se usa el máximo como techo.
      const rango = Math.max(techo - piso, valores[valores.length - 1] - piso, 1);

      const lut = construirLUT(src._opacity ?? 1);
      src._percentilesVisibles = {
        p50: q(0.50), p75: q(0.75), p90: q(0.90), p97: q(0.97),
        max: valores[valores.length - 1], n: valores.length,
        piso,
      };

      // ── Bloques sólidos ──────────────────────────────────────────────
      // Altura COMPLETA de la celda, sin el pixel de separación que usa el
      // mapa de cohortes: cuatro celdas contiguas tienen que leerse como un
      // bloque, no como cuatro líneas.
      //
      // Se dibuja de menor a mayor para que los valores altos queden arriba
      // cuando dos celdas se solapan por redondeo de pixel.
      visibles.sort((a, b) => a.v - b.v);

      const alto = Math.max(altoCelda, 1.5);
      for (const cel of visibles) {
        if (cel.v < piso) continue;
        const t = Math.min(1, (cel.v - piso) / rango);
        ctx.fillStyle = lut[(t * NIVELES) | 0];
        const x0 = Math.max(cel.x0, 0);
        const x1 = Math.min(cel.xFin, W);
        if (x1 <= x0) continue;
        ctx.fillRect(x0, cel.y, x1 - x0, alto);
      }

      ctx.restore();
    });
  }
}

class EventosPaneView {
  constructor(source) {
    this._renderer = new EventosRenderer(source);
  }
  zOrder() {
    // Debajo de las velas: el mapa es contexto, las velas son el dato.
    return 'bottom';
  }
  renderer() {
    return this._renderer;
  }
}

export class EventosPrimitive {
  constructor() {
    this._data = null;
    this._series = null;
    this._chart = null;
    this._paneViews = [new EventosPaneView(this)];
    this._opacity = 1;
    this._umbralQ = 0.50;
    this._percentilesVisibles = null;
  }

  attached({ chart, series, requestUpdate }) {
    this._chart = chart;
    this._series = series;
    this._requestUpdate = requestUpdate;
  }

  detached() {
    this._chart = null;
    this._series = null;
    this._requestUpdate = null;
  }

  paneViews() {
    return this._paneViews;
  }

  /**
   * @param {object} data  { times:number[], prices:number[], bucket:number,
   *                         celdas:[{precio,c0,c1,v,vivo}] }
   */
  setData(data) {
    this._data = data;
    this._requestUpdate?.();
  }

  /** El umbral como percentil (0–1) de lo visible. */
  setUmbral(q) {
    this._umbralQ = q;
    this._requestUpdate?.();
  }

  setOpacity(o) {
    this._opacity = o;
    this._requestUpdate?.();
  }

  /** Los percentiles del último frame, para mostrarlos en la UI. */
  percentiles() {
    return this._percentilesVisibles;
  }
}
