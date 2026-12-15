// Una fila por ballena, al estilo de la tabla de wallets de las cohortes de HyperTracker, pero calculada con NUESTROS datos
// (/muestra-posiciones o /positions del tracker): equity, sesgo, exposición, PnL no realizado, liquidación más cercana y
// PnL histórico. Funciones puras, sin React ni fetch.

import { precioMarca } from './perfilHyperliquid.js';

const fin = (x) => typeof x === 'number' && Number.isFinite(x);

/** Precio de marca estimado por activo (entrada + PnL/tamaño, mediana entre las posiciones de la muestra). */
export function marcasPorActivo(wallets) {
  const por = new Map();
  for (const w of wallets ?? []) {
    for (const p of w.positions ?? []) {
      if (!por.has(p.coin)) por.set(p.coin, []);
      por.get(p.coin).push(p);
    }
  }
  const out = {};
  for (const [coin, ps] of por) {
    const m = precioMarca(ps);
    if (m) out[coin] = m;
  }
  return out;
}

/** Etiqueta del sesgo según el % del dinero abierto que está largo. Siempre se muestra junto al número. */
export function etiquetaSesgo(pctLargo) {
  if (!fin(pctLargo)) return '—';
  if (pctLargo >= 80) return 'muy largo';
  if (pctLargo >= 60) return 'largo';
  if (pctLargo > 40) return 'parejo';
  if (pctLargo > 20) return 'corto';
  return 'muy corto';
}

/** Flecha de la escala de sesgo (1 a 2 niveles): sube = largo, baja = corto, raya = parejo. Siempre va con la etiqueta de texto. */
export function flechaSesgo(etiqueta) {
  return { 'muy largo': '↗↗', largo: '↗', parejo: '—', corto: '↘', 'muy corto': '↘↘' }[etiqueta] ?? '';
}

/**
 * La posición más cerca de liquidarse: distancia al precio de liquidación como fracción del precio de marca estimado.
 * Una posición sin precio de liquidación informado o sin marca del activo no cuenta. Si la marca estimada ya cruzó la
 * liquidación (la estimación no es exacta) la distancia queda en 0.
 */
export function liqMasCercana(positions, marcas) {
  let mejor = null;
  for (const p of positions ?? []) {
    const mark = marcas?.[p.coin];
    if (!fin(p.liquidation_px) || !(p.liquidation_px > 0) || !fin(mark) || !(mark > 0)) continue;
    const lado = p.szi >= 0 ? 'largo' : 'corto';
    const dist = Math.max(0, lado === 'largo' ? (mark - p.liquidation_px) / mark : (p.liquidation_px - mark) / mark);
    if (!mejor || dist < mejor.dist) mejor = { coin: p.coin, lado, dist, liq: p.liquidation_px };
  }
  return mejor;
}

/** La fila lista para mostrar. */
export function filaBallena(w, marcas) {
  const largo = w.long_usd || 0;
  const corto = w.short_usd || 0;
  const abierto = largo + corto;
  const equity = fin(w.perps_account_value) ? w.perps_account_value : null;
  const pctLargo = abierto > 0 ? (largo / abierto) * 100 : null;
  let mayor = null;
  for (const p of w.positions ?? []) {
    const usd = p.position_value_usd || 0;
    if (!mayor || usd > mayor.usd) mayor = { coin: p.coin, lado: p.szi >= 0 ? 'largo' : 'corto', usd };
  }
  return {
    wallet: w.wallet,
    carry: w.book_style === 'carry',
    origen: w.origen ?? null,
    equity,
    abierto,
    largo,
    corto,
    pctLargo,
    sesgo: etiquetaSesgo(pctLargo),
    exposicion: equity > 0 ? abierto / equity : null,
    upnl: fin(w.unrealized_pnl) ? w.unrealized_pnl : null,
    liq: liqMasCercana(w.positions, marcas),
    pnlHistorico: fin(w.pnl_alltime) ? w.pnl_alltime : null,
    mayor,
    nPosiciones: w.n_positions ?? (w.positions ?? []).length,
    positions: w.positions ?? [],
  };
}

/** Valor por el que se ordena cada columna. */
const VALOR = {
  equity: (f) => f.equity,
  abierto: (f) => f.abierto,
  sesgo: (f) => f.pctLargo,
  exposicion: (f) => f.exposicion,
  upnl: (f) => f.upnl,
  liq: (f) => (f.liq ? f.liq.dist : null),
  pnlHistorico: (f) => f.pnlHistorico,
  mayor: (f) => (f.mayor ? f.mayor.usd : null),
};

export const COLUMNAS_ORDENABLES = Object.keys(VALOR);

/** Ordena sin mutar. Los valores que faltan van siempre al final, sea cual sea la dirección. */
export function ordenarFilas(filas, clave, dir = 'desc') {
  const val = VALOR[clave];
  if (!val) return [...filas];
  const signo = dir === 'asc' ? 1 : -1;
  return filas
    .map((f, i) => ({ f, i, v: val(f) }))
    .sort((a, b) => {
      const an = !fin(a.v);
      const bn = !fin(b.v);
      if (an || bn) return an === bn ? a.i - b.i : an ? 1 : -1;
      return a.v === b.v ? a.i - b.i : (a.v - b.v) * signo;
    })
    .map((x) => x.f);
}

/** 'direccional' (todo lo que no es carry), 'carry' o 'todas'. */
export function filtrarEstilo(filas, estilo) {
  if (estilo === 'carry') return filas.filter((f) => f.carry);
  if (estilo === 'direccional') return filas.filter((f) => !f.carry);
  return filas;
}
