// Mapa Pro: la parte de DATOS del mapa de liquidaciones dibujado con ECharts (página aparte, /mapa-pro/).
//
// Todo lo de acá es lógica pura (sin DOM): arma, a partir de lo que ya calcula el modelo por eventos, la grilla de intensidades que se pinta, la imagen de
// esa grilla y las lecturas (zonas, acumulados, sesgo). Nada cambia el modelo ni sus cifras: es vista, igual que el resto de /mapa-avanzado/.
//
// POR QUÉ UNA GRILLA E IMAGEN Y NO RECTÁNGULOS
// --------------------------------------------
// El mapa de producción recorre las celdas y hace un fillRect por bloque en CADA cuadro (cada paso de zoom o de arrastre). Acá la intensidad de cada celda
// se calcula una sola vez por cambio de datos o de controles, se convierte en una imagen de nCols × nRows píxeles, y cada cuadro es UN drawImage escalado.
// El costo por cuadro pasa de "proporcional a la cantidad de celdas" a "proporcional a los píxeles de pantalla", que es constante.

import { percentilAbsoluto, rangosDeVelas, tocaLaVela } from './eventosPrimitive.js';
import { zonasDeLiquidez, sigueVivo } from './nivelesVivos.js';
import { suavizarFilas, suavizarColumnas, cuantizar } from './suavizarFilas.js';

// La paleta de eventosPrimitive.js (misma que usa el mapa de producción, medida contra Trading Different). Se copia y no se importa porque allá no se
// exporta y ese archivo no se toca; `mapaPro.test.mjs` verifica que los seis escalones sigan siendo los mismos que los del archivo original.
export const PALETA = [
  { hasta: 0.635, color: [12, 20, 108], alfa: 0.95 },
  { hasta: 0.76, color: [30, 84, 178], alfa: 0.92 },
  { hasta: 0.885, color: [0, 145, 145], alfa: 1.0 },
  { hasta: 0.96, color: [0, 190, 20], alfa: 1.0 },
  { hasta: 0.99, color: [230, 228, 63], alfa: 1.0 },
  { hasta: 1.01, color: [225, 64, 69], alfa: 1.0 },
];

/** Color de una celda según su percentil `q` (0–1): [r, g, b, a] con a en 0–255. */
export function colorDePercentil(q, opacidad = 1) {
  let paso = PALETA[PALETA.length - 1];
  for (const p of PALETA) {
    if (q < p.hasta) { paso = p; break; }
  }
  return [paso.color[0], paso.color[1], paso.color[2], Math.round(Math.min(1, Math.max(0, opacidad * paso.alfa)) * 255)];
}

// DEGRADÉ CONTINUO: los MISMOS colores de PALETA, interpolados (igual que el mapa principal con "Pools: Integrados"). 128 pasos.
const STOPS_CONTINUA = [
  { at: 0.0, c: [12, 20, 108], a: 0.95 },
  { at: 0.60, c: [12, 20, 108], a: 0.95 },
  { at: 0.72, c: [30, 84, 178], a: 0.93 },
  { at: 0.83, c: [0, 145, 145], a: 1 },
  { at: 0.92, c: [0, 190, 20], a: 1 },
  { at: 0.975, c: [230, 228, 63], a: 1 },
  { at: 1.0, c: [225, 64, 69], a: 1 },
];
const N_CONT = 128;
const LUT_CONTINUA = Array.from({ length: N_CONT }, (_, i) => {
  const q = i / (N_CONT - 1);
  let k = 0;
  while (k < STOPS_CONTINUA.length - 2 && q > STOPS_CONTINUA[k + 1].at) k++;
  const lo = STOPS_CONTINUA[k];
  const hi = STOPS_CONTINUA[k + 1];
  const u = Math.max(0, Math.min(1, (q - lo.at) / (hi.at - lo.at)));
  const m = (x, y) => Math.round(x + (y - x) * u);
  return { color: [m(lo.c[0], hi.c[0]), m(lo.c[1], hi.c[1]), m(lo.c[2], hi.c[2])], alfa: lo.a + (hi.a - lo.a) * u };
});

