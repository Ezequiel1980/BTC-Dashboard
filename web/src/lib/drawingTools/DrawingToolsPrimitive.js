import { limiteDibujo } from '../layoutDerecha.js';
import { lineaParalela, abanicoGann } from './geometria.js';
import { anclas, anclaEn, cuerpoEn, dashDe } from './edicion.js';
import { construir, esTipoNuevo } from './nuevas.js';

/**
 * DrawingToolsPrimitive — dibuja todas las herramientas tipo TradingView
 * (regla, posición long/short, línea de tendencia, rayo horizontal, canal
 * paralelo, grilla de Gann, rectángulo) sobre el chart.
 *
 * UNA SOLA PRIMITIVE PARA TODAS LAS HERRAMIENTAS
 * -----------------------------------------------
 * Cada tipo de dibujo podría ser su propia primitive, pero `attachPrimitive`
 * se llama una vez al crear el chart (ver LiquidationChart.jsx) y las
 * herramientas se agregan y borran en caliente. Una lista con un campo
 * `type` evita reattachear primitives cada vez que se crea o borra un
 * dibujo: se llama `setData()` y listo.
 *
 * COORDENADAS: LA LISTA GUARDA PRECIO/TIEMPO, EL RENDERER CONVIERTE
 * ------------------------------------------------------------------
 * Si se guardara en píxeles, un dibujo se despegaría de las velas en cada
 * pan o zoom. Guardando precio/tiempo, igual que `HeatmapPrimitive` con los
 * pools, el dibujo queda pegado sin que nadie tenga que reposicionarlo.
 *
 * EL BORRADOR (`setDraft`) ES OTRO DIBUJO, NO UN CASO APARTE
 * ------------------------------------------------------------
 * Mientras se está haciendo click para ubicar los puntos, hay que ver algo
 * en pantalla o la herramienta se siente rota. El borrador se dibuja con el
 * mismo `switch` que un dibujo terminado —mismo código, mismas fórmulas—
 * sólo que en trazo punteado y semitransparente. Así no hay dos
 * implementaciones del rectángulo, una "de verdad" y otra "de preview", que
 * se desincronizan la primera vez que alguien cambia una sin la otra.
 */

const COLOR_LINEA = '#f0b90b';
const COLOR_SELECCION = '#ffffff';

function xy(series, timeScale, p) {
  const x = timeScale.timeToCoordinate(p.time);
  const y = series.priceToCoordinate(p.price);
  if (x === null || y === null) return null;
  return { x, y };
}

class DrawingToolsRenderer {
  constructor(source) {
    this._source = source;
  }

  draw(target) {
    const src = this._source;
    if (!src._series || !src._chart) return;
    const lista = src._data;
    const draft = src._draft;
    if (!lista?.length && !draft) return;

    const series = src._series;
    const timeScale = src._chart.timeScale();

    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const W = limiteDibujo(mediaSize.width);
      const H = mediaSize.height;
      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, W, H);
      ctx.clip();
      ctx.font = '12px ui-sans-serif, system-ui, sans-serif';

