import { readFileSync } from 'node:fs';
import { perfilDesde } from './src/lib/perfilEventos.js';
import { paredRelevante, paredMasFuerte } from './src/lib/nivelesVivos.js';
for (const s of ['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'ZECUSDT', 'XRPUSDT']) {
  const j = JSON.parse(readFileSync(`C:/Users/Ezequiel/AppData/Local/Temp/pr/liq_eventos_mapa_${s}.json`, 'utf8'));
  const tf = j.timeframes['1h']; const px = tf.price;
  const filas = perfilDesde(tf, {}).niveles.map((n) => ({ precio: n.precio, lado: n.lado, valor: n.total, porTier: n.porTier }));
  const actual = paredMasFuerte([...(tf.paredes.arriba || []).map((p) => ({ precio: p.desde, notional: p.notional, arriba: true })), ...(tf.paredes.abajo || []).map((p) => ({ precio: p.hasta, notional: p.notional, arriba: false }))], px);
  const fmt = (r) => r ? `${((r.precio - px) / px * 100).toFixed(2)}% ${(r.notional / 1e6).toFixed(1)}M ${(r.niveles || []).join('/')}` : '-';
  console.log(`${s.padEnd(8)} ACTUAL ${fmt(actual).padEnd(26)} | ≥25% ${fmt(paredRelevante(filas, px, { frac: .25 })).padEnd(26)} | ≥35% ${fmt(paredRelevante(filas, px)).padEnd(26)} | ≥50% ${fmt(paredRelevante(filas, px, { frac: .5 }))}`);
}