/** Color de una celda con el degradé continuo: [r, g, b, a] con a en 0–255. */
export function colorContinuo(q, opacidad = 1) {
  const p = LUT_CONTINUA[Math.max(0, Math.min(N_CONT - 1, Math.round(q * (N_CONT - 1))))];
  return [p.color[0], p.color[1], p.color[2], Math.round(Math.min(1, Math.max(0, opacidad * p.alfa)) * 255)];
}

/** Cuántos escalones tiene la paleta y desde qué percentil empieza cada uno (para la leyenda). */
export const ESCALONES = PALETA.map((p, i) => ({ desde: i === 0 ? 0 : PALETA[i - 1].hasta, color: p.color, alfa: p.alfa }));

/**
 * Valor en USD de cada celda, por apalancamiento: { x25: Float64Array(nRows * nCols), … }. Es lo que lee el tooltip ("¿cuánto hay acá?").
 * Un pool vivo ocupa su fila hasta la última columna.
 */
export function grillasDeValor(mapa) {
  const out = {};
  if (!mapa?.porNivel) return out;
  const { nRows, nCols } = mapa;
  for (const [lev, celdas] of Object.entries(mapa.porNivel)) {
    const g = new Float64Array(nRows * nCols);
    for (const cel of celdas) {
      const base = cel.fila * nCols;
      const hasta = Math.min(cel.c1, nCols - 1);
      for (let c = Math.max(0, cel.c0); c <= hasta; c++) g[base + c] += cel.v;
    }
    out[lev] = g;
  }
  return out;
}

/**
 * La grilla de intensidad (percentil 0–1 de cada celda; 0 = no se pinta), con las mismas reglas que EventosPrimitive:
 *   - escala 'abs'    el percentil contra la curva de 28 días que publica el servidor;
 *   - escala 'apal'   contra las celdas visibles de su propio apalancamiento;
 *   - escala 'global' contra todas las celdas visibles juntas;
 *   - `umbralQ`       el piso: lo que queda por debajo no se pinta;
 *   - una celda no se pinta donde la vela de esa columna (o sus vecinas, con un bucket de aire) pasó por su precio: ahí el pool ya se liquidó.
 *
 * @param {object} mapa      lo que devuelve expandirEventos (sin clusters)
 * @param {object} o
 * @param {Map<number,[number,number]>|null} o.velas  tiempo (s) -> [low, high]
 * @param {'abs'|'apal'|'global'} o.escala
 * @param {{qs:number[], v:number[]}|null} o.escalaAbs
 * @param {number} o.umbralQ
 * @param {{c0:number,c1:number,f0:number,f1:number}|null} o.vista  columnas y filas visibles (sólo importan para 'apal' y 'global'; null = todas)
 * @param {{altoPx:number,anchoPx:number}|null} o.suavizar  integra los pools entre filas y columnas vecinas (ver suavizarFilas.js) y cuantiza; null = grilla cruda
 * @returns {Float32Array} nRows * nCols
 */
