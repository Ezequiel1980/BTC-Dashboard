import { heatColor } from './heatColor.js';
import { limiteDibujo, zonaExtension, FADE_PX } from './layoutDerecha.js';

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

    // Cada mapa trae su propio exponente, calculado para que su mediana caiga
    // siempre en el mismo punto de la rampa (ver denseHeatmap.js). El valor
    // fijo es el fallback del heatmap viejo del collector, que no lo calcula.
    const gamma = data.gamma ?? INTENSITY_GAMMA;

    const series = src._series;
    const timeScale = src._chart.timeScale();
    const nCols = times.length;
    const nRows = prices.length;

    // Alto de una banda de precio. Se mide una sola vez: la escala puede ser
    // logarítmica, pero en el rango de un heatmap la diferencia es despreciable
    // y medirlo por fila costaría dos conversiones por celda.
    const yMid = series.priceToCoordinate(prices[0]);
    const yEdge = series.priceToCoordinate(prices[0] + bucket / 2);
    const bandH = yMid !== null && yEdge !== null ? Math.abs(yMid - yEdge) * 2 : 0;
    if (!bandH) return;

    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      ctx.save();

      // UN clip para todas las capas del heatmap: celdas, flashes, frontera y
      // proyección. Es la forma de hacer cumplir la invariante "nada del
      // heatmap entra al carril del perfil" sin que cada capa tenga que
      // acordarse — y había cuatro, dibujando a anchos distintos.
      //
      // El perfil es otra primitive con su propio useMediaCoordinateSpace,
      // así que este clip no lo afecta: dibuja en su carril con libertad.
      ctx.beginPath();
      ctx.rect(0, 0, limiteDibujo(mediaSize.width), mediaSize.height);
      ctx.clip();

      this._drawFlashes(ctx, mediaSize, series, bandH);

      ctx.globalAlpha = src._opacity;

      // El ancho útil para el heatmap NO es el del panel: termina donde
      // empieza el carril del perfil. Recortar acá, al principio, hace que el
      // viewport culling de más abajo descarte solo las columnas del carril
      // — y que ninguna celda pueda pintarse encima de las barras del perfil
      // por más zoom que se haga.
      const W = limiteDibujo(mediaSize.width);

      // ── 1. Coordenadas y recorte al viewport ───────────────────────────
      // Antes se dibujaban las 1500 columnas estuvieran o no en pantalla.
      // Acá se acota al tramo visible: en un zoom normal eso ya descarta la
      // mayor parte del trabajo.
      const xs = new Float64Array(nCols);
      let first = -1;
      let last = -1;
      for (let c = 0; c < nCols; c++) {
        const x = timeScale.timeToCoordinate(times[c]);
        xs[c] = x === null ? NaN : x;
        if (x !== null && x >= -MARGIN_PX && x <= W + MARGIN_PX) {
          if (first < 0) first = c;
          last = c;
        }
      }
      if (first < 0) {
        ctx.restore();
        return;
      }

      // Ancho de columna: se mide una vez con dos columnas visibles en vez de
      // buscar la siguiente válida para cada una de las 1500.
      let colW = 0;
      for (let c = first; c < last; c++) {
        if (!Number.isNaN(xs[c]) && !Number.isNaN(xs[c + 1])) {
          colW = xs[c + 1] - xs[c];
          if (colW > 0) break;
        }
      }
      if (!(colW > 0)) colW = W / Math.max(1, last - first + 1);

      // ── 2. Cuántas columnas entran en un píxel ─────────────────────────
      // Con 1500 columnas en ~1100 px hay más datos que píxeles. Dibujar cada
      // columna es trabajo que el monitor no puede mostrar: se agrupan tomando
      // el MÁXIMO del grupo, que es lo que conserva los niveles cargados (un
      // promedio los diluiría justo donde importan).
      const step = Math.max(1, Math.floor(1 / Math.max(colW, 0.0001)));
      const cellW = Math.max(1, colW * step) + 1;

      // El umbral se compara contra el valor crudo una sola vez por frame, en
      // vez de normalizar celda por celda.
      const floor = src._minIntensity > 0 ? src._minIntensity * max : 0;

      // ── 3. Una pasada por fila, agrupando tramos del mismo color ───────
      for (let r = 0; r < nRows; r++) {
        const row = z[r];
        if (!row) continue;

        const yc = series.priceToCoordinate(prices[r]);
        if (yc === null) continue;
        const y = yc - bandH / 2;
        if (y + bandH < 0 || y > mediaSize.height) continue; // fila fuera de pantalla

        // Altura de la banda al dibujar. Cuando hay lugar se deja un píxel
        // libre entre filas: sin eso las bandas contiguas se funden en un
        // bloque y se pierde la noción de que cada una es un nivel de precio
        // distinto. Si la fila ya es finita, se solapa un píxel para que no
        // queden costuras.
        const drawH = bandH > 4 ? bandH - 1 : bandH + 1;

        let runQ = 0;
        let runX = 0;
        let runEnd = 0;

        for (let c = first; c <= last; c += step) {
          // Máximo del grupo de columnas que cae en este píxel.
          let v = 0;
          const hasta = Math.min(c + step, last + 1);
          for (let k = c; k < hasta; k++) {
            const vk = row[k];
            if (vk > v) v = vk;
          }
          if (v <= floor) v = 0;

          // Color cuantizado a LEVELS niveles: permite comparar tramos
          // consecutivos por un entero y pintarlos de una sola vez. A simple
          // vista no se distingue de la rampa continua.
          const q = v > 0 ? 1 + ((Math.pow(Math.min(1, v / max), gamma) * (LEVELS - 1)) | 0) : 0;

          const x = xs[c];
          if (Number.isNaN(x)) continue;

          if (q === runQ && runQ > 0 && Math.abs(x - runEnd) < colW * step + 1) {
            runEnd = x + cellW; // el tramo sigue
            continue;
          }

          if (runQ > 0) {
            ctx.fillStyle = COLOR_LUT[runQ];
            ctx.fillRect(runX, y, runEnd - runX, drawH);
          }

          runQ = q;
          runX = x;
          runEnd = x + cellW;
        }

        if (runQ > 0) {
          ctx.fillStyle = COLOR_LUT[runQ];
          ctx.fillRect(runX, y, runEnd - runX, drawH);
        }
      }

      this._proyectarVivos(ctx, mediaSize, xs, data, bandH, series, gamma, floor);
      this._dibujarFrontera(ctx, mediaSize, xs, data);

      ctx.restore();
    });
  }

  /**
   * Extiende hacia la derecha la liquidez que TODAVÍA no fue barrida.
   *
   * El mapa termina en la última vela, pero los niveles que siguen vivos no
   * terminan ahí: siguen esperando al precio. Esa franja a la derecha del
   * presente es, para operar, la parte más útil del mapa — es lo que falta
   * barrer, no lo que ya pasó.
   *
   * Una fila está viva si tiene valor en la última columna: el constructor
   * corta cada segmento en la vela donde el precio cruzó su nivel, así que
   * llegar hasta el final ya significa no haber sido tocado.
   *
   * Se dibuja con rayas en vez de lleno para que no se confunda con el
   * pasado: a la izquierda hay datos, a la derecha una proyección.
   */
  _proyectarVivos(ctx, mediaSize, xs, data, bandH, series, gamma, floor) {
    const { prices, z, max, times } = data;
    const ultima = times.length - 1;

    const xFin = xs[ultima];
    if (Number.isNaN(xFin) || xFin >= mediaSize.width) return;

    // La extensión ya no llega al borde: ocupa N columnas y se detiene antes
    // del carril del perfil. Antes dibujaba hasta `mediaSize.width` y tapaba
    // las barras del perfil, que es justo el dato que uno va a mirar ahí.
    //
    // El paso de columna sale de la distancia entre las dos últimas velas.
    // Se mide en vez de leerlo de las opciones del timeScale porque acá ya
    // están las coordenadas resueltas: si el usuario hizo zoom, esta resta
    // es el ancho real de una columna en pixeles y la opción podría no
    // estar actualizada todavía.
    const paso = ultima > 0 ? Math.abs(xs[ultima] - xs[ultima - 1]) : 6;
    const zona = zonaExtension(mediaSize.width, xFin, paso);
    if (!zona.ancho) return;

    const drawH = bandH > 4 ? bandH - 1 : bandH + 1;
    const alfa = (this._source._opacity ?? 1) * PROYECCION_ALPHA;

    // El degradado del final: la extensión es una proyección, no un dato, y
    // un corte recto a mitad del panel se lee como "acá termina la
    // información". El fade dice "esto se va desvaneciendo".
    //
    // Se arma UNA vez fuera del loop: un createLinearGradient por fila son
    // 200 objetos de gradiente por frame, y el perfil denso tiene 200 filas.
    const fade = Math.min(FADE_PX, zona.ancho * 0.4);
    const xFade = zona.hasta - fade;

    for (let r = 0; r < prices.length; r++) {
      const v = z[r]?.[ultima];
      if (!v || v <= floor) continue;

      const yc = series.priceToCoordinate(prices[r]);
      if (yc === null) continue;
      const y = yc - bandH / 2;
      if (y + bandH < 0 || y > mediaSize.height) continue;

      const q = 1 + ((Math.pow(Math.min(1, v / max), gamma) * (LEVELS - 1)) | 0);
      ctx.fillStyle = COLOR_LUT[q];
      ctx.globalAlpha = alfa;
      ctx.fillRect(zona.desde, y, zona.ancho - fade, drawH);

      // El tramo del fade, con alfa decreciente en pocos pasos. Un gradiente
      // real por fila costaría más que esto y la diferencia no se ve con
      // bandas de 2px de alto.
      if (fade > 1) {
        const pasos = 4;
        const w = fade / pasos;
        for (let i = 0; i < pasos; i++) {
          ctx.globalAlpha = alfa * (1 - (i + 1) / (pasos + 1));
          ctx.fillRect(xFade + i * w, y, w + 0.5, drawH);
        }
      }
    }

    ctx.globalAlpha = this._source._opacity ?? 1;
  }

  /**
   * Marca dónde termina la estimación por volumen y empieza el interés
   * abierto real.
   *
   * No es un detalle: a la izquierda de esa línea el mapa supone que el
   * volumen de cada vela es proporcional a las posiciones que se abrieron
   * —lo mismo que hacen Coinglass y parecidos—, y a la derecha hay ΔOI
   * medido. Son dos calidades de dato distintas y el que mira tiene derecho
   * a saber cuál está leyendo.
   */
  _dibujarFrontera(ctx, mediaSize, xs, data) {
    const col = data.oiFromCol;
    if (!col || col <= 0 || col >= xs.length) return;

    const x = xs[col];
    if (Number.isNaN(x) || x < 0 || x > mediaSize.width) return;

    ctx.globalAlpha = 1;
    ctx.strokeStyle = 'rgba(160,170,200,0.45)';
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, mediaSize.height);
    ctx.stroke();
    ctx.setLineDash([]);

    // La etiqueta va del lado estimado, que es el que necesita la aclaración.
    const texto = 'estimado ←';
    ctx.font = '10px ui-sans-serif, system-ui, sans-serif';
    const ancho = ctx.measureText(texto).width;
    if (x - ancho - 8 > 0) {
      ctx.fillStyle = 'rgba(160,170,200,0.75)';
      ctx.fillText(texto, x - ancho - 5, 12);
    }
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

