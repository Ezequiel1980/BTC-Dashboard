import assert from 'node:assert/strict';
import { flechaSesgo, marcasPorActivo, etiquetaSesgo, liqMasCercana, filaBallena, ordenarFilas, filtrarEstilo, tramoDe, resumenPorTramo, filtrarTramo } from './ballenasTabla.js';

// Etiqueta de sesgo: bordes exactos.
assert.equal(etiquetaSesgo(80), 'muy largo');
assert.equal(etiquetaSesgo(79.9), 'largo');
assert.equal(etiquetaSesgo(60), 'largo');
assert.equal(etiquetaSesgo(59.9), 'parejo');
assert.equal(etiquetaSesgo(40.1), 'parejo');
assert.equal(etiquetaSesgo(40), 'corto');
assert.equal(etiquetaSesgo(20.1), 'corto');
assert.equal(etiquetaSesgo(20), 'muy corto');
assert.equal(etiquetaSesgo(0), 'muy corto');
assert.equal(etiquetaSesgo(null), '—');
assert.equal(etiquetaSesgo(NaN), '—');

// Flecha de la escala.
assert.equal(flechaSesgo('muy largo'), '↗↗');
assert.equal(flechaSesgo('largo'), '↗');
assert.equal(flechaSesgo('parejo'), '—');
assert.equal(flechaSesgo('corto'), '↘');
assert.equal(flechaSesgo('muy corto'), '↘↘');
assert.equal(flechaSesgo('—'), '');
assert.equal(flechaSesgo(undefined), '');

// Marca estimada: entrada + pnl / tamaño. BTC largo: 68000 + 1.500.000/520 = 70884,6
const btcLargo = { coin: 'BTC', szi: 520, position_value_usd: 38e6, entry_px: 68000, unrealized_pnl: 1.5e6, leverage: 5, liquidation_px: 55000 };
const marcas = marcasPorActivo([{ wallet: 'a', positions: [btcLargo] }]);
assert.ok(Math.abs(marcas.BTC - 70884.615) < 0.01);
// Un corto con ganancia: entrada 100, tamaño −10, pnl +50 -> marca 95.
assert.equal(marcasPorActivo([{ positions: [{ coin: 'X', szi: -10, entry_px: 100, unrealized_pnl: 50 }] }]).X, 95);
// Sin datos suficientes no hay marca.
assert.deepEqual(marcasPorActivo([{ positions: [{ coin: 'Y', szi: 0, entry_px: 1, unrealized_pnl: 0 }] }]), {});
assert.deepEqual(marcasPorActivo(null), {});

// Liquidación más cercana: largo -> (marca - liq) / marca; corto -> (liq - marca) / marca.
const m = { BTC: 100, ETH: 100 };
const l1 = liqMasCercana([{ coin: 'BTC', szi: 1, liquidation_px: 80 }], m);
assert.equal(l1.dist, 0.2); assert.equal(l1.lado, 'largo');
const l2 = liqMasCercana([{ coin: 'BTC', szi: -1, liquidation_px: 130 }], m);
assert.ok(Math.abs(l2.dist - 0.3) < 1e-12); assert.equal(l2.lado, 'corto');
// Elige la más cercana entre varias.
const l3 = liqMasCercana([
  { coin: 'BTC', szi: 1, liquidation_px: 80 },
  { coin: 'ETH', szi: -1, liquidation_px: 110 },
], m);
assert.equal(l3.coin, 'ETH');
assert.ok(Math.abs(l3.dist - 0.1) < 1e-12);
// Marca ya cruzó la liquidación: distancia 0, no negativa.
assert.equal(liqMasCercana([{ coin: 'BTC', szi: 1, liquidation_px: 120 }], m).dist, 0);
// Sin liquidación informada o sin marca: no cuenta.
assert.equal(liqMasCercana([{ coin: 'BTC', szi: 1, liquidation_px: null }], m), null);
assert.equal(liqMasCercana([{ coin: 'BTC', szi: 1, liquidation_px: 0 }], m), null);
assert.equal(liqMasCercana([{ coin: 'ZZZ', szi: 1, liquidation_px: 5 }], m), null);
assert.equal(liqMasCercana(null, m), null);

// Fila completa.
const w = { wallet: 'w1', perps_account_value: 20e6, long_usd: 38e6, short_usd: 4e6, n_positions: 2, unrealized_pnl: 1.25e6, book_style: 'directional', pnl_alltime: 132e6,
  positions: [btcLargo, { coin: 'ETH', szi: -2000, position_value_usd: 4e6, entry_px: 2000, unrealized_pnl: -1e5, liquidation_px: 3000 }] };
