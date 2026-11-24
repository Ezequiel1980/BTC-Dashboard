// Mapa Pro: las funciones que PINTAN en canvas (mapa de calor como imagen, perfil lateral y niveles clave).
// Reciben una transformación `tr` ya medida sobre el gráfico de ECharts, así que no dependen de él: se pueden probar con un canvas falso.
//
//   tr = { x0, dx, y0, dy, plot: { x, y, w, h } }
//     xPix(indiceDeEje) = x0 + indiceDeEje * dx          (eje de velas: una unidad por vela)
//     yPix(precio)      = y0 + precio * dy               (dy < 0: arriba = más caro)
//
// Los colores de las barras, curvas y el ancho del carril son los de producción (perfilEventos.js, layoutDerecha.js).

import { carrilPerfil } from './layoutDerecha.js';
import { colorDePercentil, fmtM, fmtPrecio } from './mapaPro.js';

export const xPix = (tr, i) => tr.x0 + i * tr.dx;
export const yPix = (tr, p) => tr.y0 + p * tr.dy;

const RAYA_COLUMNA = 'rgba(0,0,0,0.55)';
const COLOR_TIER = { x10: '#e9d5ff', x25: '#c084fc', x50: '#a855f7', x100: '#7e22ce' };
const ORDEN_TIER = ['x10', 'x25', 'x50', 'x100'];
const COLOR_ACUM_ARRIBA = 'rgb(239,68,68)';
const COLOR_ACUM_ABAJO = 'rgb(34,197,94)';
const RATIO_BARRA_MAX = 0.9;
const MIN_ALTO_BARRA = 1.5;

/**
 * El mapa de calor: UN drawImage de la imagen de la grilla, recortada a lo visible y escalada con vecino más cercano (bordes nítidos) — o suavizada si las celdas
 * son más chicas que un píxel, donde promediar es lo correcto.
 *
 * Cada columna c ocupa de la vela (idx0 + c) a la siguiente, igual que en el mapa de producción (de centro de vela a centro de la próxima). La última columna
 * no se dibuja (queda de ancho cero): lo que está a la derecha de la última vela es del perfil.
 *
 * @param {CanvasRenderingContext2D} ctx
 * @param {CanvasImageSource} imagen  nCols × nRows, fila 0 = precio más alto
 * @param {{nCols:number, nRows:number, prices:number[], bucket:number, idx0:number}} g
 * @returns {{columnas:number, filas:number}} lo que se dibujó (para el HUD)
 */
export function dibujarCalor(ctx, imagen, g, tr, { dpr = 1, rayas = true } = {}) {
  const { nCols, nRows, prices, bucket, idx0 } = g;
  const { plot } = tr;
  if (!imagen || !nCols || !nRows || !(tr.dx > 0)) return { columnas: 0, filas: 0 };

  // Columnas visibles: la columna c ocupa [x(idx0+c), x(idx0+c+1)].
  const cA = Math.max(0, Math.floor((plot.x - xPix(tr, idx0)) / tr.dx));
  const cB = Math.min(nCols - 2, Math.ceil((plot.x + plot.w - xPix(tr, idx0)) / tr.dx) - 1);
  // Filas visibles (de arriba hacia abajo en la imagen): la fila de grilla f cubre [prices[f] - b/2, prices[f] + b/2].
  const base = prices[0] - bucket / 2;
  const pArriba = (plot.y - tr.y0) / tr.dy;                    // precio en el borde superior del área
  const pAbajo = (plot.y + plot.h - tr.y0) / tr.dy;
  const fAlta = Math.min(nRows - 1, Math.ceil((pArriba - base) / bucket) - 1);
  const fBaja = Math.max(0, Math.floor((pAbajo - base) / bucket));
  if (cB < cA || fAlta < fBaja) return { columnas: 0, filas: 0 };

  const sx = cA;
  const sw = cB - cA + 1;
  const sy = nRows - 1 - fAlta;                                // fila de imagen de la más cara visible
  const sh = fAlta - fBaja + 1;

  const dxCol = tr.dx;
  const altoFila = Math.abs(bucket * tr.dy);
  let dx0 = xPix(tr, idx0 + cA);
  let dx1 = xPix(tr, idx0 + cB + 1);
  let dy0 = yPix(tr, prices[fAlta] + bucket / 2);
  let dy1 = yPix(tr, prices[fBaja] - bucket / 2);
  // Nitidez: con celdas de 2 px o más, los bordes se redondean al píxel físico (si no, cada fila se mezcla con la vecina).
  if (dxCol >= 2) { dx0 = Math.round(dx0 * dpr) / dpr; dx1 = Math.round(dx1 * dpr) / dpr; }
  if (altoFila >= 2) { dy0 = Math.round(dy0 * dpr) / dpr; dy1 = Math.round(dy1 * dpr) / dpr; }

  ctx.save();
  ctx.beginPath();
  ctx.rect(plot.x, plot.y, plot.w, plot.h);
  ctx.clip();
  ctx.imageSmoothingEnabled = dxCol < 1 || altoFila < 1;
  ctx.drawImage(imagen, sx, sy, sw, sh, dx0, dy0, dx1 - dx0, dy1 - dy0);

  // La trama vertical: una línea oscura de 1 px en el borde de cada columna, sólo si hay lugar (>= 3 px por columna).
  if (rayas && dxCol >= 3) {
    ctx.fillStyle = RAYA_COLUMNA;
    for (let c = cA; c <= cB + 1; c++) {
      const x = Math.round(xPix(tr, idx0 + c) * dpr) / dpr;
      ctx.fillRect(x, dy0, 1 / dpr, dy1 - dy0);
    }
  }
  ctx.restore();
  return { columnas: sw, filas: sh };
}