/**
 * Exponente de la curva de intensidad, aplicado antes de buscar el color.
 *
 * Mayor que 1 EXPANDE las diferencias en el tope y manda la masa al fondo
 * oscuro. Es lo contrario de lo que parece necesario, y es lo correcto acá:
 * la liquidez acumulada no es escasa sino omnipresente — en 15m el 83% de las
 * celdas tiene algo — y lo que interesa no es "¿hay liquidez?" sino "¿dónde
 * hay MUCHO MÁS que en el resto".
 *
 * Medido sobre BTCUSDT en 15m, con p99 como referencia:
 *
 *   percentil   lineal   con 0.55 (antes)   con 1.6 (ahora)
 *   p10         0.070    0.231  visible     0.017  fondo
 *   p50         0.291    0.508  rosa medio  0.141  azul tenue
 *   p90         0.677    0.807  casi tope   0.536  verde
 *
 * Con 0.55 la mediana caía en el medio de la rampa y el mapa entero quedaba
 * del mismo color. Con 1.6 la mitad de las celdas pasa a fondo tenue y el
 * tercio superior se despliega sobre el verde-amarillo-rojo, que es donde
 * está la información.
 *
 * No toca los datos: es sólo cómo se mapea valor -> color, igual que la escala
 * logarítmica de un gráfico de volumen. El orden entre niveles se conserva.
 *
 * Este valor es sólo el FALLBACK. El mapa denso calcula el suyo según su
 * propia distribución (ver TARGET_MEDIAN en denseHeatmap.js), porque la forma
 * cambia bastante entre timeframes: con 1.6 fijo, 4h quedaba 88% en fondo.
 */
