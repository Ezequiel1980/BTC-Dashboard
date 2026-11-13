/**
 * Lógica de filtrado de los flujos on-chain, sin React: se prueba aparte (flujosFiltros.test.mjs).
 */

export const CLASE = { USDT: 'stable', USDC: 'stable', WBTC: 'BTC', BTC: 'BTC', ETH: 'ETH' };
// La cantidad en unidades sólo se puede comparar si todo lo elegido tiene la misma unidad: BTC (WBTC), ETH o stablecoins
// (1 unidad ≈ 1 USD). Con "todos" o "BTC y ETH" se mezclarían unidades distintas.
const MEZCLAN_UNIDADES = ['todos', 'btceth'];
export const cantidadAplicable = (activo) => !MEZCLAN_UNIDADES.includes(activo);

export function coincideActivo(e, activo) {
  if (activo === 'todos') return true;
  if (activo === 'btceth') return CLASE[e.activo] === 'BTC' || CLASE[e.activo] === 'ETH';
  return CLASE[e.activo] === activo || e.activo === activo;
}

/** Todos los filtros menos el de tipo (la columna de la derecha reparte por tipo ella misma). */
export function aplicarBase(eventos, f, referencia) {
  const desde = new Date(referencia).getTime() - f.ventana * 3600_000;
  const cant = Number(f.minCantidad) || 0;
  const unico = cantidadAplicable(f.activo);
  return eventos.filter((e) => {
    if (new Date(e.t).getTime() < desde) return false;
    if (!coincideActivo(e, f.activo)) return false;
    if (e.usd < f.minUsd) return false;
    if (unico && cant && e.monto < cant) return false;
    if (f.exchange && e.de_nombre !== f.exchange && e.a_nombre !== f.exchange) return false;
    if (f.ocultarAnonimas && !e.de_nombre && !e.a_nombre && e.tipo === 'transferencia') return false;
    return true;
  });
}

export function netoPorClase(eventos) {
  const out = {};
  for (const e of eventos) {
    const c = CLASE[e.activo];
    if (!c) continue;
    const o = (out[c] ||= { entra: 0, sale: 0, nEntra: 0, nSale: 0 });
    if (e.tipo === 'entrada_exchange') { o.entra += e.usd; o.nEntra += 1; }
    if (e.tipo === 'salida_exchange') { o.sale += e.usd; o.nSale += 1; }
  }
  return out;
}