export function grillaIntensidad(mapa, { velas = null, escala = 'abs', escalaAbs = null, umbralQ = 0.5, vista = null, suavizar = null } = {}) {
  const { nRows, nCols, times, bucket } = mapa;
  const t = new Float32Array(nRows * nCols);
  const mascara = suavizar ? new Uint8Array(nRows * nCols) : null;
  const niveles = Object.keys(mapa.porNivel ?? {});
  if (!niveles.length) return t;
  const cerrar = () => {
    if (suavizar) {
      suavizarFilas(t, mascara, nRows, nCols, suavizar.altoPx);
      suavizarColumnas(t, mascara, nRows, nCols, suavizar.anchoPx);
      cuantizar(t);
    }
    return t;
  };

  const rangos = rangosDeVelas(times, velas, bucket);
  const medio = bucket / 2;
  const curva = escala === 'abs' && escalaAbs?.v?.length ? escalaAbs : null;
  const global = !curva && escala === 'global';

  const visible = (cel) => {
    if (!vista) return true;
    return cel.fila >= vista.f0 && cel.fila <= vista.f1 && cel.c1 >= vista.c0 && cel.c0 <= vista.c1;
  };

  const pintar = (cel, q) => {
    const base = cel.fila * nCols;
    const hasta = Math.min(cel.c1, nCols - 1);
    for (let c = Math.max(0, cel.c0); c <= hasta; c++) {
      if (tocaLaVela(cel.precio, medio, rangos[c * 2], rangos[c * 2 + 1])) { if (mascara) mascara[base + c] = 1; continue; }
      if (q > t[base + c]) t[base + c] = q;
    }
  };

  if (curva) {
    for (const lev of niveles) {
      for (const cel of mapa.porNivel[lev]) {
        const q = percentilAbsoluto(cel.v, curva);
        if (q >= umbralQ) pintar(cel, q);
      }
    }
    return cerrar();
  }

  // 'apal' y 'global': el percentil sale de lo visible, así que primero se junta la muestra de cada grupo.
  const muestras = global ? { todos: [] } : Object.fromEntries(niveles.map((l) => [l, []]));
  for (const lev of niveles) {
    for (const cel of mapa.porNivel[lev]) {
      if (visible(cel)) (global ? muestras.todos : muestras[lev]).push(cel.v);
    }
  }
  const ordenadas = {};
  for (const [clave, vals] of Object.entries(muestras)) ordenadas[clave] = Float64Array.from(vals).sort();

  for (const lev of niveles) {
    const orden = ordenadas[global ? 'todos' : lev];
    const n = orden.length;
    if (!n) continue;
    const piso = orden[Math.min(Math.floor(n * umbralQ), n - 1)];
    for (const cel of mapa.porNivel[lev]) {
      if (cel.v < piso) continue;
      // Si la celda no se ve, su percentil no importa: se calcula igual contra la muestra visible (búsqueda binaria), como en producción.
      let lo = 0;
      let hi = n;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (orden[mid] < cel.v) lo = mid + 1; else hi = mid;
      }
      pintar(cel, lo / n);
    }
  }
  return cerrar();
}

/**
 * La grilla de intensidad como imagen RGBA de nCols × nRows. La fila 0 de la imagen es el PRECIO MÁS ALTO (como se lee en pantalla); la de la grilla es el más bajo.
 */
export function imagenDeGrilla(t, nRows, nCols, opacidad = 1, continuo = false) {
  const data = new Uint8ClampedArray(nRows * nCols * 4);
  for (let f = 0; f < nRows; f++) {
    const filaImg = nRows - 1 - f;
    for (let c = 0; c < nCols; c++) {
      const q = t[f * nCols + c];
      if (q <= 0) continue;
      const [r, g, b, a] = continuo ? colorContinuo(q, opacidad) : colorDePercentil(q, opacidad);
      const k = (filaImg * nCols + c) * 4;
      data[k] = r; data[k + 1] = g; data[k + 2] = b; data[k + 3] = a;
    }
  }
  return { data, width: nCols, height: nRows };
}

/** Columnas y filas del mapa que caen dentro de un rango visible de eje (índices de eje y precios), con un margen de una celda. */
export function vistaDeRango(mapa, idxCol0, idxMin, idxMax, pMin, pMax) {
  const { nCols, nRows, prices, bucket } = mapa;
  const c0 = Math.max(0, Math.floor(idxMin - idxCol0) - 1);
  const c1 = Math.min(nCols - 1, Math.ceil(idxMax - idxCol0) + 1);
  const base = prices[0] - bucket / 2;
  const f0 = Math.max(0, Math.floor((pMin - base) / bucket) - 1);
  const f1 = Math.min(nRows - 1, Math.ceil((pMax - base) / bucket) + 1);
  return { c0, c1, f0, f1 };
}