const INTENSITY_GAMMA = 1.6;

/**
 * Niveles de color de la tabla precalculada.
 *
 * `heatColor()` interpola entre los stops de la rampa: barato una vez, caro
 * 150.000 veces por frame. Con 48 niveles la rampa sigue viéndose continua y
 * el color de cada celda pasa a ser un acceso a un array.
 *
 * Cuantizar también es lo que permite agrupar: dos celdas vecinas con el mismo
 * nivel se pintan con un solo fillRect en vez de dos.
 */
const LEVELS = 48;

const COLOR_LUT = Array.from({ length: LEVELS + 1 }, (_, i) =>
  i === 0 ? 'rgba(0,0,0,0)' : heatColor((i - 1) / (LEVELS - 1))
);

/** Margen fuera del panel que igual se dibuja, para que al arrastrar no se vea
 *  aparecer el borde del mapa. */
const MARGIN_PX = 40;

/** Cuánto se atenúa la franja proyectada respecto del mapa. Lo suficiente
 *  para distinguirla sin que deje de leerse. */
const PROYECCION_ALPHA = 0.55;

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
    this._opacity = 1;
    this._minIntensity = 0;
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

  /**
   * Opacidad global del mapa, 0..1. Va por su propio setter y no dentro de
   * `data` a propósito: mover el slider sólo tiene que repintar, no volver a
   * expandir los segmentos a grilla.
   */
  setOpacity(opacity) {
    this._opacity = Math.max(0, Math.min(1, opacity));
    this._requestUpdate?.();
  }

  /**
   * Umbral de intensidad, 0..1: debajo de eso la celda no se dibuja.
   *
   * Va acá y no en la expansión de segmentos porque es una decisión de
   * visualización, no de datos: moverlo tiene que costar un repintado (~3 ms),
   * no reconstruir la grilla entera (~160 ms en 15m).
   */
  setMinIntensity(value) {
    this._minIntensity = Math.max(0, Math.min(1, value));
    this._requestUpdate?.();
  }
}
