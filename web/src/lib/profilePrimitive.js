/**
 * ProfilePrimitive — perfil de liquidez pegado al eje de precio.
 *
 * Barras horizontales contra el borde derecho del panel: el largo es el
 * volumen acumulado en ese nivel. Es el equivalente al volume profile de
 * TradingView, pero de pools de liquidación en vez de volumen operado.
 *
 * Va como primitive del mismo chart, y no como un panel HTML al costado,
 * justamente para que use la misma conversión precio→pixel. Un panel aparte
 * se desalinearía apenas el usuario hace zoom vertical.
 */

import { carrilPerfil } from './layoutDerecha.js';

// El ancho de la barra más larga ya no es un ratio propio: es el carril que
// reparte layoutDerecha.js. Tenerlo acá además del ratio del heatmap era
// cómo las dos capas terminaban dibujando sobre el mismo espacio.
const MIN_BAR_H = 1.5;

const COLOR = {
  long: 'rgba(239,83,80,0.55)',
  short: 'rgba(38,166,154,0.55)',
};

const EDGE = {
  long: 'rgba(239,83,80,0.95)',
  short: 'rgba(38,166,154,0.95)',
};

class ProfileRenderer {
  constructor(source) {
    this._source = source;
  }

  draw(target) {
    const src = this._source;
    const data = src._data;
    if (!data || !src._series) return;

    const { levels, max, bucket } = data;
    if (!levels.length || !max) return;

    const series = src._series;

    // Alto de una barra: el bucket de precio convertido a pixeles
    const ref = levels[0].price;
    const yA = series.priceToCoordinate(ref);
    const yB = series.priceToCoordinate(ref + bucket);
    if (yA === null || yB === null) return;
    const barH = Math.max(MIN_BAR_H, Math.abs(yA - yB));

    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const carril = carrilPerfil(mediaSize.width);
      const maxW = carril.ancho;
      ctx.save();

      // Fondo tenue del carril: marca que ese espacio es del perfil y no un
      // pedazo de gráfico vacío. Sin él, con pocos niveles el carril parece
      // un margen de más.
      ctx.fillStyle = 'rgba(255,255,255,0.02)';
      ctx.fillRect(carril.inicio, 0, carril.ancho, mediaSize.height);

      // Y el borde izquierdo del carril, que es la frontera que ninguna otra
      // capa cruza.
      ctx.fillStyle = 'rgba(255,255,255,0.06)';
      ctx.fillRect(carril.inicio, 0, 1, mediaSize.height);

      // Las barras se guardan para el tooltip: el hit-test necesita saber
      // dónde quedó cada una, y recalcularlo en el handler del mouse
      // duplicaría la conversión precio→pixel con riesgo de desfase.
      const cajas = [];

      for (const lvl of levels) {
        const y = series.priceToCoordinate(lvl.price);
        if (y === null) continue;

        const w = (lvl.volume / max) * maxW;
        if (w < 0.5) continue;

        // Crece de izquierda a derecha DESDE el inicio del carril, no desde
        // el borde del panel: así todas las barras arrancan alineadas y el
        // largo se compara de un vistazo.
        const x = carril.inicio;

        ctx.fillStyle = COLOR[lvl.side];
        ctx.fillRect(x, y - barH / 2, w, barH);

        // Filo del lado interno: da definición cuando las barras son finitas
        ctx.fillStyle = EDGE[lvl.side];
        ctx.fillRect(x, y - barH / 2, 1, barH);

        cajas.push({
          y0: y - barH / 2,
          y1: y + barH / 2,
          price: lvl.price,
          volume: lvl.volume,
          side: lvl.side,
        });
      }

      this._source._cajas = cajas;
      this._source._carril = carril;

      ctx.restore();
    });
  }
}

class ProfilePaneView {
  constructor(source) {
    this._renderer = new ProfileRenderer(source);
  }

  zOrder() {
    return 'top';
  }

  renderer() {
    return this._renderer;
  }
}

export class ProfilePrimitive {
  constructor() {
    this._data = null;
    this._series = null;
    this._requestUpdate = null;
    this._views = [new ProfilePaneView(this)];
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
    return this._views;
  }

  /**
   * @param {object|null} data
   *   levels — [{ price, volume, side }]
   *   max    — volumen del nivel más grande, para escalar
   *   bucket — separación entre niveles en USDT
   */
  setData(data) {
    this._data = data;
    if (!data) {
      // Con el perfil oculto hay que borrar las cajas del hit-test, o el
      // tooltip sigue apareciendo sobre un carril que ya no se dibuja.
      this._cajas = null;
      this._carril = null;
    }
    this._requestUpdate?.();
  }
}
