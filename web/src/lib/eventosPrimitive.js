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

    const { times, prices, porNivel, bucket } = data;
    // La guarda mira `porNivel`, que es la forma que devuelve
    // `expandirEventos` desde que los apalancamientos se mantienen separados.
    // Durante un rato miró `celdas`, el campo de la versión anterior: como ya
    // no existe, `draw()` retornaba en la primera línea y el mapa quedaba
    // vacío sin un error en consola ni un fetch fallido. Todo lo demás
    // —datos, endpoint, tipos, intensidad— estaba bien y daba verde.
    if (!porNivel || !Object.keys(porNivel).length || !prices?.length) return;

    const series = src._series;
    const timeScale = src._chart.timeScale();
    if (typeof window !== 'undefined') window.__ev = window.__ev || {};

    // Alto de una celda en pixeles. Se mide una vez: la escala puede ser
    // logarítmica, pero en un rango de ±4% la diferencia es despreciable.
    // El alto de una celda se mide en el CENTRO de la banda, no en su borde.
    //
    // `priceToCoordinate` CLAMPEA los precios fuera del rango visible: dos
    // precios distintos por debajo del mínimo visible devuelven la misma
    // coordenada. `prices[0]` es el extremo inferior de la banda de ±4% y
    // casi nunca está visible, así que yA y yB daban los dos 0, el alto
    // quedaba en 0 y `draw()` retornaba en su quinta línea.
    //
    // El centro de la banda es el precio actual, que está visible por
    // construcción. Si aun así saliera cero —escala degenerada— se cae a
    // medir sobre el alto del panel dividido por las filas, que es
    // aproximado pero dibuja.
    const medio = Math.floor(prices.length / 2);
    const yA = series.priceToCoordinate(prices[medio]);
    const yB = series.priceToCoordinate(prices[medio] + bucket);
    window.__ev.p1 = { yA, yB, medio, pm: prices[medio], bucket,
                       nTimes: times.length, niveles: Object.keys(porNivel) };
    if (yA === null || yB === null) return;

    let altoCelda = Math.abs(yA - yB);
    if (!altoCelda) {
      const yTop = series.priceToCoordinate(prices[prices.length - 1]);
      const yBot = series.priceToCoordinate(prices[0]);
      if (yTop !== null && yBot !== null && Math.abs(yBot - yTop) > 1) {
        altoCelda = Math.abs(yBot - yTop) / prices.length;
      }
    }
    window.__ev.p2 = { altoCelda };
    if (!altoCelda) return;

    target.useMediaCoordinateSpace(({ context: ctx, mediaSize }) => {
      const W = limiteDibujo(mediaSize.width);
      const H = mediaSize.height;

      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, W, H);
      ctx.clip();

      // ── Coordenadas de columna, con recorte ──────────────────────────
      window.__ev.p3 = { W, H, mw: mediaSize.width };
      const xs = new Float64Array(times.length);
      let nulos = 0;
      for (let c = 0; c < times.length; c++) {
        const x = timeScale.timeToCoordinate(times[c]);
        if (x === null) nulos++;
        xs[c] = x === null ? NaN : x;
      }
      window.__ev.p4 = { nulos, total: times.length, x0: xs[0],
                         xUlt: xs[times.length - 1], t0: times[0] };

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

      // --- Intensidad por apalancamiento -------------------------------
      //
      // Cada apalancamiento se normaliza contra SUS propias celdas visibles.
      // Un x100 grande para x100 sale amarillo aunque haya x25 con mas
      // notional absoluto, que es lo que corrige el problema medido: con la
      // escala global el mapa lo dominaban bandas de x25 en el borde del
      // rango (maximo global a +3,8% del precio) y el bloque de x100 cercano
      // salia azul, 17 de 48.
      //
      // La intensidad final de una celda es el MAXIMO de las intensidades
      // normalizadas de los apalancamientos que la ocupan. Maximo y no suma:
      // la pregunta es "hay algo grande aca?", y dos cosas medianas de
      // apalancamientos distintos no hacen una grande.
      const nCols = data.nCols;
      const nRows = data.nRows;
      const tGrid = new Float32Array(nRows * nCols);
      const porNivelPct = {};

      const niveles = Object.keys(data.porNivel);
      const global = src._escalaGlobal;

      // Con escala global, una sola muestra; por apalancamiento, una por nivel.
      const muestras = global
        ? { todos: [] }
        : Object.fromEntries(niveles.map((l) => [l, []]));

      const visiblesPorNivel = {};
      for (const lev of niveles) {
        const lista = [];
        for (const cel of data.porNivel[lev]) {
          const x0 = xs[cel.c0];
          if (Number.isNaN(x0)) continue;
          const xFin = cel.vivo
            ? Math.max(xs[Math.min(cel.c1, ultima)] || x0, zona.hasta)
            : xs[Math.min(cel.c1, ultima)];
          if (Number.isNaN(xFin) || xFin < 0 || x0 > W) continue;

          const yc = series.priceToCoordinate(cel.precio);
          if (yc === null) continue;
          const y = yc - altoCelda / 2;
          if (y + altoCelda < 0 || y > H) continue;

          lista.push(cel);
          (global ? muestras.todos : muestras[lev]).push(cel.v);
        }
        visiblesPorNivel[lev] = lista;
      }

      const cortes = {};
      for (const clave of Object.keys(muestras)) {
        const vals = muestras[clave];
        if (!vals.length) continue;
        vals.sort((a, b) => a - b);
        const q = (pp) => vals[Math.min(
          Math.floor(vals.length * pp), vals.length - 1)];
        const piso = q(src._umbralQ ?? 0.50);
        const techo = q(0.97);
        cortes[clave] = {
          piso,
          // Si el rango es casi plano, techo - piso tiende a cero y todo
          // saldria del mismo color; ahi manda el maximo.
          rango: Math.max(techo - piso, vals[vals.length - 1] - piso, 1),
          p50: q(0.50), p75: q(0.75), p90: q(0.90), p97: techo,
          max: vals[vals.length - 1], n: vals.length,
        };
      }

      for (const lev of niveles) {
        const corte = cortes[global ? 'todos' : lev];
        if (!corte) continue;
        porNivelPct[lev] = corte;

        for (const cel of visiblesPorNivel[lev]) {
          if (cel.v < corte.piso) continue;
          const t = Math.min(1, (cel.v - corte.piso) / corte.rango);
          const base = cel.fila * nCols;
          const hasta = Math.min(cel.c1, nCols - 1);
          for (let c = cel.c0; c <= hasta; c++) {
            if (t > tGrid[base + c]) tGrid[base + c] = t;
          }
        }
      }

      src._percentilesVisibles = global
        ? { global: cortes.todos }
        : porNivelPct;
      if (typeof window !== 'undefined') {
        window.__ev.visibles = Object.fromEntries(
          Object.keys(visiblesPorNivel).map((k) => [k, visiblesPorNivel[k].length]));
        window.__ev.cortes = cortes;
        window.__ev.xs = { x0: xs[0], xUlt: xs[xs.length - 1], W, nCols };
        let pintadas = 0;
        for (let i = 0; i < tGrid.length; i++) if (tGrid[i] > 0) pintadas++;
        window.__ev.celdasConT = pintadas;
      }

      // --- Bloques solidos, desde la grilla de intensidad --------------
      //
      // Altura COMPLETA de la celda, sin el pixel de separacion que usa el
      // mapa de cohortes: cuatro celdas contiguas tienen que leerse como un
      // bloque, no como cuatro lineas.
      const lut = construirLUT(src._opacity ?? 1);
      const alto = Math.max(altoCelda, 1.5);
      const ultimaX = Number.isNaN(xs[ultima]) ? W : xs[ultima];

      for (let f = 0; f < nRows; f++) {
        const yc = series.priceToCoordinate(data.prices[f]);
        if (yc === null) continue;
        const y = yc - altoCelda / 2;
        if (y + alto < 0 || y > H) continue;

        const base = f * nCols;
        let c = 0;
        while (c < nCols) {
          const t = tGrid[base + c];
          if (t <= 0) { c++; continue; }
          // Run-length sobre la intensidad: un bloque de 150 columnas con el
          // mismo color es UN fillRect.
          let c1 = c;
          while (c1 + 1 < nCols && tGrid[base + c1 + 1] === t) c1++;

          const x0 = xs[c];
          let x1 = c1 >= nCols - 1
            ? Math.max(ultimaX, zona.hasta)
            : xs[c1 + 1];
          if (Number.isNaN(x0)) { c = c1 + 1; continue; }
          if (Number.isNaN(x1)) x1 = Math.min(x0 + anchoCol, W);

          const xa = Math.max(x0, 0);
          const xb = Math.min(x1, W);
          if (xb > xa) {
            ctx.fillStyle = lut[(t * NIVELES) | 0];
            ctx.fillRect(xa, y, xb - xa, alto);
          }
          c = c1 + 1;
        }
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
    this._escalaGlobal = false;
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

  /**
   * `true` normaliza el color contra todas las celdas visibles juntas;
   * `false` (el default) contra las de cada apalancamiento por separado.
   */
  setEscalaGlobal(v) {
    this._escalaGlobal = !!v;
    this._requestUpdate?.();
  }

  /** Los percentiles del último frame, para mostrarlos en la UI. */
  percentiles() {
    return this._percentilesVisibles;
  }
}
