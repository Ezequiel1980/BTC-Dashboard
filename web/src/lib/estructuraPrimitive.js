import { limiteDibujo } from './layoutDerecha.js';

/**
 * EstructuraPrimitive — estructura de mercado, rangos de Wyckoff y FVG sobre el
 * gráfico (ver wyckoffSmc.js).
 *
 * AYUDA VISUAL, NO UNA SEÑAL: en 7 años de BTC y ETH ni el spring, ni el
 * upthrust, ni los BOS/CHoCH predijeron nada (Fase 10).
 *
 * Va encima del mapa (zOrder 'top') con rellenos muy transparentes: sobre un
 * mapa de calor que cubre casi toda la pantalla, lo que va debajo no se vería.
 */

const COLOR = {
  bos: '120,160,255',
  choch: '255,176,0',
  spring: '0,230,118',
  upthrust: '255,82,82',
  acumulacion: '0,230,118',
  distribucion: '255,82,82',
  rango: '180,140,255',
  fvgUp: '0,200,200',
  fvgDown: '230,90,200',
};

const colorDeContexto = (contexto) => {
  if (contexto === 'acumulación') return COLOR.acumulacion;
  if (contexto === 'distribución') return COLOR.distribucion;
  return COLOR.rango;
};

class EstructuraRenderer {
  constructor(source) { this._source = source; }

  draw(target) {
    const src = this._source;
    const d = src._data;
    if (!d || !src._series || !src._chart) return;
    const series = src._series;
    const ts = src._chart.timeScale();
    const a = d.analisis;

    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const W = limiteDibujo(mediaSize.width);
      const H = mediaSize.height;
      const X = (t) => ts.timeToCoordinate(t);
      const Y = (p) => series.priceToCoordinate(p);

      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, W, H);
      ctx.clip();
      ctx.font = '11px ui-monospace, monospace';
      ctx.textBaseline = 'middle';

      // Texto con halo oscuro: sobre el mapa de calor, el color solo no alcanza.
      const texto = (str, x, y, rgb) => {
        ctx.lineWidth = 3;
        ctx.strokeStyle = 'rgba(8,10,16,0.85)';
        ctx.strokeText(str, x, y);
        ctx.fillStyle = `rgba(${rgb},1)`;
        ctx.fillText(str, x, y);
      };

      // Una caja entre dos tiempos y dos precios. `t1 === null` la extiende
      // hasta el borde derecho (rango vigente, FVG sin cubrir).
      const caja = (t0, t1, p0, p1, rgb, etiqueta, rellenoAlfa = 0.10) => {
        let x0 = X(t0);
        const x1 = t1 === null ? W : X(t1);
        const y0 = Y(p0);
        const y1 = Y(p1);
        if (x1 === null || y0 === null || y1 === null) return;
        if (x0 === null) x0 = 0;           // empieza antes de lo visible
        const top = Math.min(y0, y1);
        const alto = Math.abs(y1 - y0);
        if (x1 < 0 || x0 > W || top > H || top + alto < 0) return;
        const ancho = Math.max(1, x1 - x0);
        ctx.fillStyle = `rgba(${rgb},${rellenoAlfa})`;
        ctx.fillRect(x0, top, ancho, alto);
        ctx.strokeStyle = `rgba(${rgb},0.9)`;
        ctx.setLineDash([4, 3]);
        ctx.lineWidth = 1;
        ctx.strokeRect(x0, top, ancho, alto);
        ctx.setLineDash([]);
        if (etiqueta) {
          ctx.textAlign = 'left';
          texto(etiqueta, x0 + 4, top + 10, rgb);
        }
      };

      if (d.wyckoff) {
        for (const r of a.rangos) {
          caja(r.desde, r.hasta, r.techo, r.piso, colorDeContexto(r.contexto),
            r.contexto === 'rango' ? 'rango' : `rango · ${r.contexto}?`);
        }
        if (a.rangoActual) {
          const r = a.rangoActual;
          caja(r.desde, null, r.techo, r.piso, COLOR.rango, 'rango actual', 0.07);
        }
        for (const e of a.wyckoff) {
          const x = X(e.time);
          const y = Y(e.precio);
          if (x === null || y === null || x < 0 || x > W) continue;
          const sube = e.tipo === 'SPRING';
          const rgb = COLOR[sube ? 'spring' : 'upthrust'];
          const dir = sube ? 1 : -1;          // el spring se marca debajo, el upthrust arriba
          const base = y + dir * 12;
          ctx.fillStyle = `rgba(${rgb},0.9)`;
          ctx.beginPath();
          ctx.moveTo(x, base - dir * 6);
          ctx.lineTo(x - 5, base + dir * 3);
          ctx.lineTo(x + 5, base + dir * 3);
          ctx.closePath();
          ctx.fill();
          ctx.textAlign = 'center';
          texto(sube ? 'Spring' : 'Upthrust', x, base + dir * 14, rgb);
        }
      }

      if (d.estructura) {
        for (const f of a.fvgs) {
          caja(f.time, null, f.techo, f.piso, COLOR[f.alcista ? 'fvgUp' : 'fvgDown'], 'FVG', 0.12);
        }
        for (const e of a.estructura) {
          const x0 = X(e.timeNivel);
          const x1 = X(e.time);
          const y = Y(e.nivel);
          if (x1 === null || y === null || x1 < 0) continue;
          const xIni = x0 === null ? 0 : x0;
          const esBos = e.tipo.startsWith('BOS');
          const rgb = esBos ? COLOR.bos : COLOR.choch;
          ctx.strokeStyle = `rgba(${rgb},1)`;
          ctx.lineWidth = 1.5;
          ctx.setLineDash([3, 3]);
          ctx.beginPath();
          ctx.moveTo(xIni, y);
          ctx.lineTo(x1, y);
          ctx.stroke();
          ctx.setLineDash([]);
          ctx.textAlign = 'center';
          texto(esBos ? 'BOS' : 'CHoCH', (xIni + x1) / 2, y + (e.tipo.endsWith('UP') ? -8 : 9), rgb);
        }
      }
      ctx.restore();
    });
  }
}

class EstructuraPaneView {
  constructor(source) { this._renderer = new EstructuraRenderer(source); }
  zOrder() { return 'top'; }
  renderer() { return this._renderer; }
}

export class EstructuraPrimitive {
  constructor() {
    this._data = null;
    this._series = null;
    this._chart = null;
    this._paneViews = [new EstructuraPaneView(this)];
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

  paneViews() { return this._paneViews; }

  /** @param {{analisis:object, estructura:boolean, wyckoff:boolean}|null} d */
  setData(d) {
    this._data = d;
    this._requestUpdate?.();
  }
}
