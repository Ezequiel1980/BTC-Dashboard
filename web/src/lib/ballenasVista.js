// Funciones puras de la pestaña Ballenas (Smart Money): formato es-AR, lectura de un activo y validación de las
// respuestas del tracker. Sin React ni fetch, para poder probarlas con `node`.

const nf = (digits) => new Intl.NumberFormat('es-AR', { minimumFractionDigits: digits, maximumFractionDigits: digits });
const NF0 = nf(0);
const NF1 = nf(1);
const NF2 = nf(2);

/** Dólares en forma corta: $1,21B · $108,1M · $12K · $950. Coma decimal, es-AR. */
export function fmtUsd(v) {
  if (v == null || !Number.isFinite(v)) return '—';
  const a = Math.abs(v);
  const signo = v < 0 ? '−' : '';
  if (a >= 1e9) return `${signo}$${NF2.format(a / 1e9)}B`;
  if (a >= 1e6) return `${signo}$${NF1.format(a / 1e6)}M`;
  if (a >= 1e3) return `${signo}$${NF0.format(a / 1e3)}K`;
  return `${signo}$${NF0.format(a)}`;
}

/** Cifra con signo visible (+ / −) para PnL. */
export function fmtPnl(v) {
  if (v == null || !Number.isFinite(v)) return '—';
  return `${v >= 0 ? '+' : ''}${fmtUsd(v)}`;
}

/** Precio con decimales según magnitud, es-AR. */
export function fmtPx(v) {
  if (v == null || !Number.isFinite(v)) return '—';
  if (v >= 100) return NF0.format(v);
  if (v >= 1) return NF2.format(v);
  return new Intl.NumberFormat('es-AR', { maximumSignificantDigits: 3 }).format(v);
}

/**
 * El tracker informa los instantes como "2026-09-09 03:22:31" (UTC, sin zona). Devuelve el ISO con Z para
 * que `Frescura` los entienda, o null si no es una fecha.
 */
export function snapshotIso(s) {
  if (typeof s !== 'string' || !s) return null;
  const t = /Z$|[+-]\d\d:?\d\d$/.test(s) ? s : `${s.replace(' ', 'T')}Z`;
  return Number.isNaN(Date.parse(t)) ? null : t;
}

/**
 * Lectura de un activo del consenso, lista para mostrar.
 * `lado` es el lado dominante del dinero DIRECCIONAL (el carry va aparte y no entra), `pct` su porcentaje
 * entero. Si ninguno pasa de 55 % se dice "parejo" para no inventar una inclinación.
 */
export function lecturaActivo(a) {
  if (!a || !(a.dir_total_usd > 0)) return null;
  const pctCorto = a.dir_pct_short != null ? a.dir_pct_short * 100 : (a.dir_short_usd / a.dir_total_usd) * 100;
  const dom = pctCorto >= 50 ? 'corto' : 'largo';
  const pct = Math.round(dom === 'corto' ? pctCorto : 100 - pctCorto);
  const top = a.top_wallet_share != null ? Math.round(a.top_wallet_share * 100) : null;
  return {
    coin: a.coin,
    lado: pct <= 55 ? 'parejo' : dom,
    pct,
    nLargo: a.dir_n_long ?? 0,
    nCorto: a.dir_n_short ?? 0,
    nTotal: (a.dir_n_long ?? 0) + (a.dir_n_short ?? 0),
    total: a.dir_total_usd,
    topPct: top,
    unaSolaBallena: top != null && top >= 90,
    carryUsd: (a.carry_long_usd || 0) + (a.carry_short_usd || 0),
  };
}

/** ¿La respuesta de /consensus tiene la forma que esperamos? Un 200 con otra cosa no es dato. */
export function consensoValido(d) {
  return !!d && typeof d === 'object' && !!d.snapshot_at && !!d.books && typeof d.books === 'object' && Array.isArray(d.assets);
}

/** ¿La respuesta de /positions (o /muestra-posiciones) tiene lista de wallets? */
export function posicionesValidas(d) {
  return !!d && typeof d === 'object' && Array.isArray(d.wallets);
}
