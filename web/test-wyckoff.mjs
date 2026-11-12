/**
 * El port a JavaScript tiene que dar EXACTAMENTE los eventos de Python.
 *
 *     node test-wyckoff.mjs
 *
 * Los fixtures los genera `investigacion/fixture_wyckoff.py` con velas reales de
 * Binance y la versión de Python (la del preregistro, la que tiene sus tests).
 */
import { readFileSync, readdirSync } from 'node:fs';
import { eventosEstructura, eventosWyckoff, analizar, PARAMS } from './src/lib/wyckoffSmc.js';

let fallas = 0;
const falla = (m) => { console.log(`  FALLA: ${m}`); fallas += 1; };

const archivos = readdirSync('fixtures').filter((f) => f.startsWith('wyckoff_'));
if (!archivos.length) { console.log('  SALTEADO: no hay fixtures'); process.exit(0); }

for (const f of archivos) {
  const d = JSON.parse(readFileSync(`fixtures/${f}`, 'utf8'));
  const h = d.velas.map((v) => v[2]); const l = d.velas.map((v) => v[3]); const c = d.velas.map((v) => v[4]);
  const cmp = (nombre, js, py) => {
    const a = js.map((e) => `${e.i}:${e.tipo}`);
    const b = py.map(([i, t]) => `${i}:${t}`);
    if (a.length !== b.length || a.some((x, k) => x !== b[k])) {
      const primero = a.findIndex((x, k) => x !== b[k]);
      falla(`${f} ${nombre}: JS ${a.length} eventos, Python ${b.length}; primera diferencia en #${primero}: JS ${a[primero]} vs Python ${b[primero]}`);
    } else {
      console.log(`  ok ${f} ${nombre}: ${a.length} eventos idénticos`);
    }
  };
  cmp('estructura', eventosEstructura(h, l, c), d.estructura);
  cmp('wyckoff', eventosWyckoff(h, l, c), d.wyckoff);

  // `analizar` no inventa ni pierde nada: sus spring/upthrust son los de Python espaciados.
  const velas = d.velas.map((v) => ({ time: v[0], open: v[1], high: v[2], low: v[3], close: v[4] }));
  const r = analizar(velas, { maxVelas: velas.length });
  let ultimo = null; const esperados = [];
  for (const [i, t] of d.wyckoff) {
    if (ultimo === null || i - ultimo >= PARAMS.SEPARACION_EVENTOS) { esperados.push(`${i}:${t}`); ultimo = i; }
  }
  const dados = r.wyckoff.map((e) => `${e.i}:${e.tipo}`);
  if (JSON.stringify(dados) !== JSON.stringify(esperados)) falla(`${f} analizar: eventos distintos de los espaciados de Python`);
  if (r.rangos.length !== r.wyckoff.length) falla(`${f}: hay un rango por cada evento`);
  for (const g of r.rangos) if (!(g.techo > g.piso && g.hasta > g.desde)) falla(`${f}: rango inválido`);
}

// Con pocas velas no hace nada (y no revienta).
if (analizar([]).wyckoff.length || analizar(null).estructura.length) falla('con pocas velas debe devolver vacío');

console.log(fallas ? `\n${fallas} fallas` : '  ok: wyckoff JS == Python');
process.exit(fallas ? 1 : 0);
