/**
 * Los niveles que el precio ya cruzó no pueden ser "el más cercano".
 *
 *     node test-niveles-vivos.mjs
 */
import { resumenTier, paredMasFuerte, sigueVivo } from './src/lib/nivelesVivos.js';

let fallas = 0;
const ok = (c, msg) => { if (!c) { console.log(`  FALLA: ${msg}`); fallas++; } };

// El caso real de ZEC: render a 1.160, precio vivo 1.137.
const niveles = [
  { precio: 1151.80, lado: 'long', valor: 5000 },   // barrido: está arriba
  { precio: 1126.84, lado: 'long', valor: 3000 },
  { precio: 1165.33, lado: 'short', valor: 2000 },
  { precio: 1130.00, lado: 'short', valor: 9000 },  // barrido: está abajo
];
const r = resumenTier(niveles, 1137);
ok(r.nearest?.precio === 1126.84, `cercano debería ser 1126.84, dio ${r.nearest?.precio}`);
ok(r.total === 5000, `total debería contar sólo lo vivo (5000), dio ${r.total}`);

// Antes de que el precio lo cruce, el long de 1151,80 sí estaba vivo.
ok(resumenTier(niveles, 1155).nearest?.precio === 1151.80, 'a 1.155 el long de 1151,80 vive y es el cercano');

// Valores en cero (restos de punto flotante) no cuentan.
ok(resumenTier([{ precio: 1136, lado: 'long', valor: 0 }], 1137).nearest === null,
   'un nivel de valor 0 no es un nivel');

// Sin precio no se inventa nada.
ok(resumenTier(niveles, null).nearest === null, 'sin precio, sin cercano');

// Bordes: igual al precio no está vivo de ningún lado.
ok(!sigueVivo({ precio: 100, lado: 'long' }, 100) && !sigueVivo({ precio: 100, lado: 'short' }, 100),
   'un nivel exactamente en el precio ya se tocó');

// Pared: la de abajo cruzada se descarta aunque sea la que más pesa.
const paredes = [
  { precio: 1136.2, arriba: false, notional: 1e7 },  // borde superior 1136,2 > 1130: cruzada
  { precio: 1161.8, arriba: true, notional: 1e5 },
];
ok(paredMasFuerte(paredes, 1130)?.precio === 1161.8, 'la pared cruzada no se ofrece');
ok(paredMasFuerte(paredes, 1140)?.precio === 1136.2, 'sin cruzar, gana la que más pesa');
ok(paredMasFuerte([], 1140) === null, 'sin candidatos, null');

console.log(fallas ? `\n${fallas} fallas` : '  ok: niveles vivos');
process.exit(fallas ? 1 : 0);