      src._W = W;
      src._H = H;
      if (!src._ocultar) {
        for (const d of lista || []) {
          this._dibujarUno(ctx, d, series, timeScale, W, d.id === src._seleccionado, false, d.id === src._hover, H);
        }
        const sel = (lista || []).find((d) => d.id === src._seleccionado);
        if (sel && !sel.locked) this._dibujarAnclas(ctx, sel, series, timeScale);
      }
      if (draft) {
        this._dibujarUno(ctx, draft, series, timeScale, W, false, true, false, H);
      }
      ctx.restore();
    });
  }

  _dibujarUno(ctx, d, series, timeScale, W, activo, esBorrador, hover, H = 0) {
    const pts = d.points.map((p) => xy(series, timeScale, p));
    if (pts.some((p) => !p)) return;

    ctx.setLineDash(esBorrador ? [5, 4] : dashDe(d.dash));
    ctx.globalAlpha = esBorrador ? 0.7 : 1;
    // El color propio del dibujo se conserva al seleccionarlo (como en
    // TradingView): lo que cambia son las manijas, no el color.
    ctx.strokeStyle = d.color || COLOR_LINEA;
    ctx.fillStyle = ctx.strokeStyle;
    ctx.lineWidth = (d.width || 1.5) + (activo ? 0.5 : 0) + (hover && !activo ? 1 : 0);

    switch (d.type) {
      case 'regla':
        if (pts.length >= 2) this._regla(ctx, d, pts);
        break;
      case 'linea':
        if (pts.length >= 2) {
          if (d.opciones?.extIzq || d.opciones?.extDer) this._nueva(ctx, d, pts, W, H);
          else this._trazo(ctx, pts[0], pts[1]);
        }
        break;
      case 'rayoH':
        this._trazo(ctx, pts[0], { x: W, y: pts[0].y });
        break;
      case 'canal':
        if (pts.length < 2) break;
        this._trazo(ctx, pts[0], pts[1]);
        if (pts.length >= 3) {
          const par = lineaParalela(pts[0].x, pts[0].y, pts[1].x, pts[1].y, pts[2].x, pts[2].y);
          this._trazo(ctx, { x: par.x1, y: par.y1 }, { x: par.x2, y: par.y2 });
        }
        break;
      case 'gann':
        if (pts.length >= 2) this._gann(ctx, pts, W, activo);
        break;
      case 'rectangulo':
        if (pts.length >= 2) this._rectangulo(ctx, pts);
        break;
      case 'posicion':
        this._posicion(ctx, d, pts, W);
        break;
      default:
        if (esTipoNuevo(d.type)) this._nueva(ctx, d, pts, W, H);
        break;
    }
    ctx.setLineDash([]);
    ctx.globalAlpha = 1;
  }

  /**
   * Las herramientas nuevas de Mapa Pro (líneas y Fibonacci): `construir` (nuevas.js) arma las primitivas —líneas, rellenos, círculos y textos— y acá sólo se
   * pintan, con el color, grosor y estilo del dibujo. Así lo que se ve y lo que se puede seleccionar salen de la misma geometría.
   */
  _nueva(ctx, d, pts, W, H) {
    const g = construir(d, pts, W, H || 2000, undefined, this._source ? this._source.convertidor() : null);
    const base = ctx.strokeStyle;
    const alfa = ctx.globalAlpha;
    const dashBase = d.dash && d.dash !== 'solid' ? dashDe(d.dash) : [];
    for (const r of g.rellenos) {
      ctx.globalAlpha = alfa * (r.alfa ?? 0.1);
      ctx.fillStyle = r.color;
      if (r.rect) ctx.fillRect(r.rect[0], r.rect[1], r.rect[2], r.rect[3]);
      else if (r.poli) {
        ctx.beginPath();
        r.poli.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
        ctx.closePath();
        ctx.fill();
      }
    }
    for (const c of g.circulos) {
      ctx.globalAlpha = alfa;
      ctx.strokeStyle = c.color;
      ctx.setLineDash(dashBase);
      ctx.beginPath();
      if (c.ry != null) ctx.ellipse(c.cx, c.cy, Math.max(0, c.r), Math.max(0, c.ry), 0, 0, Math.PI * 2);
      else ctx.arc(c.cx, c.cy, Math.max(0, c.r), 0, Math.PI * 2);
      if (c.rellenar) { ctx.globalAlpha = alfa * (c.alfaRelleno ?? 0.06); ctx.fillStyle = c.color; ctx.fill(); ctx.globalAlpha = alfa; }
      ctx.stroke();
    }
    for (const l of g.lineas) {
      if (l.oculta) continue;                                   // sólo cuenta para seleccionar
      ctx.globalAlpha = alfa * (l.alfa ?? 1);
      ctx.strokeStyle = l.color || base;
      ctx.setLineDash(l.dash ?? dashBase);
      this._trazo(ctx, { x: l.x1, y: l.y1 }, { x: l.x2, y: l.y2 });
    }
    ctx.setLineDash([]);
    ctx.globalAlpha = alfa;
    for (const t of g.textos) {
      ctx.textAlign = t.align || 'left';
      if (t.caja) {
        const w = ctx.measureText(t.t).width + 12;
        ctx.fillStyle = 'rgba(20,23,32,0.92)';
        ctx.fillRect(t.x - w / 2, t.y - 14, w, 20);
        ctx.fillStyle = t.color || base;
        ctx.textAlign = 'center';
        ctx.fillText(t.t, t.x, t.y);
      } else {
        ctx.fillStyle = t.color || base;
        ctx.fillText(t.t, t.x, t.y);
      }
    }
    ctx.textAlign = 'left';
    ctx.strokeStyle = base;
  }

  /** Manijas cuadradas del dibujo seleccionado, como en TradingView. */
  _dibujarAnclas(ctx, d, series, timeScale) {
    const pts = d.points.map((p) => xy(series, timeScale, p));
    ctx.save();
    ctx.setLineDash([]);
    ctx.globalAlpha = 1;
    for (const a of anclas(d, pts)) {
      ctx.fillStyle = '#131722';
      ctx.strokeStyle = COLOR_SELECCION;
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.rect(a.x - 4.5, a.y - 4.5, 9, 9);
      ctx.fill();
      ctx.stroke();
    }
    ctx.restore();
  }

  _trazo(ctx, a, b) {
    ctx.beginPath();
    ctx.moveTo(a.x, a.y);
    ctx.lineTo(b.x, b.y);
    ctx.stroke();
  }

  /** La regla: línea entre los dos puntos + Δprecio, Δ% y barras. */
  _regla(ctx, d, pts) {
    this._trazo(ctx, pts[0], pts[1]);
    const [p0, p1] = d.points;
    const dPrecio = p1.price - p0.price;
    const dPorc = p0.price !== 0 ? (dPrecio / p0.price) * 100 : 0;
    const segs = Math.abs(p1.time - p0.time);
    const barras = d.intervaloSeg ? Math.round(segs / d.intervaloSeg) : null;

    const mx = (pts[0].x + pts[1].x) / 2;
    const my = (pts[0].y + pts[1].y) / 2;
    const signo = dPrecio >= 0 ? '+' : '';
    const texto = `${signo}${dPrecio.toLocaleString('es-AR', { maximumFractionDigits: 4 })}`
      + `  (${signo}${dPorc.toFixed(2)}%)`
      + (barras !== null ? `  ·  ${barras} velas` : '');

    const anchoCaja = ctx.measureText(texto).width + 12;
    ctx.globalAlpha = 0.85;
    ctx.fillStyle = dPrecio >= 0 ? 'rgba(38,166,154,0.9)' : 'rgba(239,83,80,0.9)';
    ctx.fillRect(mx - anchoCaja / 2, my - 20, anchoCaja, 20);
    ctx.fillStyle = '#0b0e14';
    ctx.globalAlpha = 1;
    ctx.fillText(texto, mx - anchoCaja / 2 + 6, my - 6);
  }

  _gann(ctx, pts, W, activo) {
    const lineas = abanicoGann(pts[0].x, pts[0].y, pts[1].x, pts[1].y, W);
    for (const l of lineas) {
      ctx.globalAlpha = l.ratio === 1 ? 1 : 0.5;
      ctx.lineWidth = l.ratio === 1 ? (activo ? 2 : 1.5) : 1;
      this._trazo(ctx, { x: l.x1, y: l.y1 }, { x: l.x2, y: l.y2 });
      const etiqueta = l.ratio >= 1 ? `${l.ratio}x1` : `1x${Math.round(1 / l.ratio)}`;
      ctx.fillText(etiqueta, Math.min(l.x2, W - 32), l.y2);
    }
  }

  _rectangulo(ctx, pts) {
    const [a, b] = pts;
    const x0 = Math.min(a.x, b.x), x1 = Math.max(a.x, b.x);
    const y0 = Math.min(a.y, b.y), y1 = Math.max(a.y, b.y);
    const alfaPrevia = ctx.globalAlpha;
    ctx.globalAlpha = alfaPrevia * 0.15;
    ctx.fillRect(x0, y0, x1 - x0, y1 - y0);
    ctx.globalAlpha = alfaPrevia;
    ctx.strokeRect(x0, y0, x1 - x0, y1 - y0);
  }

  /**
   * Posición long/short: entrada, objetivo y stop como franjas horizontales
   * hasta el borde derecho, con el ratio riesgo:beneficio en la etiqueta —
   * es el dato que la herramienta existe para mostrar, no un adorno.
   */
  _posicion(ctx, d, pts, W) {
    const [entrada, objetivo, stop] = pts;
    if (!objetivo || !stop) {
      // Todavía no se puso el segundo o tercer punto: sólo se ve la entrada.
      this._trazo(ctx, entrada, { x: W, y: entrada.y });
      return;
    }
    const x0 = entrada.x;
    const esLong = d.side === 'long';

    const alfaPrevia = ctx.globalAlpha;
    ctx.globalAlpha = alfaPrevia * 0.25;
    ctx.fillStyle = 'rgba(38,166,154,1)';
    ctx.fillRect(x0, Math.min(entrada.y, objetivo.y), W - x0, Math.abs(entrada.y - objetivo.y));
    ctx.fillStyle = 'rgba(239,83,80,1)';
    ctx.fillRect(x0, Math.min(entrada.y, stop.y), W - x0, Math.abs(entrada.y - stop.y));
    ctx.globalAlpha = alfaPrevia;

    ctx.strokeStyle = '#eaecef';
    ctx.lineWidth = 1;
    this._trazo(ctx, entrada, { x: W, y: entrada.y });

    const riesgo = Math.abs(d.points[0].price - d.points[2].price);
    const beneficio = Math.abs(d.points[1].price - d.points[0].price);
    const rr = riesgo > 0 ? (beneficio / riesgo).toFixed(2) : '—';
    ctx.fillStyle = '#eaecef';
    ctx.fillText(`${esLong ? 'LONG' : 'SHORT'} · R:R ${rr}`, x0 + 6,
      Math.min(entrada.y, objetivo.y) - 6);
  }
}