// ───────────── lecturas ─────────────

/** Los niveles del perfil como filas {precio, lado, valor, porTier} (lo que esperan las funciones de zonas). */
export function filasDePerfil(perfil) {
  return (perfil?.niveles ?? []).map((n) => ({ precio: n.precio, lado: n.lado, valor: n.total, porTier: n.porTier }));
}

/**
 * Qué dice el mapa HOY, para la columna de lecturas: cuánta liquidez hay a cada distancia, de qué lado pesa más y cuáles son las zonas más grandes.
 * Todo contra el precio dado (el vivo, si se lo pasa; si no, el del render) y sólo con lo que sigue vivo: un long sólo existe por debajo del precio y un short por encima.
 */
export function lecturasDe(perfil, precio = perfil?.precio, { banda = 0.1, ancho = 0.004, zonasPorLado = 4 } = {}) {
  if (!perfil?.niveles?.length || !(precio > 0)) return null;
  const filas = filasDePerfil(perfil);

  const distancias = [0.01, 0.02, 0.05, 0.1].map((d) => {
    let arriba = 0;
    let abajo = 0;
    for (const n of filas) {
      if (!sigueVivo(n, precio) || !(n.valor > 0)) continue;
      if (Math.abs(n.precio - precio) / precio > d) continue;
      if (n.lado === 'short') arriba += n.valor; else abajo += n.valor;
    }
    return { pct: d * 100, arriba, abajo, total: arriba + abajo };
  });

  const zonas = zonasDeLiquidez(filas, precio, { banda, ancho }).map((z) => ({ ...z, distPct: (z.borde / precio - 1) * 100 }));
  const mayor = zonas.reduce((m, z) => (z.notional > m ? z.notional : m), 0);
  const porLado = (lado) => zonas.filter((z) => z.lado === lado).sort((a, b) => b.notional - a.notional).slice(0, zonasPorLado)
    .map((z) => ({ ...z, fraccionDelMayor: mayor > 0 ? z.notional / mayor : 0 }));

  const d5 = distancias[2];
  const sesgo = d5.total > 0 ? (d5.arriba - d5.abajo) / d5.total : 0;       // >0: más combustible arriba (shorts) que abajo (longs)
  return {
    precio, distancias, sesgo,
    zonasArriba: porLado('short').sort((a, b) => a.distPct - b.distPct),
    zonasAbajo: porLado('long').sort((a, b) => b.distPct - a.distPct),
    mayorZona: zonas.length ? zonas.reduce((m, z) => (z.notional > m.notional ? z : m)) : null,
  };
}

/**
 * Lo que hay en una celda (columna, fila): por apalancamiento y total. `valores` es lo que devuelve grillasDeValor.
 * @returns {{total:number, porTier:Object<string,number>}|null}
 */
export function lecturaDeCelda(valores, nCols, col, fila) {
  if (col < 0 || fila < 0) return null;
  const porTier = {};
  let total = 0;
  for (const [lev, g] of Object.entries(valores ?? {})) {
    const v = g[fila * nCols + col];
    if (v > 0) { porTier[lev] = v; total += v; }
  }
  return total > 0 ? { total, porTier } : null;
}

/** 1.234.567 → "1,23M" (misma notación que el resto de la app). */
export function fmtM(v) {
  if (!Number.isFinite(v)) return '—';
  const a = Math.abs(v);
  if (a >= 1e9) return `${(v / 1e9).toFixed(2).replace('.', ',')}B`;
  if (a >= 1e6) return `${(v / 1e6).toFixed(a >= 1e7 ? 1 : 2).replace('.', ',')}M`;
  if (a >= 1e3) return `${(v / 1e3).toFixed(0)}k`;
  return v.toFixed(0);
}

