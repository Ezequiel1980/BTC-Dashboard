// node src/lib/flujosFiltros.test.mjs — la lógica de filtros y el neto con exchanges de la tarjeta de flujos.
import assert from 'node:assert/strict';
import { aplicarBase, cantidadAplicable, netoPorClase } from './flujosFiltros.js';

const REF = '2026-11-13T18:00:00Z';
const ev = (id, minutos, activo, monto, usd, tipo, dn = null, an = null) => ({
  id, t: new Date(new Date(REF).getTime() - minutos * 60000).toISOString(), activo, monto, usd, tipo, de_nombre: dn, a_nombre: an,
});
const F0 = { ventana: 24, activo: 'todos', tipos: [], minUsd: 0, minCantidad: '', exchange: '', ocultarAnonimas: false };
const E = [
  ev('a', 5, 'USDC', 67e6, 67e6, 'entrada_exchange', null, 'Coinbase 10'),
  ev('b', 12, 'ETH', 6200, 22e6, 'entrada_exchange', null, 'Binance 14'),
  ev('c', 20, 'WBTC', 410, 38e6, 'salida_exchange', 'Binance 14', null),
  ev('d', 70, 'USDC', 25e6, 25e6, 'transferencia'),
  ev('e', 300, 'ETH', 9000, 31e6, 'salida_exchange', 'Coinbase 10', null),
  ev('f', 1500, 'USDT', 50e6, 50e6, 'entre_exchanges', 'Binance 14', 'Coinbase 10'),
  ev('g', 2000, 'USDC', 99e6, 99e6, 'entrada_exchange', null, 'Binance 14'),
];
const ids = (f) => aplicarBase(E, { ...F0, ...f }, REF).map((e) => e.id).join('');

assert.equal(ids({}), 'abcde', 'la ventana de 24 h deja afuera lo de hace 25 y 33 horas');
assert.equal(ids({ ventana: 1 }), 'abc', '5, 12 y 20 minutos están dentro de 1 h; los 70 no');
assert.equal(ids({ ventana: 48 }), 'abcdefg');
assert.equal(ids({ activo: 'stable' }), 'ad');
assert.equal(ids({ activo: 'BTC' }), 'c', 'BTC es WBTC');
assert.equal(ids({ activo: 'ETH' }), 'be');
assert.equal(ids({ activo: 'btceth' }), 'bce');
assert.equal(ids({ minUsd: 30e6 }), 'ace', '67M, 38M y 31M pasan; 22M y 25M no');
assert.equal(ids({ activo: 'ETH', minCantidad: '7000' }), 'e', 'cantidad mínima en unidades, con un activo puntual');
assert.equal(ids({ activo: 'USDC', minCantidad: '30000000' }), 'a');
assert.equal(ids({ activo: 'ETH', minCantidad: '7000', minUsd: 0 }).includes('b'), false);
assert.equal(ids({ activo: 'stable', minCantidad: '30000000' }), 'a', 'stablecoins: 1 unidad ≈ 1 USD, la cantidad se puede aplicar');
assert.equal(ids({ activo: 'btceth', minCantidad: '99999999' }), 'bce', 'con BTC y ETH juntos la cantidad se ignora: serían unidades distintas');
assert.equal(ids({ activo: 'todos', minCantidad: '99999999' }), 'abcde', 'con todos los activos también');
assert.equal(cantidadAplicable('todos'), false);
assert.equal(cantidadAplicable('btceth'), false);
assert.equal(cantidadAplicable('ETH'), true);
assert.equal(ids({ exchange: 'Binance 14' }), 'bc');
assert.equal(ids({ ocultarAnonimas: true }), 'abce', 'oculta sólo las transferencias entre direcciones sin etiqueta');

const n = netoPorClase(aplicarBase(E, { ...F0 }, REF));
assert.deepEqual(n.stable, { entra: 67e6, sale: 0, nEntra: 1, nSale: 0 });
assert.deepEqual(n.ETH, { entra: 22e6, sale: 31e6, nEntra: 1, nSale: 1 });
assert.deepEqual(n.BTC, { entra: 0, sale: 38e6, nEntra: 0, nSale: 1 });
assert.equal(netoPorClase(aplicarBase(E, { ...F0, ventana: 48 }, REF)).stable.entra, 67e6 + 99e6, 'la ventana cambia el neto');
assert.deepEqual(netoPorClase([]), {});
// BTC nativo y WBTC son la misma clase
const EB = [ev('x', 5, 'BTC', 900, 63e6, 'btc_dormidas'), ev('y', 6, 'WBTC', 410, 38e6, 'salida_exchange', 'Binance 14', null)];
assert.equal(aplicarBase(EB, { ...F0, activo: 'BTC' }, REF).length, 2);
assert.equal(aplicarBase(EB, { ...F0, activo: 'BTC', minCantidad: '500' }, REF).map((e) => e.id).join(''), 'x', 'cantidad en BTC');
assert.deepEqual(netoPorClase(EB), { BTC: { entra: 0, sale: 38e6, nEntra: 0, nSale: 1 } });
console.log('flujosFiltros: ok');
