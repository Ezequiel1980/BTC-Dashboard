/**
 * Los niveles que el precio ya cruzó no pueden ser "el más cercano".
 *
 *     node test-niveles-vivos.mjs
 */
import { resumenTier, paredMasFuerte, sigueVivo, mayorPool } from './src/lib/nivelesVivos.js';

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

// Mayor pool: gana la zona con más liquidez aunque esté lejos, dentro de la banda.
const filas = [
  { precio: 99.8, lado: 'long', valor: 100 },     // cerca, chico
  { precio: 97.0, lado: 'long', valor: 400 },     // lejos, grande (zona de 3 filas)
  { precio: 96.95, lado: 'long', valor: 300 },
  { precio: 96.9, lado: 'long', valor: 300 },
  { precio: 100.5, lado: 'short', valor: 500 },
  { precio: 93.0, lado: 'long', valor: 9999 },    // fuera de la banda de 5%
  { precio: 101.0, lado: 'long', valor: 9999 },   // long por encima del precio: barrido
];
const m = mayorPool(filas, 100);
ok(m && m.lado === 'long' && Math.abs(m.notional - 1000) < 1e-9, `mayor pool: esperaba 1000 de longs, dio ${JSON.stringify(m)}`);
ok(m && m.precio > 96.9 && m.precio < 97.0, 'el precio de la zona es el promedio ponderado');
ok(mayorPool(filas, 100, 0.01)?.lado === 'short', 'con banda de 1% sólo entra el short de 100,5');
ok(mayorPool([], 100) === null && mayorPool(filas, null) === null, 'sin filas o sin precio, null');
ok(mayorPool([{ precio: 100.2, lado: 'long', valor: 50 }], 100) === null, 'un long por encima del precio no cuenta');

// ── paredRelevante: la zona RELEVANTE más próxima, no cualquier pool al lado ───
import { zonasDeLiquidez, paredRelevante, FRAC_RELEVANTE } from './src/lib/nivelesVivos.js';
{
  const P = 1000;
  const fs = [
    { precio: 1003, lado: 'short', valor: 1, porTier: { x100: 1 } },                    // 0,3%: chiquita, pegada al precio
    { precio: 1014, lado: 'short', valor: 20, porTier: { x25: 12, x50: 8 } },           // 1,4%: la que importa
    { precio: 1015, lado: 'short', valor: 10, porTier: { x25: 6, x50: 4 } },            // misma zona (a <0,5%)
    { precio: 990, lado: 'long', valor: 5, porTier: { x50: 5 } },                       // 1,0%: 5 de 30 = 17%, no alcanza
    { precio: 930, lado: 'long', valor: 99, porTier: { x10: 99 } },                     // 7%: fuera de ±5%
    { precio: 1010.0, lado: 'long', valor: 99, porTier: { x10: 99 } },                  // long por encima del precio: barrido
  ];
  const z = zonasDeLiquidez(fs, P);
  ok(z.length === 3, `3 zonas vivas (una chica, la grande fusionada, un long), hay ${z.length}`);
  const grande = z.find((x) => x.lado === 'short' && x.notional > 25);
  ok(grande && Math.abs(grande.notional - 30) < 1e-9, 'las filas contiguas son UNA zona (20+10)');
  ok(grande && grande.niveles[0] === 'x25' && grande.niveles[1] === 'x50', `apalancamientos por peso: ${grande?.niveles}`);

  const r = paredRelevante(fs, P);
  ok(r && r.esPared && r.arriba && Math.abs(r.precio - 1014) < 1e-9, `la pared es la grande (borde 1014), no la de 1003: ${JSON.stringify(r)}`);
  ok(r && Math.abs(r.fraccionDelMayor - 1) < 1e-9, 'es la mayor de ±5%');
  // con umbral bajo, la chica de 3% del mayor sigue sin entrar y el long de 17% entra
  ok(paredRelevante(fs, P, { frac: 0.1 })?.precio === 990, 'con frac 10% gana el long de 1% (el más cercano que califica)');
  ok(FRAC_RELEVANTE === 0.35, 'el umbral por defecto es 35%');
  // el largo que el precio ya cruzó no cuenta: a 1020 los shorts de 1003..1015 ya fueron barridos
  ok(paredRelevante(fs, 1020)?.lado !== 'short', 'los shorts por debajo del precio no son pared');
  ok(paredRelevante([], P) === null && paredRelevante(fs, null) === null, 'sin filas o sin precio, null');
  ok(paredRelevante([{ precio: 1001, lado: 'short', valor: 0 }], P) === null, 'valor 0 no es una zona');
}

console.log(fallas ? `\n${fallas} fallas` : '  ok: niveles vivos');
process.exit(fallas ? 1 : 0);