/**
 * El perfil lateral: barras apiladas por apalancamiento (opacas, violeta) y las dos curvas de acumulado, pegado al borde derecho del área del gráfico.
 * @param {object} perfil  lo que devuelve perfilDesde
 * @returns {Array} las cajas dibujadas (para el tooltip)
 */
export function dibujarPerfil(ctx, perfil, tr) {
  const { plot } = tr;
  if (!perfil?.niveles?.length) return [];
  const carril = carrilPerfil(plot.w);
  const xAncla = plot.x + plot.w;
  const anchoBarras = carril.ancho * RATIO_BARRA_MAX;
  const bucket = perfil.bucket;

  ctx.save();
  ctx.beginPath();
  ctx.rect(plot.x, plot.y, plot.w, plot.h);
  ctx.clip();

  const visibles = [];
  let maxNivel = 0;
  for (const n of perfil.niveles) {
    const yTop = yPix(tr, n.precio + bucket / 2);
    const yBot = yPix(tr, n.precio - bucket / 2);
    const alto = Math.max(yBot - yTop, MIN_ALTO_BARRA);
    if (yTop + alto < plot.y || yTop > plot.y + plot.h) continue;
    visibles.push({ n, yTop, alto });
    if (n.total > maxNivel) maxNivel = n.total;
  }
  const cajas = [];
  if (maxNivel > 0) {
    for (const { n, yTop, alto } of visibles) {
      const largo = (n.total / maxNivel) * anchoBarras;
      let x = xAncla;
      for (const tier of ORDEN_TIER) {
        const v = n.porTier?.[tier];
        if (!v) continue;
        const w = largo * (v / n.total);
        if (w < 0.3) continue;
        ctx.fillStyle = COLOR_TIER[tier];
        ctx.fillRect(x - w, yTop, w, alto);
        x -= w;
      }
      cajas.push({ y0: yTop, y1: yTop + alto, precio: n.precio, total: n.total, porTier: n.porTier, lado: n.lado });
    }
  }

  // Curvas acumuladas: escala = el mayor acumulado DENTRO de la vista (si no, quedan aplastadas contra el borde).
  const curva = (lista, color) => {
    const puntos = [];
    let max = 0;
    for (const p of lista ?? []) {
      const y = yPix(tr, p.precio);
      if (y < plot.y - 5 || y > plot.y + plot.h + 5) continue;
      puntos.push({ y, a: p.acumulado });
      if (p.acumulado > max) max = p.acumulado;
    }
    if (puntos.length < 2 || max <= 0) return;
    ctx.beginPath();
    puntos.forEach((p, i) => {
      const x = xAncla - (p.a / max) * carril.ancho;
      if (i === 0) ctx.moveTo(x, p.y); else ctx.lineTo(x, p.y);
    });
    ctx.lineJoin = 'round';
    ctx.strokeStyle = 'rgba(8,10,16,0.75)';
    ctx.lineWidth = 3.5;
    ctx.stroke();
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.5;
    ctx.stroke();
  };
  curva(perfil.acumulados?.short, COLOR_ACUM_ARRIBA);
  curva(perfil.acumulados?.long, COLOR_ACUM_ABAJO);
  ctx.restore();
  return cajas;
}

