import assert from 'node:assert/strict';
import { fmtUsd, fmtPnl, fmtPx, snapshotIso, lecturaActivo, consensoValido, posicionesValidas } from './ballenasVista.js';

// Formato es-AR: coma decimal, signo menos tipográfico.
assert.equal(fmtUsd(108_099_774), '$108,1M');
assert.equal(fmtUsd(1_211_067_400), '$1,21B');
assert.equal(fmtUsd(12_345), '$12K');
assert.equal(fmtUsd(950.4), '$950');
assert.equal(fmtUsd(-137_856_388), '−$137,9M');
// Bordes de cada escala.
assert.equal(fmtUsd(1_000_000), '$1,0M');
assert.equal(fmtUsd(1_000_000_000), '$1,00B');
assert.equal(fmtUsd(1_000), '$1K');
assert.equal(fmtUsd(null), '—');
assert.equal(fmtUsd(NaN), '—');
assert.equal(fmtPnl(1_217_139), '+$1,2M');
assert.equal(fmtPnl(-5000), '−$5K');
assert.equal(fmtPnl(undefined), '—');
assert.equal(fmtPx(82_100.4), '82.100');
assert.equal(fmtPx(1393.11), '1.393');
assert.equal(fmtPx(100), '100');
assert.equal(fmtPx(99.5), '99,50');
assert.equal(fmtPx(1), '1,00');
assert.equal(fmtPx(3.456), '3,46');
assert.equal(fmtPx(0.012345), '0,0123');

// Instante del tracker (UTC sin zona) -> ISO con Z.
assert.equal(snapshotIso('2026-09-09 03:22:31'), '2026-09-09T03:22:31Z');
assert.equal(snapshotIso('2026-09-09T03:22:31Z'), '2026-09-09T03:22:31Z');
assert.equal(snapshotIso('basura'), null);
assert.equal(snapshotIso(null), null);

// Lectura de un activo: lado dominante del dinero direccional.
const btc = { coin: 'BTC', dir_long_usd: 4_785_680, dir_short_usd: 11_277_662, dir_n_long: 2, dir_n_short: 3, dir_total_usd: 16_063_342, dir_pct_short: 0.702, top_wallet_share: 0.5, carry_long_usd: 0, carry_short_usd: 1000 };
const l = lecturaActivo(btc);
assert.equal(l.lado, 'corto');
assert.equal(l.pct, 70);
assert.equal(l.nTotal, 5);
assert.equal(l.unaSolaBallena, false);
assert.equal(l.carryUsd, 1000);

const largo = lecturaActivo({ coin: 'ETH', dir_total_usd: 100, dir_pct_short: 0.2, dir_n_long: 3, dir_n_short: 1 });
assert.equal(largo.lado, 'largo');
assert.equal(largo.pct, 80);

// Parejo: no se inventa una inclinación con 55 % o menos.
assert.equal(lecturaActivo({ coin: 'SOL', dir_total_usd: 100, dir_pct_short: 0.52 }).lado, 'parejo');
assert.equal(lecturaActivo({ coin: 'SOL', dir_total_usd: 100, dir_pct_short: 0.45 }).lado, 'parejo');
// Borde exacto: 55 % sigue siendo parejo.
assert.equal(lecturaActivo({ coin: 'SOL', dir_total_usd: 100, dir_pct_short: 0.55 }).lado, 'parejo');
assert.equal(lecturaActivo({ coin: 'SOL', dir_total_usd: 100, dir_pct_short: 0.45 }).pct, 55);
// Justo en el borde: 56 % ya es una inclinación.
assert.equal(lecturaActivo({ coin: 'SOL', dir_total_usd: 100, dir_pct_short: 0.56 }).lado, 'corto');

// Una sola ballena: 90 % o más del dinero.
assert.equal(lecturaActivo({ coin: 'X', dir_total_usd: 10, dir_pct_short: 1, top_wallet_share: 0.9 }).unaSolaBallena, true);
assert.equal(lecturaActivo({ coin: 'X', dir_total_usd: 10, dir_pct_short: 1, top_wallet_share: 0.89 }).unaSolaBallena, false);

// Sin dinero direccional no hay lectura.
assert.equal(lecturaActivo({ coin: 'X', dir_total_usd: 0 }), null);
assert.equal(lecturaActivo(null), null);

// Sin dir_pct_short se calcula de los montos.
assert.equal(lecturaActivo({ coin: 'X', dir_total_usd: 100, dir_short_usd: 75, dir_long_usd: 25 }).pct, 75);

// Validación de forma.
assert.equal(consensoValido({ snapshot_at: 'x', books: {}, assets: [] }), true);
assert.equal(consensoValido({ snapshot_at: null, books: {}, assets: [] }), false);
assert.equal(consensoValido({ snapshot_at: 'x', books: {} }), false);
assert.equal(consensoValido('<html>'), false);
assert.equal(consensoValido(null), false);
assert.equal(posicionesValidas({ wallets: [] }), true);
assert.equal(posicionesValidas({ wallets: null }), false);
assert.equal(posicionesValidas('<html>'), false);

console.log('ballenasVista: ok');