const f = filaBallena(w, marcas);
assert.equal(f.abierto, 42e6);
assert.ok(Math.abs(f.pctLargo - (38 / 42) * 100) < 1e-9);
assert.equal(f.sesgo, 'muy largo');
assert.equal(f.exposicion, 2.1);
assert.equal(f.mayor.coin, 'BTC'); assert.equal(f.mayor.lado, 'largo');
assert.equal(f.pnlHistorico, 132e6);
assert.equal(f.carry, false);
assert.ok(f.liq);
// Sin equity no hay exposición; sin dinero abierto no hay sesgo.
assert.equal(filaBallena({ wallet: 'x', perps_account_value: 0, long_usd: 5, short_usd: 5, positions: [] }, {}).exposicion, null);
const vacia = filaBallena({ wallet: 'x', perps_account_value: 10, positions: [] }, {});
assert.equal(vacia.pctLargo, null); assert.equal(vacia.sesgo, '—'); assert.equal(vacia.mayor, null);
assert.equal(filaBallena({ wallet: 'c', book_style: 'carry', positions: [] }, {}).carry, true);

// Orden: descendente, ascendente, faltantes al final en las dos direcciones, y no muta.
const a = { equity: 5 }, b = { equity: 9 }, c = { equity: null }, d = { equity: 1 };
const lista = [a, c, b, d];
assert.deepEqual(ordenarFilas(lista, 'equity', 'desc'), [b, a, d, c]);
assert.deepEqual(ordenarFilas(lista, 'equity', 'asc'), [d, a, b, c]);
assert.deepEqual(lista, [a, c, b, d]);
assert.deepEqual(ordenarFilas(lista, 'noexiste', 'desc'), lista);
// Estable con empates.
const e1 = { equity: 3, id: 1 }, e2 = { equity: 3, id: 2 };
assert.deepEqual(ordenarFilas([e1, e2], 'equity', 'desc'), [e1, e2]);
// Por liquidación: la más cercana primero en ascendente.
const near = { liq: { dist: 0.05 } }, far = { liq: { dist: 0.4 } }, none = { liq: null };
assert.deepEqual(ordenarFilas([far, none, near], 'liq', 'asc'), [near, far, none]);

// Filtro por estilo.
const fs = [{ carry: true }, { carry: false }, { carry: false }];
assert.equal(filtrarEstilo(fs, 'direccional').length, 2);
assert.equal(filtrarEstilo(fs, 'carry').length, 1);
assert.equal(filtrarEstilo(fs, 'todas').length, 3);

// Tramos de tamaño: bordes (desde inclusive, hasta exclusive), vacíos y ponderación por dólares.
const F = (abierto, largo, corto) => ({ abierto, largo, corto });
assert.equal(tramoDe(F(0, 0, 0)), null);
assert.equal(tramoDe(F(999999, 0, 0)), 'menos1');
assert.equal(tramoDe(F(1e6, 0, 0)), '1a10');
assert.equal(tramoDe(F(10e6, 0, 0)), '10a50');
assert.equal(tramoDe(F(50e6, 0, 0)), 'mas50');
assert.equal(tramoDe(null), null);
const filasT = [F(2e6, 1.5e6, 0.5e6), F(3e6, 0, 3e6), F(60e6, 60e6, 0)];
const rt = resumenPorTramo(filasT);
assert.equal(rt.length, 4);
assert.equal(rt[0].n, 0); assert.equal(rt[0].pctLargo, null); assert.equal(rt[0].pocas, false);
assert.equal(rt[1].n, 2); assert.equal(rt[1].abierto, 5e6); assert.equal(rt[1].pctLargo, 30); assert.equal(rt[1].sesgo, 'corto'); assert.equal(rt[1].flecha, '↘'); assert.equal(rt[1].pocas, true);
assert.equal(rt[3].pctLargo, 100); assert.equal(rt[3].sesgo, 'muy largo');
const cinco = resumenPorTramo(Array.from({ length: 5 }, () => F(2e6, 1e6, 1e6)));
assert.equal(cinco[1].pocas, false); assert.equal(cinco[1].sesgo, 'parejo');
assert.equal(filtrarTramo(filasT, '1a10').length, 2);
assert.equal(filtrarTramo(filasT, null).length, 3);
assert.equal(filtrarTramo(filasT, 'menos1').length, 0);

console.log('ballenasTabla: ok');