const TEMA = { grilla: '#1e222d', texto: '#8b90a3', spot: '#5b8def', sube: '#26a69a', baja: '#ef5350', nivel: '#9ca3af' };
const FUENTE = '11px "JetBrains Mono", ui-monospace, monospace';

/**
 * La grilla del gráfico (líneas finas horizontales por precio y verticales por tiempo). Se pinta DEBAJO del mapa de calor: las celdas la tapan, como en el mapa
 * principal. `yTicks` son precios y `xTicks` índices de eje de vela.
 */
export function dibujarGrilla(ctx, tr, { yTicks = [], xTicks = [] } = {}) {
  const { plot } = tr;
  ctx.save();
  ctx.strokeStyle = TEMA.grilla;
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (const p of yTicks) {
    const y = Math.round(yPix(tr, p)) + 0.5;
    if (y < plot.y || y > plot.y + plot.h) continue;
    ctx.moveTo(plot.x, y);
    ctx.lineTo(plot.x + plot.w, y);
  }
  for (const i of xTicks) {
    const x = Math.round(xPix(tr, i)) + 0.5;
    if (x < plot.x || x > plot.x + plot.w) continue;
    ctx.moveTo(x, plot.y);
    ctx.lineTo(x, plot.y + plot.h);
  }
  ctx.stroke();
  ctx.restore();
}

/** Una etiqueta de precio pegada al eje derecho (el rectángulo de color con el número). */
function etiquetaEje(ctx, tr, y, texto, fondo, colorTexto, margenDer) {
  const { plot } = tr;
  ctx.font = FUENTE;
  ctx.textBaseline = 'middle';
  ctx.textAlign = 'left';
  const w = Math.max(margenDer - 4, ctx.measureText(texto).width + 10);
  ctx.fillStyle = fondo;
  ctx.fillRect(plot.x + plot.w, y - 9, w, 18);
  ctx.fillStyle = colorTexto;
  ctx.fillText(texto, plot.x + plot.w + 5, y);
}

/**
 * Lo que el mapa principal dibuja con las líneas de precio de la serie: los pools más grandes (línea punteada gris con su cifra en el eje), el spot (línea
 * punteada azul, etiqueta "spot" dentro del gráfico y el precio en el eje) y la etiqueta del último precio (verde o roja según la vela).
 * @param {{precio:number,total:number}[]} niveles  ya elegidos (nivelesClave con n:2, porLado:1 como en producción)
 * @param {(n:number)=>string} fmtTotal  formato de la cifra de cada nivel
 * @param {(p:number)=>string} fmtP      formato del precio
 */
