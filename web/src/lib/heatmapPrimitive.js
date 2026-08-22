import { heatColor } from './heatColor.js';

/**
 * HeatmapPrimitive — dibuja los pools de liquidación debajo de las velas.
 *
 * lightweight-charts no trae heatmap, pero expone una API de primitives: te
 * da el canvas del panel y las funciones para convertir precio y tiempo en
 * coordenadas de pantalla. Como usamos las mismas conversiones que las velas,
 * el mapa queda pegado al pan y al zoom sin escribir nada de eso.
 *
 * Se registra con zOrder 'bottom', así las velas se dibujan por encima.
 */

class HeatmapPaneRenderer {
  constructor(source) {
    this._source = source;
  }

  draw(target) {
    const src = this._source;
    const data = src._data;
    if (!data || !src._series || !src._chart) return;

    const { times, prices, z, bucket, max } = data;
    if (!max || !times.length || !prices.length) return;

    const series = src._series;
    const timeScale = src._chart.timeScale();

    // Coordenada X de cada columna. timeToCoordinate devuelve null para
    // tiempos fuera del rango cargado; esas columnas se saltean.
    const xs = times.map((t) => timeScale.timeToCoordinate(t));

    // Ancho de cada celda: hasta donde empieza la siguiente. Para la última
    // se reusa el ancho de la anterior.
    const widths = xs.map((x, i) => {
      if (x === null) return null;
      for (let j = i + 1; j < xs.length; j++) {
        if (xs[j] !== null) return (xs[j] - x) / (j - i);
      }
      for (let j = i - 1; j >= 0; j--) {
        if (xs[j] !== null) return (x - xs[j]) / (i - j);
      }
      return null;
    });

    // Alto de una banda de precio. Se mide una sola vez: la escala puede ser
    // logarítmica, pero en el rango de un heatmap la diferencia es despreciable
    // y medirlo por fila costaría dos conversiones por celda.
    const yMid = series.priceToCoordinate(prices[0]);
    const yEdge = series.priceToCoordinate(prices[0] + bucket / 2);
    const bandH = yMid !== null && yEdge !== null ? Math.abs(yMid - yEdge) * 2 : 0;
    if (!bandH) return;

    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      ctx.save();

      this._drawFlashes(ctx, mediaSize, series, bandH);

      for (let r = 0; r < prices.length; r++) {
        const row = z[r];
        if (!row) continue;

        const yc = series.priceToCoordinate(prices[r]);
        if (yc === null) continue;
        const y = yc - bandH / 2;

        for (let c = 0; c < row.length; c++) {
          const v = row[c];
          if (!v) continue;

          const x = xs[c];
          const w = widths[c];
          if (x === null || w === null) continue;

          ctx.fillStyle = heatColor(v / max);
          // +1 de ancho evita costuras de subpíxel entre columnas contiguas
          ctx.fillRect(x, y, w + 1, bandH + 1);
        }
      }

      ctx.restore();
    });
  }

  /**
   * Destello en el nivel donde acaba de ejecutarse una liquidación: una banda
   * que se enciende y se apaga. Es el momento que todo el mapa intenta
   * anticipar, así que vale la pena verlo pasar.
   */
  _drawFlashes(ctx, mediaSize, series, bandH) {
    const flashes = this._source._flashes;
    if (!flashes.length) return;

    const now = performance.now();

    for (const f of flashes) {
      const y = series.priceToCoordinate(f.price);
      if (y === null) continue;

      const progress = (now - f.t0) / FLASH_MS;
      if (progress >= 1) continue;

      const alpha = (1 - progress) ** 2;
      const h = Math.max(2, bandH * 0.5);

      ctx.fillStyle =
        f.side === 'long'
          ? `rgba(239,83,80,${alpha * 0.9})`
          : `rgba(38,166,154,${alpha * 0.9})`;
      ctx.fillRect(0, y - h / 2, mediaSize.width, h);
    }
  }
}

const FLASH_MS = 2600;

class HeatmapPaneView {
  constructor(source) {
    this._renderer = new HeatmapPaneRenderer(source);
  }

  zOrder() {
    return 'bottom';
  }

  renderer() {
    return this._renderer;
  }
}

export class HeatmapPrimitive {
  constructor() {
    this._data = null;
    this._chart = null;
    this._series = null;
    this._requestUpdate = null;
    this._flashes = [];
    this._raf = null;
    this._views = [new HeatmapPaneView(this)];
  }

  attached({ chart, series, requestUpdate }) {
    this._chart = chart;
    this._series = series;
    this._requestUpdate = requestUpdate;
  }

  detached() {
    if (this._raf) cancelAnimationFrame(this._raf);
    this._raf = null;
    this._flashes = [];
    this._chart = null;
    this._series = null;
    this._requestUpdate = null;
  }

  /** Enciende un destello en un precio. Se apaga solo. */
  flash(price, side) {
    this._flashes.push({ price, side, t0: performance.now() });
    this._animate();
  }

  /**
   * Redibuja mientras haya destellos vivos, y frena cuando no queda ninguno:
   * un rAF permanente gastaría batería sin que cambie nada en pantalla.
   */
  _animate() {
    if (this._raf) return;

    const step = () => {
      const now = performance.now();
      this._flashes = this._flashes.filter((f) => now - f.t0 < FLASH_MS);
      this._requestUpdate?.();

      this._raf = this._flashes.length ? requestAnimationFrame(step) : null;
    };

    this._raf = requestAnimationFrame(step);
  }

  paneViews() {
    return this._views;
  }

  /**
   * @param {object|null} data
   *   times  — segundos UTC, inicio de cada columna
   *   prices — centro de cada banda de precio
   *   z      — z[fila_precio][columna_tiempo], volumen en BTC
   *   bucket — alto de la banda en USDT
   *   max    — volumen máximo, para normalizar el color
   */
  setData(data) {
    this._data = data;
    this._requestUpdate?.();
  }
}
