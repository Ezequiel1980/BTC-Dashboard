import { limiteDibujoCompartido } from './layoutDerecha.js';

/**
 * BurbujasPrimitive — las liquidaciones ejecutadas, como círculos huecos.
 *
 * POR QUÉ NO SON LOS MARCADORES DE LA LIBRERÍA
 * --------------------------------------------
 * Hasta acá se dibujaban con `createSeriesMarkers` y `shape: 'circle'`. Eso
 * da un disco opaco de un color sólido, y sobre el mapa de pools —que desde
 * que cubre el 95% de las filas es un fondo de color en casi toda la
 * pantalla— un disco opaco se confunde con una celda caliente. Peor con los
 * tamaños grandes: una liquidación de varios millones tapaba el pool que la
 * explica, que es justo lo que uno quiere mirar al lado de la burbuja.
 *
 * `createSeriesMarkers` no expone relleno y borde por separado, así que el
 * círculo translúcido con borde sólido no se puede pedir: hay que dibujarlo.
 *
 * Lo que sí se pierde al salir de los marcadores es que la librería los
 * acomoda para que no se solapen entre sí. Acá se dibujan en su posición
 * exacta y dos liquidaciones al mismo precio y en la misma vela quedan una
 * encima de la otra — que para una burbuja translúcida es correcto: dos
 * superpuestas se ven más intensas que una sola, y eso es información.
 */

/** Alfa del relleno. El borde va siempre sólido. */
const ALFA_RELLENO = 0.35;

/** Radios en píxeles, del mínimo al máximo según el monto. */
const RADIO_MIN = 3;
const RADIO_MAX = 16;

const COLOR = {
  long: '239,83,80',
  short: '38,166,154',
};

class BurbujasRenderer {
  constructor(source) {
    this._source = source;
  }

  draw(target) {
    const src = this._source;
    const lista = src._data;
    if (!lista?.length || !src._series || !src._chart) return;

    const series = src._series;
    const timeScale = src._chart.timeScale();

    // El mayor notional de lo que hay para dibujar: el radio es relativo a
    // la tanda, no absoluto. Una tanda de liquidaciones chicas se ve, en vez
    // de quedar toda en el radio mínimo porque ayer hubo una de 10 M.
    let mayor = 0;
    for (const l of lista) {
      const n = l.notional_usd || 0;
      if (n > mayor) mayor = n;
    }

    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const W = limiteDibujoCompartido(mediaSize.width);
      const H = mediaSize.height;

      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, W, H);
      ctx.clip();
      ctx.lineWidth = 1;

      for (const l of lista) {
        const x = timeScale.timeToCoordinate(l.time);
        if (x === null || x < 0 || x > W) continue;

        // `priceToCoordinate` CLAMPEA fuera del rango visible: una
        // liquidación muy lejos del encuadre devolvería la coordenada del
        // borde y la burbuja aparecería pegada arriba o abajo, como si
        // hubiera pasado ahí. Se descartan comparando contra el rango.
        const y = series.priceToCoordinate(l.price);
        if (y === null || y < -RADIO_MAX || y > H + RADIO_MAX) continue;

        // Escala logarítmica: el rango de montos abarca varios órdenes de
        // magnitud y en lineal todo lo que no sea la mayor queda en un punto.
        const n = l.notional_usd || 0;
        const t = mayor > 0 ? Math.log10(1 + n) / Math.log10(1 + mayor) : 0;
        const r = RADIO_MIN + t * (RADIO_MAX - RADIO_MIN);

        const rgb = COLOR[l.side] || COLOR.long;
        ctx.beginPath();
        ctx.arc(x, y, r, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(${rgb},${ALFA_RELLENO})`;
        ctx.fill();
        // El borde sólido es lo que hace que la burbuja se lea como un
        // objeto y no como una mancha más del mapa.
        ctx.strokeStyle = `rgb(${rgb})`;
        ctx.stroke();
      }

      ctx.restore();
    });
  }
}

class BurbujasPaneView {
  constructor(source) {
    this._renderer = new BurbujasRenderer(source);
  }
  // Encima de todo: una liquidación ejecutada es un hecho, y el mapa es la
  // expectativa que ese hecho confirma o desmiente.
  zOrder() { return 'top'; }
  renderer() { return this._renderer; }
}

export class BurbujasPrimitive {
  constructor() {
    this._data = null;
    this._series = null;
    this._chart = null;
    this._paneViews = [new BurbujasPaneView(this)];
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
   * @param {Array<{time:number, price:number, side:'long'|'short',
   *                notional_usd:number}>} lista
   */
  setData(lista) {
    this._data = lista;
    this._requestUpdate?.();
  }
}