/** El precio con los decimales justos para su magnitud y miles con coma (para los textos: tooltip y panel de lecturas). */
export function fmtPrecio(p) {
  if (!Number.isFinite(p)) return '—';
  const d = p >= 1000 ? 1 : p >= 10 ? 2 : p >= 1 ? 3 : 4;
  return p.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
}

/** El precio como lo rotula el eje del mapa principal: sin separador de miles y con dos decimales (más si el precio es chico). Ej.: 82600.00 */
export function fmtPrecioEje(p) {
  if (!Number.isFinite(p)) return '—';
  const d = p >= 100 ? 2 : p >= 1 ? 4 : 6;
  return p.toFixed(d);
}

// ───────────── escalas del gráfico ─────────────

/** Rango vertical por timeframe, como fracción del precio: LOS MISMOS que el mapa principal (RANGO_VISTA de LiquidationChart.jsx). */
export const RANGO_VISTA = { '5m': 0.015, '15m': 0.03, '1h': 0.15, '4h': 0.15 };

/** Casilleros que se dejan a la derecha de la última vela al encuadrar (el mapa principal usa `candles.length + 28`). */
export const CASILLEROS_DERECHA = 28;

/**
 * Alcance vertical como en el mapa principal: automático = el de cada temporalidad; amplio = ±10 % (±25 % si los datos llegan mucho más lejos);
 * máximo = hasta donde llegan los datos (`rango_pct` del JSON).
 */
export function rangoVertical(tf, alcance = 'auto', rangoDatos = 0.2) {
  if (alcance === 'maximo') return rangoDatos;
  if (alcance === 'amplio') return rangoDatos > 0.3 ? 0.25 : 0.1;
  return RANGO_VISTA[tf] ?? 0.05;
}

/** Segundos por vela. */
export const SEG_TF = { '5m': 300, '15m': 900, '1h': 3600, '4h': 14400 };

/**
 * Alinea las columnas del mapa con las velas. Devuelve `idx0`: el índice de la vela que corresponde a la columna 0, o -1 si el mapa no cae sobre las velas.
 * Si falta alguna vela en el medio (hueco del exchange) las columnas ya no son contiguas en el eje y el dibujo no se alinea: se avisa con `contiguo: false`.
 */
export function alinearConVelas(times, velas) {
  const pos = new Map(velas.map((v, i) => [v.time, i]));
  const idx0 = pos.has(times[0]) ? pos.get(times[0]) : -1;
  if (idx0 < 0) return { idx0: -1, contiguo: false, cubiertas: 0 };
  let cubiertas = 0;
  let contiguo = true;
  for (let c = 0; c < times.length; c++) {
    const i = pos.get(times[c]);
    if (i === undefined) { contiguo = false; continue; }
    if (i !== idx0 + c) contiguo = false;
    cubiertas++;
  }
  return { idx0, contiguo, cubiertas };
}

/**
 * Cada cuántas velas va una marca del eje de tiempo (y una línea de la grilla): el menor paso "redondo" que deja al menos `minPx` entre marcas.
 * Con velas de 5 min da 12 (cada hora), con 1 h da 6 o 12, con 4 h da 6 (cada día), etc.
 */
export function pasoDeMarcas(dxPx, minPx = 80) {
  const opciones = [1, 2, 3, 4, 6, 8, 12, 24, 48, 96, 192];
  if (!(dxPx > 0)) return opciones[opciones.length - 1];
  return opciones.find((k) => k * dxPx >= minPx) ?? opciones[opciones.length - 1];
}

/** ¿Esta vela lleva marca? Las marcas caen en múltiplos del paso (a las horas en punto, a medianoche...), no en "una de cada N desde la primera". */
export const esMarca = (tiempoSeg, k, pasoSeg) => Math.round(tiempoSeg / pasoSeg) % k === 0;

