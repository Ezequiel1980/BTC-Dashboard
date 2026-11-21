// Contexto macro (liquidez neta de la Fed, tasas, COT de la CFTC): cálculos DESCRIPTIVOS sobre lo que escribe contexto_macro.py.
// Nada de esto se validó contra el retorno de BTC: es para ubicarse, no una señal. El percentil sólo dice "dónde está hoy respecto de su propia
// historia", no qué va a pasar.

export const CATEGORIAS_COT = [
  { clave: 'dealer', nombre: 'Intermediarios (dealers)', nota: 'bancos y mesas que arman mercado; suelen estar del lado opuesto a los demás' },
  { clave: 'asset', nombre: 'Gestores de activos', nota: 'fondos tradicionales y de inversión institucional' },
  { clave: 'lev', nombre: 'Fondos apalancados', nota: 'hedge funds; incluye la base trade (largo spot/ETF contra corto en futuros CME)' },
  { clave: 'other', nombre: 'Otros reportables', nota: 'otras grandes cuentas que superan el umbral de reporte' },
  { clave: 'nonrept', nombre: 'No reportables', nota: 'cuentas chicas, por diferencia' },
];

/**
 * Percentil (0–100) de `valor` dentro de `historia`: qué porcentaje de las observaciones es MENOR o igual. Con menos de `minimo` datos no se
 * calcula: un percentil sobre 5 semanas no dice nada.
 */
export function percentil(valor, historia, minimo = 26) {
  const h = (historia ?? []).filter((x) => Number.isFinite(x));
  if (!Number.isFinite(valor) || h.length < minimo) return null;
  return (h.filter((x) => x <= valor).length / h.length) * 100;
}

/**
 * Por categoría: largos, cortos, neto, cambio contra la semana anterior, neto como % del interés abierto y percentil del neto/OI en toda
 * la historia disponible. `mercado` es { serie: [{fecha, oi, dealer:[l,s], ...}] } ascendente por fecha.
 */
export function resumenCot(mercado) {
  const serie = mercado?.serie ?? [];
  if (!serie.length) return null;
  const u = serie[serie.length - 1];
  const p = serie.length > 1 ? serie[serie.length - 2] : null;
  const filas = CATEGORIAS_COT.map((c) => {
    const [l, s] = u[c.clave];
    const neto = l - s;
    const netoPrev = p ? p[c.clave][0] - p[c.clave][1] : null;
    const hist = serie.filter((x) => x.oi > 0).map((x) => (x[c.clave][0] - x[c.clave][1]) / x.oi);
    return {
      ...c, largos: l, cortos: s, neto, cambioSemanal: netoPrev == null ? null : neto - netoPrev,
      netoPctOi: u.oi > 0 ? neto / u.oi : null,
      percentil: u.oi > 0 ? percentil(neto / u.oi, hist) : null,
    };
  });
  return { fecha: u.fecha, oi: u.oi, semanas: serie.length, filas };
}

/** Filtra la serie de liquidez neta al último tramo: '1y' | '3y' | 'todo'. */
export function tramo(serie, cual) {
  if (!serie?.length || cual === 'todo') return serie ?? [];
  const meses = cual === '1y' ? 12 : 36;
  const ult = new Date(`${serie[serie.length - 1].fecha}T00:00:00Z`);
  const corte = new Date(Date.UTC(ult.getUTCFullYear(), ult.getUTCMonth() - meses, ult.getUTCDate())).toISOString().slice(0, 10);
  return serie.filter((x) => x.fecha >= corte);
}