class DrawingToolsPaneView {
  constructor(source) {
    this._renderer = new DrawingToolsRenderer(source);
  }
  zOrder() { return 'top'; }
  renderer() { return this._renderer; }
}

export class DrawingToolsPrimitive {
  constructor() {
    this._data = [];
    this._draft = null;
    this._seleccionado = null;
    this._hover = null;
    this._ocultar = false;
    this._W = 0;
    this._H = 0;
    this._velas = [];
    this._series = null;
    this._chart = null;
    this._paneViews = [new DrawingToolsPaneView(this)];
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

  /** Las velas del gráfico (la tendencia de regresión calcula sobre ellas). */
  setVelas(velas) {
    this._velas = velas || [];
    this._requestUpdate?.();
  }

  /** Conversión tiempo/precio -> pantalla y las velas, para las herramientas que las necesitan. */
  convertidor() {
    if (!this._series || !this._chart) return null;
    const ts = this._chart.timeScale();
    return { x: (t) => ts.timeToCoordinate(t), y: (p) => this._series.priceToCoordinate(p), velas: this._velas };
  }

  setData(lista) {
    this._data = lista || [];
    this._requestUpdate?.();
  }

  setDraft(draft) {
    this._draft = draft;
    this._requestUpdate?.();
  }

  setSeleccionado(id) {
    this._seleccionado = id;
    this._requestUpdate?.();
  }

  /** Dibujo bajo el cursor (se resalta). */
  setHover(id) {
    if (this._hover === id) return;
    this._hover = id;
    this._requestUpdate?.();
  }

  /** Oculta todos los dibujos sin borrarlos. */
  setOcultar(v) {
    this._ocultar = !!v;
    this._requestUpdate?.();
  }

  /** Puntos del dibujo en píxeles (null si alguno está fuera del rango de velas). */
  puntosPx(d) {
    if (!this._series || !this._chart) return null;
    const ts = this._chart.timeScale();
    const pts = d.points.map((p) => xy(this._series, ts, p));
    return pts.some((p) => !p) ? null : pts;
  }

  /** Manija del dibujo SELECCIONADO bajo (x,y), o null. Un dibujo bloqueado no tiene manijas. */
  anclaEn(x, y) {
    const d = this._data.find((q) => q.id === this._seleccionado);
    if (!d || d.locked || this._ocultar) return null;
    const pts = this.puntosPx(d);
    return pts ? anclaEn(d, pts, x, y) : null;
  }

  /** Hit-test en coordenadas de pantalla: id del dibujo bajo (x,y), el de más arriba primero. */
  buscarEn(x, y, umbral = 6) {
    if (!this._series || !this._chart || this._ocultar) return null;
    for (let i = this._data.length - 1; i >= 0; i--) {
      const d = this._data[i];
      const pts = this.puntosPx(d);
      if (pts && cuerpoEn(d, pts, x, y, this._W || 1e9, umbral, this._H || 2000, this.convertidor())) return d.id;
    }
    return null;
  }
}
