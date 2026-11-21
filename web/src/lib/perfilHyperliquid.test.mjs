import assert from 'node:assert/strict';
import fs from 'node:fs';
import { activosDisponibles, perfilReal, precioMarca } from './perfilHyperliquid.js';

const cerca = (a, b, t = 1e-6) => assert.ok(Math.abs(a - b) < t, `${a} !~ ${b}`);
// marca = entrada + pnl/szi: largo 2 BTC entrada 100 con pnl +20 -> 110; corto -2 entrada 120 con pnl +20 -> 110
const largo = { coin: 'BTC', szi: 2, position_value_usd: 220, entry_px: 100, unrealized_pnl: 20, leverage: 10, liquidation_px: 91 };
const corto = { coin: 'BTC', szi: -2, position_value_usd: 220, entry_px: 120, unrealized_pnl: 20, leverage: 5, liquidation_px: 132 };
cerca(precioMarca([largo, corto]), 110);
assert.equal(precioMarca([]), null);
// la marca es la MEDIANA: un valor atípico (y el orden) no la mueve
const pos = (e) => ({ szi: 1, entry_px: e, unrealized_pnl: 0 });
cerca(precioMarca([pos(200), pos(100), pos(110)]), 110);
cerca(precioMarca([pos(100), pos(110), pos(120), pos(1000)]), 115);
assert.equal(precioMarca([{ coin: 'X', szi: 0, entry_px: 1, unrealized_pnl: 0 }]), null);

const W = [
  { wallet: '0xaaa', book_style: 'directional', positions: [largo, { ...corto, position_value_usd: 100, liquidation_px: 140 }, { coin: 'ETH', szi: 1, position_value_usd: 5, entry_px: 1, unrealized_pnl: 0, liquidation_px: 0.5 }] },
  { wallet: '0xbbb', book_style: 'carry', positions: [{ ...corto, position_value_usd: 1000, liquidation_px: 150 }] },
  { wallet: '0xccc', book_style: 'directional', positions: [{ ...largo, position_value_usd: 50, liquidation_px: null }, { ...largo, position_value_usd: 70, liquidation_px: 10 }] },
];

// activos: ordenados por exposición
assert.deepEqual(activosDisponibles(W).map((a) => a.coin), ['BTC', 'ETH']);

// por defecto el carry NO entra y se declara aparte; lo sin precio de liquidación y lo fuera de rango también
const p = perfilReal(W, 'BTC', { rangoPct: 0.4, bins: 20 });
cerca(p.marca, 110);
assert.equal(p.incluidas.n, 2);                                   // largo 91 y corto 140
cerca(p.incluidas.usd, 220 + 100);
assert.equal(p.excluidas.carry.n, 1); cerca(p.excluidas.carry.usd, 1000);
assert.equal(p.excluidas.sinLiq.n, 1); cerca(p.excluidas.sinLiq.usd, 50);
assert.equal(p.excluidas.fueraRango.n, 1); cerca(p.excluidas.fueraRango.usd, 70);
assert.equal(p.muestra.wallets, 3); assert.equal(p.muestra.n, 5);
// lo contado no se pierde: incluidas + excluidas = muestra
cerca(p.incluidas.usd + p.excluidas.carry.usd + p.excluidas.sinLiq.usd + p.excluidas.fueraRango.usd, p.muestra.usd);
// las filas suman lo incluido, van de precio alto a bajo y los largos caen por debajo de la marca
cerca(p.filas.reduce((s, f) => s + f.long + f.short, 0), p.incluidas.usd);
for (let i = 1; i < p.filas.length; i++) assert.ok(p.filas[i - 1].desde > p.filas[i].desde);
assert.ok(p.filas.filter((f) => f.long > 0).every((f) => f.hasta <= p.marca));
assert.ok(p.filas.filter((f) => f.short > 0).every((f) => f.desde >= p.marca));
cerca(p.maxUsd, Math.max(...p.filas.map((f) => f.long + f.short)));

// con carry incluido suma la posición cubierta
const pc = perfilReal(W, 'BTC', { incluirCarry: true, rangoPct: 0.4, bins: 20 });
assert.equal(pc.incluidas.n, 3); assert.equal(pc.excluidas.carry.n, 0);
// rango más ancho recupera la de 10
const pa = perfilReal(W, 'BTC', { rangoPct: 0.95, bins: 20 });
assert.equal(pa.excluidas.fueraRango.n, 0); assert.equal(pa.incluidas.n, 3);
// un activo sin posiciones o sin marca -> null
assert.equal(perfilReal(W, 'DOGE'), null);
assert.equal(perfilReal([], 'BTC'), null);
assert.equal(perfilReal(null, 'BTC'), null);
// el borde superior cae en la última fila, no se pierde
const borde = perfilReal([{ wallet: 'w', book_style: 'directional', positions: [{ ...corto, liquidation_px: 110 * 1.4 }] }], 'BTC', { rangoPct: 0.4, bins: 10 });
assert.equal(borde.incluidas.n, 1);

// datos reales de la VM, si hay una copia: ningún dato se pierde y todo cierra
const fx = process.env.HL_POS_FIXTURE;
if (fx && fs.existsSync(fx)) {
  const d = JSON.parse(fs.readFileSync(fx, 'utf-8'));
  for (const a of activosDisponibles(d.wallets).slice(0, 6)) {
    const r = perfilReal(d.wallets, a.coin);
    if (!r) continue;
    cerca(r.incluidas.usd + r.excluidas.carry.usd + r.excluidas.sinLiq.usd + r.excluidas.fueraRango.usd, r.muestra.usd, 1e-3 * r.muestra.usd);
  }
}

console.log('perfilHyperliquid: OK');
