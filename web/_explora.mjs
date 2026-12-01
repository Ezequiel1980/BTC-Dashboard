import { readFileSync } from 'node:fs';
import { perfilDesde } from './src/lib/perfilEventos.js';
import { paredMasFuerte } from './src/lib/nivelesVivos.js';

function zonas(niveles, precio, ancho = 0.003, banda = 0.10) {
  const out = [];
  for (const lado of ['short', 'long']) {
    let f = niveles.filter((n) => n.lado === lado && (lado === 'short' ? n.precio > precio : n.precio < precio)
      && Math.abs(n.precio - precio) / precio <= banda).map((n) => ({ p: n.precio, v: n.total }));
    while (f.length) {
      // ventana de `ancho` con más liquidez
      f.sort((a, b) => a.p - b.p);
      let mejor = null; let j = 0; let suma = 0;
      for (let i = 0; i < f.length; i++) {
        suma += f[i].v;
        while (f[i].p - f[j].p > ancho * precio) { suma -= f[j].v; j++; }
        if (!mejor || suma > mejor.suma) mejor = { suma, a: j, b: i };
      }
      const seg = f.slice(mejor.a, mejor.b + 1);
      const desde = seg[0].p, hasta = seg[seg.length - 1].p;
      out.push({ lado, desde, hasta, notional: mejor.suma, borde: lado === 'short' ? desde : hasta });
      f = f.filter((x) => x.p < desde || x.p > hasta);
    }
  }
  return out;
}
for (const s of ['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'ZECUSDT', 'XRPUSDT']) {
  const j = JSON.parse(readFileSync(`C:/Users/Ezequiel/AppData/Local/Temp/pr/liq_eventos_mapa_${s}.json`, 'utf8'));
  const tf = j.timeframes['1h']; const px = tf.price;
  const pf = perfilDesde(tf, {});
  const z = zonas(pf.niveles, px).map((x) => ({ ...x, dist: (x.borde - px) / px * 100 }));
  const ref = Math.max(...z.filter((x) => Math.abs(x.dist) <= 5).map((x) => x.notional));
  const actual = paredMasFuerte([...(tf.paredes.arriba || []).map((p) => ({ precio: p.desde, notional: p.notional, arriba: true })), ...(tf.paredes.abajo || []).map((p) => ({ precio: p.hasta, notional: p.notional, arriba: false }))], px);
  console.log(`\n${s} precio ${px.toFixed(2)} | mayor zona ±5%: ${(ref / 1e6).toFixed(1)}M | ACTUAL: ${actual ? `${((actual.precio - px) / px * 100).toFixed(2)}% ${(actual.notional / 1e6).toFixed(1)}M` : '-'}`);
  const top = z.filter((x) => Math.abs(x.dist) <= 10).sort((a, b) => Math.abs(a.dist) - Math.abs(b.dist)).slice(0, 14);
  for (const x of top) console.log(`   ${x.dist >= 0 ? '+' : ''}${x.dist.toFixed(2)}%  ${(x.notional / 1e6).toFixed(1).padStart(6)}M  ${(100 * x.notional / ref).toFixed(0).padStart(3)}% del mayor  ${x.lado}`);
  for (const f of [0.25, 0.35, 0.5]) {
    const r = z.filter((x) => x.notional >= f * ref).sort((a, b) => Math.abs(a.dist) - Math.abs(b.dist))[0];
    console.log(`   regla ≥${f * 100}% del mayor ±5% → ${r ? `${r.dist.toFixed(2)}% ${(r.notional / 1e6).toFixed(1)}M ${r.lado}` : '-'}`);
  }
}
