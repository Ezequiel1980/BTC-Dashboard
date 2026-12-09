import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { COLORES, MOVIMIENTO } from './tema.js';

const ruta = (r) => fileURLToPath(new URL(r, import.meta.url));
const css = readFileSync(ruta('../../lt/lt.css'), 'utf8');
const token = (nombre) => {
  const m = css.match(new RegExp(`${nombre}:\\s*([^;]+);`));
  assert.ok(m, `falta el token ${nombre} en lt.css`);
  return m[1].trim();
};
const mismo = (a, b, que) => assert.equal(a.toLowerCase(), b.toLowerCase(), `${que}: tema.js y lt.css se separaron`);

// colores: el espejo JS coincide con los tokens
COLORES.serie.forEach((c, i) => mismo(c, token(`--ch-${i + 1}`), `--ch-${i + 1}`));
mismo(COLORES.pos, token('--pos'), '--pos');
mismo(COLORES.neg, token('--neg'), '--neg');
mismo(COLORES.warn, token('--warn'), '--warn');
mismo(COLORES.grilla, token('--ch-grid'), '--ch-grid');
mismo(COLORES.eje, token('--ch-axis'), '--ch-axis');
mismo(COLORES.cruz, token('--ch-crosshair'), '--ch-crosshair');
mismo(COLORES.texto, token('--tx-primary'), '--tx-primary');
mismo(COLORES.fondoTip, token('--bg-raised'), '--bg-raised');
mismo(COLORES.bordeTip, token('--bd-default'), '--bd-default');

// duraciones
assert.equal(token('--motion-enter'), `${MOVIMIENTO.entrada}ms`);
assert.equal(token('--motion-update'), `${MOVIMIENTO.actualizacion}ms`);
assert.equal(token('--motion-hover'), `${MOVIMIENTO.hover}ms`);

// el bloque nuevo sólo AGREGA: los tokens que usa el diseño aprobado siguen idénticos a web/diseno/lt.css
const base = readFileSync(ruta('../../../diseno/lt.css'), 'utf8');
for (const t of ['--ch-1', '--ch-2', '--ch-3', '--ch-4', '--ch-grid', '--ch-axis', '--ch-crosshair', '--pos', '--neg', '--bg-raised', '--tx-primary']) {
  const m = base.match(new RegExp(`${t}:\\s*([^;]+);`));
  assert.ok(m, `${t} no está en diseno/lt.css`);
  mismo(m[1].trim(), token(t), `${t} difiere del diseño aprobado`);
}
// y respeta el movimiento reducido
assert.ok(/prefers-reduced-motion: reduce\)\s*\{[^}]*lt-chart-linea-entra/.test(css), 'falta el bloque de movimiento reducido');
console.log('ok: tema');