export function dibujarNiveles(ctx, niveles, spot, ultimaVela, tr, { fmtTotal = String, fmtP = String, margenDer = 74 } = {}) {
  const { plot } = tr;
  const dentro = (y) => y >= plot.y && y <= plot.y + plot.h;
  ctx.save();
  ctx.beginPath();
  ctx.rect(plot.x, plot.y, plot.w + margenDer, plot.h + 30);
  ctx.clip();
  const linea = (y, color) => {
    ctx.save();
    ctx.beginPath();
    ctx.rect(plot.x, plot.y, plot.w, plot.h);
    ctx.clip();
    ctx.setLineDash([1, 3]);
    ctx.strokeStyle = color;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(plot.x, y);
    ctx.lineTo(plot.x + plot.w, y);
    ctx.stroke();
    ctx.restore();
  };
  for (const nv of niveles ?? []) {
    const y = Math.round(yPix(tr, nv.precio)) + 0.5;
    if (!dentro(y)) continue;
    linea(y, TEMA.nivel);
    etiquetaEje(ctx, tr, y, fmtTotal(nv.total), TEMA.nivel, '#0b0e14', margenDer);
  }
  if (Number.isFinite(spot)) {
    const y = Math.round(yPix(tr, spot)) + 0.5;
    if (dentro(y)) {
      linea(y, TEMA.spot);
      etiquetaEje(ctx, tr, y, fmtP(spot), TEMA.spot, '#06101f', margenDer);
      ctx.font = FUENTE;
      const w = ctx.measureText('spot').width + 10;
      ctx.fillStyle = TEMA.spot;
      ctx.fillRect(plot.x + plot.w - w, y - 9, w, 18);
      ctx.fillStyle = '#06101f';
      ctx.textAlign = 'left';
      ctx.fillText('spot', plot.x + plot.w - w + 5, y);
    }
  }
  if (ultimaVela && Number.isFinite(ultimaVela.close)) {
    const y = Math.round(yPix(tr, ultimaVela.close)) + 0.5;
    if (dentro(y)) etiquetaEje(ctx, tr, y, fmtP(ultimaVela.close), ultimaVela.close >= ultimaVela.open ? TEMA.sube : TEMA.baja, '#04141a', margenDer);
  }
  ctx.restore();
}

/**
 * El MISMO mapa de calor pintado como lo hace hoy el mapa principal: un fillRect por bloque de columnas contiguas con la misma intensidad, recorriendo la grilla
 * entera en cada cuadro (con el color armado como texto, como en EventosPrimitive). Existe sólo para MEDIR las dos técnicas con los mismos datos
 * (selector "Dibujo del calor" de la página); el modo normal es `dibujarCalor`.
 */
export function dibujarCalorRectangulos(ctx, t, g, tr, { opacidad = 1, dpr = 1 } = {}) {
  const { nCols, nRows, prices, bucket, idx0 } = g;
  const { plot } = tr;
  if (!t || !(tr.dx > 0)) return { columnas: 0, filas: 0 };
  const xs = new Float64Array(nCols + 1);
  for (let c = 0; c <= nCols; c++) xs[c] = xPix(tr, idx0 + c);
  const afilarX = tr.dx >= 3;
  let bloques = 0;
  ctx.save();
  ctx.beginPath();
  ctx.rect(plot.x, plot.y, plot.w, plot.h);
  ctx.clip();
  for (let f = 0; f < nRows; f++) {
    let ya = yPix(tr, prices[f] + bucket / 2);
    let yb = yPix(tr, prices[f] - bucket / 2);
    if (yb - ya >= 2) { ya = Math.round(ya); yb = Math.round(yb); }
    if (yb < plot.y || ya > plot.y + plot.h) continue;
    const alto = Math.max(yb - ya, 0.75);
    const base = f * nCols;
    let c = 0;
    while (c < nCols - 1) {
      const q = t[base + c];
      if (q <= 0) { c++; continue; }
      let c1 = c;
      while (c1 + 1 < nCols - 1 && t[base + c1 + 1] === q) c1++;
      let xa = xs[c];
      let xb = xs[c1 + 1];
      if (xb >= plot.x && xa <= plot.x + plot.w) {
        xa = Math.max(xa, plot.x);
        xb = Math.min(xb, plot.x + plot.w);
        if (afilarX) { xa = Math.round(xa); xb = Math.round(xb); }
        if (xb > xa) {
          const [r, gg, b, a] = colorDePercentil(q, opacidad);
          ctx.fillStyle = `rgba(${r},${gg},${b},${(a / 255).toFixed(3)})`;
          ctx.fillRect(xa, ya, xb - xa, alto);
          bloques++;
        }
      }
      c = c1 + 1;
    }
  }
  if (afilarX) {
    ctx.fillStyle = RAYA_COLUMNA;
    for (let c = 0; c <= nCols; c++) {
      const x = xs[c];
      if (x < plot.x || x > plot.x + plot.w) continue;
      ctx.fillRect(Math.round(x), plot.y, 1, plot.h);
    }
  }
  ctx.restore();
  return { columnas: bloques, filas: nRows };
}