/**
 * Aplica un precio en vivo a la lista de velas, como hace el mapa principal: el tick extiende la última vela (máximo, mínimo y cierre) y, si el precio ya está
 * en un período nuevo, abre una vela. Devuelve la MISMA lista si no cambia nada (para no volver a dibujar sin motivo) y una lista nueva si cambió.
 *
 * El archivo de velas de la VM suele ir uno o dos períodos atrasado. Los períodos que falten entre su última vela y el de ahora se rellenan con velas planas al
 * último cierre, para que el eje de velas (un casillero por período) siga siendo contiguo; cuando el archivo se actualiza, las velas reales las reemplazan.
 * Si el atraso es de más de `maxHueco` períodos no se inventa nada: el archivo está demasiado viejo para que un precio en vivo tenga sentido sobre él.
 */
export function aplicarTick(velas, precio, ahoraSeg, pasoSeg, { maxHueco = 6 } = {}) {
  if (!velas?.length || !(precio > 0) || !(pasoSeg > 0)) return velas;
  const inicio = Math.floor(ahoraSeg / pasoSeg) * pasoSeg;
  const ult = velas[velas.length - 1];
  if (inicio < ult.time) return velas;                                  // reloj del navegador atrasado respecto de las velas: no tocar
  if (inicio === ult.time) {
    const next = { ...ult, high: Math.max(ult.high, precio), low: Math.min(ult.low, precio), close: precio };
    if (next.high === ult.high && next.low === ult.low && next.close === ult.close) return velas;
    return [...velas.slice(0, -1), next];
  }
  const faltan = Math.round((inicio - ult.time) / pasoSeg) - 1;         // períodos enteros entre la última vela y la actual
  if (faltan > maxHueco) return velas;
  const relleno = [];
  for (let k = 1; k <= faltan; k++) relleno.push({ time: ult.time + k * pasoSeg, open: ult.close, high: ult.close, low: ult.close, close: ult.close, sintetica: true });
  const apertura = faltan > 0 ? ult.close : ult.close;
  return [...velas, ...relleno, { time: inicio, open: apertura, high: Math.max(apertura, precio), low: Math.min(apertura, precio), close: precio }];
}

/**
 * Lo único de las velas que cambia el MAPA DE CALOR: cuántas hay, desde cuándo y el período, mínimo y máximo de las últimas. El cierre no cuenta: con el precio en
 * vivo la lista de velas cambia en cada tick, pero el calor sólo tiene que rehacerse cuando una vela mata (o deja de matar) algún pool, o sea cuando cambia su rango.
 */
export function firmaDeRango(velas) {
  const n = velas?.length ?? 0;
  const cola = (velas ?? []).slice(-4).map((v) => `${v.time}:${v.low}:${v.high}`).join('|');
  return `${n}|${velas?.[0]?.time}|${cola}`;
}

/**
 * Cuántos casilleros dejar a la derecha de la última vela para que el perfil lateral (de `carrilPx` de ancho) quede DESPUÉS de la última vela, con `separacion`
 * casilleros de aire (el mapa principal hace lo mismo con `offsetDerechoSugerido`). Depende del propio resultado (más casilleros achican cada casillero), por eso se
 * despeja: derecha·ancho/(m+derecha) = carril + separación·ancho/(m+derecha), con `m` las columnas visibles hasta la última vela.
 */
export function casillerosDerecha(anchoPx, columnasHastaUltima, carrilPx, separacion = 8, porDefecto = 28) {
  if (!(anchoPx > carrilPx + 100) || !(columnasHastaUltima > 0)) return porDefecto;
  return Math.ceil((carrilPx * columnasHastaUltima + separacion * anchoPx) / (anchoPx - carrilPx));
}

/**
 * El "ancho de panel" que hay que decirle a la primitiva de dibujos del mapa principal para que sus dibujos lleguen hasta el BORDE del gráfico y no se corten donde
 * empieza el perfil: esa primitiva corta en `inicio del carril = ancho - carril(ancho)`, así que se le da un ancho tal que ese inicio caiga justo en el borde.
 * `carril(ancho)` es la función de layoutDerecha.js, que se pasa como parámetro para no acoplar este módulo a ella.
 */
