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

const MAX_WIDTH_RATIO = 0.16; // parte del ancho del panel que ocupa la barra más larga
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
      const maxW = mediaSize.width * MAX_WIDTH_RATIO;
      ctx.save();

      for (const lvl of levels) {
        const y = series.priceToCoordinate(lvl.price);
        if (y === null) continue;

        const w = (lvl.volume / max) * maxW;
        if (w < 0.5) continue;

        const x = mediaSize.width - w;

        ctx.fillStyle = COLOR[lvl.side];
        ctx.fillRect(x, y - barH / 2, w, barH);

        // Filo del lado interno: da definición cuando las barras son finitas
        ctx.fillStyle = EDGE[lvl.side];
        ctx.fillRect(x, y - barH / 2, 1, barH);
      }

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
    this._requestUpdate?.();
  }
}