export function anchoParaDibujosAlBorde(plotW, carril) {
  let w = plotW + carril(plotW).ancho;
  for (let i = 0; i < 8; i++) w = plotW + carril(w).ancho;
  return w;
}

/**
 * Escala un rango [lo, hi] alrededor de su CENTRO por un factor (>1 amplía, <1 achica) respetando un ancho mínimo y uno máximo. Es lo que hace arrastrar o usar
 * la rueda sobre un eje: el centro de la vista no se mueve y sólo cambia cuánto se ve. Si el rango ya está fuera de los topes, se lleva al tope más cercano.
 */
export function escalarRango(lo, hi, factor, { minAncho = 0, maxAncho = Infinity } = {}) {
  if (![lo, hi, factor].every(Number.isFinite) || !(factor > 0) || !(hi > lo)) return { lo, hi };
  const centro = (lo + hi) / 2;
  const ancho = Math.min(maxAncho, Math.max(minAncho, (hi - lo) * factor));
  return { lo: centro - ancho / 2, hi: centro + ancho / 2 };
}

/**
 * Prolonga los pools VIVOS con las velas que llegaron después del último cálculo del modelo.
 *
 * El modelo publica el mapa hasta su última columna (cada ~5 min); las velas siguen avanzando y, sin esto, los pools se quedan "atrás" hasta el próximo cálculo.
 * Un pool que seguía vivo en la última columna sigue vivo mientras el precio no lo toque: se lo extiende columna por columna y se lo corta en la primera vela cuyo
 * rango (mínimo–máximo) pasa por su banda de precio (la misma regla `tocaLaVela` que apaga las celdas bajo las velas). Lo que NO hace: crear pools nuevos ni
 * sumar o restar liquidez — eso sólo lo sabe el modelo y llega en su próximo cálculo.
 *
 * Sólo cuenta como "posterior" una vela que continúa sin huecos desde la última columna (período exacto): si faltan velas, no se inventa nada.
 * No muta el mapa original; si no hay nada que extender devuelve el mismo objeto.
 * @param {object} mapa   lo que devuelve expandirEventos
 * @param {{time:number,low:number,high:number}[]} velas  ordenadas por tiempo
 */
export function extenderVivos(mapa, velas) {
  if (!mapa?.times?.length || !velas?.length || mapa.times.length < 2) return mapa;
  const ultima = mapa.times[mapa.times.length - 1];
  const paso = mapa.times[1] - mapa.times[0];
  if (!(paso > 0)) return mapa;
  const posteriores = [];
  for (const v of velas) {
    if (v.time <= ultima) continue;
    if (v.time !== ultima + (posteriores.length + 1) * paso) break;
    posteriores.push(v);
  }
  const extra = posteriores.length;
  if (!extra) return mapa;

  const nCols = mapa.nCols + extra;
  const medio = mapa.bucket / 2;
  const porNivel = {};
  for (const [lev, celdas] of Object.entries(mapa.porNivel ?? {})) {
    porNivel[lev] = celdas.map((cel) => {
      if (cel.c1 < mapa.nCols - 1) return cel;                          // ya murió dentro del modelo
      let fin = nCols - 1;
      for (let k = 0; k < extra; k++) {
        if (tocaLaVela(cel.precio, medio, posteriores[k].low, posteriores[k].high)) { fin = mapa.nCols - 1 + k; break; }   // la vela que la toca la mata: llega hasta la columna anterior
      }
      // si la primera vela posterior ya la toca, el pool termina donde terminaba (no se extiende)
      return { ...cel, c1: fin, vivo: fin === nCols - 1 };
    });
  }
  const times = [...mapa.times];
  for (let k = 1; k <= extra; k++) times.push(ultima + k * paso);
  return { ...mapa, nCols, times, porNivel, hasta: times[times.length - 1], extendidoEn: extra };
}
